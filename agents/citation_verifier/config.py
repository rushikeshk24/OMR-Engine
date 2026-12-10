"""Configuration for the OrgMind Citation Verifier Agent."""

from __future__ import annotations

from pydantic import BaseModel, Field


class CitationVerifierConfig(BaseModel):
    verifier_version: str = Field(default="1.0.0", min_length=1, max_length=32)
    provider_name: str = Field(default="anthropic", min_length=1, max_length=32)
    model_name: str = Field(default="claude-sonnet-4-20250514", min_length=1, max_length=128)
    support_confidence_threshold: float = Field(default=0.70, ge=0.0, le=1.0)
    partial_confidence_threshold: float = Field(default=0.45, ge=0.0, le=1.0)
    max_retries: int = Field(default=3, ge=1, le=10)
