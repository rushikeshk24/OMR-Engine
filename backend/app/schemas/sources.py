from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

SupportedConnectorType = Literal["slack", "gmail", "drive", "meet", "meetings"]
SourceAuthMode = Literal["bot_token", "org_delegated", "admin_oauth"]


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
    owner_type: str = "workspace"
    connected_by: str | None = None
    auth_mode: str = "admin_oauth"
    status: str
    scope_summary: str | None = None
    scope: dict[str, Any] = Field(default_factory=dict)
    channels_or_labels: list[str] = Field(default_factory=list)
    excluded_channels_or_labels: list[str] = Field(default_factory=list)
    last_sync: datetime | None = None
    last_sync_at: datetime | None = None
    items_ingested: int = 0
    has_credentials: bool = False
    sync_state: SyncStateSummary | None = None


class SourceConnectRequest(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    channels_or_labels: list[str] = Field(default_factory=list)
    excluded_channels_or_labels: list[str] = Field(default_factory=list)
    redirect_uri: str | None = None
    bot_token: str | None = None
    use_env_bot_token: bool = False
    team_id: str | None = None
    exclude_private: bool = True
    auth_mode: SourceAuthMode | None = None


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


class SourceScopeUpdateRequest(BaseModel):
    channel_ids: list[str] = Field(default_factory=list)
    exclude_private: bool = True
    users: list[str] = Field(default_factory=list)
    groups: list[str] = Field(default_factory=list)
    gmail_labels: list[str] = Field(default_factory=list)
    drive_folders: list[str] = Field(default_factory=list)
    include_meet_transcripts: bool = True
    excluded_channels_or_labels: list[str] | None = None


class SlackChannelResponse(BaseModel):
    id: str
    name: str
    is_private: bool = False
    num_members: int = 0
    topic: str = ""


class GoogleOrgConnectRequest(BaseModel):
    auth_mode: Literal["org_delegated", "admin_oauth"] = "org_delegated"
    service_account_json: dict[str, Any] | str | None = None
    use_env_credentials: bool = True
    delegated_admin_email: str | None = None
    services: list[Literal["gmail", "drive", "meet"]] = Field(
        default_factory=lambda: ["gmail", "drive", "meet"]
    )
    scope: SourceScopeUpdateRequest = Field(default_factory=SourceScopeUpdateRequest)
    redirect_uri: str | None = None


class GoogleOrgConnectResponse(BaseModel):
    status: str
    auth_mode: str
    authorization_url: str | None = None
    state: str | None = None
    message: str | None = None
    source: SourceConnectorResponse
    sources: list[SourceConnectorResponse] = Field(default_factory=list)


class SourceSyncRequest(BaseModel):
    incremental: bool = True


class SourceSyncResponse(BaseModel):
    status: str
    task_id: str | None = None
    sync_mode: str
    synced_at: datetime | None = None
    items_ingested: int | None = None
    source: SourceConnectorResponse


class SourceDisconnectResponse(BaseModel):
    status: str = "disconnected"
    connection_id: str
    tokens_revoked: bool
    deletion_policy: Literal["immediate_purge", "retention_window"]
    deleted_items_count: int
    retained_items_count: int
    source: SourceConnectorResponse


class TranscriptUploadResponse(BaseModel):
    connection_id: str
    file_name: str
    ingested_count: int
    duplicate_count: int
    item_ids: list[str]
