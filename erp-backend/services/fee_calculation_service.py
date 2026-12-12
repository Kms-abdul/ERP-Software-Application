"""Pure Decimal read-only fee calculation and receipt integrity layer (Gate 1A).

All arithmetic uses exact Decimal with ROUND_HALF_UP to 2 decimal places while
preserving unquantized raw stored Decimal values for anomaly detection.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any, Iterable, Sequence

MONEY_QUANT = Decimal("0.01")
ZERO = Decimal("0.00")
ONE_HUNDRED = Decimal("100.00")
DISCREPANCY_TOLERANCE = Decimal("0.01")


class InvalidMonetaryInputError(ValueError):
    """Raised on invalid or non-finite (NaN, Infinity, -Infinity) monetary input."""


class InvalidConcessionError(ValueError):
    """Raised when concession input is negative, non-percentage >100%, or overflows."""


def to_decimal(val: Any, *, allow_none: bool = True) -> Decimal | None:
    """Parse monetary value strictly into a finite Decimal.

    Rejects booleans, unparseable strings, and non-finite values (NaN, Infinity, -Infinity).
    """
    if val is None or (isinstance(val, str) and val.strip() == ""):
        return ZERO if allow_none else None
    if isinstance(val, bool):
        raise InvalidMonetaryInputError(f"Boolean is not a valid monetary value: {val!r}")
    try:
        d = val if isinstance(val, Decimal) else Decimal(str(val).strip())
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise InvalidMonetaryInputError(f"Invalid monetary value: {val!r}") from exc
    if not d.is_finite():
        raise InvalidMonetaryInputError(f"Non-finite monetary value rejected: {val!r}")
    return d


def quantize_money(val: Decimal) -> Decimal:
    """Quantize a finite Decimal to 2 decimal places using ROUND_HALF_UP."""
    if not isinstance(val, Decimal) or not val.is_finite():
        raise InvalidMonetaryInputError(f"Cannot quantize non-finite value: {val!r}")
    return val.quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)


def _fmt_decimal(val: Decimal) -> str:
    return f"{quantize_money(val):.2f}"


def compute_concession_amount(
    gross_fee: Any,
    concession_value: Any,
    *,
    is_percentage: bool = True,
    allow_overflow: bool = False,
) -> Decimal:
    """Calculate a validated concession amount from gross fee and rule/input value.

    Never silently normalizes invalid negative concessions or >100% percentages.
    """
    gross = to_decimal(gross_fee)
    val = to_decimal(concession_value)
    assert gross is not None and val is not None

    if gross < ZERO:
        raise InvalidMonetaryInputError(f"Gross fee cannot be negative: {gross!r}")
    if val < ZERO:
        raise InvalidConcessionError(f"Concession cannot be negative: {val!r}")

    calc_gross = quantize_money(gross)
    if is_percentage:
        if val > ONE_HUNDRED:
            raise InvalidConcessionError(f"Percentage concession cannot exceed 100%: {val!r}")
        return quantize_money((calc_gross * val) / Decimal("100"))

    calc_concession = quantize_money(val)
    if not allow_overflow and calc_concession > calc_gross:
        raise InvalidConcessionError(
            f"Flat concession {calc_concession} cannot exceed gross fee {calc_gross}"
        )
    return calc_concession


@dataclass(frozen=True)
class InstallmentReadView:
    """Read-only financial snapshot for one StudentFee installment row."""

    # Raw unquantized stored values
    raw_stored_gross: Decimal
    raw_stored_concession: Decimal
    raw_stored_paid: Decimal
    raw_stored_due: Decimal
    raw_stored_status: str | None

    # Quantized calculation values (2 decimals, ROUND_HALF_UP)
    calc_gross: Decimal
    calc_concession: Decimal
    calc_paid: Decimal
    calc_stored_due: Decimal
    raw_net_payable: Decimal
    net_payable: Decimal
    calculated_due_amount: Decimal
    overpaid_amount: Decimal
    balance_discrepancy: Decimal

    # Anomaly & diagnostic flags (evaluated against raw stored values)
    has_negative_gross: bool
    has_negative_concession: bool
    has_negative_paid: bool
    has_negative_stored_due: bool
    has_sub_cent_precision: bool
    has_concession_overflow: bool
    has_overpayment: bool
    has_balance_discrepancy: bool
    has_status_discrepancy: bool
    has_any_anomaly: bool

    # Settlement & legacy flags
    legacy_paid: bool
    is_settled: bool
    is_paid_in_cash: bool
    has_cash_collection: bool
    balance_status: str
    settlement_reason: str

    def to_api_fields(self) -> dict[str, Any]:
        """Return additive read-only canonical, raw, anomaly, and settlement fields."""
        return {
            # Exact raw stored representations (preserving any sub-cent/negative anomalies)
            "raw_stored_gross": str(self.raw_stored_gross),
            "raw_stored_concession": str(self.raw_stored_concession),
            "raw_stored_paid": str(self.raw_stored_paid),
            "raw_stored_due": str(self.raw_stored_due),
            "raw_stored_status": self.raw_stored_status,
            # Quantized canonical arithmetic fields
            "gross_fee": float(self.calc_gross),
            "net_payable": float(self.net_payable),
            "raw_net_payable": float(self.raw_net_payable),
            "stored_due_amount": float(self.calc_stored_due),
            "calculated_due_amount": float(self.calculated_due_amount),
            "overpaid_amount": float(self.overpaid_amount),
            "balance_discrepancy": float(self.balance_discrepancy),
            # Legacy compatibility + explicit settlement semantics
            "legacy_paid": self.legacy_paid,
            "is_settled": self.is_settled,
            "is_paid_in_cash": self.is_paid_in_cash,
            "has_cash_collection": self.has_cash_collection,
            "balance_status": self.balance_status,
            "settlement_reason": self.settlement_reason,
            # Anomaly flags
            "has_negative_gross": self.has_negative_gross,
            "has_negative_concession": self.has_negative_concession,
            "has_negative_paid": self.has_negative_paid,
            "has_negative_stored_due": self.has_negative_stored_due,
            "has_sub_cent_precision": self.has_sub_cent_precision,
            "has_concession_overflow": self.has_concession_overflow,
            "has_overpayment": self.has_overpayment,
            "has_balance_discrepancy": self.has_balance_discrepancy,
            "has_status_discrepancy": self.has_status_discrepancy,
            "has_any_anomaly": self.has_any_anomaly,
        }


def compute_installment_read_view(
    *,
    gross_fee: Any,
    concession: Any,
    paid_amount: Any,
    stored_due_amount: Any,
    stored_status: str | None = None,
    legacy_paid: bool | None = None,
) -> InstallmentReadView:
    """Compute a read-only view without mutating or normalizing legacy anomalies."""
    raw_gross = to_decimal(gross_fee)
    raw_concession = to_decimal(concession)
    raw_paid = to_decimal(paid_amount)
    raw_due = to_decimal(stored_due_amount)
    assert (
        raw_gross is not None
        and raw_concession is not None
        and raw_paid is not None
        and raw_due is not None
    )

    calc_gross = quantize_money(raw_gross)
    calc_concession = quantize_money(raw_concession)
    calc_paid = quantize_money(raw_paid)
    calc_stored_due = quantize_money(raw_due)

    raw_net_payable = quantize_money(calc_gross - calc_concession)
    net_payable = max(ZERO, raw_net_payable)
    effective_paid = max(ZERO, calc_paid)
    calculated_due_amount = max(ZERO, quantize_money(net_payable - effective_paid))
    overpaid_amount = max(ZERO, quantize_money(effective_paid - net_payable))
    balance_discrepancy = quantize_money(calc_stored_due - calculated_due_amount)

    # Anomaly detection against raw unquantized stored values
    has_negative_gross = raw_gross < ZERO
    has_negative_concession = raw_concession < ZERO
    has_negative_paid = raw_paid < ZERO
    has_negative_stored_due = raw_due < ZERO
    has_sub_cent_precision = any(
        raw != quantize_money(raw) for raw in (raw_gross, raw_concession, raw_paid, raw_due)
    )
    has_concession_overflow = raw_concession > raw_gross
    raw_effective_net = max(ZERO, raw_gross - raw_concession)
    has_overpayment = raw_paid > raw_effective_net
    has_balance_discrepancy = abs(raw_due - calculated_due_amount) > DISCREPANCY_TOLERANCE

    # Settlement & cash collection flags
    is_settled = (raw_due <= ZERO) and (calculated_due_amount <= ZERO)
    is_paid_in_cash = raw_paid > ZERO
    has_cash_collection = is_paid_in_cash

    if has_balance_discrepancy:
        balance_status = "Discrepancy"
    elif is_settled:
        balance_status = "Paid"
    elif is_paid_in_cash:
        balance_status = "Partial"
    else:
        balance_status = "Pending"

    has_status_discrepancy = bool(stored_status) and (
        (stored_status == "Paid" and not is_settled)
        or (stored_status != "Paid" and is_settled)
        or (stored_status == "Pending" and is_paid_in_cash and not is_settled)
        or (stored_status == "Partial" and not is_paid_in_cash and not is_settled)
    )

    has_any_anomaly = any(
        [
            has_negative_gross,
            has_negative_concession,
            has_negative_paid,
            has_negative_stored_due,
            has_sub_cent_precision,
            has_concession_overflow,
            has_overpayment,
            has_balance_discrepancy,
            has_status_discrepancy,
        ]
    )

    if has_balance_discrepancy:
        settlement_reason = "Discrepancy"
    elif is_settled:
        if is_paid_in_cash:
            settlement_reason = "Paid in Full"
        elif calc_concession > ZERO or (calc_gross > ZERO and net_payable == ZERO):
            settlement_reason = "Full Concession"
        else:
            settlement_reason = "Zero Fee"
    elif is_paid_in_cash:
        settlement_reason = "Partial Payment"
    else:
        settlement_reason = "Unpaid"

    if legacy_paid is None:
        legacy_paid_val = (stored_status == "Paid") or (
            float(calc_gross) > 0 and float(calc_paid) >= float(calc_gross)
        )
    else:
        legacy_paid_val = bool(legacy_paid)

    return InstallmentReadView(
        raw_stored_gross=raw_gross,
        raw_stored_concession=raw_concession,
        raw_stored_paid=raw_paid,
        raw_stored_due=raw_due,
        raw_stored_status=stored_status,
        calc_gross=calc_gross,
        calc_concession=calc_concession,
        calc_paid=calc_paid,
        calc_stored_due=calc_stored_due,
        raw_net_payable=raw_net_payable,
        net_payable=net_payable,
        calculated_due_amount=calculated_due_amount,
        overpaid_amount=overpaid_amount,
        balance_discrepancy=balance_discrepancy,
        has_negative_gross=has_negative_gross,
        has_negative_concession=has_negative_concession,
        has_negative_paid=has_negative_paid,
        has_negative_stored_due=has_negative_stored_due,
        has_sub_cent_precision=has_sub_cent_precision,
        has_concession_overflow=has_concession_overflow,
        has_overpayment=has_overpayment,
        has_balance_discrepancy=has_balance_discrepancy,
        has_status_discrepancy=has_status_discrepancy,
        has_any_anomaly=has_any_anomaly,
        legacy_paid=legacy_paid_val,
        is_settled=is_settled,
        is_paid_in_cash=is_paid_in_cash,
        has_cash_collection=has_cash_collection,
        balance_status=balance_status,
        settlement_reason=settlement_reason,
    )


def compute_student_summary_read_view(
    installment_views: Sequence[InstallmentReadView],
) -> dict[str, Any]:
    """Aggregate student-level installment views using exact Decimal arithmetic."""
    if not installment_views:
        return {
            "gross_fee": 0.0,
            "concession": 0.0,
            "net_payable": 0.0,
            "paid_amount": 0.0,
            "stored_due_amount": 0.0,
            "calculated_due_amount": 0.0,
            "balance_discrepancy": 0.0,
            "has_balance_discrepancy": False,
            "has_any_anomaly": False,
            "is_settled": False,
            "is_paid_in_cash": False,
            "has_cash_collection": False,
            "balance_status": "Pending",
            "settlement_reason": "No Active Fees",
        }

    gross_sum = quantize_money(sum((v.calc_gross for v in installment_views), ZERO))
    concession_sum = quantize_money(sum((v.calc_concession for v in installment_views), ZERO))
    net_payable_sum = quantize_money(sum((v.net_payable for v in installment_views), ZERO))
    paid_sum = quantize_money(sum((v.calc_paid for v in installment_views), ZERO))
    stored_due_sum = quantize_money(sum((v.calc_stored_due for v in installment_views), ZERO))
    calc_due_sum = quantize_money(
        sum((v.calculated_due_amount for v in installment_views), ZERO)
    )
    balance_discrepancy = quantize_money(stored_due_sum - calc_due_sum)

    has_balance_discrepancy = any(v.has_balance_discrepancy for v in installment_views) or (
        abs(balance_discrepancy) > DISCREPANCY_TOLERANCE
    )
    has_any_anomaly = any(v.has_any_anomaly for v in installment_views) or has_balance_discrepancy
    is_settled = all(v.is_settled for v in installment_views)
    is_paid_in_cash = paid_sum > ZERO
    has_cash_collection = any(v.has_cash_collection for v in installment_views)

    if has_balance_discrepancy:
        balance_status = "Discrepancy"
        settlement_reason = "Discrepancy"
    elif is_settled:
        balance_status = "Paid"
        if is_paid_in_cash:
            settlement_reason = "Paid in Full"
        elif concession_sum > ZERO or (gross_sum > ZERO and net_payable_sum == ZERO):
            settlement_reason = "Full Concession"
        else:
            settlement_reason = "Zero Fee"
    elif is_paid_in_cash:
        balance_status = "Partial"
        settlement_reason = "Partial Payment"
    else:
        balance_status = "Pending"
        settlement_reason = "Unpaid"

    return {
        "gross_fee": float(gross_sum),
        "concession": float(concession_sum),
        "net_payable": float(net_payable_sum),
        "paid_amount": float(paid_sum),
        "stored_due_amount": float(stored_due_sum),
        "calculated_due_amount": float(calc_due_sum),
        "balance_discrepancy": float(balance_discrepancy),
        "has_balance_discrepancy": has_balance_discrepancy,
        "has_any_anomaly": has_any_anomaly,
        "is_settled": is_settled,
        "is_paid_in_cash": is_paid_in_cash,
        "has_cash_collection": has_cash_collection,
        "balance_status": balance_status,
        "settlement_reason": settlement_reason,
    }


def _installment_key(fee_type: str | None, installment_name: str | None) -> tuple[str, str]:
    ft = (fee_type or "").strip().lower()
    inst = (installment_name or "One-Time").strip().lower()
    return (ft, inst)


def _sf_key(sf: Any) -> tuple[str, str]:
    ft = ""
    if getattr(sf, "fee_type", None) is not None:
        ft = getattr(sf.fee_type, "feetype", "") or ""
    inst = getattr(sf, "month", None) or "One-Time"
    return _installment_key(ft, inst)


def _payment_snapshot(p: Any) -> dict[str, Any]:
    gross = quantize_money(to_decimal(getattr(p, "gross_amount", None)) or ZERO)
    conc = quantize_money(to_decimal(getattr(p, "concession_amount", None)) or ZERO)
    paid = quantize_money(to_decimal(getattr(p, "amount_paid", None)) or ZERO)
    due = quantize_money(to_decimal(getattr(p, "due_amount", None)) or ZERO)

    raw_net_attr = getattr(p, "net_payable", None)
    calc_net = quantize_money(gross - conc)
    if raw_net_attr is not None:
        net = quantize_money(to_decimal(raw_net_attr) or ZERO)
        legacy_snapshot_mismatch = abs(net - calc_net) > DISCREPANCY_TOLERANCE
    else:
        net = calc_net
        legacy_snapshot_mismatch = False

    return {
        "payment_id": getattr(p, "id", None),
        "student_fee_id": getattr(p, "student_fee_id", None),
        "fee_type": getattr(p, "fee_type", None),
        "installment": getattr(p, "installment_name", None),
        "key": _installment_key(getattr(p, "fee_type", None), getattr(p, "installment_name", None)),
        "gross": gross,
        "concession": conc,
        "net_payable": net,
        "paid": paid,
        "due": due,
        "legacy_snapshot_mismatch": legacy_snapshot_mismatch,
    }


def aggregate_receipt_with_integrity(
    receipt_payments: Sequence[Any],
    *,
    all_student_active_payments: Iterable[Any] | None = None,
    student_fees: Iterable[Any] | None = None,
) -> dict[str, Any]:
    """Aggregate one receipt's FeePayment rows without double-counting duplicate obligations.

    Preserves every row by payment_id and preserves legacy numeric sums (never None)
    while returning canonical consolidated_* values (None on obligation snapshot conflicts).
    """
    snaps = [_payment_snapshot(p) for p in receipt_payments]

    # Legacy numeric sums across every row (preserved unchanged for Gate 1A compatibility)
    legacy_gross = quantize_money(sum((s["gross"] for s in snaps), ZERO))
    legacy_concession = quantize_money(sum((s["concession"] for s in snaps), ZERO))
    legacy_net_sum = quantize_money(sum((s["net_payable"] for s in snaps), ZERO))
    legacy_payable = quantize_money(legacy_gross - legacy_concession)
    legacy_paid = quantize_money(sum((s["paid"] for s in snaps), ZERO))
    legacy_due = quantize_money(sum((s["due"] for s in snaps), ZERO))

    # Group snapshots by student_fee_id when present, falling back to installment key
    by_key: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
    for snap in snaps:
        sf_id = snap["student_fee_id"]
        gkey = ("sf", int(sf_id)) if sf_id is not None else ("key", snap["key"])
        by_key.setdefault(gkey, []).append(snap)

    has_duplicate_lines = any(len(group) > 1 for group in by_key.values())
    conflict_reasons: list[str] = []
    has_conflict = False

    # Inspect StudentFee cardinality per key if supplied
    sf_by_key: dict[tuple[str, str], list[Any]] = {}
    if student_fees is not None:
        for sf in student_fees:
            sf_by_key.setdefault(_sf_key(sf), []).append(sf)

    has_ambiguous_match = False

    consolidated_gross_acc = ZERO
    consolidated_conc_acc = ZERO
    consolidated_net_acc = ZERO
    consolidated_due_acc = ZERO

    for gkey, group in by_key.items():
        if gkey[0] == "key" and student_fees is not None and len(sf_by_key.get(gkey[1], [])) > 1:
            has_ambiguous_match = True

        if len(group) == 1:
            s = group[0]
            consolidated_gross_acc += s["gross"]
            consolidated_conc_acc += s["concession"]
            consolidated_net_acc += s["net_payable"]
            consolidated_due_acc += s["due"]
            continue

        # Multiple rows share the same installment key in this receipt
        has_ambiguous_match = True
        ordered_group = sorted(
            group,
            key=lambda x: (x["payment_id"] is None, x["payment_id"] or 0),
        )
        base = ordered_group[0]
        obligations_match = all(
            s["gross"] == base["gross"]
            and s["concession"] == base["concession"]
            and s["net_payable"] == base["net_payable"]
            for s in ordered_group[1:]
        )

        # Check monotonic decreasing/non-increasing remaining due and consistency
        due_monotonic = True
        for prev, curr in zip(ordered_group, ordered_group[1:]):
            if curr["due"] > prev["due"]:
                due_monotonic = False
                break
            expected_step = quantize_money(prev["due"] - curr["paid"])
            if curr["due"] != expected_step:
                due_monotonic = False
                break

        if not obligations_match or not due_monotonic:
            has_conflict = True
            if "CONFLICTING_OBLIGATION_SNAPSHOTS_IN_RECEIPT" not in conflict_reasons:
                conflict_reasons.append("CONFLICTING_OBLIGATION_SNAPSHOTS_IN_RECEIPT")
        else:
            # Consistent duplicate obligation snapshot: count obligation once, final due once
            consolidated_gross_acc += base["gross"]
            consolidated_conc_acc += base["concession"]
            consolidated_net_acc += base["net_payable"]
            consolidated_due_acc += ordered_group[-1]["due"]

    if has_conflict:
        consolidated_gross = None
        consolidated_concession = None
        consolidated_net_payable = None
        consolidated_due = None
        has_ambiguous_match = True
    else:
        consolidated_gross = float(quantize_money(consolidated_gross_acc))
        consolidated_concession = float(quantize_money(consolidated_conc_acc))
        consolidated_net_payable = float(quantize_money(consolidated_net_acc))
        consolidated_due = float(quantize_money(consolidated_due_acc))

    # Persisted Phase 2 prior_paid_amount vs provisional legacy estimation
    previously_paid: float | None = None
    cumulative_paid: float | None = None
    is_prior_paid_estimated = True
    prior_paid_estimation_method = "UNAVAILABLE_AMBIGUOUS"

    persisted_prior_values = [getattr(p, "prior_paid_amount", None) for p in receipt_payments]
    all_persisted_prior = bool(receipt_payments) and all(v is not None for v in persisted_prior_values)

    if has_conflict or has_duplicate_lines or has_ambiguous_match:
        previously_paid = None
        cumulative_paid = None
        prior_paid_estimation_method = "UNAVAILABLE_AMBIGUOUS"
    elif all_persisted_prior:
        prior_sum = quantize_money(
            sum((quantize_money(to_decimal(v) or ZERO) for v in persisted_prior_values), ZERO)
        )
        previously_paid = float(prior_sum)
        cumulative_paid = float(quantize_money(prior_sum + legacy_paid))
        is_prior_paid_estimated = False
        prior_paid_estimation_method = "PERSISTED_SNAPSHOT"
    elif all_student_active_payments is None:
        previously_paid = None
        cumulative_paid = None
        prior_paid_estimation_method = "NOT_AVAILABLE"
    else:
        # Earliest payment_id per key in this receipt forms the boundary
        min_id_by_key: dict[tuple[str, str], int] = {}
        missing_id = False
        for snap in snaps:
            pid = snap["payment_id"]
            if pid is None:
                missing_id = True
                break
            k = snap["key"]
            if k not in min_id_by_key or pid < min_id_by_key[k]:
                min_id_by_key[k] = pid

        if missing_id:
            prior_paid_estimation_method = "UNAVAILABLE_AMBIGUOUS"
        else:
            prior_sum = ZERO
            for p in all_student_active_payments:
                if getattr(p, "status", "A") != "A":
                    continue
                pk = _installment_key(
                    getattr(p, "fee_type", None), getattr(p, "installment_name", None)
                )
                pid = getattr(p, "id", None)
                if pk in min_id_by_key and pid is not None and pid < min_id_by_key[pk]:
                    prior_sum += quantize_money(to_decimal(getattr(p, "amount_paid", None)) or ZERO)
            prior_sum = quantize_money(prior_sum)
            previously_paid = float(prior_sum)
            cumulative_paid = float(quantize_money(prior_sum + legacy_paid))
            prior_paid_estimation_method = "LEGACY_ID_ORDER_ACTIVE_SUM"

    items_meta = [
        {
            "payment_id": s["payment_id"],
            "net_payable": _fmt_decimal(s["net_payable"]),
            "legacy_snapshot_mismatch": s["legacy_snapshot_mismatch"],
        }
        for s in snaps
    ]

    receipt_txn_ids = {
        getattr(p, "receipt_transaction_id", None)
        for p in receipt_payments
        if getattr(p, "receipt_transaction_id", None) is not None
    }
    receipt_transaction_id = next(iter(receipt_txn_ids)) if len(receipt_txn_ids) == 1 else None
    ext_ref = None
    ext_desc = None
    if receipt_payments:
        ext_ref = getattr(receipt_payments[0], "TransactionDetails", None)
        ext_desc = getattr(receipt_payments[0], "transaction_ref", None)

    return {
        "receipt_transaction_id": receipt_transaction_id,
        "external_transaction_reference": ext_ref,
        "external_transaction_description": ext_desc,
        "legacy_gross": float(legacy_gross),
        "legacy_concession": float(legacy_concession),
        "legacy_net_sum": float(legacy_net_sum),
        "legacy_payable": float(legacy_payable),
        "legacy_paid": float(legacy_paid),
        "legacy_due": float(legacy_due),
        "consolidated_gross_amount": consolidated_gross,
        "consolidated_concession": consolidated_concession,
        "consolidated_net_payable": consolidated_net_payable,
        "consolidated_due_amount": consolidated_due,
        "has_obligation_snapshot_conflict": has_conflict,
        "obligation_conflict_reasons": conflict_reasons,
        "previously_paid": previously_paid,
        "cumulative_paid": cumulative_paid,
        "is_prior_paid_estimated": is_prior_paid_estimated,
        "prior_paid_estimation_method": prior_paid_estimation_method,
        "has_ambiguous_installment_match": has_ambiguous_match,
        "has_duplicate_installment_lines_in_receipt": has_duplicate_lines,
        "items_meta": items_meta,
    }
