from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class DecisionCandidateResponse(BaseModel):
    id: str
    workspace_id: str
    clean_item_id: str
    classification_result_id: str
    raw_item_id: str
    source: str
    source_id: str
    author: str | None
    channel_or_subject: str | None
    url: str | None
    source_timestamp: datetime | None
    title: str | None
    summary: str | None
    rationale: list[str]
    options_considered: list[dict[str, Any]]
    decided_by: list[str]
    decided_at: str | None
    decision_status: str
    confidence: float
    evidence: list[dict[str, Any]]
    extraction_status: str
    rejection_reason: str | None
    extractor_version: str
    provider_name: str
    model_name: str
    created_at: datetime
    updated_at: datetime


class ExtractionRunRequest(BaseModel):
    clean_item_ids: list[str] | None = None
    limit: int = Field(default=50, ge=1, le=200)
    force: bool = False
    extractor_version: str | None = Field(default=None, min_length=1, max_length=32)
    model_name: str | None = Field(default=None, min_length=1, max_length=128)


class ExtractionRunSummary(BaseModel):
    workspace_id: str
    processed_count: int
    extracted_count: int
    rejected_count: int
    skipped_count: int
    candidate_ids: list[str]


class AsyncExtractionResponse(BaseModel):
    status: str = "queued"
    task_id: str
    workspace_id: str
