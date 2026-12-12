"""Portable ANSI SQLAlchemy expressions for read-only Gate 1A fee queries."""

from sqlalchemy import and_, case, func
from models import StudentFee


def safe_net_payable_expr(model=StudentFee):
    """MAX(0, COALESCE(total_fee, 0) - COALESCE(concession, 0))."""
    raw_net = func.coalesce(model.total_fee, 0) - func.coalesce(model.concession, 0)
    return case((raw_net > 0, raw_net), else_=0)


def effective_paid_expr(model=StudentFee):
    """MAX(0, COALESCE(paid_amount, 0))."""
    paid = func.coalesce(model.paid_amount, 0)
    return case((paid > 0, paid), else_=0)


def calculated_due_expr(model=StudentFee):
    """MAX(0, safe_net_payable - effective_paid)."""
    raw_due = safe_net_payable_expr(model) - effective_paid_expr(model)
    return case((raw_due > 0, raw_due), else_=0)


def stored_due_expr(model=StudentFee):
    """COALESCE(due_amount, 0)."""
    return func.coalesce(model.due_amount, 0)


def is_settled_expr(model=StudentFee):
    """True when both stored due and calculated due are <= 0."""
    return and_(stored_due_expr(model) <= 0, calculated_due_expr(model) <= 0)


def balance_discrepancy_expr(model=StudentFee):
    """Stored due minus calculated due."""
    return stored_due_expr(model) - calculated_due_expr(model)
