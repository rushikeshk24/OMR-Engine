"""Create pipeline_runs and pipeline_checkpoints tables for LangGraph orchestration.

Revision ID: 0008_pipeline_orchestration
Revises: 0007_decision_links
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008_pipeline_orchestration"
down_revision: str | None = "0007_decision_links"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "pipeline_runs",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.String(64),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "actor_user_id",
            sa.String(64),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("trigger_mode", sa.String(32), nullable=False, server_default="sync"),
        sa.Column("idempotency_key", sa.String(128), nullable=True),
        sa.Column("force", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("raw_item_ids", sa.JSON(), nullable=False),
        sa.Column("clean_item_ids", sa.JSON(), nullable=False),
        sa.Column("relevant_clean_item_ids", sa.JSON(), nullable=False),
        sa.Column("classification_ids", sa.JSON(), nullable=False),
        sa.Column("decision_candidate_ids", sa.JSON(), nullable=False),
        sa.Column("decision_ids", sa.JSON(), nullable=False),
        sa.Column("link_ids", sa.JSON(), nullable=False),
        sa.Column("chunk_ids", sa.JSON(), nullable=False),
        sa.Column("completed_stages", sa.JSON(), nullable=False),
        sa.Column("stage_statuses", sa.JSON(), nullable=False),
        sa.Column("graph_build_status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("embedding_status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("current_stage", sa.String(32), nullable=False, server_default="initialized"),
        sa.Column("pipeline_status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("errors", sa.JSON(), nullable=False),
        sa.Column("execution_metadata", sa.JSON(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("workspace_id", "idempotency_key", name="uq_pipeline_runs_ws_idem"),
    )
    op.create_index("ix_pipeline_runs_workspace_id", "pipeline_runs", ["workspace_id"])
    op.create_index("ix_pipeline_runs_actor_user_id", "pipeline_runs", ["actor_user_id"])
    op.create_index("ix_pipeline_runs_idempotency_key", "pipeline_runs", ["idempotency_key"])
    op.create_index("ix_pipeline_runs_pipeline_status", "pipeline_runs", ["pipeline_status"])

    op.create_table(
        "pipeline_checkpoints",
        sa.Column("thread_id", sa.String(128), primary_key=True),
        sa.Column("checkpoint_ns", sa.String(128), primary_key=True, server_default=""),
        sa.Column("checkpoint_id", sa.String(128), primary_key=True),
        sa.Column("parent_checkpoint_id", sa.String(128), nullable=True),
        sa.Column("type_name", sa.String(64), nullable=True),
        sa.Column("checkpoint_blob", sa.Text(), nullable=True),
        sa.Column("metadata_blob", sa.Text(), nullable=True),
        sa.Column("writes_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("pipeline_checkpoints")
    op.drop_table("pipeline_runs")
