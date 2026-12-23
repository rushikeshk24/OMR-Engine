from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.postgres import Base


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _uuid() -> str:
    return str(uuid4())


class WorkspaceAISettings(Base):
    """Per-workspace AI provider/model configuration and employee allow-list policy (spec §18)."""

    __tablename__ = "workspace_ai_settings"
    __table_args__ = (
        UniqueConstraint("workspace_id", name="uq_workspace_ai_settings_workspace_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_uuid)
    workspace_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    default_chat_provider: Mapped[str] = mapped_column(String(32), default="ollama", nullable=False)
    default_chat_model: Mapped[str] = mapped_column(
        String(128), default="qwen2.5:1.5b", nullable=False
    )
    default_embedding_provider: Mapped[str] = mapped_column(
        String(32), default="ollama", nullable=False
    )
    default_embedding_model: Mapped[str] = mapped_column(
        String(128), default="nomic-embed-text:latest", nullable=False
    )
    capability_configs: Mapped[dict[str, Any]] = mapped_column(
        JSON, default=dict, nullable=False
    )
    ollama_base_url: Mapped[str | None] = mapped_column(String(255), nullable=True)
    hosted_providers_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    hosted_disclosure_acknowledged: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    hosted_disclosure_acknowledged_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    hosted_disclosure_acknowledged_by: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    employee_selection_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    employee_allow_list: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, default=list, nullable=False
    )
    active_embedding_collection: Mapped[str | None] = mapped_column(String(128), nullable=True)
    updated_by: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )


class WorkspaceAISecret(Base):
    """Fernet-encrypted server-side provider API keys per workspace (never returned to clients)."""

    __tablename__ = "workspace_ai_secrets"
    __table_args__ = (
        UniqueConstraint("workspace_id", "provider_id", name="uq_workspace_ai_secrets_ws_prov"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_uuid)
    workspace_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider_id: Mapped[str] = mapped_column(String(32), nullable=False)
    encrypted_api_key: Mapped[str] = mapped_column(Text, nullable=False)
    key_hint: Mapped[str | None] = mapped_column(String(32), nullable=True)
    updated_by: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )


class UserAIPreference(Base):
    """Optional per-user model selection strictly bounded by Admin employee_allow_list."""

    __tablename__ = "user_ai_preferences"
    __table_args__ = (
        UniqueConstraint("workspace_id", "user_id", name="uq_user_ai_preferences_ws_user"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_uuid)
    workspace_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    preferred_chat_provider: Mapped[str | None] = mapped_column(String(32), nullable=True)
    preferred_chat_model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )


class AIUsageLog(Base):
    """Operational telemetry per capability/provider/model (never logs prompts or credentials)."""

    __tablename__ = "ai_usage_logs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_uuid)
    workspace_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    capability: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    provider_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    model_id: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="success", nullable=False)
    error_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    prompt_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    completion_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    estimated_cost_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)
