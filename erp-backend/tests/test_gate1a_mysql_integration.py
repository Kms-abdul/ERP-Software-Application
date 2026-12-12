"""Isolated MySQL integration tests for Gate 1A (skipped unless TEST_DATABASE_URL is set)."""

from __future__ import annotations

import os
import sys
import unittest
from datetime import date
from decimal import Decimal

import jwt

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from extensions import db
from models import FeePayment, FeeType, Student, StudentAcademicRecord, StudentFee, User
from tests.conftest import disposable_mysql_app


@unittest.skipUnless(
    bool(os.getenv("TEST_DATABASE_URL", "").strip()),
    "TEST_DATABASE_URL not set; skipping live MySQL integration tests.",
)
class TestGate1AMySQLIntegration(unittest.TestCase):
    def setUp(self):
        self._ctx = disposable_mysql_app()
        self.app = self._ctx.__enter__()
        self.client = self.app.test_client()

        with self.app.app_context():
            u = User(
                username="gate1a_tester",
                email="gate1a@example.com",
                password="x",
                role="BranchUser",
                branch="HATC",
                location="Hyderabad",
            )
            db.session.add(u)
            db.session.flush()
            self.user_id = u.user_id

            ft = FeeType(feetype="Tuition Fee", type="Installment", branch="HATC", academic_year="2026-2027")
            db.session.add(ft)
            db.session.flush()
            self.fee_type_id = ft.id

            st = Student(
                admission_no="HATC9001",
                first_name="Ayaan",
                last_name="Khan",
                clazz="5",
                section="A",
                branch="HATC",
                location="Hyderabad",
                academic_year="2026-2027",
                status="Active",
            )
            db.session.add(st)
            db.session.flush()
            self.student_id = st.student_id

            rec = StudentAcademicRecord(
                student_id=self.student_id,
                academic_year="2026-2027",
                class_name="5",
                section="A",
                branch="HATC",
            )
            db.session.add(rec)
            db.session.commit()

            token = jwt.encode(
                {"user_id": self.user_id, "role": "BranchUser", "branch": "HATC"},
                self.app.config["SECRET_KEY"],
                algorithm="HS256",
            )
            self.headers = {
                "Authorization": f"Bearer {token}",
                "X-Academic-Year": "2026-2027",
                "X-Branch": "HATC",
            }

    def tearDown(self):
        self._ctx.__exit__(None, None, None)

    def test_conflicting_duplicate_receipt_rows_keep_legacy_numbers(self):
        with self.app.app_context():
            p1 = FeePayment(
                receipt_no="R015",
                branch="HATC",
                location="Hyderabad",
                academic_year="2026-2027",
                student_id=self.student_id,
                class_name="5",
                section="A",
                installment_name="June Fee",
                fee_type="Tuition Fee",
                gross_amount=Decimal("3500.00"),
                concession_amount=Decimal("0.00"),
                net_payable=Decimal("3500.00"),
                amount_paid=Decimal("1000.00"),
                due_amount=Decimal("2500.00"),
                payment_mode="Cash",
                payment_date=date(2026, 11, 10),
                payment_month=11,
                payment_year=2026,
                status="A",
            )
            p2 = FeePayment(
                receipt_no="R015",
                branch="HATC",
                location="Hyderabad",
                academic_year="2026-2027",
                student_id=self.student_id,
                class_name="5",
                section="A",
                installment_name="June Fee",
                fee_type="Tuition Fee",
                gross_amount=Decimal("2000.00"),
                concession_amount=Decimal("0.00"),
                net_payable=Decimal("2000.00"),
                amount_paid=Decimal("500.00"),
                due_amount=Decimal("1500.00"),
                payment_mode="Cash",
                payment_date=date(2026, 11, 10),
                payment_month=11,
                payment_year=2026,
                status="A",
            )
            db.session.add_all([p1, p2])
            db.session.commit()

        resp = self.client.get("/api/reports/fees/receipt/R015", headers=self.headers)
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        for legacy_key in ("amount", "concession", "payable", "paid", "due"):
            self.assertIsInstance(data[legacy_key], (int, float))
        self.assertIsNone(data["consolidated_gross_amount"])
        self.assertIsNone(data["consolidated_net_payable"])
        self.assertTrue(data["has_obligation_snapshot_conflict"])
        self.assertEqual(len(data["items"]), 2)

    def test_consistent_duplicate_snapshot_counted_once(self):
        with self.app.app_context():
            sf = StudentFee(
                student_id=self.student_id,
                fee_type_id=self.fee_type_id,
                academic_year="2026-2027",
                month="June Fee",
                total_fee=Decimal("3500.00"),
                concession=Decimal("500.00"),
                paid_amount=Decimal("1500.00"),
                due_amount=Decimal("1500.00"),
                status="Partial",
                is_active=True,
            )
            p1 = FeePayment(
                receipt_no="R016",
                branch="HATC",
                location="Hyderabad",
                academic_year="2026-2027",
                student_id=self.student_id,
                class_name="5",
                section="A",
                installment_name="June Fee",
                fee_type="Tuition Fee",
                gross_amount=Decimal("3500.00"),
                concession_amount=Decimal("500.00"),
                net_payable=Decimal("3000.00"),
                amount_paid=Decimal("1000.00"),
                due_amount=Decimal("2000.00"),
                payment_mode="Cash",
                payment_date=date(2026, 11, 10),
                payment_month=11,
                payment_year=2026,
                status="A",
            )
            p2 = FeePayment(
                receipt_no="R016",
                branch="HATC",
                location="Hyderabad",
                academic_year="2026-2027",
                student_id=self.student_id,
                class_name="5",
                section="A",
                installment_name="June Fee",
                fee_type="Tuition Fee",
                gross_amount=Decimal("3500.00"),
                concession_amount=Decimal("500.00"),
                net_payable=Decimal("3000.00"),
                amount_paid=Decimal("500.00"),
                due_amount=Decimal("1500.00"),
                payment_mode="Cash",
                payment_date=date(2026, 11, 10),
                payment_month=11,
                payment_year=2026,
                status="A",
            )
            db.session.add_all([sf, p1, p2])
            db.session.commit()

        resp = self.client.get("/api/reports/fees/receipt/R016", headers=self.headers)
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["consolidated_net_payable"], 3000.0)
        self.assertEqual(data["paid"], 1500.0)
        self.assertTrue(data["has_duplicate_installment_lines_in_receipt"])
        self.assertEqual(data["prior_paid_estimation_method"], "UNAVAILABLE_AMBIGUOUS")

    def test_settlement_discrepancy_and_rbac(self):
        with self.app.app_context():
            sf_conc = StudentFee(
                student_id=self.student_id,
                fee_type_id=self.fee_type_id,
                academic_year="2026-2027",
                month="June Fee",
                total_fee=Decimal("3500.00"),
                concession=Decimal("3500.00"),
                paid_amount=Decimal("0.00"),
                due_amount=Decimal("0.00"),
                status="Paid",
                is_active=True,
            )
            sf_disc = StudentFee(
                student_id=self.student_id,
                fee_type_id=self.fee_type_id,
                academic_year="2026-2027",
                month="July Fee",
                total_fee=Decimal("3500.00"),
                concession=Decimal("0.00"),
                paid_amount=Decimal("3000.00"),
                due_amount=Decimal("0.00"),
                status="Paid",
                is_active=True,
            )
            other_st = Student(
                admission_no="B9001",
                first_name="Other",
                last_name="Branch",
                clazz="5",
                section="A",
                branch="OTHER_BRANCH",
                location="Hyderabad",
                academic_year="2026-2027",
                status="Active",
            )
            db.session.add_all([sf_conc, sf_disc, other_st])
            db.session.commit()
            other_id = other_st.student_id

        resp = self.client.get(f"/api/fees/student-details/{self.student_id}", headers=self.headers)
        self.assertEqual(resp.status_code, 200)
        inst = {i["month"]: i for i in resp.get_json()["installments"]}
        self.assertTrue(inst["June Fee"]["paid"])
        self.assertTrue(inst["June Fee"]["is_settled"])
        self.assertFalse(inst["June Fee"]["is_paid_in_cash"])
        self.assertEqual(inst["June Fee"]["settlement_reason"], "Full Concession")

        self.assertFalse(inst["July Fee"]["is_settled"])
        self.assertTrue(inst["July Fee"]["has_balance_discrepancy"])
        self.assertEqual(inst["July Fee"]["balance_status"], "Discrepancy")

        forbidden = self.client.get(f"/api/fees/student-details/{other_id}", headers=self.headers)
        self.assertEqual(forbidden.status_code, 403)


if __name__ == "__main__":
    unittest.main()
