"""Enhance sync_state for initial/incremental sync tracking and 1-to-1 connection uniqueness.

Revision ID: 0003_sync_state_tracking
Revises: 0002_raw_items_idempotency
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_sync_state_tracking"
down_revision: str | None = "0002_raw_items_idempotency"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("sync_state") as batch_op:
        batch_op.add_column(
            sa.Column("sync_mode", sa.String(32), nullable=False, server_default="initial")
        )
        batch_op.add_column(
            sa.Column("last_items_synced", sa.Integer(), nullable=False, server_default="0")
        )
        batch_op.add_column(
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            )
        )
        batch_op.create_unique_constraint("uq_sync_state_connection_id", ["connection_id"])


def downgrade() -> None:
    with op.batch_alter_table("sync_state") as batch_op:
        batch_op.drop_constraint("uq_sync_state_connection_id", type_="unique")
        batch_op.drop_column("updated_at")
        batch_op.drop_column("last_items_synced")
        batch_op.drop_column("sync_mode")
