"""Create classification_results table for Classifier Agent outputs.

Revision ID: 0005_classification_results
Revises: 0004_clean_items_table
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_classification_results"
down_revision: str | None = "0004_clean_items_table"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "classification_results",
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
        sa.Column("is_decision_relevant", sa.Boolean(), nullable=False),
        sa.Column("relevance_score", sa.Float(), nullable=False),
        sa.Column("classification_label", sa.String(64), nullable=False),
        sa.Column("reasoning", sa.Text(), nullable=False),
        sa.Column("detected_signals", sa.JSON(), nullable=False),
        sa.Column("classifier_version", sa.String(32), nullable=False, server_default="1.0.0"),
        sa.Column("clean_hash", sa.String(128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "workspace_id", "clean_item_id", name="uq_classification_ws_clean_item_id"
        ),
    )
    op.create_index(
        "ix_classification_results_workspace_id", "classification_results", ["workspace_id"]
    )
    op.create_index(
        "ix_classification_results_clean_item_id", "classification_results", ["clean_item_id"]
    )
    op.create_index(
        "ix_classification_results_is_decision_relevant",
        "classification_results",
        ["is_decision_relevant"],
    )
    op.create_index(
        "ix_classification_results_classification_label",
        "classification_results",
        ["classification_label"],
    )


def downgrade() -> None:
    op.drop_table("classification_results")
