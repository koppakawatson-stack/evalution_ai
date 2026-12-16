"""Add triage_queue and plagiarism_report_json to reports

Revision ID: 0003_phase6_9_report_plagiarism_triage
Revises: 0002_phase2_submission_outbox_tasks
Create Date: 2026-12-16 17:00:00

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0003_phase6_9_report_plagiarism_triage"
down_revision: Union[str, None] = "0002_phase2_submission_outbox_tasks"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("reports", sa.Column("triage_queue", sa.String(32), nullable=False, server_default="needs_review"))
    op.add_column("reports", sa.Column("plagiarism_report_json", JSONB, nullable=True))


def downgrade() -> None:
    op.drop_column("reports", "plagiarism_report_json")
    op.drop_column("reports", "triage_queue")
