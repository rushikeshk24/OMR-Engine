from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

SupportedConnectorType = Literal["slack", "gmail", "drive", "meetings"]


class SyncStateSummary(BaseModel):
    status: str
    sync_mode: str
    cursor: str | None = None
    last_items_synced: int = 0
    last_synced_at: datetime | None = None
    last_error: str | None = None


class SourceConnectorResponse(BaseModel):
    id: str
    workspace_id: str
    type: str
    name: str
    status: str
    scope_summary: str | None = None
    channels_or_labels: list[str] = Field(default_factory=list)
    excluded_channels_or_labels: list[str] = Field(default_factory=list)
    last_sync: datetime | None = None
    items_ingested: int = 0
    has_credentials: bool = False
    sync_state: SyncStateSummary | None = None


class SourceConnectRequest(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    channels_or_labels: list[str] = Field(default_factory=list)
    excluded_channels_or_labels: list[str] = Field(default_factory=list)
    redirect_uri: str | None = None


class SourceConnectResponse(BaseModel):
    status: str
    authorization_url: str | None = None
    state: str | None = None
    message: str | None = None
    source: SourceConnectorResponse


class SourceOAuthCallbackRequest(BaseModel):
    code: str = Field(min_length=1)
    state: str = Field(min_length=1)
    redirect_uri: str | None = None


class SourceSyncRequest(BaseModel):
    incremental: bool = True


class SourceSyncResponse(BaseModel):
    status: str
    task_id: str | None = None
    sync_mode: str
    synced_at: datetime | None = None
    items_ingested: int | None = None
    source: SourceConnectorResponse


class TranscriptUploadResponse(BaseModel):
    connection_id: str
    file_name: str
    ingested_count: int
    duplicate_count: int
    item_ids: list[str]
