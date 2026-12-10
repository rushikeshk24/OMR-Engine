"""Strict Pydantic schemas for Citation Verifier claims, spans, and aggregated outcomes."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from agents.retrieval.schemas import EvidenceItemSchema

ClaimVerificationStatus = Literal[
    "verified",
    "partially_supported",
    "unsupported",
    "invalid_reference",
    "unverifiable",
]

SemanticEntailmentLabel = Literal[
    "supports",
    "partially_supports",
    "contradicts",
    "unrelated",
]

OverallVerificationStatus = Literal[
    "verified",
    "partially_verified",
    "unverified",
    "insufficient_evidence",
]


class SourceRecordSnapshot(BaseModel):
    """Read-only workspace-isolated source snapshot loaded from CleanItem/RawItem."""

    workspace_id: str
    source: str
    source_id: str
    cleaned_text: str | None = None
    raw_text: str | None = None
    offset_map: list[dict[str, Any]] = Field(default_factory=list)
    access_scope: list[str] = Field(default_factory=list)
    available: bool = True


class ClaimVerificationInput(BaseModel):
    """Single answer claim + citation span submitted for verification."""

    claim: str = Field(min_length=1)
    quote: str = Field(default="")
    source: str | None = None
    source_id: str = Field(default="")
    decision_id: str | None = None
    clean_start: int | None = None
    clean_end: int | None = None
    raw_start: int | None = None
    raw_end: int | None = None
    workspace_id: str


class RawSemanticVerdictPayload(BaseModel):
    """Strict structured JSON schema returned by semantic entailment LLM provider."""

    entailment: SemanticEntailmentLabel
    confidence: float = Field(ge=0.0, le=1.0)
    explanation: str = Field(min_length=1)


class ClaimVerificationResult(BaseModel):
    claim: str
    source_id: str
    source: str | None = None
    quote: str
    decision_id: str | None = None
    status: ClaimVerificationStatus
    semantic_label: SemanticEntailmentLabel | None = None
    confidence: float = Field(ge=0.0, le=1.0)
    explanation: str
    quote_matched: bool = False
    offsets_valid: bool = False
    workspace_verified: bool = False
    clean_start: int | None = None
    clean_end: int | None = None
    raw_start: int | None = None
    raw_end: int | None = None


class VerificationSummary(BaseModel):
    overall_status: OverallVerificationStatus
    total_claims: int
    verified_count: int
    partially_supported_count: int
    unsupported_count: int
    invalid_reference_count: int
    unverifiable_count: int
    verified_confidence: float = Field(ge=0.0, le=1.0)
    explanation: str


class AnswerVerificationResult(BaseModel):
    original_answer: str
    verified_answer: str
    citation_verification_status: OverallVerificationStatus
    verification_explanation: str
    claim_results: list[ClaimVerificationResult] = Field(default_factory=list)
    verified_evidence: list[EvidenceItemSchema] = Field(default_factory=list)
    unsupported_claims: list[ClaimVerificationResult] = Field(default_factory=list)
    partially_supported_claims: list[ClaimVerificationResult] = Field(default_factory=list)
    unverifiable_claims: list[ClaimVerificationResult] = Field(default_factory=list)
    invalid_reference_claims: list[ClaimVerificationResult] = Field(default_factory=list)
    summary: VerificationSummary
    provider_name: str
    model_name: str
    verifier_version: str
