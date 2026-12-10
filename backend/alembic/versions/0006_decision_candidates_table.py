"""Create decision_candidates table for Extractor Agent outputs.

Revision ID: 0006_decision_candidates
Revises: 0005_classification_results
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_decision_candidates"
down_revision: str | None = "0005_classification_results"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "decision_candidates",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.String(64),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "clean_item_id",
            sa.String(64),
            sa.ForeignKey("clean_items.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "classification_result_id",
            sa.String(64),
            sa.ForeignKey("classification_results.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "raw_item_id",
            sa.String(64),
            sa.ForeignKey("raw_items.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("source_id", sa.String(255), nullable=False),
        sa.Column("author", sa.String(255), nullable=True),
        sa.Column("channel_or_subject", sa.String(255), nullable=True),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column("source_timestamp", sa.DateTime(timezone=True), nullable=True),
        sa.Column("title", sa.String(512), nullable=True),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("rationale", sa.JSON(), nullable=False),
        sa.Column("options_considered", sa.JSON(), nullable=False),
        sa.Column("decided_by", sa.JSON(), nullable=False),
        sa.Column("decided_at", sa.String(64), nullable=True),
        sa.Column("decision_status", sa.String(32), nullable=False, server_default="active"),
        sa.Column("confidence", sa.Float(), nullable=False, server_default="0"),
        sa.Column("evidence", sa.JSON(), nullable=False),
        sa.Column(
            "extraction_status", sa.String(32), nullable=False, server_default="extracted"
        ),
        sa.Column("rejection_reason", sa.Text(), nullable=True),
        sa.Column("extractor_version", sa.String(32), nullable=False, server_default="1.0.0"),
        sa.Column("provider_name", sa.String(64), nullable=False, server_default="anthropic"),
        sa.Column(
            "model_name",
            sa.String(128),
            nullable=False,
            server_default="claude-sonnet-4-20250514",
        ),
        sa.Column("clean_hash", sa.String(128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "workspace_id", "clean_item_id", name="uq_decision_candidates_ws_clean_item_id"
        ),
    )
    op.create_index(
        "ix_decision_candidates_workspace_id", "decision_candidates", ["workspace_id"]
    )
    op.create_index(
        "ix_decision_candidates_clean_item_id", "decision_candidates", ["clean_item_id"]
    )
    op.create_index(
        "ix_decision_candidates_classification_result_id",
        "decision_candidates",
        ["classification_result_id"],
    )
    op.create_index(
        "ix_decision_candidates_raw_item_id", "decision_candidates", ["raw_item_id"]
    )
    op.create_index("ix_decision_candidates_source_id", "decision_candidates", ["source_id"])
    op.create_index(
        "ix_decision_candidates_extraction_status",
        "decision_candidates",
        ["extraction_status"],
    )


def downgrade() -> None:
    op.drop_table("decision_candidates")
