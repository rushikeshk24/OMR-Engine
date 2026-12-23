"""Schemas for Neo4j Graph Retrieval, ChromaDB Vector Retrieval, Context, and Answer Synthesis."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class GraphDecisionEvidence(BaseModel):
    source: str
    source_id: str
    author: str | None = None
    channel_or_subject: str | None = None
    url: str | None = None
    timestamp: str | None = None
    claim: str | None = None
    clean_start: int | None = None
    clean_end: int | None = None
    raw_start: int | None = None
    raw_end: int | None = None
    access_scope: dict[str, Any] | list[str] | None = None


class GraphDecisionRecord(BaseModel):
    decision_id: str
    title: str
    summary: str = ""
    status: str = "active"
    confidence: float = 0.0
    decided_at: str = ""
    decided_by: list[str] = Field(default_factory=list)
    teams: list[str] = Field(default_factory=list)
    selected_options: list[str] = Field(default_factory=list)
    rejected_options: list[dict[str, Any]] = Field(default_factory=list)
    vendors: list[str] = Field(default_factory=list)
    projects: list[str] = Field(default_factory=list)
    features: list[str] = Field(default_factory=list)
    topics: list[str] = Field(default_factory=list)
    dependencies: list[dict[str, Any]] = Field(default_factory=list)
    history_chain: list[dict[str, Any]] = Field(default_factory=list)
    conflicts: list[dict[str, Any]] = Field(default_factory=list)
    evidence_refs: list[GraphDecisionEvidence] = Field(default_factory=list)


class GraphRetrievalResult(BaseModel):
    decisions: list[GraphDecisionRecord] = Field(default_factory=list)
    cypher_queries_executed: list[str] = Field(default_factory=list)
    partial_failure: bool = False
    error: str | None = None


class VectorChunkHit(BaseModel):
    chunk_id: str
    text: str
    similarity: float
    distance: float
    source: str
    source_id: str
    url: str | None = None
    author: str | None = None
    timestamp: str | None = None
    channel_or_subject: str | None = None
    clean_start: int | None = None
    clean_end: int | None = None
    raw_start: int | None = None
    raw_end: int | None = None
    decision_ids: list[str] = Field(default_factory=list)
    access_scope: list[str] = Field(default_factory=list)
    acl_scope: dict[str, Any] | None = None


class VectorRetrievalResult(BaseModel):
    chunks: list[VectorChunkHit] = Field(default_factory=list)
    partial_failure: bool = False
    error: str | None = None


class EvidenceItemSchema(BaseModel):
    claim: str
    quote: str
    source: str
    source_id: str
    url: str | None = None
    author: str | None = None
    timestamp: str | None = None
    clean_start: int | None = None
    clean_end: int | None = None
    raw_start: int | None = None
    raw_end: int | None = None
    decision_id: str | None = None
    access_scope: dict[str, Any] | list[str] | None = None


class HybridRetrievalResult(BaseModel):
    plan_intent: str
    decisions: list[GraphDecisionRecord] = Field(default_factory=list)
    chunks: list[VectorChunkHit] = Field(default_factory=list)
    evidence_items: list[EvidenceItemSchema] = Field(default_factory=list)
    sources_queried: list[str] = Field(default_factory=list)
    partial_failures: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class ContextBundle(BaseModel):
    formatted_context: str
    token_count: int
    truncated: bool = False
    decisions_included: list[GraphDecisionRecord] = Field(default_factory=list)
    chunks_included: list[VectorChunkHit] = Field(default_factory=list)
    evidence_catalog: list[EvidenceItemSchema] = Field(default_factory=list)
    workspace_id: str
    access_scope_applied: list[str] | None = None


class ClaimCitationLink(BaseModel):
    claim: str
    source_id: str
    quote: str
    decision_id: str | None = None
    raw_start: int | None = None
    raw_end: int | None = None
    verified_by_verifier: bool = False


class RawAnswerPayload(BaseModel):
    """Strict structured JSON schema expected from LLM answer synthesis."""

    answer: str = Field(min_length=1)
    confidence: float = Field(ge=0.0, le=1.0)
    key_findings: list[str] = Field(default_factory=list)
    supporting_decision_ids: list[str] = Field(default_factory=list)
    cited_evidence: list[dict[str, Any]] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    insufficient_evidence: bool = False

    @field_validator(
        "key_findings",
        "supporting_decision_ids",
        "cited_evidence",
        "limitations",
        mode="before",
    )
    @classmethod
    def _coerce_null_or_scalar_lists(cls, v: Any) -> Any:
        if v is None:
            return []
        if isinstance(v, str):
            stripped = v.strip()
            return [stripped] if stripped and stripped.lower() != "none" else []
        return v

    @field_validator("confidence", mode="before")
    @classmethod
    def _coerce_confidence(cls, v: Any) -> Any:
        return 0.5 if v is None else v

    @field_validator("insufficient_evidence", mode="before")
    @classmethod
    def _coerce_bool(cls, v: Any) -> Any:
        return False if v is None else v


class SynthesizedAnswer(BaseModel):
    answer: str
    intent: str
    confidence: float = Field(ge=0.0, le=1.0)
    key_findings: list[str] = Field(default_factory=list)
    supporting_decisions: list[dict[str, Any]] = Field(default_factory=list)
    evidence: list[EvidenceItemSchema] = Field(default_factory=list)
    claim_links: list[ClaimCitationLink] = Field(default_factory=list)
    sources: list[dict[str, Any]] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    insufficient_evidence: bool = False
    citation_verification_status: Literal["unverified_pending_verifier"] = (
        "unverified_pending_verifier"
    )
    provider_name: str
    model_name: str
