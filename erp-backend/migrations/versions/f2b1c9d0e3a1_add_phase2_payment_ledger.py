"""Add Phase 2 payment ledger, reversal, and reconciliation adjustment tables

Revision ID: f2b1c9d0e3a1
Revises: 43b709f66512
Create Date: 2026-12-08 17:30:00.000000

Strictly additive migration: zero updates or deletes on existing financial rows.
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "f2b1c9d0e3a1"
down_revision = "43b709f66512"
branch_labels = None
depends_on = None


def upgrade():
    # 1. fee_receipt_transactions header table
    op.create_table(
        "fee_receipt_transactions",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("receipt_no", sa.String(length=50), nullable=True),
        sa.Column("student_id", sa.Integer(), nullable=False),
        sa.Column("branch_id", sa.Integer(), nullable=False),
        sa.Column("academic_year", sa.String(length=20), nullable=False),
        sa.Column("idempotency_key", sa.String(length=64), nullable=False),
        sa.Column("request_payload_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "lifecycle_status",
            sa.Enum("PENDING", "POSTED", "CANCELLED", name="fee_receipt_lifecycle_status"),
            server_default="POSTED",
            nullable=False,
        ),
        sa.Column("allocation_count", sa.Integer(), nullable=False),
        sa.Column("total_gross_amount", sa.Numeric(precision=10, scale=2), nullable=False, server_default="0.00"),
        sa.Column("total_txn_concession", sa.Numeric(precision=10, scale=2), nullable=False, server_default="0.00"),
        sa.Column("total_net_payable", sa.Numeric(precision=10, scale=2), nullable=False, server_default="0.00"),
        sa.Column("total_amount_paid", sa.Numeric(precision=10, scale=2), nullable=False, server_default="0.00"),
        sa.Column("payment_mode", sa.String(length=50), nullable=True),
        sa.Column("payment_date", sa.Date(), nullable=True),
        sa.Column("note", sa.String(length=100), nullable=True),
        sa.Column("external_transaction_reference", sa.String(length=100), nullable=True),
        sa.Column("external_transaction_description", sa.String(length=255), nullable=True),
        sa.Column("cheque_no", sa.String(length=50), nullable=True),
        sa.Column("bank_name", sa.String(length=100), nullable=True),
        sa.Column("cheque_date", sa.Date(), nullable=True),
        sa.Column("collected_by", sa.Integer(), nullable=True),
        sa.Column("collected_by_name", sa.String(length=100), nullable=True),
        sa.Column("cancelled_by", sa.Integer(), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(), nullable=True),
        sa.Column("cancel_reason", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("updated_by", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["student_id"], ["students.student_id"], name="fk_frt_student"),
        sa.ForeignKeyConstraint(["branch_id"], ["branches.id"], name="fk_frt_branch"),
        sa.ForeignKeyConstraint(["collected_by"], ["users.user_id"], name="fk_frt_collected_by"),
        sa.ForeignKeyConstraint(["cancelled_by"], ["users.user_id"], name="fk_frt_cancelled_by"),
        sa.ForeignKeyConstraint(["created_by"], ["users.user_id"], name="fk_frt_created_by"),
        sa.ForeignKeyConstraint(["updated_by"], ["users.user_id"], name="fk_frt_updated_by"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("receipt_no", name="uq_fee_receipt_transactions_receipt_no"),
        sa.UniqueConstraint("branch_id", "idempotency_key", name="uq_fee_receipt_branch_idempotency"),
        sa.CheckConstraint("allocation_count >= 1", name="chk_fee_receipt_allocation_count"),
    )
    op.create_index("ix_fee_receipt_transactions_student_id", "fee_receipt_transactions", ["student_id"], unique=False)
    op.create_index("ix_fee_receipt_transactions_branch_id", "fee_receipt_transactions", ["branch_id"], unique=False)
    op.create_index("idx_fee_receipt_student_year", "fee_receipt_transactions", ["student_id", "academic_year"], unique=False)
    op.create_index("idx_fee_receipt_branch_status", "fee_receipt_transactions", ["branch_id", "lifecycle_status"], unique=False)

    # 2. Strictly additive nullable / server-default columns on fee_payments (zero data backfill/mutation)
    op.add_column("fee_payments", sa.Column("student_fee_id", sa.Integer(), nullable=True))
    op.add_column("fee_payments", sa.Column("receipt_transaction_id", sa.BigInteger(), nullable=True))
    op.add_column("fee_payments", sa.Column("txn_concession_amount", sa.Numeric(precision=10, scale=2), nullable=True))
    op.add_column("fee_payments", sa.Column("pre_applied_concession_snapshot", sa.Numeric(precision=10, scale=2), nullable=True))
    op.add_column("fee_payments", sa.Column("prior_paid_amount", sa.Numeric(precision=10, scale=2), nullable=True))
    op.add_column(
        "fee_payments",
        sa.Column(
            "concession_origin_status",
            sa.Enum("EXPLICIT_TXN", "PRE_PHASE2_UNKNOWN", name="fee_concession_origin_status"),
            server_default="PRE_PHASE2_UNKNOWN",
            nullable=False,
        ),
    )
    op.create_foreign_key(
        "fk_fee_payments_student_fee",
        "fee_payments",
        "studentfees",
        ["student_fee_id"],
        ["id"],
    )
    op.create_foreign_key(
        "fk_fee_payments_receipt_transaction",
        "fee_payments",
        "fee_receipt_transactions",
        ["receipt_transaction_id"],
        ["id"],
    )
    op.create_index("ix_fee_payments_student_fee_id", "fee_payments", ["student_fee_id"], unique=False)
    op.create_index("ix_fee_payments_receipt_transaction_id", "fee_payments", ["receipt_transaction_id"], unique=False)
    op.create_index("idx_fee_payment_student_year_status", "fee_payments", ["student_id", "academic_year", "status"], unique=False)
    op.create_index("idx_fee_payment_sf_status", "fee_payments", ["student_fee_id", "status"], unique=False)

    # 3. Append-only fee_payment_reversals ledger (no updated_at / updated_by columns)
    op.create_table(
        "fee_payment_reversals",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("original_payment_id", sa.Integer(), nullable=False),
        sa.Column("receipt_transaction_id", sa.BigInteger(), nullable=True),
        sa.Column("student_fee_id", sa.Integer(), nullable=True),
        sa.Column("student_id", sa.Integer(), nullable=False),
        sa.Column("receipt_no", sa.String(length=50), nullable=False),
        sa.Column("reversed_amount_paid", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column("reversed_txn_concession", sa.Numeric(precision=10, scale=2), nullable=False, server_default="0.00"),
        sa.Column("preserved_pre_concession", sa.Numeric(precision=10, scale=2), nullable=False, server_default="0.00"),
        sa.Column("reason", sa.String(length=255), nullable=False),
        sa.Column("reversed_by", sa.Integer(), nullable=True),
        sa.Column("reversed_at", sa.DateTime(), nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["original_payment_id"], ["fee_payments.payment_id"], name="fk_fpr_original_payment"),
        sa.ForeignKeyConstraint(["receipt_transaction_id"], ["fee_receipt_transactions.id"], name="fk_fpr_receipt_transaction"),
        sa.ForeignKeyConstraint(["student_fee_id"], ["studentfees.id"], name="fk_fpr_student_fee"),
        sa.ForeignKeyConstraint(["student_id"], ["students.student_id"], name="fk_fpr_student"),
        sa.ForeignKeyConstraint(["reversed_by"], ["users.user_id"], name="fk_fpr_reversed_by"),
        sa.ForeignKeyConstraint(["created_by"], ["users.user_id"], name="fk_fpr_created_by"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("original_payment_id", name="uq_fee_payment_reversal_original"),
    )
    op.create_index("ix_fee_payment_reversals_receipt_transaction_id", "fee_payment_reversals", ["receipt_transaction_id"], unique=False)
    op.create_index("ix_fee_payment_reversals_student_fee_id", "fee_payment_reversals", ["student_fee_id"], unique=False)
    op.create_index("ix_fee_payment_reversals_student_id", "fee_payment_reversals", ["student_id"], unique=False)
    op.create_index("ix_fee_payment_reversals_receipt_no", "fee_payment_reversals", ["receipt_no"], unique=False)

    # 4. Gate 2D maker-checker student_fee_adjustments table
    op.create_table(
        "student_fee_adjustments",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("student_fee_id", sa.Integer(), nullable=False),
        sa.Column("student_id", sa.Integer(), nullable=False),
        sa.Column("branch_id", sa.Integer(), nullable=False),
        sa.Column("academic_year", sa.String(length=20), nullable=False),
        sa.Column(
            "adjustment_scope",
            sa.Enum("PAID_BALANCE", "CONCESSION", "BOTH", name="student_fee_adjustment_scope"),
            nullable=False,
        ),
        sa.Column("delta_paid_amount", sa.Numeric(precision=10, scale=2), nullable=False, server_default="0.00"),
        sa.Column("delta_concession", sa.Numeric(precision=10, scale=2), nullable=False, server_default="0.00"),
        sa.Column("old_paid_amount", sa.Numeric(precision=10, scale=2), nullable=True),
        sa.Column("new_paid_amount", sa.Numeric(precision=10, scale=2), nullable=True),
        sa.Column("old_concession", sa.Numeric(precision=10, scale=2), nullable=True),
        sa.Column("new_concession", sa.Numeric(precision=10, scale=2), nullable=True),
        sa.Column("old_due_amount", sa.Numeric(precision=10, scale=2), nullable=True),
        sa.Column("new_due_amount", sa.Numeric(precision=10, scale=2), nullable=True),
        sa.Column("reason", sa.String(length=500), nullable=False),
        sa.Column("evidence_reference", sa.String(length=255), nullable=False),
        sa.Column(
            "approval_status",
            sa.Enum("PROPOSED", "APPROVED", "REJECTED", name="student_fee_adjustment_status"),
            server_default="PROPOSED",
            nullable=False,
        ),
        sa.Column("proposed_by", sa.Integer(), nullable=False),
        sa.Column("proposed_at", sa.DateTime(), nullable=False),
        sa.Column("approved_by", sa.Integer(), nullable=True),
        sa.Column("approved_at", sa.DateTime(), nullable=True),
        sa.Column("rejection_reason", sa.String(length=500), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["student_fee_id"], ["studentfees.id"], name="fk_sfa_student_fee"),
        sa.ForeignKeyConstraint(["student_id"], ["students.student_id"], name="fk_sfa_student"),
        sa.ForeignKeyConstraint(["branch_id"], ["branches.id"], name="fk_sfa_branch"),
        sa.ForeignKeyConstraint(["proposed_by"], ["users.user_id"], name="fk_sfa_proposed_by"),
        sa.ForeignKeyConstraint(["approved_by"], ["users.user_id"], name="fk_sfa_approved_by"),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("approved_by IS NULL OR approved_by <> proposed_by", name="chk_sfa_maker_checker_distinct"),
    )
    op.create_index("ix_student_fee_adjustments_student_fee_id", "student_fee_adjustments", ["student_fee_id"], unique=False)
    op.create_index("ix_student_fee_adjustments_student_id", "student_fee_adjustments", ["student_id"], unique=False)
    op.create_index("ix_student_fee_adjustments_branch_id", "student_fee_adjustments", ["branch_id"], unique=False)
    op.create_index("idx_sfa_sf_status", "student_fee_adjustments", ["student_fee_id", "approval_status"], unique=False)


def downgrade():
    op.drop_index("idx_sfa_sf_status", table_name="student_fee_adjustments")
    op.drop_index("ix_student_fee_adjustments_branch_id", table_name="student_fee_adjustments")
    op.drop_index("ix_student_fee_adjustments_student_id", table_name="student_fee_adjustments")
    op.drop_index("ix_student_fee_adjustments_student_fee_id", table_name="student_fee_adjustments")
    op.drop_table("student_fee_adjustments")

    op.drop_index("ix_fee_payment_reversals_receipt_no", table_name="fee_payment_reversals")
    op.drop_index("ix_fee_payment_reversals_student_id", table_name="fee_payment_reversals")
    op.drop_index("ix_fee_payment_reversals_student_fee_id", table_name="fee_payment_reversals")
    op.drop_index("ix_fee_payment_reversals_receipt_transaction_id", table_name="fee_payment_reversals")
    op.drop_table("fee_payment_reversals")

    op.drop_index("idx_fee_payment_sf_status", table_name="fee_payments")
    op.drop_index("idx_fee_payment_student_year_status", table_name="fee_payments")
    op.drop_index("ix_fee_payments_receipt_transaction_id", table_name="fee_payments")
    op.drop_index("ix_fee_payments_student_fee_id", table_name="fee_payments")
    op.drop_constraint("fk_fee_payments_receipt_transaction", "fee_payments", type_="foreignkey")
    op.drop_constraint("fk_fee_payments_student_fee", "fee_payments", type_="foreignkey")
    op.drop_column("fee_payments", "concession_origin_status")
    op.drop_column("fee_payments", "prior_paid_amount")
    op.drop_column("fee_payments", "pre_applied_concession_snapshot")
    op.drop_column("fee_payments", "txn_concession_amount")
    op.drop_column("fee_payments", "receipt_transaction_id")
    op.drop_column("fee_payments", "student_fee_id")

    op.drop_index("idx_fee_receipt_branch_status", table_name="fee_receipt_transactions")
    op.drop_index("idx_fee_receipt_student_year", table_name="fee_receipt_transactions")
    op.drop_index("ix_fee_receipt_transactions_branch_id", table_name="fee_receipt_transactions")
    op.drop_index("ix_fee_receipt_transactions_student_id", table_name="fee_receipt_transactions")
    op.drop_table("fee_receipt_transactions")
