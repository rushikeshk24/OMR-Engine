"""Add org-level source connection fields and webhook_events table.

Revision ID: 0010_org_source_connections
Revises: 0009_org_roles_invites
Create Date: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0010_org_source_connections"
down_revision: str | None = "0009_org_roles_invites"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    scope_type = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")
    with op.batch_alter_table("connections") as batch_op:
        batch_op.add_column(
            sa.Column("owner_type", sa.String(32), nullable=False, server_default="workspace")
        )
        batch_op.add_column(sa.Column("connected_by", sa.String(64), nullable=True))
        batch_op.add_column(
            sa.Column("auth_mode", sa.String(32), nullable=False, server_default="admin_oauth")
        )
        batch_op.add_column(sa.Column("encrypted_credentials", sa.Text(), nullable=True))
        batch_op.add_column(
            sa.Column("scope", scope_type, nullable=False, server_default="{}")
        )
        batch_op.add_column(
            sa.Column("last_sync_at", sa.DateTime(timezone=True), nullable=True)
        )

    # Migrate existing connection rows cleanly to workspace ownership + admin_oauth
    op.execute(
        sa.text(
            "UPDATE connections SET owner_type = 'workspace', auth_mode = 'admin_oauth', "
            "encrypted_credentials = COALESCE(encrypted_credentials, encrypted_token), "
            "last_sync_at = COALESCE(last_sync_at, last_sync)"
        )
    )

    op.create_table(
        "webhook_events",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.String(64),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "connection_id",
            sa.String(64),
            sa.ForeignKey("connections.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("event_id", sa.String(255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("workspace_id", "source", "event_id", name="uq_webhook_events_ws_src_evt"),
    )
    op.create_index("ix_webhook_events_workspace_id", "webhook_events", ["workspace_id"])
    op.create_index("ix_webhook_events_connection_id", "webhook_events", ["connection_id"])


def downgrade() -> None:
    op.drop_index("ix_webhook_events_connection_id", table_name="webhook_events")
    op.drop_index("ix_webhook_events_workspace_id", table_name="webhook_events")
    op.drop_table("webhook_events")

    with op.batch_alter_table("connections") as batch_op:
        batch_op.drop_column("last_sync_at")
        batch_op.drop_column("scope")
        batch_op.drop_column("encrypted_credentials")
        batch_op.drop_column("auth_mode")
        batch_op.drop_column("connected_by")
        batch_op.drop_column("owner_type")
