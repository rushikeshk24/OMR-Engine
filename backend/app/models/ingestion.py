from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from agents.acl import normalize_acl_scope
from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.postgres import Base


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _uuid() -> str:
    return str(uuid4())


class Connection(Base):
    __tablename__ = "connections"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_uuid)
    workspace_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    type: Mapped[str] = mapped_column(String(32), nullable=False)  # slack, gmail, drive, meet, meetings
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    owner_type: Mapped[str] = mapped_column(String(32), default="workspace", nullable=False)
    connected_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    auth_mode: Mapped[str] = mapped_column(
        Enum("bot_token", "org_delegated", "admin_oauth", name="source_auth_mode", native_enum=False),
        default="admin_oauth",
        nullable=False,
    )
    status: Mapped[str] = mapped_column(String(32), default="disconnected", nullable=False)
    encrypted_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    encrypted_credentials: Mapped[str | None] = mapped_column(Text, nullable=True)
    scope_summary: Mapped[str | None] = mapped_column(String(255), nullable=True)
    scope: Mapped[dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"), default=dict, nullable=False
    )
    channels_or_labels: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    excluded_channels_or_labels: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    last_sync: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    items_ingested: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    sync_states: Mapped[list["SyncState"]] = relationship(
        back_populates="connection", cascade="all, delete-orphan"
    )


class WebhookEvent(Base):
    __tablename__ = "webhook_events"
    __table_args__ = (
        UniqueConstraint("workspace_id", "source", "event_id", name="uq_webhook_events_ws_src_evt"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_uuid)
    workspace_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    connection_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("connections.id", ondelete="SET NULL"), nullable=True, index=True
    )
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    event_id: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class SyncState(Base):
    __tablename__ = "sync_state"
    __table_args__ = (
        UniqueConstraint("connection_id", name="uq_sync_state_connection_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_uuid)
    connection_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("connections.id", ondelete="CASCADE"), nullable=False, index=True
    )
    cursor: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="idle", nullable=False)
    sync_mode: Mapped[str] = mapped_column(String(32), default="initial", nullable=False)
    last_items_synced: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    connection: Mapped[Connection] = relationship(back_populates="sync_states")


class RawItem(Base):
    __tablename__ = "raw_items"
    __table_args__ = (
        UniqueConstraint("workspace_id", "source", "source_id", name="uq_raw_items_ws_source_id"),
        UniqueConstraint("workspace_id", "content_hash", name="uq_raw_items_ws_content_hash"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_uuid)
    workspace_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    connection_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("connections.id", ondelete="SET NULL"), nullable=True, index=True
    )
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    source_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    author: Mapped[str | None] = mapped_column(String(255), nullable=True)
    channel_or_subject: Mapped[str | None] = mapped_column(String(255), nullable=True)
    url: Mapped[str | None] = mapped_column(Text, nullable=True)
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    access_scope: Mapped[list[str]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"), default=list, nullable=False
    )
    acl_scope: Mapped[dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"),
        default=lambda: {"visibility": "org", "person_ids": [], "group_ids": []},
        nullable=False,
    )
    source_metadata: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    source_timestamp: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    def __init__(self, **kwargs: Any) -> None:
        if "acl_scope" not in kwargs and "access_scope" in kwargs:
            kwargs["acl_scope"] = normalize_acl_scope(None, fallback_tags=kwargs["access_scope"])
        super().__init__(**kwargs)


class CleanItem(Base):
    __tablename__ = "clean_items"
    __table_args__ = (
        UniqueConstraint("workspace_id", "raw_item_id", name="uq_clean_items_ws_raw_item_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_uuid)
    workspace_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    raw_item_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("raw_items.id", ondelete="CASCADE"), nullable=False, index=True
    )
    connection_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("connections.id", ondelete="SET NULL"), nullable=True, index=True
    )
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    source_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    author: Mapped[str | None] = mapped_column(String(255), nullable=True)
    channel_or_subject: Mapped[str | None] = mapped_column(String(255), nullable=True)
    url: Mapped[str | None] = mapped_column(Text, nullable=True)
    cleaned_text: Mapped[str] = mapped_column(Text, nullable=False)
    source_content_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    clean_hash: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    access_scope: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    acl_scope: Mapped[dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"),
        default=lambda: {"visibility": "org", "person_ids": [], "group_ids": []},
        nullable=False,
    )
    source_metadata: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    source_timestamp: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    offset_map: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    redaction_summary: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    cleaner_version: Mapped[str] = mapped_column(String(32), default="1.0.0", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="cleaned", nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    def __init__(self, **kwargs: Any) -> None:
        if "acl_scope" not in kwargs and "access_scope" in kwargs:
            kwargs["acl_scope"] = normalize_acl_scope(None, fallback_tags=kwargs["access_scope"])
        super().__init__(**kwargs)


class ClassificationResult(Base):
    __tablename__ = "classification_results"
    __table_args__ = (
        UniqueConstraint("workspace_id", "clean_item_id", name="uq_classification_ws_clean_item_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_uuid)
    workspace_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    clean_item_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("clean_items.id", ondelete="CASCADE"), nullable=False, index=True
    )
    is_decision_relevant: Mapped[bool] = mapped_column(Boolean, nullable=False, index=True)
    relevance_score: Mapped[float] = mapped_column(Float, nullable=False)
    classification_label: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    reasoning: Mapped[str] = mapped_column(Text, nullable=False)
    detected_signals: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    classifier_version: Mapped[str] = mapped_column(String(32), default="1.0.0", nullable=False)
    clean_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )
