from typing import Any

from pydantic import BaseModel, Field, model_validator


class AskRequest(BaseModel):
    query: str | None = Field(default=None, max_length=2000)
    question: str | None = Field(default=None, max_length=2000)
    decision_ids: list[str] | None = None
    allowed_access_scope: list[str] | None = None
    top_k: int | None = Field(default=None, ge=1, le=50)
    provider: str | None = Field(default=None, max_length=32)
    model: str | None = Field(default=None, max_length=128)

    @model_validator(mode="after")
    def _validate_and_clean_query(self) -> "AskRequest":
        raw = self.query if self.query is not None else self.question
        if raw is None:
            raise ValueError("Either 'query' or 'question' must be provided.")
        cleaned = " ".join(raw.split())
        if len(cleaned) < 2:
            raise ValueError("Query must contain at least 2 non-whitespace characters.")
        self.query = cleaned
        self.question = cleaned
        return self

    @property
    def effective_query(self) -> str:
        return self.query or self.question or ""


class AskEvidenceItemResponse(BaseModel):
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


class AskClaimLinkResponse(BaseModel):
    claim: str
    source_id: str
    quote: str
    decision_id: str | None = None
    raw_start: int | None = None
    raw_end: int | None = None
    verified_by_verifier: bool = False


class AskClaimVerificationResponse(BaseModel):
    claim: str
    source_id: str
    source: str | None = None
    quote: str
    decision_id: str | None = None
    status: str
    semantic_label: str | None = None
    confidence: float
    explanation: str
    quote_matched: bool
    offsets_valid: bool
    workspace_verified: bool
    clean_start: int | None = None
    clean_end: int | None = None
    raw_start: int | None = None
    raw_end: int | None = None


class AskVerificationSummaryResponse(BaseModel):
    overall_status: str
    total_claims: int
    verified_count: int
    partially_supported_count: int
    unsupported_count: int
    invalid_reference_count: int
    unverifiable_count: int
    verified_confidence: float
    explanation: str


class AskResponse(BaseModel):
    workspace_id: str
    query_id: str
    answer: str
    verified_answer: str
    intent: str
    spec_intent_code: str
    confidence: float
    key_findings: list[str]
    supporting_decisions: list[dict[str, Any]]
    evidence: list[AskEvidenceItemResponse]
    verified_evidence: list[AskEvidenceItemResponse]
    claim_links: list[AskClaimLinkResponse]
    claim_verifications: list[AskClaimVerificationResponse]
    unsupported_claims: list[AskClaimVerificationResponse]
    partially_supported_claims: list[AskClaimVerificationResponse]
    unverifiable_claims: list[AskClaimVerificationResponse]
    invalid_reference_claims: list[AskClaimVerificationResponse]
    sources: list[dict[str, Any]]
    limitations: list[str]
    insufficient_evidence: bool
    citation_verification_status: str
    verification_status: str
    verification_explanation: str
    verification_summary: AskVerificationSummaryResponse
    required_retrieval_sources: list[str]
    sources_queried: list[str]
    partial_failures: list[str]
    provider_name: str
    model_name: str
    verifier_provider_name: str
    verifier_model_name: str
    latency_ms: int
