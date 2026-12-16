"""Add 12-parameter evaluation and 13-section final report columns

Revision ID: 0004_phase11_12param_report
Revises: 0003_phase6_9_report_plagiarism_triage
Create Date: 2026-12-16 17:15:00

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0004_phase11_12param_report"
down_revision: Union[str, None] = "0003_phase6_9_report_plagiarism_triage"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("reports", sa.Column("parameter_evaluations_json", JSONB, nullable=True))
    op.add_column("reports", sa.Column("final_report_json", JSONB, nullable=True))


def downgrade() -> None:
    op.drop_column("reports", "final_report_json")
    op.drop_column("reports", "parameter_evaluations_json")
