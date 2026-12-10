from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class PipelineRunRequest(BaseModel):
    raw_item_ids: list[str] | None = None
    limit: int = Field(default=100, ge=1, le=500)
    force: bool = False
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=128)


class PipelineResumeRequest(BaseModel):
    retry_stages: list[str] | None = None
    force: bool = False


class PipelineRunResponse(BaseModel):
    id: str
    workspace_id: str
    trigger_mode: str
    idempotency_key: str | None
    force: bool
    raw_item_ids: list[str]
    clean_item_ids: list[str]
    relevant_clean_item_ids: list[str]
    classification_ids: list[str]
    decision_candidate_ids: list[str]
    decision_ids: list[str]
    link_ids: list[str]
    chunk_ids: list[str]
    completed_stages: list[str]
    stage_statuses: dict[str, Any]
    graph_build_status: str
    embedding_status: str
    current_stage: str
    pipeline_status: str
    retry_count: int
    errors: list[dict[str, Any]]
    execution_metadata: dict[str, Any]
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class AsyncPipelineRunResponse(BaseModel):
    status: str = "queued"
    run_id: str
    task_id: str
    workspace_id: str


class AgentStageMetricResponse(BaseModel):
    id: str
    name: str
    status: str
    config_status: str
    availability: str
    throughput: str
    latency_ms: float
    processed_count: int
    recent_failures: int
    last_success_at: datetime | None = None
    last_error: str | None = None


class AgentLogEntryResponse(BaseModel):
    id: str
    timestamp: str
    agent: str
    level: str
    message: str
    source: str | None = None


class AgentsStatusResponse(BaseModel):
    workspace_id: str
    pipeline_state: str
    total_items_ingested: int
    celery_worker_available: bool
    neo4j_available: bool
    chromadb_available: bool
    agents: list[AgentStageMetricResponse]
    logs: list[AgentLogEntryResponse]
