from typing import Any

from pydantic import BaseModel, Field, field_validator


class AskRequest(BaseModel):
    query: str = Field(min_length=2, max_length=2000)
    decision_ids: list[str] | None = None
    allowed_access_scope: list[str] | None = None
    top_k: int | None = Field(default=None, ge=1, le=50)

    @field_validator("query")
    @classmethod
    def _clean_query(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if len(cleaned) < 2:
            raise ValueError("Query must contain at least 2 non-whitespace characters.")
        return cleaned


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


class AskResponse(BaseModel):
    workspace_id: str
    query_id: str
    answer: str
    intent: str
    spec_intent_code: str
    confidence: float
    key_findings: list[str]
    supporting_decisions: list[dict[str, Any]]
    evidence: list[AskEvidenceItemResponse]
    claim_links: list[AskClaimLinkResponse]
    sources: list[dict[str, Any]]
    limitations: list[str]
    insufficient_evidence: bool
    citation_verification_status: str
    required_retrieval_sources: list[str]
    sources_queried: list[str]
    partial_failures: list[str]
    provider_name: str
    model_name: str
    latency_ms: int
