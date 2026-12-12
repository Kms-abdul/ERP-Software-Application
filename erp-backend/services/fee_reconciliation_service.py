from __future__ import annotations

from decimal import Decimal
from typing import Any

from sqlalchemy import or_
from sqlalchemy.orm import selectinload

from extensions import db, get_now
from helpers import (
    StudentRecordLockedError,
    ensure_student_editable_locked,
    has_global_branch_access,
    user_can_access_branch,
)
from models import (
    Branch,
    FeePayment,
    Student,
    StudentFee,
    StudentFeeAdjustment,
)
from services.fee_calculation_service import ZERO, quantize_money, to_decimal
from services.fee_transaction_service import (
    FeeTransactionError,
    _approved_adjustments_by_sf,
    _record_audit_log_if_needed,
    _recompute_student_fee_from_active_ledger,
    _student_has_branch_transfer_audit,
    classify_legacy_payment_mapping,
    compute_sf_reconciliation_diagnostics,
    resolve_branch_aliases,
    run_in_locked_transaction,
)
from services.sequence_service import SequenceService


def _require_reconciliation_role(current_user: Any) -> None:
    if getattr(current_user, "role", None) not in ("Admin", "Director"):
        raise FeeTransactionError(
            "Only Admin or Director can access fee reconciliation controls.",
            status_code=403,
            error_code="UNAUTHORIZED",
        )


def _adjustment_to_dict(adj: StudentFeeAdjustment) -> dict[str, Any]:
    return {
        "id": adj.id,
        "student_fee_id": adj.student_fee_id,
        "student_id": adj.student_id,
        "branch_id": adj.branch_id,
        "academic_year": adj.academic_year,
        "adjustment_scope": adj.adjustment_scope,
        "delta_paid_amount": float(to_decimal(adj.delta_paid_amount) or ZERO),
        "delta_concession": float(to_decimal(adj.delta_concession) or ZERO),
        "old_paid_amount": float(adj.old_paid_amount) if adj.old_paid_amount is not None else None,
        "new_paid_amount": float(adj.new_paid_amount) if adj.new_paid_amount is not None else None,
        "old_concession": float(adj.old_concession) if adj.old_concession is not None else None,
        "new_concession": float(adj.new_concession) if adj.new_concession is not None else None,
        "old_due_amount": float(adj.old_due_amount) if adj.old_due_amount is not None else None,
        "new_due_amount": float(adj.new_due_amount) if adj.new_due_amount is not None else None,
        "reason": adj.reason,
        "evidence_reference": adj.evidence_reference,
        "approval_status": adj.approval_status,
        "proposed_by": adj.proposed_by,
        "proposed_at": adj.proposed_at.isoformat() if adj.proposed_at else None,
        "approved_by": adj.approved_by,
        "approved_at": adj.approved_at.isoformat() if adj.approved_at else None,
        "rejection_reason": adj.rejection_reason,
    }


def run_dry_run_reconciliation(
    *,
    current_user: Any,
    academic_year: str | None = None,
    branch_hint: str | None = None,
    student_id: int | None = None,
    only_discrepancies: bool = True,
) -> dict[str, Any]:
    """
    Strictly read-only Gate 2D dry-run diagnostic audit comparing StudentFee
    operational balances against active FeePayment ledgers, approved adjustments,
    and legacy 1:1 / ambiguous / branch-transfer mappings. Never mutates DB state.
    """
    _require_reconciliation_role(current_user)

    sf_query = (
        StudentFee.query.options(
            selectinload(StudentFee.fee_type),
            selectinload(StudentFee.student),
        )
        .join(Student, StudentFee.student_id == Student.student_id)
        .filter(StudentFee.is_active == True)
    )
    if academic_year and academic_year not in ("All", "All Years", "all"):
        sf_query = sf_query.filter(StudentFee.academic_year == academic_year)
    if student_id is not None:
        sf_query = sf_query.filter(StudentFee.student_id == int(student_id))

    effective_branch = (
        branch_hint if has_global_branch_access(current_user) else getattr(current_user, "branch", None)
    )
    branch_aliases: list[str] = []
    if effective_branch and effective_branch not in (
        "All",
        "All Branches",
        "AllBranches",
        "All Locations",
        "all",
        "all branches",
    ):
        b_id = SequenceService.resolve_branch_id(effective_branch)
        b_obj = db.session.get(Branch, b_id) if b_id else None
        branch_aliases = resolve_branch_aliases(b_obj, effective_branch)
        if branch_aliases:
            sf_query = sf_query.filter(Student.branch.in_(branch_aliases))
        elif not has_global_branch_access(current_user):
            return {
                "dry_run": True,
                "summary": {
                    "total_checked": 0,
                    "reconciled_count": 0,
                    "discrepancy_count": 0,
                    "ambiguous_orphan_payment_count": 0,
                },
                "items": [],
                "orphan_payments": [],
            }
    elif not has_global_branch_access(current_user):
        return {
            "dry_run": True,
            "summary": {
                "total_checked": 0,
                "reconciled_count": 0,
                "discrepancy_count": 0,
                "ambiguous_orphan_payment_count": 0,
            },
            "items": [],
            "orphan_payments": [],
        }

    all_sfs = sf_query.order_by(StudentFee.student_id.asc(), StudentFee.id.asc()).all()

    legacy_pay_q = FeePayment.query.filter(
        FeePayment.status == "A",
        FeePayment.student_fee_id.is_(None),
    )
    if academic_year and academic_year not in ("All", "All Years", "all"):
        legacy_pay_q = legacy_pay_q.filter(
            (FeePayment.academic_year == academic_year) | (FeePayment.academic_year.is_(None))
        )
    if student_id is not None:
        legacy_pay_q = legacy_pay_q.filter(FeePayment.student_id == int(student_id))
    if branch_aliases:
        legacy_pay_q = legacy_pay_q.filter(FeePayment.branch.in_(branch_aliases))
    candidate_legacy_payments = legacy_pay_q.order_by(FeePayment.id.asc()).all()

    if not all_sfs and not candidate_legacy_payments:
        return {
            "dry_run": True,
            "summary": {
                "total_checked": 0,
                "reconciled_count": 0,
                "discrepancy_count": 0,
                "ambiguous_orphan_payment_count": 0,
            },
            "items": [],
            "orphan_payments": [],
        }

    fee_student_ids = {sf.student_id for sf in all_sfs}
    legacy_student_ids = {p.student_id for p in candidate_legacy_payments}
    student_ids = sorted(fee_student_ids | legacy_student_ids)
    sf_ids = [sf.id for sf in all_sfs]

    # Preload full active StudentFee sets for accurate legacy 1:1 / multi-fee classification
    full_sfs_by_student: dict[int, list[StudentFee]] = {}
    for sf in (
        StudentFee.query.options(selectinload(StudentFee.fee_type))
        .filter(StudentFee.student_id.in_(student_ids), StudentFee.is_active == True)
        .all()
    ):
        full_sfs_by_student.setdefault(sf.student_id, []).append(sf)

    active_payments_by_student: dict[int, list[FeePayment]] = {}
    for p in (
        FeePayment.query.filter(
            FeePayment.student_id.in_(student_ids),
            FeePayment.status == "A",
        )
        .order_by(FeePayment.id.asc())
        .all()
    ):
        active_payments_by_student.setdefault(p.student_id, []).append(p)

    adj_map = _approved_adjustments_by_sf(sf_ids) if sf_ids else {}

    pending_adj_rows = (
        StudentFeeAdjustment.query.filter(
            StudentFeeAdjustment.student_fee_id.in_(sf_ids),
            StudentFeeAdjustment.approval_status == "PROPOSED",
        ).all()
        if sf_ids
        else []
    )
    pending_by_sf: dict[int, list[int]] = {}
    for adj in pending_adj_rows:
        pending_by_sf.setdefault(adj.student_fee_id, []).append(adj.id)

    branch_transfer_cache: dict[int, bool] = {
        sid: _student_has_branch_transfer_audit(sid) for sid in student_ids
    }

    items: list[dict[str, Any]] = []
    reconciled_count = 0
    discrepancy_count = 0

    for sf in all_sfs:
        student = sf.student
        s_fees = full_sfs_by_student.get(sf.student_id, [])
        s_payments = active_payments_by_student.get(sf.student_id, [])
        approved_paid_adj, _ = adj_map.get(sf.id, (ZERO, ZERO))
        diag = compute_sf_reconciliation_diagnostics(
            sf,
            student,
            s_fees,
            s_payments,
            approved_paid_adjustment=approved_paid_adj,
            has_branch_transfer_history=branch_transfer_cache.get(sf.student_id, False),
        )
        if diag["is_reconciled"]:
            reconciled_count += 1
            if only_discrepancies:
                continue
        else:
            discrepancy_count += 1

        student_name = " ".join(
            part for part in (student.first_name, student.StudentMiddleName, student.last_name) if part
        ).strip()
        items.append(
            {
                "student_fee_id": sf.id,
                "student_id": sf.student_id,
                "admission_no": student.admission_no,
                "student_name": student_name,
                "branch": student.branch,
                "academic_year": sf.academic_year,
                "fee_type": sf.fee_type.feetype if sf.fee_type else "General",
                "installment_name": sf.month or "One-Time",
                "gross_fee": diag["gross_fee"],
                "stored_concession": diag["stored_concession"],
                "stored_paid_amount": diag["stored_paid_amount"],
                "ledger_active_paid": diag["ledger_active_paid"],
                "approved_paid_adjustments": diag["approved_paid_adjustments"],
                "stored_due_amount": diag["stored_due_amount"],
                "calculated_due_amount": diag["calculated_due_amount"],
                "ambiguous_payment_ids": diag["ambiguous_payment_ids"],
                "reasons": diag["reasons"],
                "is_reconciled": diag["is_reconciled"],
                "pending_adjustment_ids": pending_by_sf.get(sf.id, []),
            }
        )

    orphan_payments: list[dict[str, Any]] = []
    for sid in student_ids:
        s_fees = full_sfs_by_student.get(sid, [])
        student = s_fees[0].student if s_fees and hasattr(s_fees[0], "student") else Student.query.get(sid)
        if not student:
            continue
        for p in active_payments_by_student.get(sid, []):
            if p.student_fee_id is not None:
                continue
            if academic_year and academic_year not in ("All", "All Years", "all"):
                if p.academic_year and p.academic_year != academic_year:
                    continue
            mapping = classify_legacy_payment_mapping(
                p,
                student,
                s_fees,
                has_branch_transfer_history=branch_transfer_cache.get(sid, False),
            )
            if mapping["classification"] != "EXACT_1_TO_1":
                orphan_payments.append(
                    {
                        "payment_id": p.id,
                        "receipt_no": p.receipt_no,
                        "student_id": p.student_id,
                        "academic_year": p.academic_year,
                        "branch": p.branch,
                        "fee_type": p.fee_type,
                        "installment_name": p.installment_name,
                        "amount_paid": float(to_decimal(p.amount_paid) or ZERO),
                        "classification": mapping["classification"],
                        "candidate_student_fee_ids": mapping["candidate_student_fee_ids"],
                    }
                )

    return {
        "dry_run": True,
        "summary": {
            "total_checked": len(all_sfs),
            "reconciled_count": reconciled_count,
            "discrepancy_count": discrepancy_count,
            "ambiguous_orphan_payment_count": len(orphan_payments),
        },
        "items": items,
        "orphan_payments": orphan_payments,
    }


def list_student_fee_adjustments(
    *,
    current_user: Any,
    student_fee_id: int | None = None,
    student_id: int | None = None,
    approval_status: str | None = None,
) -> list[dict[str, Any]]:
    _require_reconciliation_role(current_user)
    q = StudentFeeAdjustment.query.join(Student, StudentFeeAdjustment.student_id == Student.student_id)
    if student_fee_id is not None:
        q = q.filter(StudentFeeAdjustment.student_fee_id == int(student_fee_id))
    if student_id is not None:
        q = q.filter(StudentFeeAdjustment.student_id == int(student_id))
    if approval_status:
        q = q.filter(StudentFeeAdjustment.approval_status == approval_status)
    if not has_global_branch_access(current_user):
        branch_id = SequenceService.resolve_branch_id(getattr(current_user, "branch", None))
        if not branch_id:
            return []
        q = q.filter(StudentFeeAdjustment.branch_id == branch_id)
    rows = q.order_by(StudentFeeAdjustment.id.desc()).all()
    return [_adjustment_to_dict(r) for r in rows]


def propose_student_fee_adjustment(
    *,
    current_user: Any,
    data: dict[str, Any],
) -> tuple[dict[str, Any], int]:
    """
    Creates an append-only PROPOSED StudentFeeAdjustment row without mutating StudentFee.
    Requires non-blank reason & evidence_reference; strictly separated from approval.
    """
    _require_reconciliation_role(current_user)

    sf_id_raw = data.get("student_fee_id")
    scope = str(data.get("adjustment_scope") or "").strip().upper()
    reason = str(data.get("reason") or "").strip()
    evidence = str(data.get("evidence_reference") or "").strip()

    if not sf_id_raw:
        raise FeeTransactionError("student_fee_id is required.", 400, "VALIDATION_ERROR")
    if scope not in ("PAID_BALANCE", "CONCESSION", "BOTH"):
        raise FeeTransactionError(
            "adjustment_scope must be PAID_BALANCE, CONCESSION, or BOTH.",
            400,
            "INVALID_ADJUSTMENT_SCOPE",
        )
    if not reason:
        raise FeeTransactionError("reason is required.", 400, "REASON_REQUIRED")
    if not evidence:
        raise FeeTransactionError("evidence_reference is required.", 400, "EVIDENCE_REFERENCE_REQUIRED")

    d_paid = quantize_money(to_decimal(data.get("delta_paid_amount", 0)) or ZERO)
    d_conc = quantize_money(to_decimal(data.get("delta_concession", 0)) or ZERO)
    if scope == "PAID_BALANCE":
        if d_conc != ZERO:
            raise FeeTransactionError(
                "PAID_BALANCE adjustment requires zero delta_concession.",
                400,
                "INVALID_ADJUSTMENT_DELTA",
            )
    elif scope == "CONCESSION":
        if d_paid != ZERO or d_conc == ZERO:
            raise FeeTransactionError(
                "CONCESSION adjustment requires non-zero delta_concession and zero delta_paid_amount.",
                400,
                "INVALID_ADJUSTMENT_DELTA",
            )
    elif d_paid == ZERO and d_conc == ZERO:
        raise FeeTransactionError(
            "BOTH adjustment requires at least one non-zero delta.",
            400,
            "INVALID_ADJUSTMENT_DELTA",
        )

    def _tx() -> tuple[dict[str, Any], int]:
        sf = StudentFee.query.get(int(sf_id_raw))
        if not sf or not sf.is_active:
            raise FeeTransactionError("StudentFee not found or inactive.", 404, "STUDENT_FEE_NOT_FOUND")

        student = Student.query.get(sf.student_id)
        if not student:
            raise FeeTransactionError("Student not found.", 404, "STUDENT_NOT_FOUND")
        if not has_global_branch_access(current_user) and not user_can_access_branch(
            current_user, student.branch
        ):
            raise FeeTransactionError("Unauthorized", 403, "UNAUTHORIZED")

        branch_id = SequenceService.resolve_branch_id(student.branch)
        if not branch_id:
            raise FeeTransactionError(f"Branch {student.branch} not found.", 400, "INVALID_BRANCH")

        all_sfs = (
            StudentFee.query.options(selectinload(StudentFee.fee_type))
            .filter(StudentFee.student_id == student.student_id, StudentFee.is_active == True)
            .all()
        )
        active_payments = (
            FeePayment.query.filter(
                FeePayment.student_id == student.student_id,
                FeePayment.status == "A",
            )
            .order_by(FeePayment.id.asc())
            .all()
        )
        app_paid_adj, _ = _approved_adjustments_by_sf([sf.id]).get(sf.id, (ZERO, ZERO))
        diag = compute_sf_reconciliation_diagnostics(
            sf,
            student,
            all_sfs,
            active_payments,
            approved_paid_adjustment=app_paid_adj,
            has_branch_transfer_history=_student_has_branch_transfer_audit(student.student_id),
        )
        gross = quantize_money(to_decimal(sf.total_fee) or ZERO)
        baseline_paid = max(ZERO, diag["authoritative_paid_decimal"])
        old_conc = quantize_money(to_decimal(sf.concession) or ZERO)
        proj_paid = quantize_money(baseline_paid + d_paid)
        proj_conc = quantize_money(old_conc + d_conc)
        if proj_paid < ZERO or proj_conc < ZERO or proj_conc > gross:
            raise FeeTransactionError(
                "Proposed adjustment produces invalid negative or over-gross balance.",
                400,
                "ADJUSTMENT_BOUNDS_EXCEEDED",
            )

        now = get_now()
        adj = StudentFeeAdjustment(
            student_fee_id=sf.id,
            student_id=student.student_id,
            branch_id=branch_id,
            academic_year=sf.academic_year or student.academic_year,
            adjustment_scope=scope,
            delta_paid_amount=d_paid,
            delta_concession=d_conc,
            reason=reason[:500],
            evidence_reference=evidence[:255],
            approval_status="PROPOSED",
            proposed_by=current_user.user_id,
            proposed_at=now,
            created_at=now,
        )
        db.session.add(adj)
        db.session.flush()
        _record_audit_log_if_needed(
            table_name="student_fee_adjustments",
            record_id=adj.id,
            action="CREATE",
            old_data=None,
            new_data=_adjustment_to_dict(adj),
            user_id=current_user.user_id,
        )
        return (
            {
                "message": "Reconciliation adjustment proposed successfully.",
                "adjustment": _adjustment_to_dict(adj),
            },
            201,
        )

    return run_in_locked_transaction(_tx)


def approve_student_fee_adjustment(
    *,
    current_user: Any,
    adjustment_id: int,
) -> dict[str, Any]:
    """
    Gate 2D strict maker-checker approval: enforces distinct reviewer
    (approved_by != proposed_by), locks StudentAcademicRecord -> Student -> StudentFee
    -> StudentFeeAdjustment, validates bounds, updates operational StudentFee balance,
    and freezes adjustment row as APPROVED.
    """
    _require_reconciliation_role(current_user)

    def _tx() -> dict[str, Any]:
        adj_peek = StudentFeeAdjustment.query.get(int(adjustment_id))
        if not adj_peek:
            raise FeeTransactionError("Adjustment proposal not found.", 404, "ADJUSTMENT_NOT_FOUND")

        if adj_peek.approval_status != "PROPOSED":
            raise FeeTransactionError(
                f"Adjustment is already {adj_peek.approval_status} and cannot be modified.",
                409,
                "ADJUSTMENT_ALREADY_FINALIZED",
            )

        if int(current_user.user_id) == int(adj_peek.proposed_by):
            raise FeeTransactionError(
                "Maker-checker segregation of duties violation: proposer cannot approve their own adjustment.",
                status_code=403,
                error_code="SEGREGATION_OF_DUTIES_REQUIRED",
            )

        if adj_peek.academic_year:
            try:
                ensure_student_editable_locked(adj_peek.student_id, adj_peek.academic_year)
            except StudentRecordLockedError as exc:
                raise FeeTransactionError(str(exc), 403, "STUDENT_RECORD_LOCKED") from exc
            except ValueError as exc:
                raise FeeTransactionError(str(exc), 400, "ACADEMIC_RECORD_NOT_FOUND") from exc

        student = (
            db.session.query(Student)
            .with_for_update()
            .filter_by(student_id=adj_peek.student_id)
            .first()
        )
        if not student:
            raise FeeTransactionError("Student not found.", 404, "STUDENT_NOT_FOUND")
        if not has_global_branch_access(current_user) and not user_can_access_branch(
            current_user, student.branch
        ):
            raise FeeTransactionError("Unauthorized", 403, "UNAUTHORIZED")

        all_sfs = (
            db.session.query(StudentFee)
            .options(selectinload(StudentFee.fee_type))
            .populate_existing()
            .with_for_update()
            .filter(
                StudentFee.student_id == adj_peek.student_id,
                StudentFee.is_active == True,
            )
            .order_by(StudentFee.id.asc())
            .all()
        )
        sf = next((item for item in all_sfs if item.id == adj_peek.student_fee_id), None)
        if not sf or not sf.is_active:
            raise FeeTransactionError("StudentFee not found or inactive.", 404, "STUDENT_FEE_NOT_FOUND")

        adj = (
            db.session.query(StudentFeeAdjustment)
            .populate_existing()
            .with_for_update()
            .filter_by(id=int(adjustment_id))
            .first()
        )
        if adj.approval_status != "PROPOSED":
            raise FeeTransactionError(
                f"Adjustment is already {adj.approval_status}.",
                409,
                "ADJUSTMENT_ALREADY_FINALIZED",
            )

        gross = quantize_money(to_decimal(sf.total_fee) or ZERO)
        old_paid = quantize_money(to_decimal(sf.paid_amount) or ZERO)
        old_conc = quantize_money(to_decimal(sf.concession) or ZERO)
        old_due = quantize_money(to_decimal(sf.due_amount) or ZERO)
        old_status = sf.status

        d_paid = quantize_money(to_decimal(adj.delta_paid_amount) or ZERO)
        d_conc = quantize_money(to_decimal(adj.delta_concession) or ZERO)
        new_conc = quantize_money(old_conc + d_conc)
        if new_conc < ZERO or new_conc > gross:
            raise FeeTransactionError(
                "Adjustment concession exceeds valid fee bounds at approval time.",
                409,
                "ADJUSTMENT_BOUNDS_EXCEEDED",
            )

        sf.concession = new_conc
        has_bt = _student_has_branch_transfer_audit(student.student_id)
        recomputed = _recompute_student_fee_from_active_ledger(
            sf,
            student,
            all_sfs,
            has_branch_transfer_history=has_bt,
        )
        new_paid = quantize_money(recomputed["paid_amount"] + d_paid)
        if new_paid < ZERO:
            raise FeeTransactionError(
                "Adjustment produces negative paid balance at approval time.",
                409,
                "ADJUSTMENT_BOUNDS_EXCEEDED",
            )
        net_payable = max(ZERO, quantize_money(gross - new_conc))
        new_due = max(ZERO, quantize_money(net_payable - new_paid))
        sf.paid_amount = new_paid
        sf.due_amount = new_due
        sf.status = "Paid" if new_due <= ZERO else ("Partial" if new_paid > ZERO else "Pending")

        now = get_now()
        adj.old_paid_amount = old_paid
        adj.new_paid_amount = new_paid
        adj.old_concession = old_conc
        adj.new_concession = new_conc
        adj.old_due_amount = old_due
        adj.new_due_amount = new_due
        adj.approval_status = "APPROVED"
        adj.approved_by = current_user.user_id
        adj.approved_at = now

        _record_audit_log_if_needed(
            table_name="studentfees",
            record_id=sf.id,
            action="UPDATE",
            old_data={
                "paid_amount": float(old_paid),
                "concession": float(old_conc),
                "due_amount": float(old_due),
                "status": old_status,
            },
            new_data={
                "paid_amount": float(new_paid),
                "concession": float(new_conc),
                "due_amount": float(new_due),
                "status": sf.status,
            },
            user_id=current_user.user_id,
        )
        _record_audit_log_if_needed(
            table_name="student_fee_adjustments",
            record_id=adj.id,
            action="UPDATE",
            old_data={"approval_status": "PROPOSED"},
            new_data=_adjustment_to_dict(adj),
            user_id=current_user.user_id,
        )

        return {
            "message": "Reconciliation adjustment approved and StudentFee balance updated.",
            "adjustment": _adjustment_to_dict(adj),
        }

    return run_in_locked_transaction(_tx)


def reject_student_fee_adjustment(
    *,
    current_user: Any,
    adjustment_id: int,
    rejection_reason: str,
) -> dict[str, Any]:
    _require_reconciliation_role(current_user)
    clean_reason = str(rejection_reason or "").strip()
    if not clean_reason:
        raise FeeTransactionError("rejection_reason is required.", 400, "REJECTION_REASON_REQUIRED")

    def _tx() -> dict[str, Any]:
        adj_peek = StudentFeeAdjustment.query.get(int(adjustment_id))
        if not adj_peek:
            raise FeeTransactionError("Adjustment proposal not found.", 404, "ADJUSTMENT_NOT_FOUND")
        if adj_peek.approval_status != "PROPOSED":
            raise FeeTransactionError(
                f"Adjustment is already {adj_peek.approval_status}.",
                409,
                "ADJUSTMENT_ALREADY_FINALIZED",
            )

        student = (
            db.session.query(Student)
            .with_for_update()
            .filter_by(student_id=adj_peek.student_id)
            .first()
        )
        if student and not has_global_branch_access(current_user) and not user_can_access_branch(
            current_user, student.branch
        ):
            raise FeeTransactionError("Unauthorized", 403, "UNAUTHORIZED")

        adj = (
            db.session.query(StudentFeeAdjustment)
            .populate_existing()
            .with_for_update()
            .filter_by(id=int(adjustment_id))
            .first()
        )
        if adj.approval_status != "PROPOSED":
            raise FeeTransactionError(
                f"Adjustment is already {adj.approval_status}.",
                409,
                "ADJUSTMENT_ALREADY_FINALIZED",
            )

        adj.approval_status = "REJECTED"
        adj.rejection_reason = clean_reason[:500]
        # Keep approved_by NULL on rejection to satisfy distinct approver constraint cleanly
        adj.approved_at = get_now()

        _record_audit_log_if_needed(
            table_name="student_fee_adjustments",
            record_id=adj.id,
            action="UPDATE",
            old_data={"approval_status": "PROPOSED"},
            new_data=_adjustment_to_dict(adj),
            user_id=current_user.user_id,
        )
        return {
            "message": "Reconciliation adjustment rejected.",
            "adjustment": _adjustment_to_dict(adj),
        }

    return run_in_locked_transaction(_tx)
