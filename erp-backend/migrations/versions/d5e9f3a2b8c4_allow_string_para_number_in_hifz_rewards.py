"""allow string para_number in hifz rewards

Revision ID: d5e9f3a2b8c4
Revises: c4d8e2f1a7b3
Create Date: 2026-12-15 11:05:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'd5e9f3a2b8c4'
down_revision = 'c4d8e2f1a7b3'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('hifzrewards_master', schema=None) as batch_op:
        batch_op.alter_column(
            'para_number',
            existing_type=sa.Integer(),
            type_=sa.String(length=100),
            existing_nullable=False,
        )

    with op.batch_alter_table('student_hifz_rewards', schema=None) as batch_op:
        batch_op.alter_column(
            'para_number',
            existing_type=sa.Integer(),
            type_=sa.String(length=100),
            existing_nullable=False,
        )


def downgrade():
    with op.batch_alter_table('student_hifz_rewards', schema=None) as batch_op:
        batch_op.alter_column(
            'para_number',
            existing_type=sa.String(length=100),
            type_=sa.Integer(),
            existing_nullable=False,
        )

    with op.batch_alter_table('hifzrewards_master', schema=None) as batch_op:
        batch_op.alter_column(
            'para_number',
            existing_type=sa.String(length=100),
            type_=sa.Integer(),
            existing_nullable=False,
        )
