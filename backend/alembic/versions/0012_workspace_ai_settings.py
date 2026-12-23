"""Add workspace AI settings, encrypted provider secrets, user preferences, and usage logs.

Revision ID: 0012_workspace_ai_settings
Revises: 0011_identity_and_acl_capture
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012_workspace_ai_settings"
down_revision: str | None = "0011_identity_and_acl_capture"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "workspace_ai_settings",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("workspace_id", sa.String(length=64), nullable=False),
        sa.Column("default_chat_provider", sa.String(length=32), nullable=False, server_default="ollama"),
        sa.Column("default_chat_model", sa.String(length=128), nullable=False, server_default="qwen2.5:1.5b"),
        sa.Column("default_embedding_provider", sa.String(length=32), nullable=False, server_default="ollama"),
        sa.Column(
            "default_embedding_model",
            sa.String(length=128),
            nullable=False,
            server_default="nomic-embed-text:latest",
        ),
        sa.Column("capability_configs", sa.JSON(), nullable=False),
        sa.Column("ollama_base_url", sa.String(length=255), nullable=True),
        sa.Column("hosted_providers_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column(
            "hosted_disclosure_acknowledged", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
        sa.Column("hosted_disclosure_acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("hosted_disclosure_acknowledged_by", sa.String(length=64), nullable=True),
        sa.Column(
            "employee_selection_enabled", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
        sa.Column("employee_allow_list", sa.JSON(), nullable=False),
        sa.Column("active_embedding_collection", sa.String(length=128), nullable=True),
        sa.Column("updated_by", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["hosted_disclosure_acknowledged_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["updated_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("workspace_id", name="uq_workspace_ai_settings_workspace_id"),
    )
    op.create_index(
        op.f("ix_workspace_ai_settings_workspace_id"),
        "workspace_ai_settings",
        ["workspace_id"],
        unique=False,
    )

    op.create_table(
        "workspace_ai_secrets",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("workspace_id", sa.String(length=64), nullable=False),
        sa.Column("provider_id", sa.String(length=32), nullable=False),
        sa.Column("encrypted_api_key", sa.Text(), nullable=False),
        sa.Column("key_hint", sa.String(length=32), nullable=True),
        sa.Column("updated_by", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["updated_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("workspace_id", "provider_id", name="uq_workspace_ai_secrets_ws_prov"),
    )
    op.create_index(
        op.f("ix_workspace_ai_secrets_workspace_id"),
        "workspace_ai_secrets",
        ["workspace_id"],
        unique=False,
    )

    op.create_table(
        "user_ai_preferences",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("workspace_id", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.String(length=64), nullable=False),
        sa.Column("preferred_chat_provider", sa.String(length=32), nullable=True),
        sa.Column("preferred_chat_model", sa.String(length=128), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("workspace_id", "user_id", name="uq_user_ai_preferences_ws_user"),
    )
    op.create_index(
        op.f("ix_user_ai_preferences_workspace_id"),
        "user_ai_preferences",
        ["workspace_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_user_ai_preferences_user_id"),
        "user_ai_preferences",
        ["user_id"],
        unique=False,
    )

    op.create_table(
        "ai_usage_logs",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("workspace_id", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.String(length=64), nullable=True),
        sa.Column("capability", sa.String(length=64), nullable=False),
        sa.Column("provider_id", sa.String(length=32), nullable=False),
        sa.Column("model_id", sa.String(length=128), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="success"),
        sa.Column("error_type", sa.String(length=64), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("prompt_tokens", sa.Integer(), nullable=True),
        sa.Column("completion_tokens", sa.Integer(), nullable=True),
        sa.Column("estimated_cost_usd", sa.Float(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_ai_usage_logs_workspace_id"), "ai_usage_logs", ["workspace_id"])
    op.create_index(op.f("ix_ai_usage_logs_user_id"), "ai_usage_logs", ["user_id"])
    op.create_index(op.f("ix_ai_usage_logs_capability"), "ai_usage_logs", ["capability"])
    op.create_index(op.f("ix_ai_usage_logs_provider_id"), "ai_usage_logs", ["provider_id"])
    op.create_index(op.f("ix_ai_usage_logs_created_at"), "ai_usage_logs", ["created_at"])


def downgrade() -> None:
    op.drop_index(op.f("ix_ai_usage_logs_created_at"), table_name="ai_usage_logs")
    op.drop_index(op.f("ix_ai_usage_logs_provider_id"), table_name="ai_usage_logs")
    op.drop_index(op.f("ix_ai_usage_logs_capability"), table_name="ai_usage_logs")
    op.drop_index(op.f("ix_ai_usage_logs_user_id"), table_name="ai_usage_logs")
    op.drop_index(op.f("ix_ai_usage_logs_workspace_id"), table_name="ai_usage_logs")
    op.drop_table("ai_usage_logs")

    op.drop_index(op.f("ix_user_ai_preferences_user_id"), table_name="user_ai_preferences")
    op.drop_index(op.f("ix_user_ai_preferences_workspace_id"), table_name="user_ai_preferences")
    op.drop_table("user_ai_preferences")

    op.drop_index(op.f("ix_workspace_ai_secrets_workspace_id"), table_name="workspace_ai_secrets")
    op.drop_table("workspace_ai_secrets")

    op.drop_index(
        op.f("ix_workspace_ai_settings_workspace_id"), table_name="workspace_ai_settings"
    )
    op.drop_table("workspace_ai_settings")
