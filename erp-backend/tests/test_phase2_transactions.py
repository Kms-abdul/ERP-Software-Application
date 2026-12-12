"""Phase 2 comprehensive transactional, accounting, cancellation, remittance & reconciliation unit tests.

Runs strictly against an isolated SQLite :memory: database; never touches .env or production DB.
"""

from __future__ import annotations

import os
import sys
import unittest
from datetime import date, datetime
from decimal import Decimal
from unittest.mock import patch

import jwt
from flask import Flask
from sqlalchemy.exc import OperationalError

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from extensions import db  # noqa: E402
from models import (  # noqa: E402
    AuditLog,
    Branch,
    BranchYearSequence,
    Concession,
    ConcessionRequest,
    FeePayment,
    FeePaymentReversal,
    FeeReceiptTransaction,
    FeeType,
    ImmutableLedgerError,
    OrgMaster,
    RemittanceMaster,
    RemittanceReceipt,
    Student,
    StudentAcademicRecord,
    StudentFee,
    StudentFeeAdjustment,
    User,
)
from routes.fee_transaction_routes import bp as fee_tx_bp  # noqa: E402
from routes.remittance_routes import remittance_bp  # noqa: E402
from routes.report_routes import bp as report_bp  # noqa: E402
from services.fee_calculation_service import aggregate_receipt_with_integrity  # noqa: E402
from services.fee_transaction_service import (  # noqa: E402
    FeeTransactionError,
    assign_concession_locked,
    cancel_payment,
    cancel_receipt,
    compute_branch_fy_cash_summary_locked,
    create_payment,
    run_in_locked_transaction,
    update_receipt_instrument_metadata,
    update_student_fee_locked,
)


class _DummyPyMySQLError(Exception):
    def __init__(self, code: int, msg: str):
        super().__init__(msg)
        self.args = (code, msg)


class Phase2TransactionsTestCase(unittest.TestCase):
    def setUp(self):
        self.app = Flask("phase2_unit_test")
        self.app.config["TESTING"] = True
        self.app.config["SECRET_KEY"] = "test-secret-key-phase2-unit-0123456789"
        self.app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"
        self.app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

        db.init_app(self.app)
        if fee_tx_bp.name not in self.app.blueprints:
            self.app.register_blueprint(fee_tx_bp)
        if report_bp.name not in self.app.blueprints:
            self.app.register_blueprint(report_bp)
        if remittance_bp.name not in self.app.blueprints:
            self.app.register_blueprint(remittance_bp, url_prefix="/api/remittances")

        self.ctx = self.app.app_context()
        self.ctx.push()
        db.create_all()

        self.ay = OrgMaster(
            id=1,
            master_type="ACADEMIC_YEAR",
            code="2026-2027",
            display_name="2026-2027",
            is_active=True,
        )
        self.branch = Branch(
            id=1,
            branch_name="MS HifzAcademy Tolichowki",
            branch_code="TC",
            location_code="HYD",
            is_active=True,
        )
        self.admin_a = User(
            user_id=1,
            username="admin_a",
            password="hashed",
            role="Admin",
            branch="AllBranches",
            location="Hyderabad",
        )
        self.director_b = User(
            user_id=2,
            username="director_b",
            password="hashed",
            role="Director",
            branch="AllBranches",
            location="Hyderabad",
        )
        self.cashier = User(
            user_id=3,
            username="cashier_tc",
            password="hashed",
            role="Accountant",
            branch="MS HifzAcademy Tolichowki",
            location="Hyderabad",
        )
        self.ft_tuition = FeeType(
            id=1,
            feetype="Tuition Fee",
            displayname="Tuition Fee",
            category="Fee",
            branch="All",
            type="Monthly",
        )
        self.ft_exam = FeeType(
            id=2,
            feetype="Exam Fee",
            displayname="Exam Fee",
            category="Fee",
            branch="All",
            type="Annual",
        )
        self.student = Student(
            student_id=101,
            admission_no="HTC2601",
            first_name="Amaan",
            last_name="Khan",
            academic_year="2026-2027",
            branch="MS HifzAcademy Tolichowki",
            location="Hyderabad",
            clazz="Hifz",
            section="A",
            status="Active",
        )
        self.sar = StudentAcademicRecord(
            id=1,
            student_id=101,
            academic_year="2026-2027",
            class_name="Hifz",
            section="A",
            is_locked=False,
        )
        self.seq = BranchYearSequence(
            id=1,
            branch_id=1,
            academic_year_id=1,
            admission_prefix="HTC",
            last_admission_no=10,
            receipt_prefix="TC",
            last_receipt_no=0,
            remittance_prefix="REM-TC",
            last_remittance_no=0,
        )
        db.session.add_all(
            [
                self.ay,
                self.branch,
                self.admin_a,
                self.director_b,
                self.cashier,
                self.ft_tuition,
                self.ft_exam,
                self.student,
                self.sar,
                self.seq,
            ]
        )
        db.session.commit()
        self.client = self.app.test_client()

    def tearDown(self):
        db.session.rollback()
        db.session.remove()
        db.drop_all()
        self.ctx.pop()

    def _headers(self, user: User) -> dict[str, str]:
        token = jwt.encode(
            {"user_id": user.user_id},
            self.app.config["SECRET_KEY"],
            algorithm="HS256",
        )
        return {
            "Authorization": f"Bearer {token}",
            "X-Academic-Year": "2026-2027",
            "X-Branch": "MS HifzAcademy Tolichowki",
            "Content-Type": "application/json",
        }

    def test_direct_posted_payment_idempotency_and_external_ref_separation(self):
        sf = StudentFee(
            id=10,
            student_id=101,
            fee_type_id=1,
            total_fee=Decimal("5000.00"),
            concession=Decimal("1000.00"),
            paid_amount=Decimal("0.00"),
            due_amount=Decimal("4000.00"),
            status="Pending",
            academic_year="2026-2027",
            month="June Fee",
            is_active=True,
        )
        db.session.add(sf)
        db.session.commit()

        payload = {
            "student_id": 101,
            "payment_mode": "UPI",
            "payment_date": "2026-06-10",
            "external_transaction_reference": "UTR99887766",
            "external_transaction_description": "GPay Father",
            "idempotency_key": "idem-key-001",
            "fee_allocations": [{"student_fee_id": 10, "amount": "1500.00", "concession_amount": "500.00"}],
        }
        r1 = self.client.post("/api/fees/payment", json=payload, headers=self._headers(self.cashier))
        self.assertEqual(r1.status_code, 201, r1.get_json())
        d1 = r1.get_json()
        self.assertEqual(d1["lifecycle_status"], "POSTED")
        self.assertEqual(d1["allocation_count"], 1)
        self.assertEqual(d1["external_transaction_reference"], "UTR99887766")
        self.assertIsNotNone(d1["receipt_transaction_id"])
        self.assertFalse(d1["idempotent_replay"])

        # Replay with identical payload + idempotency_key -> HTTP 200 idempotent replay
        r2 = self.client.post("/api/fees/payment", json=payload, headers=self._headers(self.cashier))
        self.assertEqual(r2.status_code, 200)
        d2 = r2.get_json()
        self.assertTrue(d2["idempotent_replay"])
        self.assertEqual(d2["receipt_no"], d1["receipt_no"])
        self.assertEqual(FeePayment.query.filter_by(student_id=101).count(), 1)

        # Mismatched payload with same idempotency_key -> 409 IDEMPOTENCY_KEY_CONFLICT
        bad_payload = dict(payload)
        bad_payload["fee_allocations"] = [{"student_fee_id": 10, "amount": "1000.00", "concession_amount": "0.00"}]
        r3 = self.client.post("/api/fees/payment", json=bad_payload, headers=self._headers(self.cashier))
        self.assertEqual(r3.status_code, 409)
        self.assertEqual(r3.get_json()["error_code"], "IDEMPOTENCY_KEY_CONFLICT")

        # Verify persisted prior_paid_amount on subsequent Receipt B -> is_prior_paid_estimated=False
        payload_b = {
            "student_id": 101,
            "payment_mode": "Cash",
            "payment_date": "2026-06-15",
            "idempotency_key": "idem-key-002",
            "fee_allocations": [{"student_fee_id": 10, "amount": "1000.00", "concession_amount": "0.00"}],
        }
        rb = self.client.post("/api/fees/payment", json=payload_b, headers=self._headers(self.cashier))
        self.assertEqual(rb.status_code, 201)

        payments_b = FeePayment.query.filter_by(receipt_no=rb.get_json()["receipt_no"]).all()
        agg = aggregate_receipt_with_integrity(
            payments_b,
            all_student_active_payments=FeePayment.query.filter_by(student_id=101, status="A").all(),
            student_fees=[sf],
        )
        self.assertFalse(agg["is_prior_paid_estimated"])
        self.assertEqual(agg["prior_paid_estimation_method"], "PERSISTED_SNAPSHOT")
        self.assertEqual(agg["previously_paid"], 1500.0)
        self.assertEqual(agg["cumulative_paid"], 2500.0)

    def test_cancel_receipt_a_after_receipt_b_worked_example_and_immutability(self):
        sf = StudentFee(
            id=11,
            student_id=101,
            fee_type_id=1,
            total_fee=Decimal("5000.00"),
            concession=Decimal("1000.00"),
            paid_amount=Decimal("0.00"),
            due_amount=Decimal("4000.00"),
            status="Pending",
            academic_year="2026-2027",
            month="June Fee",
            is_active=True,
        )
        db.session.add(sf)
        db.session.commit()

        # Receipt A: txn_conc=500, paid=1500
        res_a, code_a = create_payment(
            current_user=self.cashier,
            student_id=101,
            academic_year="2026-2027",
            idempotency_key="work-a",
            data={
                "payment_mode": "Cash",
                "payment_date": "2026-06-05",
                "fee_allocations": [{"student_fee_id": 11, "amount": 1500, "concession_amount": 500}],
            },
        )
        self.assertEqual(code_a, 201)

        # Receipt B: txn_conc=0, paid=1000
        res_b, code_b = create_payment(
            current_user=self.cashier,
            student_id=101,
            academic_year="2026-2027",
            idempotency_key="work-b",
            data={
                "payment_mode": "Cash",
                "payment_date": "2026-06-06",
                "fee_allocations": [{"student_fee_id": 11, "amount": 1000, "concession_amount": 0}],
            },
        )
        self.assertEqual(code_b, 201)
        db.session.refresh(sf)
        self.assertEqual(Decimal(str(sf.concession)), Decimal("1500.00"))
        self.assertEqual(Decimal(str(sf.paid_amount)), Decimal("2500.00"))
        self.assertEqual(Decimal(str(sf.due_amount)), Decimal("1000.00"))

        # Admin cancels Receipt A while Receipt B stays active
        rc = self.client.post(
            f"/api/fees/receipts/{res_a['receipt_no']}/cancel",
            json={"reason": "Parent paid wrong amount", "student_id": 101},
            headers=self._headers(self.admin_a),
        )
        self.assertEqual(rc.status_code, 200, rc.get_json())

        db.session.refresh(sf)
        # Pre-applied 1000 preserved, Receipt B (1000) preserved, due = 5000 - 1000 - 1000 = 3000
        self.assertEqual(Decimal(str(sf.concession)), Decimal("1000.00"))
        self.assertEqual(Decimal(str(sf.paid_amount)), Decimal("1000.00"))
        self.assertEqual(Decimal(str(sf.due_amount)), Decimal("3000.00"))
        self.assertEqual(sf.status, "Partial")

        pay_a = FeePayment.query.filter_by(receipt_no=res_a["receipt_no"]).first()
        pay_b = FeePayment.query.filter_by(receipt_no=res_b["receipt_no"]).first()
        self.assertEqual(pay_a.status, "I")
        self.assertEqual(pay_b.status, "A")

        rev = FeePaymentReversal.query.filter_by(original_payment_id=pay_a.id).first()
        self.assertIsNotNone(rev)
        self.assertEqual(Decimal(str(rev.reversed_amount_paid)), Decimal("1500.00"))
        self.assertEqual(Decimal(str(rev.reversed_txn_concession)), Decimal("500.00"))
        self.assertEqual(Decimal(str(rev.preserved_pre_concession)), Decimal("1000.00"))

        # Test ORM Immutability guards
        with self.assertRaises(ImmutableLedgerError):
            rev.reason = "tampered"
            db.session.flush()
        db.session.rollback()

        with self.assertRaises(ImmutableLedgerError):
            db.session.delete(rev)
            db.session.flush()
        db.session.rollback()

        with self.assertRaises(ImmutableLedgerError):
            pay_b = FeePayment.query.filter_by(receipt_no=res_b["receipt_no"]).first()
            pay_b.amount_paid = Decimal("999.00")
            db.session.flush()
        db.session.rollback()

        with self.assertRaises(ImmutableLedgerError):
            pay_a = FeePayment.query.filter_by(receipt_no=res_a["receipt_no"]).first()
            pay_a.status = "A"
            db.session.flush()
        db.session.rollback()

        # Expired status must still be checked against persisted DB status
        with self.assertRaises(ImmutableLedgerError):
            pay_a = FeePayment.query.filter_by(receipt_no=res_a["receipt_no"]).first()
            db.session.expire(pay_a, ["status"])
            pay_a.status = "A"
            db.session.flush()
        db.session.rollback()

        pay_b = FeePayment.query.filter_by(receipt_no=res_b["receipt_no"]).first()
        db.session.expire(pay_b, ["status"])
        pay_b.status = "I"
        db.session.flush()
        db.session.rollback()

    def test_fail_closed_legacy_reconciliation_and_gate2d_maker_checker_unblock(self):
        # (a) Stored paid_amount (1000) disagrees with FeePayment ledger sum (500)
        sf_mismatch = StudentFee(
            id=20,
            student_id=101,
            fee_type_id=1,
            total_fee=Decimal("3000.00"),
            concession=Decimal("0.00"),
            paid_amount=Decimal("1000.00"),
            due_amount=Decimal("2000.00"),
            status="Partial",
            academic_year="2026-2027",
            month="July Fee",
            is_active=True,
        )
        legacy_p = FeePayment(
            id=501,
            receipt_no="LEG-501",
            branch="MS HifzAcademy Tolichowki",
            location="Hyderabad",
            academic_year="2026-2027",
            student_id=101,
            class_name="Hifz",
            section="A",
            installment_name="July Fee",
            fee_type="Tuition Fee",
            gross_amount=Decimal("3000.00"),
            concession_amount=Decimal("0.00"),
            net_payable=Decimal("3000.00"),
            amount_paid=Decimal("500.00"),
            due_amount=Decimal("2500.00"),
            payment_mode="Cash",
            payment_date=date(2026, 7, 1),
            collected_by=1,
            collected_by_name="admin_a",
            status="A",
        )
        # (b) Two duplicate StudentFee rows matching unlinked Exam Fee / One-Time -> AMBIGUOUS_MULTI_FEE
        sf_dup1 = StudentFee(
            id=21,
            student_id=101,
            fee_type_id=2,
            total_fee=Decimal("1000.00"),
            concession=Decimal("0.00"),
            paid_amount=Decimal("200.00"),
            due_amount=Decimal("800.00"),
            status="Partial",
            academic_year="2026-2027",
            month="One-Time",
            is_active=True,
        )
        sf_dup2 = StudentFee(
            id=22,
            student_id=101,
            fee_type_id=2,
            total_fee=Decimal("1000.00"),
            concession=Decimal("0.00"),
            paid_amount=Decimal("0.00"),
            due_amount=Decimal("1000.00"),
            status="Pending",
            academic_year="2026-2027",
            month="One-Time",
            is_active=True,
        )
        legacy_ambig = FeePayment(
            receipt_no="LEG-502",
            branch="MS HifzAcademy Tolichowki",
            location="Hyderabad",
            academic_year="2026-2027",
            student_id=101,
            class_name="Hifz",
            section="A",
            installment_name="One-Time",
            fee_type="Exam Fee",
            gross_amount=Decimal("1000.00"),
            concession_amount=Decimal("0.00"),
            net_payable=Decimal("1000.00"),
            amount_paid=Decimal("200.00"),
            due_amount=Decimal("800.00"),
            payment_mode="Cash",
            payment_date=date(2026, 7, 2),
            collected_by=1,
            collected_by_name="admin_a",
            status="A",
        )
        db.session.add_all([sf_mismatch, legacy_p, sf_dup1, sf_dup2, legacy_ambig])
        db.session.commit()

        # Non-blocking operational collection: Cashier collects ₹500 on sf_mismatch AND ₹200 on sf_dup1
        # immediately without holding up parents, while emitting reconciliation_warning=True.
        r_collect_a = self.client.post(
            "/api/fees/payment",
            json={
                "student_id": 101,
                "payment_mode": "Cash",
                "payment_date": "2026-07-05",
                "fee_allocations": [{"student_fee_id": 20, "amount": "500.00", "concession_amount": "0.00"}],
            },
            headers=self._headers(self.cashier),
        )
        self.assertEqual(r_collect_a.status_code, 201, r_collect_a.get_json())
        self.assertTrue(r_collect_a.get_json()["reconciliation_warning"])
        db.session.refresh(sf_mismatch)
        self.assertEqual(Decimal(str(sf_mismatch.paid_amount)), Decimal("1500.00"))
        self.assertEqual(Decimal(str(sf_mismatch.due_amount)), Decimal("1500.00"))

        # Cancelling that new receipt restores pre-existing ₹1,000 balance (does NOT erase ₹500 legacy balance)
        r_cancel_c = self.client.post(
            f"/api/fees/receipts/{r_collect_a.get_json()['receipt_no']}/cancel",
            json={"reason": "Parent paid wrong item", "student_id": 101},
            headers=self._headers(self.admin_a),
        )
        self.assertEqual(r_cancel_c.status_code, 200, r_cancel_c.get_json())
        db.session.refresh(sf_mismatch)
        self.assertEqual(Decimal(str(sf_mismatch.paid_amount)), Decimal("1000.00"))
        self.assertEqual(Decimal(str(sf_mismatch.due_amount)), Decimal("2000.00"))

        # Still blocks genuine over-collection (> 3000 - 1000 = 2000) -> 409 INSUFFICIENT_FEE_BALANCE
        r_overpay = self.client.post(
            "/api/fees/payment",
            json={
                "student_id": 101,
                "payment_mode": "Cash",
                "payment_date": "2026-07-05",
                "fee_allocations": [{"student_fee_id": 20, "amount": "2500.00", "concession_amount": "0.00"}],
            },
            headers=self._headers(self.cashier),
        )
        self.assertEqual(r_overpay.status_code, 409)
        self.assertEqual(r_overpay.get_json()["error_code"], "INSUFFICIENT_FEE_BALANCE")

        r_collect_b = self.client.post(
            "/api/fees/payment",
            json={
                "student_id": 101,
                "payment_mode": "Cash",
                "payment_date": "2026-07-05",
                "fee_allocations": [{"student_fee_id": 21, "amount": "200.00", "concession_amount": "0.00"}],
            },
            headers=self._headers(self.cashier),
        )
        self.assertEqual(r_collect_b.status_code, 201, r_collect_b.get_json())
        self.assertTrue(r_collect_b.get_json()["reconciliation_warning"])

        # Dry-run read-only diagnostic audit still surfaces discrepancies cleanly
        r_audit = self.client.get(
            "/api/reports/fees/reconciliation-audit?student_id=101",
            headers=self._headers(self.admin_a),
        )
        self.assertEqual(r_audit.status_code, 200)
        audit_data = r_audit.get_json()
        self.assertTrue(audit_data["dry_run"])
        self.assertGreaterEqual(audit_data["summary"]["discrepancy_count"], 2)

        # Admin A proposes adjustment of +500 on sf_mismatch (aligning sf_mismatch=1000 with ledger 500 + adj 500)
        r_prop = self.client.post(
            "/api/fees/reconciliation/adjustments",
            json={
                "student_fee_id": 20,
                "adjustment_scope": "PAID_BALANCE",
                "delta_paid_amount": "500.00",
                "delta_concession": "0.00",
                "reason": "Legacy manual register cash entry",
                "evidence_reference": "REG-PAGE-14",
            },
            headers=self._headers(self.admin_a),
        )
        self.assertEqual(r_prop.status_code, 201, r_prop.get_json())
        adj_id = r_prop.get_json()["adjustment"]["id"]

        # Self-approval rejected via Maker-Checker segregation of duties
        r_self = self.client.post(
            f"/api/fees/reconciliation/adjustments/{adj_id}/approve",
            headers=self._headers(self.admin_a),
        )
        self.assertEqual(r_self.status_code, 403)
        self.assertEqual(r_self.get_json()["error_code"], "SEGREGATION_OF_DUTIES_REQUIRED")

        r_appr = self.client.post(
            f"/api/fees/reconciliation/adjustments/{adj_id}/approve",
            headers=self._headers(self.director_b),
        )
        self.assertEqual(r_appr.status_code, 200, r_appr.get_json())
        db.session.refresh(sf_mismatch)
        self.assertEqual(Decimal(str(sf_mismatch.paid_amount)), Decimal("1000.00"))
        self.assertEqual(Decimal(str(sf_mismatch.due_amount)), Decimal("2000.00"))

        # Subsequent payment after reconciliation succeeds with zero reconciliation warning!
        r_ok = self.client.post(
            "/api/fees/payment",
            json={
                "student_id": 101,
                "payment_mode": "Cash",
                "payment_date": "2026-07-06",
                "fee_allocations": [{"student_fee_id": 20, "amount": "500.00", "concession_amount": "0.00"}],
            },
            headers=self._headers(self.cashier),
        )
        self.assertEqual(r_ok.status_code, 201, r_ok.get_json())
        self.assertFalse(r_ok.get_json()["reconciliation_warning"])
        db.session.refresh(sf_mismatch)
        self.assertEqual(Decimal(str(sf_mismatch.paid_amount)), Decimal("1500.00"))

        # Finalized adjustment is ORM-immutable
        adj_row = StudentFeeAdjustment.query.get(adj_id)
        with self.assertRaises(ImmutableLedgerError):
            adj_row.reason = "altered after approval"
            db.session.flush()
        db.session.rollback()

    def test_independent_hardcoded_fy_remittance_cash_position_and_metadata_edits(self):
        # Independent hardcoded FY boundary + opening balance scenario:
        # Prior FY (before 2026-04-01): Cash 10000 (2026-03-31) minus Approved Remittance 6500 (2026-03-31) -> Opening = 3500.00
        # Current FY (2026-04-01 .. 2027-03-31): Cash 2000 (2026-04-01) + Cash 500 (2027-03-31) = 2500.00
        # Next FY (2027-04-01): Cash 900 (excluded from FY 2026-2027!)
        # Multi-batch in FY 2026-2027: Approved 2000, Pending 1200, Rejected 1000 (excluded)
        # Wait: verify test cases separately:
        # 1) FY boundary + opening check without current-FY remittances: 10000 - 6500 + 2000 + 500 = 6000.00
        sf = StudentFee(
            id=30,
            student_id=101,
            fee_type_id=1,
            total_fee=Decimal("20000.00"),
            concession=Decimal("0.00"),
            paid_amount=Decimal("0.00"),
            due_amount=Decimal("20000.00"),
            status="Pending",
            academic_year="2026-2027",
            month="One-Time",
            is_active=True,
        )
        p_prior = FeePayment(
            id=601,
            receipt_no="FY-P1",
            branch="MS HifzAcademy Tolichowki",
            location="Hyderabad",
            academic_year="2025-2026",
            student_id=101,
            student_fee_id=30,
            class_name="Hifz",
            installment_name="One-Time",
            fee_type="Tuition Fee",
            gross_amount=Decimal("10000.00"),
            concession_amount=Decimal("0.00"),
            net_payable=Decimal("10000.00"),
            amount_paid=Decimal("10000.00"),
            due_amount=Decimal("10000.00"),
            payment_mode="Cash",
            payment_date=date(2026, 3, 31),
            status="A",
        )
        rm_prior = RemittanceMaster(
            id=1,
            remittance_no="REM-PRIOR-1",
            branch_id=1,
            business_date=date(2026, 3, 31),
            academic_year="2025-2026",
            cash_in_hand=Decimal("10000.00"),
            deposit_amount=Decimal("6500.00"),
            remaining_cash=Decimal("3500.00"),
            status="Approved",
            is_active=True,
        )
        p_fy1 = FeePayment(
            id=602,
            receipt_no="R04",
            branch="MS HifzAcademy Tolichowki",
            location="Hyderabad",
            academic_year="2026-2027",
            student_id=101,
            student_fee_id=30,
            class_name="Hifz",
            installment_name="One-Time",
            fee_type="Tuition Fee",
            gross_amount=Decimal("10000.00"),
            concession_amount=Decimal("0.00"),
            net_payable=Decimal("10000.00"),
            amount_paid=Decimal("2000.00"),
            due_amount=Decimal("8000.00"),
            payment_mode="Cash",
            payment_date=date(2026, 4, 1),
            status="A",
        )
        p_fy2 = FeePayment(
            id=603,
            receipt_no="R07",
            branch="MS HifzAcademy Tolichowki",
            location="Hyderabad",
            academic_year="2026-2027",
            student_id=101,
            student_fee_id=30,
            class_name="Hifz",
            installment_name="One-Time",
            fee_type="Tuition Fee",
            gross_amount=Decimal("10000.00"),
            concession_amount=Decimal("0.00"),
            net_payable=Decimal("10000.00"),
            amount_paid=Decimal("500.00"),
            due_amount=Decimal("7500.00"),
            payment_mode="Cash",
            payment_date=date(2027, 3, 31),
            status="A",
        )
        p_next_fy = FeePayment(
            id=604,
            receipt_no="R-NEXT",
            branch="MS HifzAcademy Tolichowki",
            location="Hyderabad",
            academic_year="2027-2028",
            student_id=101,
            student_fee_id=30,
            class_name="Hifz",
            installment_name="One-Time",
            fee_type="Tuition Fee",
            gross_amount=Decimal("10000.00"),
            concession_amount=Decimal("0.00"),
            net_payable=Decimal("10000.00"),
            amount_paid=Decimal("900.00"),
            due_amount=Decimal("6600.00"),
            payment_mode="Cash",
            payment_date=date(2027, 4, 1),
            status="A",
        )
        db.session.add_all([sf, p_prior, rm_prior, p_fy1, p_fy2, p_next_fy])
        db.session.commit()

        summary = compute_branch_fy_cash_summary_locked(
            self.branch,
            fy_start=date(2026, 4, 1),
            fy_end=date(2027, 3, 31),
            academic_year_hint="2026-2027",
        )
        self.assertEqual(summary["opening_balance"], Decimal("3500.00"))
        self.assertEqual(summary["fy_cash"], Decimal("2500.00"))
        self.assertEqual(summary["net_cash_in_hand"], Decimal("6000.00"))

        # Add Approved (5500), Pending (300), Rejected (1000) -> net cash = 6000 - 5800 = 200.00
        rm_app = RemittanceMaster(
            id=2,
            remittance_no="REM-2",
            branch_id=1,
            business_date=date(2026, 4, 5),
            academic_year="2026-2027",
            cash_in_hand=Decimal("6000.00"),
            deposit_amount=Decimal("5500.00"),
            remaining_cash=Decimal("500.00"),
            status="Approved",
            is_active=True,
        )
        rm_pend = RemittanceMaster(
            id=3,
            remittance_no="REM-3",
            branch_id=1,
            business_date=date(2026, 4, 6),
            academic_year="2026-2027",
            cash_in_hand=Decimal("500.00"),
            deposit_amount=Decimal("300.00"),
            remaining_cash=Decimal("200.00"),
            status="Pending",
            is_active=True,
        )
        rm_rej = RemittanceMaster(
            id=4,
            remittance_no="REM-4",
            branch_id=1,
            business_date=date(2026, 4, 7),
            academic_year="2026-2027",
            cash_in_hand=Decimal("200.00"),
            deposit_amount=Decimal("1000.00"),
            remaining_cash=Decimal("200.00"),
            status="Rejected",
            is_active=True,
        )
        # Link p_fy2 to Pending REM-3
        link_pend = RemittanceReceipt(id=10, remittance_id=3, fee_receipt_id=603, receipt_amount=Decimal("500.00"))
        db.session.add_all([rm_app, rm_pend, rm_rej, link_pend])
        db.session.commit()

        summary2 = compute_branch_fy_cash_summary_locked(
            self.branch,
            fy_start=date(2026, 4, 1),
            fy_end=date(2027, 3, 31),
            academic_year_hint="2026-2027",
        )
        self.assertEqual(summary2["fy_remitted"], Decimal("5800.00"))
        self.assertEqual(summary2["net_cash_in_hand"], Decimal("200.00"))

        # (a) Switching unlinked R04 (2000 Cash) -> UPI drops cash 200 - 2000 < 0 -> 409 CASH_POSITION_ALREADY_REMITTED
        with self.assertRaises(FeeTransactionError) as ctx_cash:
            update_receipt_instrument_metadata(
                current_user=self.admin_a,
                receipt_no="R04",
                data={"mode": "UPI", "transaction_id": "UPI-01"},
                student_id=101,
                academic_year="2026-2027",
            )
        self.assertEqual(ctx_cash.exception.error_code, "CASH_POSITION_ALREADY_REMITTED")

        # (b) Editing R07 linked to Pending remittance -> 409 RECEIPT_LINKED_TO_PENDING_REMITTANCE
        r_pend_edit = self.client.put(
            "/api/reports/fees/receipt/R07",
            json={"mode": "UPI", "transaction_id": "UPI-02", "student_id": 101},
            headers=self._headers(self.admin_a),
        )
        self.assertEqual(r_pend_edit.status_code, 409)
        self.assertEqual(r_pend_edit.get_json()["error_code"], "RECEIPT_LINKED_TO_PENDING_REMITTANCE")

        # Approve REM-3 via PATCH /api/remittances/3/status then confirm 409 RECEIPT_LINKED_TO_APPROVED_REMITTANCE
        r_stat = self.client.patch(
            "/api/remittances/3/status",
            json={"status": "Approved"},
            headers=self._headers(self.director_b),
        )
        self.assertEqual(r_stat.status_code, 200)
        r_app_edit = self.client.put(
            "/api/reports/fees/receipt/R07",
            json={"mode": "UPI", "transaction_id": "UPI-02", "student_id": 101},
            headers=self._headers(self.admin_a),
        )
        self.assertEqual(r_app_edit.status_code, 409)
        self.assertEqual(r_app_edit.get_json()["error_code"], "RECEIPT_LINKED_TO_APPROVED_REMITTANCE")

        # Mark rm_app & rm_pend Rejected so R04 (2000) is unremitted, then Cash->UPI succeeds & net cash drops by 2000!
        rm_app.status = "Rejected"
        rm_pend.status = "Rejected"
        db.session.commit()

        r_ok_edit = self.client.put(
            "/api/reports/fees/receipt/R04",
            json={"mode": "UPI", "external_transaction_reference": "UPI-UNREMITTED-99", "student_id": 101},
            headers=self._headers(self.admin_a),
        )
        self.assertEqual(r_ok_edit.status_code, 200)
        summary3 = compute_branch_fy_cash_summary_locked(
            self.branch,
            fy_start=date(2026, 4, 1),
            fy_end=date(2027, 3, 31),
            academic_year_hint="2026-2027",
        )
        self.assertEqual(summary3["net_cash_in_hand"], Decimal("4000.00"))

    def test_gate2b2_cannot_reduce_below_collected_and_multi_line_cancel(self):
        sf1 = StudentFee(
            id=40,
            student_id=101,
            fee_type_id=1,
            total_fee=Decimal("4000.00"),
            concession=Decimal("0.00"),
            paid_amount=Decimal("0.00"),
            due_amount=Decimal("4000.00"),
            status="Pending",
            academic_year="2026-2027",
            month="September Fee",
            is_active=True,
        )
        sf2 = StudentFee(
            id=41,
            student_id=101,
            fee_type_id=1,
            total_fee=Decimal("4000.00"),
            concession=Decimal("0.00"),
            paid_amount=Decimal("0.00"),
            due_amount=Decimal("4000.00"),
            status="Pending",
            academic_year="2026-2027",
            month="October Fee",
            is_active=True,
        )
        sf3 = StudentFee(
            id=42,
            student_id=101,
            fee_type_id=2,
            total_fee=Decimal("1000.00"),
            concession=Decimal("0.00"),
            paid_amount=Decimal("0.00"),
            due_amount=Decimal("1000.00"),
            status="Pending",
            academic_year="2026-2027",
            month="One-Time",
            is_active=True,
        )
        db.session.add_all([sf1, sf2, sf3])
        db.session.commit()

        # Post 3-line receipt R05
        res_m, code_m = create_payment(
            current_user=self.cashier,
            student_id=101,
            academic_year="2026-2027",
            idempotency_key="multi-05",
            data={
                "payment_mode": "Cash",
                "payment_date": "2026-09-05",
                "fee_allocations": [
                    {"student_fee_id": 40, "amount": 3000, "concession_amount": 0},
                    {"student_fee_id": 41, "amount": 1000, "concession_amount": 0},
                    {"student_fee_id": 42, "amount": 500, "concession_amount": 0},
                ],
            },
        )
        self.assertEqual(code_m, 201)
        self.assertEqual(res_m["allocation_count"], 3)

        # Gate 2B2: trying to reduce sf1 total_fee below collected 3000 -> 409 CANNOT_REDUCE_BELOW_COLLECTED
        with self.assertRaises(FeeTransactionError) as ctx_red:
            update_student_fee_locked(
                current_user=self.admin_a,
                fee_id=40,
                academic_year="2026-2027",
                total_fee=2000,
                concession=0,
            )
        self.assertEqual(ctx_red.exception.error_code, "CANNOT_REDUCE_BELOW_COLLECTED")

        # Partial DELETE /api/fees/payment/<id> on 3-line receipt rejected -> 409 PARTIAL_RECEIPT_CANCELLATION_NOT_ALLOWED
        first_pid = FeePayment.query.filter_by(receipt_no=res_m["receipt_no"]).first().id
        with self.assertRaises(FeeTransactionError) as ctx_part:
            cancel_payment(current_user=self.admin_a, payment_id=first_pid, reason="Partial attempt")
        self.assertEqual(ctx_part.exception.error_code, "PARTIAL_RECEIPT_CANCELLATION_NOT_ALLOWED")

        # Full atomic cancel_receipt reverts all 3 lines cleanly
        cres = cancel_receipt(
            current_user=self.admin_a,
            receipt_no=res_m["receipt_no"],
            reason="Cancel multi-line receipt",
            student_id=101,
        )
        self.assertEqual(cres["reversed_count"], 3)
        for sf_item in (sf1, sf2, sf3):
            db.session.refresh(sf_item)
            self.assertEqual(Decimal(str(sf_item.paid_amount)), Decimal("0.00"))
            self.assertEqual(sf_item.status, "Pending")

    def test_deadlock_retry_replays_from_start_cleanly(self):
        attempts = {"count": 0}

        def flaky_tx():
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise OperationalError(
                    "UPDATE studentfees",
                    {},
                    _DummyPyMySQLError(1213, "Deadlock found when trying to get lock"),
                )
            return "committed-after-retry"

        with patch("services.fee_transaction_service.time.sleep", return_value=None):
            result = run_in_locked_transaction(flaky_tx, max_retries=2)
        self.assertEqual(result, "committed-after-retry")
        self.assertEqual(attempts["count"], 2)

    def test_concession_request_5000_pay_4500_then_approve_500_becomes_zero(self):
        sf = StudentFee(
            id=50,
            student_id=101,
            fee_type_id=1,
            total_fee=Decimal("5000.00"),
            concession=Decimal("0.00"),
            paid_amount=Decimal("0.00"),
            due_amount=Decimal("5000.00"),
            status="Pending",
            academic_year="2026-2027",
            month="November Fee",
            is_active=True,
        )
        db.session.add(sf)
        db.session.commit()

        # 1. Accountant raises ₹500 concession request -> StudentFee stays Pending with Due ₹5000
        r_req = self.client.post(
            "/api/concessions/requests",
            json={
                "student_id": 101,
                "concession_title": "Sibling Concession",
                "academic_year": "2026-2027",
                "remarks": "Parent hardship request",
                "items": [{"student_fee_id": 50, "requested_amount": "500.00"}],
            },
            headers=self._headers(self.cashier),
        )
        self.assertEqual(r_req.status_code, 201, r_req.get_json())
        req_id = r_req.get_json()["requests"][0]["id"]
        db.session.refresh(sf)
        self.assertEqual(Decimal(str(sf.concession)), Decimal("0.00"))
        self.assertEqual(Decimal(str(sf.due_amount)), Decimal("5000.00"))

        # Accountant cannot approve their own/any concession request
        r_unauth = self.client.post(
            f"/api/concessions/requests/{req_id}/approve",
            headers=self._headers(self.cashier),
        )
        self.assertEqual(r_unauth.status_code, 403)

        # 2. Parent pays ₹4500 before approval -> Paid = 4500, Due = 500, Partial
        r_pay = self.client.post(
            "/api/fees/payment",
            json={
                "student_id": 101,
                "payment_mode": "Cash",
                "payment_date": "2026-11-10",
                "fee_allocations": [{"student_fee_id": 50, "amount": "4500.00", "concession_amount": "0.00"}],
            },
            headers=self._headers(self.cashier),
        )
        self.assertEqual(r_pay.status_code, 201, r_pay.get_json())
        db.session.refresh(sf)
        self.assertEqual(Decimal(str(sf.paid_amount)), Decimal("4500.00"))
        self.assertEqual(Decimal(str(sf.concession)), Decimal("0.00"))
        self.assertEqual(Decimal(str(sf.due_amount)), Decimal("500.00"))
        self.assertEqual(sf.status, "Partial")

        # 3. Director approves ₹500 concession -> Concession becomes 500, Due becomes 0, Paid!
        r_app = self.client.post(
            f"/api/concessions/requests/{req_id}/approve",
            headers=self._headers(self.director_b),
        )
        self.assertEqual(r_app.status_code, 200, r_app.get_json())
        db.session.refresh(sf)
        self.assertEqual(Decimal(str(sf.concession)), Decimal("500.00"))
        self.assertEqual(Decimal(str(sf.paid_amount)), Decimal("4500.00"))
        self.assertEqual(Decimal(str(sf.due_amount)), Decimal("0.00"))
        self.assertEqual(sf.status, "Paid")

    def test_partial_installment_concession_request_reject_and_remaining_due_cap(self):
        sf_partial = StudentFee(
            id=51,
            student_id=101,
            fee_type_id=1,
            total_fee=Decimal("17330.00"),
            concession=Decimal("0.00"),
            paid_amount=Decimal("16660.00"),
            due_amount=Decimal("670.00"),
            status="Partial",
            academic_year="2026-2027",
            month="December Fee",
            is_active=True,
        )
        sf_reject = StudentFee(
            id=52,
            student_id=101,
            fee_type_id=2,
            total_fee=Decimal("5000.00"),
            concession=Decimal("0.00"),
            paid_amount=Decimal("4000.00"),
            due_amount=Decimal("1000.00"),
            status="Partial",
            academic_year="2026-2027",
            month="One-Time",
            is_active=True,
        )
        db.session.add_all([sf_partial, sf_reject])
        db.session.commit()

        # Partial installment can raise request up to remaining due (₹670)
        r_part = self.client.post(
            "/api/concessions/requests",
            json={
                "student_id": 101,
                "concession_title": "Merit",
                "academic_year": "2026-2027",
                "items": [{"student_fee_id": 51, "requested_amount": "500.00"}],
            },
            headers=self._headers(self.cashier),
        )
        self.assertEqual(r_part.status_code, 201, r_part.get_json())
        req_part_id = r_part.get_json()["requests"][0]["id"]

        # Parent pays ₹300 on sf_partial (remaining due drops to ₹370 < ₹500)
        r_p = self.client.post(
            "/api/fees/payment",
            json={
                "student_id": 101,
                "payment_mode": "Cash",
                "payment_date": "2026-12-01",
                "fee_allocations": [{"student_fee_id": 51, "amount": "300.00"}],
            },
            headers=self._headers(self.cashier),
        )
        self.assertEqual(r_p.status_code, 201)

        # Approving full ₹500 now fails cleanly with CONCESSION_EXCEEDS_REMAINING_DUE
        r_too_high = self.client.post(
            f"/api/concessions/requests/{req_part_id}/approve",
            headers=self._headers(self.admin_a),
        )
        self.assertEqual(r_too_high.status_code, 409)
        self.assertEqual(r_too_high.get_json()["error_code"], "CONCESSION_EXCEEDS_REMAINING_DUE")

        # Approving adjusted ₹370 succeeds cleanly and settles sf_partial
        r_adj = self.client.post(
            f"/api/concessions/requests/{req_part_id}/approve",
            json={"approved_amount": "370.00"},
            headers=self._headers(self.admin_a),
        )
        self.assertEqual(r_adj.status_code, 200)
        db.session.refresh(sf_partial)
        self.assertEqual(Decimal(str(sf_partial.due_amount)), Decimal("0.00"))
        self.assertEqual(sf_partial.status, "Paid")

        # Raise + Reject flow leaves StudentFee untouched
        r_rej_req = self.client.post(
            "/api/concessions/requests",
            json={
                "student_id": 101,
                "concession_title": "Staff Discount",
                "academic_year": "2026-2027",
                "items": [{"student_fee_id": 52, "requested_amount": "500.00"}],
            },
            headers=self._headers(self.cashier),
        )
        self.assertEqual(r_rej_req.status_code, 201)
        rej_id = r_rej_req.get_json()["requests"][0]["id"]
        r_rej = self.client.post(
            f"/api/concessions/requests/{rej_id}/reject",
            json={"rejection_reason": "Documents missing"},
            headers=self._headers(self.admin_a),
        )
        self.assertEqual(r_rej.status_code, 200)
        db.session.refresh(sf_reject)
        self.assertEqual(Decimal(str(sf_reject.concession)), Decimal("0.00"))
        self.assertEqual(Decimal(str(sf_reject.due_amount)), Decimal("1000.00"))

    def test_partial_split_across_non_consecutive_installments_single_receipt(self):
        # July Fee (17330), Seat Reservation (30000 - skipped!), Security Deposit (5000)
        sf_july = StudentFee(
            id=60,
            student_id=101,
            fee_type_id=1,
            total_fee=Decimal("17330.00"),
            concession=Decimal("0.00"),
            paid_amount=Decimal("0.00"),
            due_amount=Decimal("17330.00"),
            status="Pending",
            academic_year="2026-2027",
            month="July Fee",
            is_active=True,
        )
        sf_seat = StudentFee(
            id=61,
            student_id=101,
            fee_type_id=2,
            total_fee=Decimal("30000.00"),
            concession=Decimal("5000.00"),
            paid_amount=Decimal("20000.00"),
            due_amount=Decimal("5000.00"),
            status="Partial",
            academic_year="2026-2027",
            month="Seat Reservation",
            is_active=True,
        )
        sf_sec = StudentFee(
            id=62,
            student_id=101,
            fee_type_id=2,
            total_fee=Decimal("5000.00"),
            concession=Decimal("0.00"),
            paid_amount=Decimal("0.00"),
            due_amount=Decimal("5000.00"),
            status="Pending",
            academic_year="2026-2027",
            month="Security Deposit",
            is_active=True,
        )
        db.session.add_all([sf_july, sf_seat, sf_sec])
        db.session.commit()

        # Parent pays half of July Fee (₹8,665) + half of Security Deposit (₹2,500), skipping sf_seat
        r_split = self.client.post(
            "/api/fees/payment",
            json={
                "student_id": 101,
                "payment_mode": "Cash",
                "payment_date": "2026-12-09",
                "idempotency_key": "split-multi-01",
                "fee_allocations": [
                    {"student_fee_id": 60, "amount": "8665.00", "concession_amount": "0.00"},
                    {"student_fee_id": 62, "amount": "2500.00", "concession_amount": "0.00"},
                ],
            },
            headers=self._headers(self.cashier),
        )
        self.assertEqual(r_split.status_code, 201, r_split.get_json())
        d = r_split.get_json()
        self.assertEqual(d["allocation_count"], 2)
        self.assertEqual(d["total_paid"], "11165.00")

        db.session.refresh(sf_july)
        db.session.refresh(sf_seat)
        db.session.refresh(sf_sec)
        self.assertEqual(Decimal(str(sf_july.paid_amount)), Decimal("8665.00"))
        self.assertEqual(Decimal(str(sf_july.due_amount)), Decimal("8665.00"))
        self.assertEqual(sf_july.status, "Partial")
        self.assertEqual(Decimal(str(sf_seat.paid_amount)), Decimal("20000.00"))
        self.assertEqual(Decimal(str(sf_sec.paid_amount)), Decimal("2500.00"))
        self.assertEqual(Decimal(str(sf_sec.due_amount)), Decimal("2500.00"))
        self.assertEqual(sf_sec.status, "Partial")

    def test_post_approved_remittance_cancellation_reflects_in_cash_ledger_and_remittance(self):
        from extensions import get_today

        today = get_today()
        orig_date = date(today.year, 9, 6)

        sf = StudentFee(
            id=70,
            student_id=101,
            fee_type_id=1,
            total_fee=Decimal("10000.00"),
            concession=Decimal("0.00"),
            paid_amount=Decimal("0.00"),
            due_amount=Decimal("10000.00"),
            status="Pending",
            academic_year="2026-2027",
            month="September Fee",
            is_active=True,
        )
        db.session.add(sf)
        db.session.commit()

        # 1. Collect ₹5000 cash on 6th Sep
        r_pay = self.client.post(
            "/api/fees/payment",
            json={
                "student_id": 101,
                "payment_mode": "Cash",
                "payment_date": orig_date.isoformat(),
                "idempotency_key": "remit-cancel-01",
                "fee_allocations": [
                    {"student_fee_id": 70, "amount": "5000.00", "concession_amount": "0.00"},
                ],
            },
            headers=self._headers(self.cashier),
        )
        self.assertEqual(r_pay.status_code, 201, r_pay.get_json())
        rcp_no = r_pay.get_json()["receipt_no"]

        # 2. Submit ₹5000 Pending remittance -> verify cancel is BLOCKED while Pending
        r_pos_pre = self.client.get(
            "/api/remittances/cash-position?branch_id=1",
            headers=self._headers(self.cashier),
        )
        self.assertEqual(r_pos_pre.status_code, 200, r_pos_pre.get_json())
        self.assertEqual(r_pos_pre.get_json()["cash_in_hand"], 5000.0)
        pid = db.session.query(FeePayment.id).filter_by(receipt_no=rcp_no).scalar()

        rm = RemittanceMaster(
            id=101,
            remittance_no="REM-TC-2026-0101",
            branch_id=1,
            business_date=orig_date,
            academic_year="2026-2027",
            deposit_type="Bank",
            bank_name="HDFC",
            cash_in_hand=Decimal("5000.00"),
            deposit_amount=Decimal("5000.00"),
            remaining_cash=Decimal("0.00"),
            status="Pending",
            is_active=True,
        )
        rr = RemittanceReceipt(
            id=101,
            remittance_id=101,
            fee_receipt_id=pid,
            receipt_amount=Decimal("5000.00"),
        )
        db.session.add_all([rm, rr])
        db.session.commit()
        rem_id = 101

        r_pend_cancel = self.client.post(
            f"/api/fees/receipts/{rcp_no}/cancel",
            json={"reason": "Should fail while pending", "student_id": 101},
            headers=self._headers(self.admin_a),
        )
        self.assertEqual(r_pend_cancel.status_code, 409)
        self.assertEqual(r_pend_cancel.get_json()["error_code"], "RECEIPT_LINKED_TO_PENDING_REMITTANCE")

        # 3. Approve remittance on 6th -> Admin cancels receipt later (today)
        r_app = self.client.patch(
            f"/api/remittances/{rem_id}/status",
            json={"status": "Approved"},
            headers=self._headers(self.director_b),
        )
        self.assertEqual(r_app.status_code, 200, r_app.get_json())

        r_cancel = self.client.post(
            f"/api/fees/receipts/{rcp_no}/cancel",
            json={"reason": "Parent refund requested on 9th", "student_id": 101},
            headers=self._headers(self.admin_a),
        )
        self.assertEqual(r_cancel.status_code, 200, r_cancel.get_json())
        c_data = r_cancel.get_json()
        self.assertTrue(c_data["post_remittance_adjustment"])
        self.assertEqual(len(c_data["linked_approved_remittances"]), 1)

        # Student balance restored
        db.session.refresh(sf)
        self.assertEqual(Decimal(str(sf.paid_amount)), Decimal("0.00"))
        self.assertEqual(Decimal(str(sf.due_amount)), Decimal("10000.00"))

        # 4. Month-Wise & Detailed Cash Ledger reflect BOTH original collection, remittance, and cancellation reversal
        r_mw = self.client.get(
            "/api/reports/reconciliation/month-wise?academic_year=2026-2027&branch=MS+HifzAcademy+Tolichowki",
            headers=self._headers(self.admin_a),
        )
        self.assertEqual(r_mw.status_code, 200, r_mw.get_json())
        sep_row = next(x for x in r_mw.get_json() if x["particulars"] == f"Sep-{today.year}")
        self.assertEqual(sep_row["debit"], 5000.0)
        self.assertEqual(sep_row["remitted_credit"], 5000.0)

        today_lbl = today.strftime("%b-%Y")
        today_month_row = next(x for x in r_mw.get_json() if x["particulars"] == today_lbl)
        self.assertEqual(today_month_row["cancelled_credit"], 5000.0)
        self.assertEqual(today_month_row["cash_in_hand"], -5000.0)

        r_det = self.client.get(
            "/api/reports/reconciliation/details?academic_year=2026-2027&branch=MS+HifzAcademy+Tolichowki",
            headers=self._headers(self.admin_a),
        )
        self.assertEqual(r_det.status_code, 200, r_det.get_json())
        det_rows = r_det.get_json()
        vtypes = [row["voucher_type"] for row in det_rows]
        self.assertIn("Fee Receipt", vtypes)
        self.assertIn("Remittance Deposit", vtypes)
        self.assertIn("Receipt Cancelled", vtypes)
        self.assertEqual(det_rows[-1]["cash_in_hand"], -5000.0)

        # 5. Remittance Cash Position reflects -₹5000 today_cancelled & List shows cancelled_linked_amount
        r_pos = self.client.get(
            "/api/remittances/cash-position?branch_id=1",
            headers=self._headers(self.cashier),
        )
        self.assertEqual(r_pos.status_code, 200, r_pos.get_json())
        pos = r_pos.get_json()
        self.assertEqual(pos["today_cancelled"], 5000.0)
        self.assertEqual(pos["cash_in_hand"], -5000.0)
        self.assertEqual(pos["unremitted_receipts"], [])

        r_list = self.client.get(
            "/api/remittances?branch_id=1&status=Approved",
            headers=self._headers(self.admin_a),
        )
        self.assertEqual(r_list.status_code, 200, r_list.get_json())
        self.assertTrue(r_list.get_json()[0]["has_cancelled_receipts"])
        self.assertEqual(r_list.get_json()[0]["cancelled_linked_amount"], 5000.0)

        # 6. Subsequent ₹8000 cash collection offsets the -₹5000 carry-forward to +₹3000 Cash in Hand
        r_next = self.client.post(
            "/api/fees/payment",
            json={
                "student_id": 101,
                "payment_mode": "Cash",
                "payment_date": today.isoformat(),
                "idempotency_key": "remit-cancel-02",
                "fee_allocations": [
                    {"student_fee_id": 70, "amount": "8000.00", "concession_amount": "0.00"},
                ],
            },
            headers=self._headers(self.cashier),
        )
        self.assertEqual(r_next.status_code, 201, r_next.get_json())
        r_pos2 = self.client.get(
            "/api/remittances/cash-position?branch_id=1",
            headers=self._headers(self.cashier),
        )
        self.assertEqual(r_pos2.get_json()["cash_in_hand"], 3000.0)

    def test_remittance_approval_permissions_conflict_and_stale_refresh(self):
        """Cover #2, #3, #7: role enforcement, 409 on opposite decision, and locked refresh."""
        from models import RemittanceMaster

        rem = RemittanceMaster(
            id=201,
            remittance_no="REM-HYD-TEST-001",
            branch_id=1,
            academic_year="2026-2027",
            business_date=date.today(),
            cash_in_hand=Decimal("1000.00"),
            deposit_amount=Decimal("1000.00"),
            remaining_cash=Decimal("0.00"),
            status="Pending",
            is_active=True,
        )
        db.session.add(rem)
        db.session.commit()
        rem_id = rem.id

        # Non-reviewer (Accountant) must be denied
        r_denied = self.client.patch(
            f"/api/remittances/{rem_id}/status",
            json={"status": "Approved"},
            headers=self._headers(self.cashier),
        )
        self.assertEqual(r_denied.status_code, 403, r_denied.get_json())
        db.session.refresh(rem)
        self.assertEqual(rem.status, "Pending")

        # Admin approves
        r_app = self.client.patch(
            f"/api/remittances/{rem_id}/status",
            json={"status": "Approved"},
            headers=self._headers(self.admin_a),
        )
        self.assertEqual(r_app.status_code, 200, r_app.get_json())
        db.session.refresh(rem)
        self.assertEqual(rem.status, "Approved")
        first_approver = rem.approved_by

        # Same-status retry is idempotent 200
        r_same = self.client.patch(
            f"/api/remittances/{rem_id}/status",
            json={"status": "Approved"},
            headers=self._headers(self.director_b),
        )
        self.assertEqual(r_same.status_code, 200, r_same.get_json())
        db.session.refresh(rem)
        self.assertEqual(rem.approved_by, first_approver)

        # Opposite decision returns 409 conflict
        r_opp = self.client.patch(
            f"/api/remittances/{rem_id}/status",
            json={"status": "Rejected"},
            headers=self._headers(self.director_b),
        )
        self.assertEqual(r_opp.status_code, 409, r_opp.get_json())
        self.assertEqual(r_opp.get_json().get("error_code"), "REMITTANCE_ALREADY_FINALIZED")
        db.session.refresh(rem)
        self.assertEqual(rem.status, "Approved")

    def test_fy_reversal_scoping_schema_error_and_undated_legacy_reconciliation(self):
        """Cover #1, #5, #6: FY scoping on today_cancelled, inspection errors, undated legacy debits."""
        from unittest.mock import patch
        from models import FeePayment

        today = date.today()
        # Undated legacy cash payment in 2026-2027, cancelled today
        sf = StudentFee(
            id=80,
            student_id=101,
            fee_type_id=1,
            total_fee=Decimal("500.00"),
            concession=Decimal("0.00"),
            paid_amount=Decimal("100.00"),
            due_amount=Decimal("400.00"),
            status="Partial",
            academic_year="2026-2027",
            month="May Fee",
            is_active=True,
        )
        db.session.add(sf)
        db.session.add(
            FeePayment(
                receipt_no="LEG-UNDATED-01",
                branch="MS HifzAcademy Tolichowki",
                location="Hyderabad",
                academic_year="2026-2027",
                student_id=101,
                class_name="Hifz",
                installment_name="May Fee",
                fee_type="Tuition Fee",
                gross_amount=Decimal("500.00"),
                concession_amount=Decimal("0.00"),
                net_payable=Decimal("500.00"),
                amount_paid=Decimal("100.00"),
                due_amount=Decimal("400.00"),
                payment_mode="Cash",
                payment_date=None,
                status="A",
            )
        )
        db.session.commit()

        r_cancel = self.client.post(
            "/api/fees/receipts/LEG-UNDATED-01/cancel",
            json={"reason": "Test undated legacy cancel", "student_id": 101},
            headers=self._headers(self.admin_a),
        )
        self.assertEqual(r_cancel.status_code, 200, r_cancel.get_json())

        # Prior FY (2025-2026) must NOT include today's reversal in today_cancelled
        prior_headers = {**self._headers(self.cashier), "X-Academic-Year": "2025-2026"}
        r_prior_pos = self.client.get(
            "/api/remittances/cash-position?branch_id=1",
            headers=prior_headers,
        )
        self.assertEqual(r_prior_pos.status_code, 200, r_prior_pos.get_json())
        self.assertEqual(r_prior_pos.get_json()["today_cancelled"], 0.0)

        # Current FY (2026-2027) includes today_cancelled and undated debit -> net 0.0
        r_curr_pos = self.client.get(
            "/api/remittances/cash-position?branch_id=1&academic_year=2026-2027",
            headers=self._headers(self.cashier),
        )
        self.assertEqual(r_curr_pos.status_code, 200, r_curr_pos.get_json())
        self.assertEqual(r_curr_pos.get_json()["today_cancelled"], 100.0)
        self.assertEqual(r_curr_pos.get_json()["cash_in_hand"], 0.0)

        # Month-wise and details reconciliation match cash_in_hand == 0.0
        r_mw = self.client.get(
            "/api/reports/reconciliation/month-wise?academic_year=2026-2027&branch=MS+HifzAcademy+Tolichowki",
            headers=self._headers(self.admin_a),
        )
        self.assertEqual(r_mw.status_code, 200, r_mw.get_json())
        self.assertEqual(r_mw.get_json()[-1]["cash_in_hand"], 0.0)

        r_det = self.client.get(
            "/api/reports/reconciliation/details?academic_year=2026-2027&branch=MS+HifzAcademy+Tolichowki",
            headers=self._headers(self.admin_a),
        )
        self.assertEqual(r_det.status_code, 200, r_det.get_json())
        self.assertTrue(any(row.get("date_formatted") == "Undated (Legacy)" for row in r_det.get_json()))
        self.assertEqual(r_det.get_json()[-1]["cash_in_hand"], 0.0)

        # Schema inspection failure must propagate (500), not silently fall back to legacy 200
        with patch("routes.report_routes.inspect", side_effect=RuntimeError("db inspect failed")):
            r_fail = self.client.get(
                "/api/reports/reconciliation/month-wise?academic_year=2026-2027&branch=MS+HifzAcademy+Tolichowki",
                headers=self._headers(self.admin_a),
            )
            self.assertEqual(r_fail.status_code, 500)

    def test_per_installment_due_canonical_membership_and_receipt_integrity(self):
        """Cover #8, #9, #10: per-installment due, canonical due membership, and R2 integrity after R1 cancel."""
        # Two installments: #1 overpaid by 20 (100 gross, 10 conc, 110 paid -> 0 due), #2 underpaid (100 gross, 10 conc, 20 paid -> 70 due)
        sf1 = StudentFee(
            id=81,
            student_id=101,
            fee_type_id=1,
            total_fee=Decimal("100.00"),
            concession=Decimal("10.00"),
            paid_amount=Decimal("110.00"),
            due_amount=Decimal("0.00"),
            status="Paid",
            academic_year="2026-2027",
            month="July Fee",
            due_date=date(2026, 4, 1),
            is_active=True,
        )
        sf2 = StudentFee(
            id=82,
            student_id=101,
            fee_type_id=1,
            total_fee=Decimal("100.00"),
            concession=Decimal("10.00"),
            paid_amount=Decimal("20.00"),
            due_amount=Decimal("70.00"),
            status="Partial",
            academic_year="2026-2027",
            month="August Fee",
            due_date=date(2026, 4, 1),
            is_active=True,
        )
        # Student 102: canonical due 60 (100 gross, 40 paid, 0 conc) even with stored due_amount=0
        st102 = Student(
            student_id=102,
            admission_no="HTC2602",
            first_name="Zaid",
            last_name="Ali",
            academic_year="2026-2027",
            branch="MS HifzAcademy Tolichowki",
            location="Hyderabad",
            clazz="Hifz",
            section="A",
            status="Active",
        )
        sf3 = StudentFee(
            id=83,
            student_id=102,
            fee_type_id=1,
            total_fee=Decimal("100.00"),
            concession=Decimal("0.00"),
            paid_amount=Decimal("40.00"),
            due_amount=Decimal("0.00"),
            status="Paid",
            academic_year="2026-2027",
            month="June Fee",
            due_date=date(2026, 4, 1),
            is_active=True,
        )
        db.session.add_all([st102, sf1, sf2, sf3])
        db.session.commit()

        r_std = self.client.get(
            "/api/reports/fees/standard-due",
            headers=self._headers(self.admin_a),
        )
        self.assertEqual(r_std.status_code, 200, r_std.get_json())
        by_sid = {row["student_id"]: row for row in r_std.get_json()}
        self.assertEqual(by_sid[101]["calculated_due_amount"], 70.0)
        self.assertIn(102, by_sid)
        self.assertEqual(by_sid[102]["calculated_due_amount"], 60.0)

        r_conc = self.client.get(
            "/api/reports/fees/concession-report",
            headers=self._headers(self.admin_a),
        )
        self.assertEqual(r_conc.status_code, 200, r_conc.get_json())
        conc_by_sid = {row["student_id"]: row for row in r_conc.get_json()["concessions"]}
        self.assertEqual(conc_by_sid[101]["calculated_due_amount"], 70.0)

        r_due = self.client.get("/api/reports/fees/due", headers=self._headers(self.admin_a))
        self.assertEqual(r_due.status_code, 200, r_due.get_json())
        due_by_sid = {row["student_id"]: row for row in r_due.get_json()}
        self.assertIn(102, due_by_sid)
        self.assertEqual(due_by_sid[102]["calculated_due_amount"], 60.0)

        # #9: R1 and R2 on a clean installment; cancelling R1 must not mutate R2's frozen printed amounts
        sf4 = StudentFee(
            id=84,
            student_id=101,
            fee_type_id=1,
            total_fee=Decimal("500.00"),
            concession=Decimal("0.00"),
            paid_amount=Decimal("0.00"),
            due_amount=Decimal("500.00"),
            status="Pending",
            academic_year="2026-2027",
            month="November Fee",
            is_active=True,
        )
        db.session.add(sf4)
        db.session.commit()

        r1 = self.client.post(
            "/api/fees/payment",
            json={
                "student_id": 101,
                "payment_mode": "Cash",
                "idempotency_key": "r1-integrity",
                "fee_allocations": [{"student_fee_id": 84, "amount": "100.00", "concession_amount": "0.00"}],
            },
            headers=self._headers(self.cashier),
        ).get_json()["receipt_no"]
        r2 = self.client.post(
            "/api/fees/payment",
            json={
                "student_id": 101,
                "payment_mode": "Cash",
                "idempotency_key": "r2-integrity",
                "fee_allocations": [{"student_fee_id": 84, "amount": "150.00", "concession_amount": "0.00"}],
            },
            headers=self._headers(self.cashier),
        ).get_json()["receipt_no"]

        r2_before = self.client.get(
            f"/api/reports/fees/receipt/{r2}?student_id=101",
            headers=self._headers(self.admin_a),
        ).get_json()

        r_c1 = self.client.post(
            f"/api/fees/receipts/{r1}/cancel",
            json={"reason": "Cancel R1", "student_id": 101},
            headers=self._headers(self.admin_a),
        )
        self.assertEqual(r_c1.status_code, 200, r_c1.get_json())

        r2_after = self.client.get(
            f"/api/reports/fees/receipt/{r2}?student_id=101",
            headers=self._headers(self.admin_a),
        ).get_json()

        for key in ("paid", "amount", "due", "consolidated_net_payable", "previously_paid", "cumulative_paid"):
            self.assertEqual(r2_before[key], r2_after[key])

    def test_reconciliation_proposal_baseline_orphan_without_fees_and_unresolved_branch_fail_closed(self):
        """Cover #4, #5, #6 in fee_reconciliation_service."""
        from types import SimpleNamespace
        from services.fee_reconciliation_service import (
            list_student_fee_adjustments,
            propose_student_fee_adjustment,
            run_dry_run_reconciliation,
        )

        # #4: Stored paid=0, active ledger=40 -> proposing -10 must succeed (net 30 >= 0)
        sf = StudentFee(
            id=85,
            student_id=101,
            fee_type_id=1,
            total_fee=Decimal("100.00"),
            concession=Decimal("0.00"),
            paid_amount=Decimal("0.00"),
            due_amount=Decimal("100.00"),
            status="Pending",
            academic_year="2026-2027",
            month="December Fee",
            is_active=True,
        )
        db.session.add(sf)
        db.session.add(
            FeePayment(
                receipt_no="LEG-BASE-40",
                branch="MS HifzAcademy Tolichowki",
                location="Hyderabad",
                academic_year="2026-2027",
                student_id=101,
                student_fee_id=85,
                class_name="Hifz",
                installment_name="December Fee",
                fee_type="Tuition Fee",
                gross_amount=Decimal("100.00"),
                concession_amount=Decimal("0.00"),
                net_payable=Decimal("100.00"),
                amount_paid=Decimal("40.00"),
                due_amount=Decimal("60.00"),
                payment_mode="Cash",
                payment_date=date.today(),
                status="A",
            )
        )
        # #5: Student 103 has no active StudentFee rows, only an unmapped legacy payment
        st103 = Student(
            student_id=103,
            admission_no="HTC2603",
            first_name="Omar",
            last_name="Farooq",
            academic_year="2026-2027",
            branch="MS HifzAcademy Tolichowki",
            location="Hyderabad",
            clazz="Hifz",
            section="A",
            status="Active",
        )
        db.session.add(st103)
        db.session.add(
            FeePayment(
                receipt_no="LEG-ORPHAN-103",
                branch="MS HifzAcademy Tolichowki",
                location="Hyderabad",
                academic_year="2026-2027",
                student_id=103,
                student_fee_id=None,
                class_name="Hifz",
                installment_name="Unknown Fee",
                fee_type="Tuition Fee",
                gross_amount=Decimal("100.00"),
                concession_amount=Decimal("0.00"),
                net_payable=Decimal("100.00"),
                amount_paid=Decimal("50.00"),
                due_amount=Decimal("50.00"),
                payment_mode="Cash",
                payment_date=date.today(),
                status="A",
            )
        )
        db.session.commit()

        prop, status = propose_student_fee_adjustment(
            current_user=self.admin_a,
            data={
                "student_fee_id": 85,
                "adjustment_scope": "PAID_BALANCE",
                "delta_paid_amount": "-10.00",
                "reason": "Ledger offset test",
                "evidence_reference": "EV-BASE-1",
            },
        )
        self.assertEqual(status, 201, prop)

        dry = run_dry_run_reconciliation(
            current_user=self.admin_a,
            academic_year="2026-2027",
            student_id=103,
        )
        self.assertEqual(dry["summary"]["ambiguous_orphan_payment_count"], 1)
        self.assertEqual(dry["orphan_payments"][0]["receipt_no"], "LEG-ORPHAN-103")

        # #6: Non-global Admin with unresolvable branch must fail closed (empty results)
        bad_admin = SimpleNamespace(user_id=99, role="Admin", branch="NONEXISTENT_BRANCH")
        self.assertEqual(list_student_fee_adjustments(current_user=bad_admin), [])
        dry_bad = run_dry_run_reconciliation(current_user=bad_admin, academic_year="2026-2027")
        self.assertEqual(dry_bad["items"], [])
        self.assertEqual(dry_bad["orphan_payments"], [])

    def test_concession_request_proof_document_reuse_and_validation(self):
        """Verify student_document_id links across monthly requests and rejects cross-student docs."""
        from models import DocumentType, StudentDocument

        dt = DocumentType(id=1, code="CONC_PROOF", name="Income Certificate", is_active=True)
        sf_june = StudentFee(
            id=86,
            student_id=101,
            fee_type_id=1,
            total_fee=Decimal("500.00"),
            concession=Decimal("0.00"),
            paid_amount=Decimal("0.00"),
            due_amount=Decimal("500.00"),
            status="Pending",
            academic_year="2026-2027",
            month="June Fee",
            is_active=True,
        )
        sf_july = StudentFee(
            id=87,
            student_id=101,
            fee_type_id=1,
            total_fee=Decimal("500.00"),
            concession=Decimal("0.00"),
            paid_amount=Decimal("0.00"),
            due_amount=Decimal("500.00"),
            status="Pending",
            academic_year="2026-2027",
            month="July Fee",
            is_active=True,
        )
        st102 = Student(
            student_id=102,
            admission_no="HTC2602",
            first_name="Zaid",
            last_name="Ali",
            academic_year="2026-2027",
            branch="MS HifzAcademy Tolichowki",
            location="Hyderabad",
            clazz="Hifz",
            section="A",
            status="Active",
        )
        doc101 = StudentDocument(
            id=1,
            student_id=101,
            document_type_id=1,
            file_name="income_cert_101.pdf",
            file_path="Media/student_document/101/income_cert_101.pdf",
            mime_type="application/pdf",
        )
        doc102 = StudentDocument(
            id=2,
            student_id=102,
            document_type_id=1,
            file_name="income_cert_102.pdf",
            file_path="Media/student_document/102/income_cert_102.pdf",
            mime_type="application/pdf",
        )
        db.session.add_all([dt, sf_june, sf_july, st102, doc101, doc102])
        db.session.commit()

        # Month 1 & Month 2 reuse the same student_document_id=1
        for sf_id in (86, 87):
            r = self.client.post(
                "/api/concessions/requests",
                json={
                    "student_id": 101,
                    "concession_title": "Orphan",
                    "academic_year": "2026-2027",
                    "student_document_id": 1,
                    "items": [{"student_fee_id": sf_id, "requested_amount": "100.00"}],
                },
                headers=self._headers(self.cashier),
            )
            self.assertEqual(r.status_code, 201, r.get_json())

        # Listing returns document metadata for approver
        r_list = self.client.get(
            "/api/concessions/requests?status=Pending",
            headers=self._headers(self.admin_a),
        )
        self.assertEqual(r_list.status_code, 200, r_list.get_json())
        reqs = [x for x in r_list.get_json()["requests"] if x["student_fee_id"] in (86, 87)]
        self.assertEqual(len(reqs), 2)
        for row in reqs:
            self.assertEqual(row["student_document_id"], 1)
            self.assertEqual(row["document_type_name"], "Income Certificate")
            self.assertEqual(row["document_file_name"], "income_cert_101.pdf")

        # Cross-student document must be rejected
        r_bad_doc = self.client.post(
            "/api/concessions/requests",
            json={
                "student_id": 101,
                "concession_title": "Orphan",
                "academic_year": "2026-2027",
                "student_document_id": 2,
                "items": [{"student_fee_id": 86, "requested_amount": "50.00"}],
            },
            headers=self._headers(self.cashier),
        )
        self.assertEqual(r_bad_doc.status_code, 400)
        self.assertEqual(r_bad_doc.get_json().get("error_code"), "INVALID_STUDENT_DOCUMENT")

        # Non-integer document ID must be rejected
        r_nan = self.client.post(
            "/api/concessions/requests",
            json={
                "student_id": 101,
                "concession_title": "Orphan",
                "academic_year": "2026-2027",
                "student_document_id": "abc",
                "items": [{"student_fee_id": 86, "requested_amount": "50.00"}],
            },
            headers=self._headers(self.cashier),
        )
        self.assertEqual(r_nan.status_code, 400)
        self.assertEqual(r_nan.get_json().get("error_code"), "INVALID_DOCUMENT_ID")


if __name__ == "__main__":
    unittest.main()
