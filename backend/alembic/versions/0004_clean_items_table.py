"""Create clean_items table for Cleaner & PII Redaction Agent outputs.

Revision ID: 0004_clean_items_table
Revises: 0003_sync_state_tracking
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004_clean_items_table"
down_revision: str | None = "0003_sync_state_tracking"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "clean_items",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.String(64),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "raw_item_id",
            sa.String(64),
            sa.ForeignKey("raw_items.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "connection_id",
            sa.String(64),
            sa.ForeignKey("connections.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("source_id", sa.String(255), nullable=False),
        sa.Column("author", sa.String(255), nullable=True),
        sa.Column("channel_or_subject", sa.String(255), nullable=True),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column("cleaned_text", sa.Text(), nullable=False),
        sa.Column("source_content_hash", sa.String(128), nullable=False),
        sa.Column("clean_hash", sa.String(128), nullable=False),
        sa.Column("access_scope", sa.JSON(), nullable=False),
        sa.Column("source_metadata", sa.JSON(), nullable=False),
        sa.Column("source_timestamp", sa.DateTime(timezone=True), nullable=True),
        sa.Column("offset_map", sa.JSON(), nullable=False),
        sa.Column("redaction_summary", sa.JSON(), nullable=False),
        sa.Column("cleaner_version", sa.String(32), nullable=False, server_default="1.0.0"),
        sa.Column("status", sa.String(32), nullable=False, server_default="cleaned"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("workspace_id", "raw_item_id", name="uq_clean_items_ws_raw_item_id"),
    )
    op.create_index("ix_clean_items_workspace_id", "clean_items", ["workspace_id"])
    op.create_index("ix_clean_items_raw_item_id", "clean_items", ["raw_item_id"])
    op.create_index("ix_clean_items_connection_id", "clean_items", ["connection_id"])
    op.create_index("ix_clean_items_source_id", "clean_items", ["source_id"])
    op.create_index("ix_clean_items_clean_hash", "clean_items", ["clean_hash"])
    op.create_index("ix_clean_items_status", "clean_items", ["status"])


def downgrade() -> None:
    op.drop_table("clean_items")
