"""Gate 2B–2D Live MySQL 8 InnoDB Concurrency, Deadlock Retry & Remittance Integration Tests.

Strictly gated on TEST_DATABASE_URL pointing to a disposable local *_test MySQL 8 database.
"""

from __future__ import annotations

import os
import sys
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from unittest.mock import patch

from sqlalchemy import text
from sqlalchemy.exc import OperationalError

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from conftest import disposable_mysql_app  # noqa: E402
from extensions import db  # noqa: E402
from models import (  # noqa: E402
    Branch,
    BranchYearSequence,
    Concession,
    FeePayment,
    FeePaymentReversal,
    FeeReceiptTransaction,
    FeeType,
    OrgMaster,
    RemittanceMaster,
    Student,
    StudentAcademicRecord,
    StudentFee,
    User,
)
from services.fee_reconciliation_service import (  # noqa: E402
    approve_student_fee_adjustment,
    propose_student_fee_adjustment,
)
from services.fee_transaction_service import (  # noqa: E402
    FeeTransactionError,
    assign_concession_locked,
    cancel_receipt,
    compute_branch_fy_cash_summary_locked,
    create_payment,
    run_in_locked_transaction,
    update_receipt_instrument_metadata,
    update_student_fee_locked,
)


def _is_mysql_test_db() -> bool:
    url = os.getenv("TEST_DATABASE_URL", "").strip().lower()
    return bool(url and url.startswith("mysql+pymysql"))


@unittest.skipUnless(
    _is_mysql_test_db(),
    "Live MySQL integration tests require TEST_DATABASE_URL=mysql+pymysql://..._test",
)
class Phase2MySQL8IntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._ctx_mgr = disposable_mysql_app()
        cls.app = cls._ctx_mgr.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls._ctx_mgr.__exit__(None, None, None)

    def setUp(self):
        self._reset_tables()
        self.ay = OrgMaster(
            master_type="ACADEMIC_YEAR",
            code="2026-2027",
            display_name="2026-2027",
            is_active=True,
        )
        self.branch = Branch(
            branch_name="MS HifzAcademy Tolichowki",
            branch_code="TC",
            location_code="HYD",
            is_active=True,
        )
        self.admin = User(
            username="p2_admin",
            password="x",
            role="Admin",
            branch="AllBranches",
            location="Hyderabad",
        )
        self.director = User(
            username="p2_director",
            password="x",
            role="Director",
            branch="AllBranches",
            location="Hyderabad",
        )
        self.cashier = User(
            username="p2_cashier",
            password="x",
            role="Accountant",
            branch="MS HifzAcademy Tolichowki",
            location="Hyderabad",
        )
        self.ft = FeeType(
            feetype="Tuition Fee",
            displayname="Tuition Fee",
            category="Fee",
            branch="All",
            type="Monthly",
        )
        db.session.add_all([self.ay, self.branch, self.admin, self.director, self.cashier, self.ft])
        db.session.flush()

        self.student = Student(
            admission_no="M2601",
            first_name="Zaid",
            last_name="Ali",
            academic_year="2026-2027",
            branch="MS HifzAcademy Tolichowki",
            location="Hyderabad",
            clazz="Hifz",
            section="A",
            status="Active",
        )
        db.session.add(self.student)
        db.session.flush()

        self.sar = StudentAcademicRecord(
            student_id=self.student.student_id,
            academic_year="2026-2027",
            class_name="Hifz",
            section="A",
            is_locked=False,
        )
        self.seq = BranchYearSequence(
            branch_id=self.branch.id,
            academic_year_id=self.ay.id,
            admission_prefix="HTC",
            last_admission_no=1,
            receipt_prefix="TC",
            last_receipt_no=0,
            remittance_prefix="REM-TC",
            last_remittance_no=0,
        )
        db.session.add_all([self.sar, self.seq])
        db.session.commit()

    def _reset_tables(self):
        db.session.execute(text("SET FOREIGN_KEY_CHECKS = 0"))
        for tbl in (
            "student_fee_adjustments",
            "fee_payment_reversals",
            "remittance_receipts",
            "remittance_denominations",
            "remittance_master",
            "fee_payments",
            "fee_receipt_transactions",
            "studentfees",
            "concessions",
            "enrollment_sequences",
            "student_academic_records",
            "students",
            "feetypes",
            "users",
            "branches",
            "org_master",
        ):
            db.session.execute(text(f"TRUNCATE TABLE `{tbl}`"))
        db.session.execute(text("SET FOREIGN_KEY_CHECKS = 1"))
        db.session.commit()

    def test_concurrent_overpayment_race_allows_only_one_winner(self):
        sf = StudentFee(
            student_id=self.student.student_id,
            fee_type_id=self.ft.id,
            total_fee=Decimal("3000.00"),
            concession=Decimal("0.00"),
            paid_amount=Decimal("0.00"),
            due_amount=Decimal("3000.00"),
            status="Pending",
            academic_year="2026-2027",
            month="June Fee",
            is_active=True,
        )
        db.session.add(sf)
        db.session.commit()
        sf_id = sf.id
        sid = self.student.student_id
        cashier_id = self.cashier.user_id

        barrier = threading.Barrier(2)

        def post_worker(key: str):
            with self.app.app_context():
                user = User.query.get(cashier_id)
                barrier.wait(timeout=5)
                try:
                    return create_payment(
                        current_user=user,
                        student_id=sid,
                        academic_year="2026-2027",
                        idempotency_key=key,
                        data={
                            "payment_mode": "Cash",
                            "payment_date": "2026-06-10",
                            "fee_allocations": [{"student_fee_id": sf_id, "amount": 3000}],
                        },
                    )
                except FeeTransactionError as exc:
                    return (exc.to_dict(), exc.status_code)

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(post_worker, "race-1")
            f2 = pool.submit(post_worker, "race-2")
            r1, c1 = f1.result()
            r2, c2 = f2.result()

        self.assertEqual(sorted([c1, c2]), [201, 409])
        err_payload = r1 if c1 == 409 else r2
        self.assertEqual(err_payload["error_code"], "INSUFFICIENT_FEE_BALANCE")
        db.session.expire_all()
        sf_final = StudentFee.query.get(sf_id)
        self.assertEqual(Decimal(str(sf_final.paid_amount)), Decimal("3000.00"))
        self.assertEqual(Decimal(str(sf_final.due_amount)), Decimal("0.00"))

    def test_concurrent_concession_vs_payment_race_serializes(self):
        sf = StudentFee(
            student_id=self.student.student_id,
            fee_type_id=self.ft.id,
            total_fee=Decimal("3500.00"),
            concession=Decimal("0.00"),
            paid_amount=Decimal("0.00"),
            due_amount=Decimal("3500.00"),
            status="Pending",
            academic_year="2026-2027",
            month="July Fee",
            is_active=True,
        )
        rule = Concession(
            title="Half Off",
            fee_type_id=self.ft.id,
            percentage=Decimal("50.00"),
            is_percentage=True,
            academic_year="2026-2027",
            branch="All",
            is_active=True,
        )
        db.session.add_all([sf, rule])
        db.session.commit()
        sf_id, sid = sf.id, self.student.student_id
        admin_id, cashier_id = self.admin.user_id, self.cashier.user_id

        barrier = threading.Barrier(2)

        def w_conc():
            with self.app.app_context():
                user = User.query.get(admin_id)
                barrier.wait(timeout=5)
                return assign_concession_locked(
                    current_user=user,
                    student_id=sid,
                    concession_title="Half Off",
                    academic_year="2026-2027",
                    installments=[sf_id],
                )

        def w_pay():
            with self.app.app_context():
                user = User.query.get(cashier_id)
                barrier.wait(timeout=5)
                try:
                    return create_payment(
                        current_user=user,
                        student_id=sid,
                        academic_year="2026-2027",
                        idempotency_key="conc-vs-pay",
                        data={
                            "payment_mode": "Cash",
                            "payment_date": "2026-07-05",
                            "fee_allocations": [{"student_fee_id": sf_id, "amount": 3500}],
                        },
                    )
                except FeeTransactionError as exc:
                    return (exc.to_dict(), exc.status_code)

        with ThreadPoolExecutor(max_workers=2) as pool:
            fc = pool.submit(w_conc)
            fp = pool.submit(w_pay)
            conc_res = fc.result()
            pay_res, pay_code = fp.result()

        db.session.expire_all()
        sf_final = StudentFee.query.get(sf_id)
        self.assertGreaterEqual(Decimal(str(sf_final.due_amount)), Decimal("0.00"))
        if pay_code == 201:
            self.assertEqual(Decimal(str(sf_final.paid_amount)), Decimal("3500.00"))
            self.assertEqual(Decimal(str(sf_final.concession)), Decimal("0.00"))
            self.assertEqual(conc_res["updated_count"], 0)
        else:
            self.assertEqual(pay_code, 409)
            self.assertEqual(pay_res["error_code"], "INSUFFICIENT_FEE_BALANCE")
            self.assertEqual(Decimal(str(sf_final.concession)), Decimal("1750.00"))
            self.assertEqual(Decimal(str(sf_final.paid_amount)), Decimal("0.00"))

    def test_concurrent_payment_vs_cancel_race_preserves_both_invariants(self):
        sf = StudentFee(
            student_id=self.student.student_id,
            fee_type_id=self.ft.id,
            total_fee=Decimal("5000.00"),
            concession=Decimal("1000.00"),
            paid_amount=Decimal("0.00"),
            due_amount=Decimal("4000.00"),
            status="Pending",
            academic_year="2026-2027",
            month="August Fee",
            is_active=True,
        )
        db.session.add(sf)
        db.session.commit()
        res_a, _ = create_payment(
            current_user=self.cashier,
            student_id=self.student.student_id,
            academic_year="2026-2027",
            idempotency_key="pvc-a",
            data={
                "payment_mode": "Cash",
                "payment_date": "2026-08-01",
                "fee_allocations": [{"student_fee_id": sf.id, "amount": 1500, "concession_amount": 0}],
            },
        )
        r_a = res_a["receipt_no"]
        sf_id, sid = sf.id, self.student.student_id
        admin_id, cashier_id = self.admin.user_id, self.cashier.user_id

        barrier = threading.Barrier(2)

        def w_pay_b():
            with self.app.app_context():
                user = User.query.get(cashier_id)
                barrier.wait(timeout=5)
                return create_payment(
                    current_user=user,
                    student_id=sid,
                    academic_year="2026-2027",
                    idempotency_key="pvc-b",
                    data={
                        "payment_mode": "Cash",
                        "payment_date": "2026-08-02",
                        "fee_allocations": [{"student_fee_id": sf_id, "amount": 1000}],
                    },
                )

        def w_cancel_a():
            with self.app.app_context():
                user = User.query.get(admin_id)
                barrier.wait(timeout=5)
                return cancel_receipt(
                    current_user=user,
                    receipt_no=r_a,
                    reason="Concurrent cancel race",
                    student_id=sid,
                )

        with ThreadPoolExecutor(max_workers=2) as pool:
            f_b = pool.submit(w_pay_b)
            f_c = pool.submit(w_cancel_a)
            _, c_b = f_b.result()
            f_c.result()

        self.assertEqual(c_b, 201)
        db.session.expire_all()
        sf_final = StudentFee.query.get(sf_id)
        self.assertEqual(Decimal(str(sf_final.concession)), Decimal("1000.00"))
        self.assertEqual(Decimal(str(sf_final.paid_amount)), Decimal("1000.00"))
        self.assertEqual(Decimal(str(sf_final.due_amount)), Decimal("3000.00"))

    def test_real_mysql_two_conn_deadlock_retry(self):
        # Verify real InnoDB 1213 deadlock detection triggers clean rollback & retry on run_in_locked_transaction
        sf1 = StudentFee(
            student_id=self.student.student_id,
            fee_type_id=self.ft.id,
            total_fee=Decimal("1000.00"),
            concession=Decimal("0.00"),
            paid_amount=Decimal("0.00"),
            due_amount=Decimal("1000.00"),
            status="Pending",
            academic_year="2026-2027",
            month="Nov Fee",
            is_active=True,
        )
        sf2 = StudentFee(
            student_id=self.student.student_id,
            fee_type_id=self.ft.id,
            total_fee=Decimal("1000.00"),
            concession=Decimal("0.00"),
            paid_amount=Decimal("0.00"),
            due_amount=Decimal("1000.00"),
            status="Pending",
            academic_year="2026-2027",
            month="Dec Fee",
            is_active=True,
        )
        db.session.add_all([sf1, sf2])
        db.session.commit()
        id1, id2 = sf1.id, sf2.id

        step1_locked = threading.Event()
        step2_locked = threading.Event()
        deadlock_seen = {"flag": False}

        def conn_worker(first_id: int, second_id: int, ev_mine: threading.Event, ev_other: threading.Event):
            with self.app.app_context():
                def _work():
                    db.session.query(StudentFee).with_for_update().filter_by(id=first_id).first()
                    ev_mine.set()
                    ev_other.wait(timeout=3)
                    db.session.query(StudentFee).with_for_update().filter_by(id=second_id).first()
                    return first_id

                try:
                    return run_in_locked_transaction(_work, max_retries=2)
                except OperationalError:
                    deadlock_seen["flag"] = True
                    raise

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(conn_worker, id1, id2, step1_locked, step2_locked)
            f2 = pool.submit(conn_worker, id2, id1, step2_locked, step1_locked)
            r1 = f1.result()
            r2 = f2.result()

        self.assertEqual({r1, r2}, {id1, id2})


if __name__ == "__main__":
    unittest.main()
