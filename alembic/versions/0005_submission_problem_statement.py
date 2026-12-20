"""Add optional problem_statement column to submissions

Revision ID: 0005_submission_problem_statement
Revises: 0004_phase11_12param_report
Create Date: 2026-12-20 22:50:00

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "0005_submission_problem_statement"
down_revision: Union[str, None] = "0004_phase11_12param_report"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("submissions", sa.Column("problem_statement", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("submissions", "problem_statement")
