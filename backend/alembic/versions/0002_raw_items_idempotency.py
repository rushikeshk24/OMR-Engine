"""Add source_metadata, source_timestamp, and workspace-scoped unique constraints to raw_items.

Revision ID: 0002_raw_items_idempotency
Revises: 0001_initial_schema
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_raw_items_idempotency"
down_revision: str | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("raw_items") as batch_op:
        batch_op.add_column(
            sa.Column("source_metadata", sa.JSON(), nullable=False, server_default="{}")
        )
        batch_op.add_column(
            sa.Column("source_timestamp", sa.DateTime(timezone=True), nullable=True)
        )
        batch_op.create_unique_constraint(
            "uq_raw_items_ws_source_id", ["workspace_id", "source", "source_id"]
        )
        batch_op.create_unique_constraint(
            "uq_raw_items_ws_content_hash", ["workspace_id", "content_hash"]
        )


def downgrade() -> None:
    with op.batch_alter_table("raw_items") as batch_op:
        batch_op.drop_constraint("uq_raw_items_ws_content_hash", type_="unique")
        batch_op.drop_constraint("uq_raw_items_ws_source_id", type_="unique")
        batch_op.drop_column("source_timestamp")
        batch_op.drop_column("source_metadata")
