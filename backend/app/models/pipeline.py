from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.postgres import Base


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _uuid() -> str:
    return str(uuid4())


class PipelineRun(Base):
    """Durable workspace-isolated execution state and audit projection for LangGraph pipeline runs."""

    __tablename__ = "pipeline_runs"
    __table_args__ = (
        UniqueConstraint("workspace_id", "idempotency_key", name="uq_pipeline_runs_ws_idem"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_uuid)
    workspace_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    actor_user_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    trigger_mode: Mapped[str] = mapped_column(String(32), default="sync", nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    force: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    raw_item_ids: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    clean_item_ids: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    relevant_clean_item_ids: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    classification_ids: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    decision_candidate_ids: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    decision_ids: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    link_ids: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    chunk_ids: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)

    completed_stages: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    stage_statuses: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    graph_build_status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    embedding_status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    current_stage: Mapped[str] = mapped_column(String(32), default="initialized", nullable=False)
    pipeline_status: Mapped[str] = mapped_column(
        String(32), default="pending", nullable=False, index=True
    )
    retry_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    errors: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    execution_metadata: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)

    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )


class PipelineCheckpoint(Base):
    """PostgreSQL-backed LangGraph StateGraph checkpoint storage."""

    __tablename__ = "pipeline_checkpoints"

    thread_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    checkpoint_ns: Mapped[str] = mapped_column(String(128), primary_key=True, default="")
    checkpoint_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    parent_checkpoint_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    type_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    checkpoint_blob: Mapped[str | None] = mapped_column(Text, nullable=True)
    metadata_blob: Mapped[str | None] = mapped_column(Text, nullable=True)
    writes_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
