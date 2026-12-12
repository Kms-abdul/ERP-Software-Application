"""Unit tests for Gate 1A pure Decimal fee calculation and receipt aggregation."""

from __future__ import annotations

import os
import sys
import unittest
from decimal import Decimal
from types import SimpleNamespace

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from services.fee_calculation_service import (
    InvalidConcessionError,
    InvalidMonetaryInputError,
    aggregate_receipt_with_integrity,
    compute_concession_amount,
    compute_installment_read_view,
    compute_student_summary_read_view,
    to_decimal,
)


class TestFeeCalculationService(unittest.TestCase):
    def test_non_finite_inputs_rejected(self):
        for bad in (Decimal("NaN"), Decimal("Infinity"), Decimal("-Infinity"), "nan", "inf", "-inf"):
            with self.assertRaises(InvalidMonetaryInputError):
                to_decimal(bad)
            with self.assertRaises(InvalidMonetaryInputError):
                compute_concession_amount("1000", bad, is_percentage=False)
            with self.assertRaises(InvalidMonetaryInputError):
                compute_installment_read_view(
                    gross_fee=bad, concession="0", paid_amount="0", stored_due_amount="0"
                )

    def test_boolean_and_garbage_inputs_rejected(self):
        for bad in (True, False, "abc", "12.34.56"):
            with self.assertRaises(InvalidMonetaryInputError):
                to_decimal(bad)

    def test_raw_vs_quantized_preservation_and_sub_cent_flag(self):
        view = compute_installment_read_view(
            gross_fee=Decimal("3500.125"),
            concession=Decimal("0"),
            paid_amount=Decimal("0"),
            stored_due_amount=Decimal("3500.13"),
            stored_status="Pending",
        )
        self.assertEqual(view.raw_stored_gross, Decimal("3500.125"))
        self.assertEqual(view.calc_gross, Decimal("3500.13"))
        self.assertTrue(view.has_sub_cent_precision)
        api = view.to_api_fields()
        self.assertEqual(api["raw_stored_gross"], "3500.125")
        self.assertEqual(api["gross_fee"], 3500.13)

    def test_invalid_concession_rejected(self):
        with self.assertRaises(InvalidConcessionError):
            compute_concession_amount("1000", "-50", is_percentage=False)
        with self.assertRaises(InvalidConcessionError):
            compute_concession_amount("1000", "-5", is_percentage=True)
        with self.assertRaises(InvalidConcessionError):
            compute_concession_amount("1000", "105", is_percentage=True)
        with self.assertRaises(InvalidConcessionError):
            compute_concession_amount("1000", "1500", is_percentage=False)

    def test_legacy_negative_and_overflow_anomalies_exposed_without_mutation(self):
        view = compute_installment_read_view(
            gross_fee=Decimal("1000.00"),
            concession=Decimal("-25.00"),
            paid_amount=Decimal("0.00"),
            stored_due_amount=Decimal("1025.00"),
            stored_status="Pending",
        )
        self.assertTrue(view.has_negative_concession)
        self.assertTrue(view.has_any_anomaly)
        self.assertEqual(view.raw_stored_concession, Decimal("-25.00"))
        self.assertEqual(view.calculated_due_amount, Decimal("1025.00"))

        overflow = compute_installment_read_view(
            gross_fee=Decimal("1000.00"),
            concession=Decimal("1200.00"),
            paid_amount=Decimal("0.00"),
            stored_due_amount=Decimal("0.00"),
            stored_status="Paid",
        )
        self.assertTrue(overflow.has_concession_overflow)
        self.assertEqual(overflow.net_payable, Decimal("0.00"))
        self.assertEqual(overflow.raw_net_payable, Decimal("-200.00"))
        self.assertTrue(overflow.is_settled)

    def test_full_concession_settlement_vs_cash_collection(self):
        view = compute_installment_read_view(
            gross_fee="3500.00",
            concession="3500.00",
            paid_amount="0.00",
            stored_due_amount="0.00",
            stored_status="Paid",
        )
        self.assertTrue(view.legacy_paid)
        self.assertTrue(view.is_settled)
        self.assertFalse(view.is_paid_in_cash)
        self.assertFalse(view.has_cash_collection)
        self.assertEqual(view.settlement_reason, "Full Concession")
        self.assertEqual(view.balance_status, "Paid")

    def test_balance_discrepancy_prevents_settled(self):
        view = compute_installment_read_view(
            gross_fee="3500.00",
            concession="0.00",
            paid_amount="3000.00",
            stored_due_amount="0.00",
            stored_status="Paid",
        )
        self.assertTrue(view.has_balance_discrepancy)
        self.assertTrue(view.has_status_discrepancy)
        self.assertFalse(view.is_settled)
        self.assertEqual(view.balance_status, "Discrepancy")
        self.assertEqual(view.settlement_reason, "Discrepancy")

    def test_student_summary_decimal_aggregation(self):
        v1 = compute_installment_read_view(
            gross_fee="1000.00", concession="200.00", paid_amount="300.00", stored_due_amount="500.00", stored_status="Partial"
        )
        v2 = compute_installment_read_view(
            gross_fee="1000.00", concession="1000.00", paid_amount="0.00", stored_due_amount="0.00", stored_status="Paid"
        )
        summary = compute_student_summary_read_view([v1, v2])
        self.assertEqual(summary["gross_fee"], 2000.0)
        self.assertEqual(summary["concession"], 1200.0)
        self.assertEqual(summary["net_payable"], 800.0)
        self.assertEqual(summary["paid_amount"], 300.0)
        self.assertEqual(summary["calculated_due_amount"], 500.0)
        self.assertFalse(summary["is_settled"])
        self.assertTrue(summary["is_paid_in_cash"])

    def test_example_a_clean_multi_line_receipt(self):
        p1 = SimpleNamespace(
            id=101,
            fee_type="Tuition Fee",
            installment_name="June Fee",
            gross_amount=Decimal("3500.00"),
            concession_amount=Decimal("500.00"),
            net_payable=Decimal("3000.00"),
            amount_paid=Decimal("1000.00"),
            due_amount=Decimal("2000.00"),
            status="A",
        )
        p2 = SimpleNamespace(
            id=102,
            fee_type="Tuition Fee",
            installment_name="July Fee",
            gross_amount=Decimal("3500.00"),
            concession_amount=Decimal("0.00"),
            net_payable=Decimal("3500.00"),
            amount_paid=Decimal("3500.00"),
            due_amount=Decimal("0.00"),
            status="A",
        )
        res = aggregate_receipt_with_integrity(
            [p1, p2],
            all_student_active_payments=[p1, p2],
            student_fees=[],
        )
        self.assertFalse(res["has_obligation_snapshot_conflict"])
        self.assertEqual(res["consolidated_gross_amount"], 7000.0)
        self.assertEqual(res["consolidated_concession"], 500.0)
        self.assertEqual(res["consolidated_net_payable"], 6500.0)
        self.assertEqual(res["consolidated_due_amount"], 2000.0)
        self.assertEqual(res["previously_paid"], 0.0)
        self.assertEqual(res["cumulative_paid"], 4500.0)
        self.assertEqual(res["prior_paid_estimation_method"], "LEGACY_ID_ORDER_ACTIVE_SUM")

    def test_example_b_conflicting_duplicate_installment_snapshots(self):
        p1 = SimpleNamespace(
            id=120,
            fee_type="Tuition Fee",
            installment_name="June Fee",
            gross_amount=Decimal("3500.00"),
            concession_amount=Decimal("0.00"),
            net_payable=Decimal("3500.00"),
            amount_paid=Decimal("1000.00"),
            due_amount=Decimal("2500.00"),
            status="A",
        )
        p2 = SimpleNamespace(
            id=121,
            fee_type="Tuition Fee",
            installment_name="June Fee",
            gross_amount=Decimal("2000.00"),
            concession_amount=Decimal("0.00"),
            net_payable=Decimal("2000.00"),
            amount_paid=Decimal("500.00"),
            due_amount=Decimal("1500.00"),
            status="A",
        )
        res = aggregate_receipt_with_integrity([p1, p2], all_student_active_payments=[p1, p2])
        # Legacy sums remain numeric floats (never None)
        self.assertEqual(res["legacy_gross"], 5500.0)
        self.assertEqual(res["legacy_paid"], 1500.0)
        self.assertEqual(res["legacy_due"], 4000.0)
        # Canonical consolidated obligations are None under conflict
        self.assertIsNone(res["consolidated_gross_amount"])
        self.assertIsNone(res["consolidated_concession"])
        self.assertIsNone(res["consolidated_net_payable"])
        self.assertIsNone(res["consolidated_due_amount"])
        self.assertTrue(res["has_obligation_snapshot_conflict"])
        self.assertIn("CONFLICTING_OBLIGATION_SNAPSHOTS_IN_RECEIPT", res["obligation_conflict_reasons"])
        self.assertEqual(res["prior_paid_estimation_method"], "UNAVAILABLE_AMBIGUOUS")
        self.assertTrue(res["has_duplicate_installment_lines_in_receipt"])

    def test_consistent_duplicate_installment_snapshots_counted_once(self):
        sf = SimpleNamespace(fee_type=SimpleNamespace(feetype="Tuition Fee"), month="June Fee")
        p1 = SimpleNamespace(
            id=201,
            fee_type="Tuition Fee",
            installment_name="June Fee",
            gross_amount=Decimal("3500.00"),
            concession_amount=Decimal("500.00"),
            net_payable=Decimal("3000.00"),
            amount_paid=Decimal("1000.00"),
            due_amount=Decimal("2000.00"),
            status="A",
        )
        p2 = SimpleNamespace(
            id=202,
            fee_type="Tuition Fee",
            installment_name="June Fee",
            gross_amount=Decimal("3500.00"),
            concession_amount=Decimal("500.00"),
            net_payable=Decimal("3000.00"),
            amount_paid=Decimal("500.00"),
            due_amount=Decimal("1500.00"),
            status="A",
        )
        res = aggregate_receipt_with_integrity(
            [p1, p2], all_student_active_payments=[p1, p2], student_fees=[sf]
        )
        self.assertFalse(res["has_obligation_snapshot_conflict"])
        self.assertEqual(res["consolidated_gross_amount"], 3500.0)
        self.assertEqual(res["consolidated_concession"], 500.0)
        self.assertEqual(res["consolidated_net_payable"], 3000.0)
        self.assertEqual(res["consolidated_due_amount"], 1500.0)
        self.assertEqual(res["legacy_paid"], 1500.0)
        self.assertTrue(res["has_duplicate_installment_lines_in_receipt"])
        self.assertEqual(res["prior_paid_estimation_method"], "UNAVAILABLE_AMBIGUOUS")

    def test_prior_payment_estimation_with_id_order(self):
        prior = SimpleNamespace(
            id=10,
            fee_type="Tuition Fee",
            installment_name="June Fee",
            gross_amount=Decimal("3500.00"),
            concession_amount=Decimal("500.00"),
            net_payable=Decimal("3000.00"),
            amount_paid=Decimal("1000.00"),
            due_amount=Decimal("2000.00"),
            status="A",
        )
        cancelled_prior = SimpleNamespace(
            id=11,
            fee_type="Tuition Fee",
            installment_name="June Fee",
            gross_amount=Decimal("3500.00"),
            concession_amount=Decimal("500.00"),
            net_payable=Decimal("3000.00"),
            amount_paid=Decimal("999.00"),
            due_amount=Decimal("2000.00"),
            status="I",
        )
        curr = SimpleNamespace(
            id=12,
            fee_type="Tuition Fee",
            installment_name="June Fee",
            gross_amount=Decimal("3500.00"),
            concession_amount=Decimal("0.00"),
            net_payable=Decimal("3000.00"),
            amount_paid=Decimal("2000.00"),
            due_amount=Decimal("0.00"),
            status="A",
        )
        res = aggregate_receipt_with_integrity(
            [curr], all_student_active_payments=[prior, cancelled_prior, curr]
        )
        self.assertEqual(res["previously_paid"], 1000.0)
        self.assertEqual(res["cumulative_paid"], 3000.0)
        self.assertEqual(res["prior_paid_estimation_method"], "LEGACY_ID_ORDER_ACTIVE_SUM")
        self.assertTrue(res["items_meta"][0]["legacy_snapshot_mismatch"])

    def test_summary_preserves_has_cash_collection_when_signed_paid_nets_to_zero(self):
        v1 = compute_installment_read_view(
            gross_fee=Decimal("100.00"),
            concession=Decimal("0.00"),
            paid_amount=Decimal("20.00"),
            stored_due_amount=Decimal("80.00"),
        )
        v2 = compute_installment_read_view(
            gross_fee=Decimal("100.00"),
            concession=Decimal("0.00"),
            paid_amount=Decimal("-20.00"),
            stored_due_amount=Decimal("120.00"),
        )
        summary = compute_student_summary_read_view([v1, v2])
        self.assertEqual(summary["paid_amount"], 0.0)
        self.assertTrue(summary["has_cash_collection"])

    def test_duplicate_snapshot_rejects_due_step_mismatch_and_separates_distinct_sf_ids(self):
        # 2000 -> 1600 on 500 paid must conflict (expected 1500)
        p1 = SimpleNamespace(
            id=1,
            fee_type="Tuition Fee",
            installment_name="June Fee",
            gross_amount=Decimal("2000.00"),
            concession_amount=Decimal("0.00"),
            net_payable=Decimal("2000.00"),
            amount_paid=Decimal("0.00"),
            due_amount=Decimal("2000.00"),
        )
        p2 = SimpleNamespace(
            id=2,
            fee_type="Tuition Fee",
            installment_name="June Fee",
            gross_amount=Decimal("2000.00"),
            concession_amount=Decimal("0.00"),
            net_payable=Decimal("2000.00"),
            amount_paid=Decimal("500.00"),
            due_amount=Decimal("1600.00"),
        )
        bad = aggregate_receipt_with_integrity([p1, p2])
        self.assertTrue(bad["has_obligation_snapshot_conflict"])
        self.assertIsNone(bad["consolidated_due_amount"])

        # Two distinct student_fee_id values with same fee_type/month aggregate independently
        d1 = SimpleNamespace(
            id=10,
            student_fee_id=101,
            fee_type="Tuition Fee",
            installment_name="June Fee",
            gross_amount=Decimal("1000.00"),
            concession_amount=Decimal("0.00"),
            net_payable=Decimal("1000.00"),
            amount_paid=Decimal("400.00"),
            due_amount=Decimal("600.00"),
        )
        d2 = SimpleNamespace(
            id=11,
            student_fee_id=102,
            fee_type="Tuition Fee",
            installment_name="June Fee",
            gross_amount=Decimal("1000.00"),
            concession_amount=Decimal("0.00"),
            net_payable=Decimal("1000.00"),
            amount_paid=Decimal("400.00"),
            due_amount=Decimal("200.00"),
        )
        ok = aggregate_receipt_with_integrity([d1, d2])
        self.assertFalse(ok["has_obligation_snapshot_conflict"])
        self.assertEqual(ok["consolidated_gross_amount"], 2000.0)
        self.assertEqual(ok["consolidated_due_amount"], 800.0)


if __name__ == "__main__":
    unittest.main()
