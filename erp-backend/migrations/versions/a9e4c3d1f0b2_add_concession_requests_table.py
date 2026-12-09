"""Add concession_requests table for student concession approval workflow

Revision ID: a9e4c3d1f0b2
Revises: f2b1c9d0e3a1
Create Date: 2026-12-09 14:15:00.000000

Strictly additive migration: zero updates or deletes on existing financial rows.
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "a9e4c3d1f0b2"
down_revision = "f2b1c9d0e3a1"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "concession_requests",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("student_id", sa.Integer(), nullable=False),
        sa.Column("student_fee_id", sa.Integer(), nullable=False),
        sa.Column("branch_id", sa.Integer(), nullable=True),
        sa.Column("branch", sa.String(length=50), nullable=False),
        sa.Column("academic_year", sa.String(length=20), nullable=False),
        sa.Column("concession_title", sa.String(length=100), nullable=False),
        sa.Column("requested_amount", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column("approved_amount", sa.Numeric(precision=10, scale=2), nullable=True),
        sa.Column(
            "status",
            sa.Enum("Pending", "Approved", "Rejected", name="concession_request_status"),
            server_default="Pending",
            nullable=False,
        ),
        sa.Column("remarks", sa.String(length=500), nullable=True),
        sa.Column("rejection_reason", sa.String(length=500), nullable=True),
        sa.Column("requested_by", sa.Integer(), nullable=False),
        sa.Column("requested_by_name", sa.String(length=100), nullable=True),
        sa.Column("requested_at", sa.DateTime(), nullable=False),
        sa.Column("approved_by", sa.Integer(), nullable=True),
        sa.Column("approved_by_name", sa.String(length=100), nullable=True),
        sa.Column("approved_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("updated_by", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["student_id"], ["students.student_id"], name="fk_cr_student"),
        sa.ForeignKeyConstraint(["student_fee_id"], ["studentfees.id"], name="fk_cr_student_fee"),
        sa.ForeignKeyConstraint(["branch_id"], ["branches.id"], name="fk_cr_branch"),
        sa.ForeignKeyConstraint(["requested_by"], ["users.user_id"], name="fk_cr_requested_by"),
        sa.ForeignKeyConstraint(["approved_by"], ["users.user_id"], name="fk_cr_approved_by"),
        sa.ForeignKeyConstraint(["created_by"], ["users.user_id"], name="fk_cr_created_by"),
        sa.ForeignKeyConstraint(["updated_by"], ["users.user_id"], name="fk_cr_updated_by"),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("requested_amount > 0", name="chk_cr_requested_positive"),
    )
    op.create_index("ix_concession_requests_student_id", "concession_requests", ["student_id"], unique=False)
    op.create_index("ix_concession_requests_student_fee_id", "concession_requests", ["student_fee_id"], unique=False)
    op.create_index("ix_concession_requests_branch_id", "concession_requests", ["branch_id"], unique=False)
    op.create_index("ix_concession_requests_academic_year", "concession_requests", ["academic_year"], unique=False)
    op.create_index("idx_cr_status_branch_year", "concession_requests", ["status", "branch_id", "academic_year"], unique=False)
    op.create_index("idx_cr_sf_status", "concession_requests", ["student_fee_id", "status"], unique=False)


def downgrade():
    op.drop_index("idx_cr_sf_status", table_name="concession_requests")
    op.drop_index("idx_cr_status_branch_year", table_name="concession_requests")
    op.drop_index("ix_concession_requests_academic_year", table_name="concession_requests")
    op.drop_index("ix_concession_requests_branch_id", table_name="concession_requests")
    op.drop_index("ix_concession_requests_student_fee_id", table_name="concession_requests")
    op.drop_index("ix_concession_requests_student_id", table_name="concession_requests")
    op.drop_table("concession_requests")
