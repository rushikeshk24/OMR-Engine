"""Strict Pydantic schemas and config for the Decision Extractor Agent."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class ExtractedOption(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    selected: bool = False
    rejected_because: str | None = None

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Option name must not be blank")
        return cleaned


class ExtractedEvidenceSpan(BaseModel):
    claim: str = Field(min_length=1)
    quote: str = Field(min_length=1)
    clean_start: int | None = Field(default=None, ge=0)
    clean_end: int | None = Field(default=None, gt=0)
    raw_start: int | None = Field(default=None, ge=0)
    raw_end: int | None = Field(default=None, gt=0)
    source: str | None = None
    source_id: str | None = None
    author: str | None = None
    url: str | None = None
    timestamp: str | None = None
    access_scope: dict[str, Any] | None = None

    @field_validator("claim", "quote")
    @classmethod
    def _strip_required(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Evidence claim and quote must not be blank")
        return cleaned


class DecisionCandidatePayload(BaseModel):
    """Strict structured DecisionCandidate schema aligned with spec.md §6.4."""

    title: str = Field(min_length=1, max_length=512)
    summary: str = Field(min_length=1)
    rationale: list[str] = Field(default_factory=list)
    options_considered: list[ExtractedOption] = Field(default_factory=list)
    decided_by: list[str] = Field(default_factory=list)
    decided_at: str | None = None
    status: Literal["active", "superseded", "disputed"] = "active"
    confidence: float = Field(ge=0.0, le=1.0)
    evidence: list[ExtractedEvidenceSpan] = Field(default_factory=list)

    @field_validator("title", "summary")
    @classmethod
    def _require_non_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field must not be blank")
        return cleaned

    @field_validator("rationale", "decided_by")
    @classmethod
    def _clean_string_list(cls, items: list[str]) -> list[str]:
        return [item.strip() for item in items if item and item.strip()]


@dataclass(frozen=True)
class ExtractorConfig:
    extractor_version: str = "1.0.0"
    provider_name: str = "anthropic"
    model_name: str = "claude-sonnet-4-20250514"
    max_retries: int = 3
    min_confidence: float = 0.0


@dataclass
class ExtractionResult:
    status: Literal["extracted", "rejected_unsupported", "failed"]
    candidate: DecisionCandidatePayload | None
    rejection_reason: str | None
    extractor_version: str
    provider_name: str
    model_name: str
