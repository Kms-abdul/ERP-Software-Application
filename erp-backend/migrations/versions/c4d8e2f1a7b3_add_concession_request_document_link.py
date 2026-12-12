"""Add student_document_id and document snapshot columns to concession_requests

Revision ID: c4d8e2f1a7b3
Revises: a9e4c3d1f0b2
Create Date: 2026-12-12 10:55:00.000000

Strictly additive migration: zero updates or deletes on existing rows.
"""
from alembic import op
import sqlalchemy as sa


revision = "c4d8e2f1a7b3"
down_revision = "a9e4c3d1f0b2"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("concession_requests", sa.Column("student_document_id", sa.Integer(), nullable=True))
    op.add_column("concession_requests", sa.Column("document_type_name", sa.String(length=100), nullable=True))
    op.add_column("concession_requests", sa.Column("document_file_name", sa.String(length=255), nullable=True))
    op.create_index(
        "ix_concession_requests_student_document_id",
        "concession_requests",
        ["student_document_id"],
        unique=False,
    )
    op.create_foreign_key(
        "fk_cr_student_document",
        "concession_requests",
        "student_documents",
        ["student_document_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade():
    op.drop_constraint("fk_cr_student_document", "concession_requests", type_="foreignkey")
    op.drop_index("ix_concession_requests_student_document_id", table_name="concession_requests")
    op.drop_column("concession_requests", "document_file_name")
    op.drop_column("concession_requests", "document_type_name")
    op.drop_column("concession_requests", "student_document_id")
