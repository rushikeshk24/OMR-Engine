"""Configuration for LangGraph multi-agent pipeline orchestration."""

from __future__ import annotations

from pydantic import BaseModel, Field


class OrchestratorConfig(BaseModel):
    orchestrator_version: str = Field(default="1.0.0", min_length=1, max_length=32)
    max_stage_retries: int = Field(default=3, ge=1, le=10)
    retry_base_delay_seconds: float = Field(default=0.25, ge=0.0, le=10.0)
    batch_limit: int = Field(default=100, ge=1, le=500)
    skip_completed_on_resume: bool = True
