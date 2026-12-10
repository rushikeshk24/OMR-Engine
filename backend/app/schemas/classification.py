from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class ClassificationResultResponse(BaseModel):
    id: str
    workspace_id: str
    clean_item_id: str
    is_decision_relevant: bool
    relevance_score: float
    classification_label: str
    reasoning: str
    detected_signals: dict[str, Any]
    classifier_version: str
    created_at: datetime
    updated_at: datetime


class ClassificationRunRequest(BaseModel):
    clean_item_ids: list[str] | None = None
    limit: int = Field(default=100, ge=1, le=500)
    force: bool = False
    relevance_threshold: float | None = Field(default=None, ge=0.0, le=1.0)
    classifier_version: str | None = Field(default=None, min_length=1, max_length=32)


class ClassificationRunSummary(BaseModel):
    workspace_id: str
    processed_count: int
    created_count: int
    updated_count: int
    skipped_count: int
    relevant_count: int
    classification_ids: list[str]


class AsyncClassificationResponse(BaseModel):
    status: str = "queued"
    task_id: str
    workspace_id: str
