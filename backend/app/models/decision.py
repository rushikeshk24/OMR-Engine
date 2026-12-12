from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import JSON, DateTime, Float, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.postgres import Base


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _uuid() -> str:
    return str(uuid4())


class Decision(Base):
    __tablename__ = "decisions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_uuid)
    workspace_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    rationale: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    options_considered: Mapped[list[dict]] = mapped_column(JSON, default=list, nullable=False)
    decided_by: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    decided_at: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False, index=True)
    confidence: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    tags: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    evidence: Mapped[list[dict]] = mapped_column(JSON, default=list, nullable=False)
    dependencies: Mapped[list[dict]] = mapped_column(JSON, default=list, nullable=False)
    history: Mapped[list[dict]] = mapped_column(JSON, default=list, nullable=False)
    cluster_key: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    linker_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    candidate_ids: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    clean_hash_signature: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )


class ReviewQueueItem(Base):
    __tablename__ = "review_queue"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_uuid)
    workspace_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    decision_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("decisions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    source_label: Mapped[str | None] = mapped_column(String(255), nullable=True)
    confidence: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class DecisionCandidate(Base):
    __tablename__ = "decision_candidates"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id", "clean_item_id", name="uq_decision_candidates_ws_clean_item_id"
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_uuid)
    workspace_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    clean_item_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("clean_items.id", ondelete="CASCADE"), nullable=False, index=True
    )
    classification_result_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("classification_results.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    raw_item_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("raw_items.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    source_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    author: Mapped[str | None] = mapped_column(String(255), nullable=True)
    channel_or_subject: Mapped[str | None] = mapped_column(String(255), nullable=True)
    url: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_timestamp: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    title: Mapped[str | None] = mapped_column(String(512), nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    rationale: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    options_considered: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, default=list, nullable=False
    )
    decided_by: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    decided_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    decision_status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)
    confidence: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    evidence: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    extraction_status: Mapped[str] = mapped_column(
        String(32), default="extracted", nullable=False, index=True
    )
    rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    extractor_version: Mapped[str] = mapped_column(String(32), default="1.0.0", nullable=False)
    provider_name: Mapped[str] = mapped_column(String(64), default="anthropic", nullable=False)
    model_name: Mapped[str] = mapped_column(
        String(128), default="claude-sonnet-4-20250514", nullable=False
    )
    clean_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    acl_scope: Mapped[dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"),
        default=lambda: {"visibility": "org", "person_ids": [], "group_ids": []},
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )


class DecisionLink(Base):
    __tablename__ = "decision_links"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "source_candidate_id",
            "target_candidate_id",
            "relationship_type",
            name="uq_decision_links_ws_pair_type",
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_uuid)
    workspace_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_candidate_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("decision_candidates.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    target_candidate_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("decision_candidates.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    source_decision_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("decisions.id", ondelete="SET NULL"), nullable=True, index=True
    )
    target_decision_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("decisions.id", ondelete="SET NULL"), nullable=True, index=True
    )
    relationship_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    confidence: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    evidence: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    detection_reason: Mapped[str] = mapped_column(Text, nullable=False)
    score_breakdown: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    graph_payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    linker_version: Mapped[str] = mapped_column(String(32), default="1.0.0", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )
