"""Configuration for the OrgMind Query Intent Router Agent."""

from __future__ import annotations

from pydantic import BaseModel, Field


class QueryRouterConfig(BaseModel):
    router_version: str = Field(default="1.0.0", min_length=1, max_length=32)
    provider_name: str = Field(default="anthropic", min_length=1, max_length=32)
    model_name: str = Field(default="claude-sonnet-4-20250514", min_length=1, max_length=128)
    confidence_threshold: float = Field(default=0.55, ge=0.0, le=1.0)
    allow_rule_fallback: bool = False
    min_query_length: int = Field(default=2, ge=1, le=50)
    max_query_length: int = Field(default=2000, ge=20, le=10000)
    max_retries: int = Field(default=3, ge=1, le=10)
    default_impact_depth: int = Field(default=2, ge=1, le=5)
