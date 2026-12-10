from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class CleanItemResponse(BaseModel):
    id: str
    workspace_id: str
    raw_item_id: str
    connection_id: str | None = None
    source: str
    source_id: str
    author: str | None = None
    channel_or_subject: str | None = None
    url: str | None = None
    cleaned_text: str
    source_content_hash: str
    clean_hash: str
    access_scope: list[str]
    source_metadata: dict[str, Any]
    source_timestamp: datetime | None = None
    offset_map: list[dict[str, Any]]
    redaction_summary: dict[str, Any]
    cleaner_version: str
    status: str
    created_at: datetime
    updated_at: datetime


class CleanRunRequest(BaseModel):
    raw_item_ids: list[str] | None = None
    limit: int = Field(default=100, ge=1, le=500)
    force: bool = False


class CleanRunResult(BaseModel):
    workspace_id: str
    processed_count: int
    created_count: int
    skipped_count: int
    empty_count: int
    clean_item_ids: list[str]


class AsyncCleanResponse(BaseModel):
    status: str = "queued"
    task_id: str
    workspace_id: str


class SpanResolutionResponse(BaseModel):
    clean_item_id: str
    raw_item_id: str
    clean_start: int
    clean_end: int
    raw_start: int
    raw_end: int
