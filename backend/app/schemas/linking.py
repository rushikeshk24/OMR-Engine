from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class LinkingRunRequest(BaseModel):
    candidate_ids: list[str] | None = None
    force: bool = False
    linker_version: str | None = Field(default=None, min_length=1, max_length=32)
    duplicate_merge_threshold: float | None = Field(default=None, ge=0.0, le=1.0)
    uncertain_lower_threshold: float | None = Field(default=None, ge=0.0, le=1.0)
    related_threshold: float | None = Field(default=None, ge=0.0, le=1.0)
    time_window_days: int | None = Field(default=None, ge=1, le=365)


class DecisionLinkResponse(BaseModel):
    id: str
    workspace_id: str
    source_candidate_id: str
    target_candidate_id: str
    source_decision_id: str | None
    target_decision_id: str | None
    relationship_type: str
    confidence: float
    evidence: list[dict[str, Any]]
    detection_reason: str
    score_breakdown: dict[str, Any]
    graph_payload: dict[str, Any]
    linker_version: str
    created_at: datetime
    updated_at: datetime


class LinkingRunSummary(BaseModel):
    workspace_id: str
    linker_version: str
    candidates_evaluated: int
    decisions_created: int
    decisions_updated: int
    decisions_skipped: int
    links_created: int
    links_updated: int
    review_queue_queued: int
    decision_ids: list[str]
    link_ids: list[str]
    graph_ready_edge_count: int


class AsyncLinkingResponse(BaseModel):
    status: str = "queued"
    task_id: str
    workspace_id: str


class DecisionResponse(BaseModel):
    id: str
    workspace_id: str
    title: str
    summary: str
    rationale: list[str]
    options_considered: list[dict[str, Any]]
    decided_by: list[str]
    decided_at: str
    status: str
    confidence: float
    tags: list[str]
    evidence: list[dict[str, Any]]
    dependencies: list[dict[str, Any]]
    history: list[dict[str, Any]]
    cluster_key: str | None = None
    linker_version: str | None = None
    candidate_ids: list[str] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class DecisionPatchRequest(BaseModel):
    action: Literal["approve", "edit", "reject"] | None = None
    status: Literal["active", "superseded", "disputed"] | None = None
    title: str | None = Field(default=None, min_length=1, max_length=512)
    summary: str | None = None
    rationale: list[str] | None = None


class ReviewQueueItemResponse(BaseModel):
    id: str
    workspace_id: str
    decision_id: str
    title: str
    reason: str | None
    source: str
    source_label: str | None
    confidence: float
    status: str
    created_at: datetime
