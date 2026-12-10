from typing import Any

from pydantic import BaseModel, Field, field_validator


class QueryRouteRequest(BaseModel):
    query: str = Field(min_length=2, max_length=2000)
    decision_ids: list[str] | None = None

    @field_validator("query")
    @classmethod
    def _clean_query(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if len(cleaned) < 2:
            raise ValueError("Query must contain at least 2 non-whitespace characters.")
        return cleaned


class ReasoningRequirementsResponse(BaseModel):
    needs_rationale: bool
    needs_rejected_options: bool
    needs_dependency_traversal: bool
    traversal_depth: int
    needs_ownership_lookup: bool
    needs_timeline_chain: bool
    needs_semantic_chunks: bool
    needs_clarification: bool
    clarification_prompt: str | None
    routing_strategy: str
    explanation: str


class QueryRouteResponse(BaseModel):
    workspace_id: str
    intent: str
    spec_intent_code: str
    confidence: float
    normalized_query: str
    entities: list[str]
    decision_ids: list[str]
    time_references: list[str]
    required_retrieval_sources: list[str]
    reasoning_requirements: ReasoningRequirementsResponse | dict[str, Any]
    provider_name: str
    model_name: str
    router_version: str
    used_rule_fallback: bool
