"""Query Intent Router Agent mapping natural-language questions to GraphRAG retrieval plans."""

from __future__ import annotations

from pydantic import ValidationError

from agents.query_router.config import QueryRouterConfig
from agents.query_router.provider import (
    BaseQueryRouterProvider,
    QueryRouterCredentialsError,
    QueryRouterOutputError,
    RuleBasedQueryRouterProvider,
)
from agents.query_router.schemas import (
    QueryIntentType,
    QueryRoutingPlan,
    RawProviderRoutePayload,
    ReasoningRequirements,
    RetrievalSourceType,
    SpecIntentCode,
)

_SPEC_CODE_MAP: dict[QueryIntentType, SpecIntentCode] = {
    "why": "WHY_DECISION",
    "impact": "IMPACT",
    "who": "WHO_WHEN",
    "when": "WHO_WHEN",
    "history": "HISTORY",
    "general": "GENERAL",
    "ambiguous": "AMBIGUOUS",
    "unsupported": "UNSUPPORTED",
}


class QueryRouterAgent:
    """Routes user questions into validated intents, entities, and retrieval sources."""

    def __init__(
        self,
        *,
        provider: BaseQueryRouterProvider,
        config: QueryRouterConfig | None = None,
    ) -> None:
        self.provider = provider
        self.config = config or QueryRouterConfig(
            provider_name=provider.provider_name,
            model_name=provider.model_name,
        )

    def _build_requirements(
        self,
        *,
        intent: QueryIntentType,
        explanation: str,
        clarification_prompt: str | None,
    ) -> tuple[list[RetrievalSourceType], ReasoningRequirements]:
        if intent == "why":
            return (
                ["graph", "vector"],
                ReasoningRequirements(
                    needs_rationale=True,
                    needs_rejected_options=True,
                    needs_semantic_chunks=True,
                    routing_strategy="Cypher for Decision rationale, rejected options, and SUPPORTED_BY evidence; ChromaDB semantic chunks filtered by decision_ids.",
                    explanation=explanation or "Why query requires causal decision graph and supporting semantic chunks.",
                ),
            )
        if intent == "impact":
            return (
                ["graph"],
                ReasoningRequirements(
                    needs_dependency_traversal=True,
                    traversal_depth=self.config.default_impact_depth,
                    routing_strategy="Neo4j graph traversal along DEPENDS_ON and ABOUT edges to depth N.",
                    explanation=explanation or "Impact query requires Neo4j dependency traversal.",
                ),
            )
        if intent in {"who", "when"}:
            return (
                ["graph"],
                ReasoningRequirements(
                    needs_ownership_lookup=True,
                    routing_strategy="Neo4j Cypher lookup for Person-[:MADE]->Decision and decided_at timestamp.",
                    explanation=explanation or "Attribution/timing query maps directly to Neo4j graph metadata.",
                ),
            )
        if intent == "history":
            return (
                ["graph", "vector"],
                ReasoningRequirements(
                    needs_timeline_chain=True,
                    needs_semantic_chunks=True,
                    traversal_depth=self.config.default_impact_depth,
                    routing_strategy="Follow Neo4j SUPERSEDES chain ordered by date plus chronological ChromaDB context.",
                    explanation=explanation or "History query traces supersession edges and supporting evidence chronologically.",
                ),
            )
        if intent == "general":
            return (
                ["vector"],
                ReasoningRequirements(
                    needs_semantic_chunks=True,
                    routing_strategy="Hybrid ChromaDB semantic vector search with workspace and ACL metadata filters.",
                    explanation=explanation or "General organizational discussion lookup uses semantic vector retrieval.",
                ),
            )
        if intent == "ambiguous":
            return (
                ["vector"],
                ReasoningRequirements(
                    needs_semantic_chunks=True,
                    needs_clarification=True,
                    clarification_prompt=clarification_prompt
                    or "Could you clarify the target vendor, feature, decision, or question focus (why, impact, who, when, history)?",
                    routing_strategy="Request user clarification alongside optional broad semantic context.",
                    explanation=explanation or "Query confidence fell below routing threshold or had competing intents.",
                ),
            )
        return (
            [],
            ReasoningRequirements(
                routing_strategy="Reject unsupported request safely without querying organizational memory.",
                explanation=explanation or "Query falls outside OrgMind's organizational memory scope.",
            ),
        )

    def route(self, query: str) -> QueryRoutingPlan:
        cleaned_query = " ".join((query or "").split())
        if len(cleaned_query) < self.config.min_query_length:
            raise ValueError(
                f"Query must be at least {self.config.min_query_length} characters long."
            )
        if len(cleaned_query) > self.config.max_query_length:
            raise ValueError(
                f"Query exceeds maximum allowed length of {self.config.max_query_length} characters."
            )

        used_fallback = False
        active_provider = self.provider
        try:
            raw_dict = active_provider.route_raw(query=cleaned_query)
        except QueryRouterCredentialsError:
            if not self.config.allow_rule_fallback:
                raise
            fallback_provider = RuleBasedQueryRouterProvider()
            active_provider = fallback_provider
            used_fallback = True
            raw_dict = fallback_provider.route_raw(query=cleaned_query)

        try:
            parsed = RawProviderRoutePayload.model_validate(raw_dict)
        except ValidationError as exc:
            raise QueryRouterOutputError(
                f"Query router payload failed schema validation: {exc}"
            ) from exc

        final_intent: QueryIntentType = parsed.intent
        clarification = parsed.clarification_prompt

        if (
            final_intent not in {"ambiguous", "unsupported"}
            and parsed.confidence < self.config.confidence_threshold
        ):
            final_intent = "ambiguous"
            if not clarification:
                clarification = (
                    "Query intent confidence was below threshold; please clarify whether you are "
                    "asking why a choice was made, its impact, who approved it, when it happened, or its history."
                )

        retrieval_sources, requirements = self._build_requirements(
            intent=final_intent,
            explanation=parsed.explanation,
            clarification_prompt=clarification,
        )

        # Preserve only entities that actually appear in the normalized query (case-insensitive)
        # to guard against hallucinated entities, while keeping explicit time references & IDs cleanly checked.
        q_lower = cleaned_query.lower()
        grounded_entities = [e for e in parsed.entities if e.strip().lower() in q_lower]
        grounded_decision_ids = [d for d in parsed.decision_ids if d.strip().lower() in q_lower]

        return QueryRoutingPlan(
            intent=final_intent,
            spec_intent_code=_SPEC_CODE_MAP[final_intent],
            confidence=parsed.confidence,
            normalized_query=cleaned_query,
            entities=grounded_entities,
            decision_ids=grounded_decision_ids,
            time_references=parsed.time_references,
            required_retrieval_sources=retrieval_sources,
            reasoning_requirements=requirements,
            provider_name=active_provider.provider_name,
            model_name=active_provider.model_name,
            router_version=self.config.router_version,
            used_rule_fallback=used_fallback,
        )
