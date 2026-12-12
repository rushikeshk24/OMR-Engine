from datetime import UTC, datetime
from typing import Any, Literal

from agents.acl import acl_to_legacy_tags, default_org_acl, normalize_acl_scope
from pydantic import BaseModel, Field, field_validator, model_validator

SupportedSource = Literal["slack", "gmail", "drive", "meet", "meetings"]


class RawItemIngest(BaseModel):
    """Normalized source item accepted by the Collector agent/service."""

    source: SupportedSource
    source_id: str = Field(min_length=1, max_length=255)
    raw_text: str = Field(min_length=1)
    author: str | None = Field(default=None, max_length=255)
    channel_or_subject: str | None = Field(default=None, max_length=255)
    url: str | None = None
    access_scope: list[str] = Field(default_factory=lambda: ["workspace:public"])
    acl_scope: dict[str, Any] | None = None
    connection_id: str | None = Field(default=None, max_length=64)
    source_timestamp: datetime | None = None
    source_metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def _coerce_acl_input(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        payload = dict(data)
        raw_as = payload.get("access_scope")
        raw_acl = payload.get("acl_scope")
        if isinstance(raw_as, dict):
            norm_acl = normalize_acl_scope(raw_as)
            payload["acl_scope"] = norm_acl
            payload["access_scope"] = acl_to_legacy_tags(norm_acl)
        elif raw_acl is not None:
            norm_acl = normalize_acl_scope(raw_acl)
            payload["acl_scope"] = norm_acl
            if "access_scope" not in payload or payload["access_scope"] is None:
                payload["access_scope"] = acl_to_legacy_tags(norm_acl)
        return payload

    @field_validator("source", mode="before")
    @classmethod
    def _normalize_source(cls, value: Any) -> str:
        if isinstance(value, str):
            return value.strip().lower()
        return value

    @field_validator("source_id", "raw_text")
    @classmethod
    def _require_non_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Field must not be blank")
        return stripped

    @field_validator("author", "channel_or_subject")
    @classmethod
    def _strip_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None

    @field_validator("access_scope")
    @classmethod
    def _normalize_access_scope(cls, value: list[str]) -> list[str]:
        cleaned = [scope.strip() for scope in value if scope and scope.strip()]
        return list(dict.fromkeys(cleaned)) or ["workspace:public"]

    @model_validator(mode="after")
    def _ensure_acl_scope(self) -> "RawItemIngest":
        if self.acl_scope is None:
            self.acl_scope = normalize_acl_scope(self.access_scope)
        else:
            self.acl_scope = normalize_acl_scope(self.acl_scope)
        return self

    @field_validator("source_timestamp")
    @classmethod
    def _ensure_utc_timestamp(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)


class CollectorIngestBatchRequest(BaseModel):
    items: list[RawItemIngest] = Field(min_length=1, max_length=500)
    connection_id: str | None = Field(default=None, max_length=64)


class SyntheticIngestRequest(BaseModel):
    count: int = Field(default=12, ge=1, le=100)
    seed: int = Field(default=42)
    async_mode: bool = False
    include_restricted: bool = False
    connection_id: str | None = Field(default=None, max_length=64)


class RawItemResponse(BaseModel):
    id: str
    workspace_id: str
    connection_id: str | None = None
    source: str
    source_id: str
    author: str | None = None
    channel_or_subject: str | None = None
    url: str | None = None
    raw_text: str
    content_hash: str
    access_scope: list[str]
    acl_scope: dict[str, Any] = Field(default_factory=default_org_acl)
    source_metadata: dict[str, Any]
    source_timestamp: datetime | None = None
    created_at: datetime


class CollectorIngestResult(BaseModel):
    workspace_id: str
    total_received: int
    ingested_count: int
    duplicate_count: int
    item_ids: list[str]


class AsyncIngestResponse(BaseModel):
    status: str = "queued"
    task_id: str
    workspace_id: str
    item_count: int
