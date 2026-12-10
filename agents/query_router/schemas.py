"""Strict Pydantic schemas for Query Intent Router outputs and retrieval planning."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator

QueryIntentType = Literal[
    "why",
    "impact",
    "who",
    "when",
    "history",
    "general",
    "ambiguous",
    "unsupported",
]

SpecIntentCode = Literal[
    "WHY_DECISION",
    "IMPACT",
    "WHO_WHEN",
    "HISTORY",
    "GENERAL",
    "AMBIGUOUS",
    "UNSUPPORTED",
]

RetrievalSourceType = Literal["graph", "vector"]


class ReasoningRequirements(BaseModel):
    """Downstream GraphRAG retrieval and reasoning instructions."""

    needs_rationale: bool = False
    needs_rejected_options: bool = False
    needs_dependency_traversal: bool = False
    traversal_depth: int = Field(default=1, ge=0, le=5)
    needs_ownership_lookup: bool = False
    needs_timeline_chain: bool = False
    needs_semantic_chunks: bool = False
    needs_clarification: bool = False
    clarification_prompt: str | None = None
    routing_strategy: str
    explanation: str


class QueryRoutingPlan(BaseModel):
    """Validated structured routing plan consumed by downstream GraphRAG retrieval."""

    intent: QueryIntentType
    spec_intent_code: SpecIntentCode
    confidence: float = Field(ge=0.0, le=1.0)
    normalized_query: str = Field(min_length=1, max_length=2000)
    entities: list[str] = Field(default_factory=list)
    decision_ids: list[str] = Field(default_factory=list)
    time_references: list[str] = Field(default_factory=list)
    required_retrieval_sources: list[RetrievalSourceType] = Field(default_factory=list)
    reasoning_requirements: ReasoningRequirements
    provider_name: str
    model_name: str
    router_version: str
    used_rule_fallback: bool = False

    @field_validator("normalized_query")
    @classmethod
    def _strip_query(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("normalized_query must not be blank")
        return cleaned

    @field_validator("entities", "decision_ids", "time_references")
    @classmethod
    def _dedupe_clean_list(cls, items: list[str]) -> list[str]:
        seen: set[str] = set()
        out: list[str] = []
        for item in items:
            cleaned = " ".join(str(item).split())
            if cleaned and cleaned.lower() not in seen:
                seen.add(cleaned.lower())
                out.append(cleaned)
        return out


class RawProviderRoutePayload(BaseModel):
    """Strict schema validated against raw LLM / fallback JSON outputs."""

    intent: QueryIntentType
    confidence: float = Field(ge=0.0, le=1.0)
    entities: list[str] = Field(default_factory=list)
    decision_ids: list[str] = Field(default_factory=list)
    time_references: list[str] = Field(default_factory=list)
    explanation: str = Field(default="")
    clarification_prompt: str | None = None
