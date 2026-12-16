"""Phase 2 schema updates: add tasks, outbox_events, and update submissions & jobs

Revision ID: 0002_phase2_submission_outbox_tasks
Revises: 0001_initial_schema
Create Date: 2026-11-14 20:30:00

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID, JSONB

revision: str = "0002_phase2_submission_outbox_tasks"
down_revision: Union[str, None] = "0001_initial_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Create tasks table
    op.create_table(
        "tasks",
        sa.Column("id", sa.String(128), primary_key=True),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("rubric_version_id", UUID(as_uuid=True), sa.ForeignKey("rubric_versions.id"), nullable=False),
        sa.Column("allowed_languages", JSONB, nullable=True),
        sa.Column("max_repository_size_kb", sa.Integer(), nullable=False, server_default="102400"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    # 2. Create outbox_events table
    op.create_table(
        "outbox_events",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("event_type", sa.String(64), nullable=False, server_default="evaluation.job.created"),
        sa.Column("payload", JSONB, nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="PENDING"),
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("idx_outbox_status", "outbox_events", ["status"])
    op.create_index("idx_outbox_created_at", "outbox_events", ["created_at"])

    # 3. Update submissions table
    op.add_column("submissions", sa.Column("task_id", sa.String(128), sa.ForeignKey("tasks.id"), nullable=True))
    op.add_column("submissions", sa.Column("repository_owner", sa.String(128), nullable=True))
    op.add_column("submissions", sa.Column("repository_name", sa.String(128), nullable=True))
    op.add_column("submissions", sa.Column("commit_hash", sa.String(64), nullable=True))
    op.add_column("submissions", sa.Column("primary_language", sa.String(64), nullable=True))
    op.add_column("submissions", sa.Column("detected_languages", JSONB, nullable=True))
    op.add_column("submissions", sa.Column("repository_size_kb", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("submissions", sa.Column("validation_status", sa.String(32), nullable=False, server_default="VALIDATED"))
    op.add_column("submissions", sa.Column("submission_status", sa.String(32), nullable=False, server_default="PENDING"))
    op.create_index("idx_submissions_task", "submissions", ["task_id"])

    # 4. Update jobs table
    op.add_column("jobs", sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("jobs", sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="3"))
    op.add_column("jobs", sa.Column("error_message", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("jobs", "error_message")
    op.drop_column("jobs", "max_attempts")
    op.drop_column("jobs", "attempt_count")
    op.drop_index("idx_submissions_task", "submissions")
    op.drop_column("submissions", "submission_status")
    op.drop_column("submissions", "validation_status")
    op.drop_column("submissions", "repository_size_kb")
    op.drop_column("submissions", "detected_languages")
    op.drop_column("submissions", "primary_language")
    op.drop_column("submissions", "commit_hash")
    op.drop_column("submissions", "repository_name")
    op.drop_column("submissions", "repository_owner")
    op.drop_column("submissions", "task_id")
    op.drop_table("outbox_events")
    op.drop_table("tasks")

