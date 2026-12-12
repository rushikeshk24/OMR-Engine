"""Add memberships, invitations, person_identities, workspace org fields, and audit IP.

Revision ID: 0009_org_roles_invites
Revises: 0008_pipeline_orchestration
Create Date: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009_org_roles_invites"
down_revision: str | None = "0008_pipeline_orchestration"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("workspaces") as batch_op:
        batch_op.add_column(sa.Column("created_by", sa.String(64), nullable=True))
        batch_op.add_column(
            sa.Column("settings", sa.JSON(), nullable=False, server_default="{}")
        )
    op.create_index("ix_workspaces_created_by", "workspaces", ["created_by"])

    with op.batch_alter_table("audit_log") as batch_op:
        batch_op.add_column(sa.Column("ip_address", sa.String(64), nullable=True))

    op.create_table(
        "memberships",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.String(64),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.String(64),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("role", sa.String(32), nullable=False, server_default="EMPLOYEE"),
        sa.Column("status", sa.String(32), nullable=False, server_default="active"),
        sa.Column("token_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("workspace_id", "user_id", name="uq_memberships_ws_user"),
    )
    op.create_index("ix_memberships_workspace_id", "memberships", ["workspace_id"])
    op.create_index("ix_memberships_user_id", "memberships", ["user_id"])

    op.create_table(
        "invitations",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.String(64),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("role", sa.String(32), nullable=False, server_default="EMPLOYEE"),
        sa.Column("token_hash", sa.String(128), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "invited_by",
            sa.String(64),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_invitations_workspace_id", "invitations", ["workspace_id"])
    op.create_index("ix_invitations_email", "invitations", ["email"])
    op.create_index("ix_invitations_token_hash", "invitations", ["token_hash"])
    op.create_index("ix_invitations_invited_by", "invitations", ["invited_by"])

    op.create_table(
        "person_identities",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.String(64),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("person_id", sa.String(64), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("external_id", sa.String(255), nullable=False),
        sa.Column("email", sa.String(255), nullable=True),
        sa.Column("display_name", sa.String(255), nullable=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="matched"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "workspace_id",
            "provider",
            "external_id",
            name="uq_person_identities_ws_prov_ext",
        ),
    )
    op.create_index("ix_person_identities_workspace_id", "person_identities", ["workspace_id"])
    op.create_index("ix_person_identities_person_id", "person_identities", ["person_id"])
    op.create_index("ix_person_identities_email", "person_identities", ["email"])

    # Backfill existing users -> memberships (Admin -> ADMIN, Editor/Viewer -> EMPLOYEE)
    conn = op.get_bind()
    conn.execute(
        sa.text(
            """
            INSERT INTO memberships (
                id, workspace_id, user_id, role, status, token_version, created_at, updated_at
            )
            SELECT
                u.id,
                u.workspace_id,
                u.id,
                CASE WHEN LOWER(COALESCE(r.name, '')) = 'admin' THEN 'ADMIN' ELSE 'EMPLOYEE' END,
                CASE WHEN u.is_active THEN 'active' ELSE 'deactivated' END,
                1,
                u.created_at,
                u.created_at
            FROM users u
            LEFT JOIN roles r ON u.role_id = r.id
            WHERE NOT EXISTS (
                SELECT 1
                FROM memberships m
                WHERE m.workspace_id = u.workspace_id AND m.user_id = u.id
            )
            """
        )
    )
    conn.execute(
        sa.text(
            """
            UPDATE workspaces
            SET created_by = (
                SELECT m.user_id
                FROM memberships m
                WHERE m.workspace_id = workspaces.id AND m.role = 'ADMIN'
                ORDER BY m.created_at ASC
                LIMIT 1
            )
            WHERE created_by IS NULL
            """
        )
    )


def downgrade() -> None:
    op.drop_table("person_identities")
    op.drop_table("invitations")
    op.drop_table("memberships")

    with op.batch_alter_table("audit_log") as batch_op:
        batch_op.drop_column("ip_address")

    op.drop_index("ix_workspaces_created_by", table_name="workspaces")
    with op.batch_alter_table("workspaces") as batch_op:
        batch_op.drop_column("settings")
        batch_op.drop_column("created_by")
