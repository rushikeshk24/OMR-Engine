"""Pydantic schemas for AI provider registry, workspace settings, re-indexing, and usage."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.ai.interfaces import CapabilityName, ProviderMetadata, ProviderModelSpec


class CapabilityModelSelection(BaseModel):
    provider_id: str = Field(min_length=1, max_length=32)
    model_id: str = Field(min_length=1, max_length=128)


class ProviderSecretStatus(BaseModel):
    provider_id: str
    has_secret: bool = False
    key_hint: str | None = None
    source: str = "none"  # "workspace" | "env" | "none"


class WorkspaceAISettingsResponse(BaseModel):
    workspace_id: str
    default_chat_provider: str
    default_chat_model: str
    default_embedding_provider: str
    default_embedding_model: str
    capability_configs: dict[str, CapabilityModelSelection] = Field(default_factory=dict)
    ollama_base_url: str
    hosted_providers_enabled: bool = False
    hosted_disclosure_acknowledged: bool = False
    hosted_disclosure_acknowledged_at: datetime | None = None
    employee_selection_enabled: bool = False
    employee_allow_list: list[CapabilityModelSelection] = Field(default_factory=list)
    active_embedding_collection: str
    provider_secrets: list[ProviderSecretStatus] = Field(default_factory=list)


class WorkspaceAISettingsUpdateRequest(BaseModel):
    default_chat_provider: str | None = Field(default=None, max_length=32)
    default_chat_model: str | None = Field(default=None, max_length=128)
    default_embedding_provider: str | None = Field(default=None, max_length=32)
    default_embedding_model: str | None = Field(default=None, max_length=128)
    capability_configs: dict[CapabilityName, CapabilityModelSelection] | None = None
    ollama_base_url: str | None = Field(default=None, max_length=255)
    hosted_providers_enabled: bool | None = None
    hosted_disclosure_acknowledged: bool | None = None
    employee_selection_enabled: bool | None = None
    employee_allow_list: list[CapabilityModelSelection] | None = None
    api_keys: dict[str, str] | None = None
    clear_api_keys: list[str] | None = None


class ProviderTestRequest(BaseModel):
    model_id: str | None = Field(default=None, max_length=128)
    capability: CapabilityName | None = None
    ollama_base_url: str | None = Field(default=None, max_length=255)


class ProviderTestResponse(BaseModel):
    provider_id: str
    ok: bool
    latency_ms: int
    tested_model: str
    capability: str
    message: str


class AIReindexRequest(BaseModel):
    provider_id: str | None = Field(default=None, max_length=32)
    model_id: str | None = Field(default=None, max_length=128)
    batch_size: int = Field(default=50, ge=1, le=200)


class AIReindexResponse(BaseModel):
    workspace_id: str
    previous_collection: str | None = None
    active_collection: str
    provider_id: str
    model_id: str
    dimensions: int
    items_processed: int
    chunks_upserted: int
    verified_chunks: int
    sanity_query_hits: int


class AIUsageBreakdownItem(BaseModel):
    provider_id: str
    model_id: str
    capability: str
    total_calls: int
    success_count: int
    error_count: int
    avg_latency_ms: float
    p95_latency_ms: float
    estimated_cost_usd: float | None = None


class AIUsageSummaryResponse(BaseModel):
    workspace_id: str
    total_calls: int
    total_errors: int
    breakdown: list[AIUsageBreakdownItem] = Field(default_factory=list)


class UserAIPreferenceResponse(BaseModel):
    workspace_id: str
    employee_selection_enabled: bool
    employee_allow_list: list[CapabilityModelSelection] = Field(default_factory=list)
    preferred_chat_provider: str | None = None
    preferred_chat_model: str | None = None
    effective_models: dict[str, dict[str, Any]] = Field(default_factory=dict)


class UserAIPreferenceUpdateRequest(BaseModel):
    preferred_chat_provider: str | None = Field(default=None, max_length=32)
    preferred_chat_model: str | None = Field(default=None, max_length=128)


class AIProvidersListResponse(BaseModel):
    providers: list[ProviderMetadata]


class AIModelsListResponse(BaseModel):
    models: list[ProviderModelSpec]
