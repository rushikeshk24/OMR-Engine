import sys
from pathlib import Path

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai import (
    AIProviderError,
    RegistryQueryRouterProvider,
    build_chat_provider,
)
from app.core.config import get_settings
from app.models.decision import Decision
from app.models.governance import AuditLog
from app.models.workspace import Workspace
from app.schemas.query_router import QueryRouteResponse, ReasoningRequirementsResponse

logger = structlog.get_logger(__name__)


def _ensure_agents_importable() -> None:
    try:
        import agents.query_router  # noqa: F401
    except ModuleNotFoundError:
        repo_root = Path(__file__).resolve().parents[3]
        if str(repo_root) not in sys.path:
            sys.path.insert(0, str(repo_root))


_ensure_agents_importable()

from agents.ollama import resolve_ollama_model  # noqa: E402
from agents.query_router import (  # noqa: E402
    AnthropicQueryRouterProvider,
    BaseQueryRouterProvider,
    OllamaQueryRouterProvider,
    QueryRouterAgent,
    QueryRouterConfig,
    QueryRouterCredentialsError,
    QueryRouterOutputError,
    QueryRouterProviderError,
    RuleBasedQueryRouterProvider,
)


class QueryRouterNotFoundError(LookupError):
    """Raised when a workspace cannot be found for query routing."""


def build_default_query_router_provider() -> BaseQueryRouterProvider:
    settings = get_settings()
    provider_name = settings.query_router_provider.strip().lower()
    if provider_name == "rule_based":
        return RuleBasedQueryRouterProvider()
    if provider_name == "ollama":
        return OllamaQueryRouterProvider(
            base_url=settings.ollama_base_url,
            model_name=resolve_ollama_model(settings.query_router_model, settings.ollama_model),
            max_retries=settings.query_router_max_retries,
            timeout_seconds=settings.ollama_timeout_seconds,
        )
    if provider_name == "anthropic":
        return AnthropicQueryRouterProvider(
            api_key=settings.anthropic_api_key,
            model_name=settings.query_router_model,
            max_retries=settings.query_router_max_retries,
        )
    try:
        chat = build_chat_provider(capability="query_routing", settings=settings)
    except AIProviderError as exc:
        from app.ai.agent_bridges import _map_to_agent_error

        raise _map_to_agent_error(exc, kind="query_router") from exc
    return RegistryQueryRouterProvider(
        chat,
        max_retries=settings.query_router_max_retries,
    )


_ORIG_BUILD_DEFAULT_QUERY_ROUTER_PROVIDER = build_default_query_router_provider


class QueryRouterService:
    """Routes workspace queries safely and enriches identifiable workspace Decision IDs."""

    @staticmethod
    def _resolve_workspace_decision_ids(
        db: Session,
        *,
        workspace_id: str,
        explicit_ids: list[str],
        entities: list[str],
    ) -> list[str]:
        """Ground identifiable Decision IDs strictly within `workspace_id`; never invent IDs."""
        resolved: list[str] = []
        seen: set[str] = set()

        candidate_ids = [did.strip() for did in explicit_ids if did and did.strip()]
        if candidate_ids:
            verified = list(
                db.scalars(
                    select(Decision.id).where(
                        Decision.workspace_id == workspace_id,
                        Decision.id.in_(candidate_ids),
                    )
                ).all()
            )
            for did in verified:
                if did not in seen:
                    seen.add(did)
                    resolved.append(did)

        if entities:
            ws_decisions = list(
                db.execute(
                    select(Decision.id, Decision.title, Decision.tags).where(
                        Decision.workspace_id == workspace_id
                    )
                ).all()
            )
            ent_lowers = [e.strip().lower() for e in entities if e and e.strip()]
            for dec_id, title, tags in ws_decisions:
                if dec_id in seen:
                    continue
                title_l = (title or "").lower()
                tag_lowers = [str(t).lower() for t in (tags or [])]
                if any(
                    (e in title_l or any(e == tl or e in tl for tl in tag_lowers))
                    for e in ent_lowers
                ):
                    seen.add(dec_id)
                    resolved.append(dec_id)

        return resolved

    @classmethod
    def route_query(
        cls,
        db: Session,
        *,
        workspace_id: str,
        query: str,
        explicit_decision_ids: list[str] | None = None,
        actor_user_id: str | None = None,
        provider: BaseQueryRouterProvider | None = None,
        allow_rule_fallback: bool | None = None,
        confidence_threshold: float | None = None,
        requested_provider: str | None = None,
        requested_model: str | None = None,
    ) -> QueryRouteResponse:
        workspace = db.get(Workspace, workspace_id)
        if workspace is None:
            raise QueryRouterNotFoundError(f"Workspace '{workspace_id}' not found")

        settings = get_settings()
        if provider is not None:
            resolved_provider = provider
        elif build_default_query_router_provider is not _ORIG_BUILD_DEFAULT_QUERY_ROUTER_PROVIDER:
            resolved_provider = build_default_query_router_provider()
        elif settings.query_router_provider.strip().lower() == "rule_based" and not (
            requested_provider or requested_model
        ):
            resolved_provider = RuleBasedQueryRouterProvider()
        else:
            chat = build_chat_provider(
                db=db,
                workspace_id=workspace_id,
                capability="query_routing",
                user_id=actor_user_id,
                requested_provider=requested_provider,
                requested_model=requested_model,
                settings=settings,
            )
            resolved_provider = RegistryQueryRouterProvider(
                chat,
                db=db,
                workspace_id=workspace_id,
                user_id=actor_user_id,
                max_retries=settings.query_router_max_retries,
            )
        cfg = QueryRouterConfig(
            router_version=settings.query_router_version,
            provider_name=resolved_provider.provider_name,
            model_name=resolved_provider.model_name,
            confidence_threshold=(
                confidence_threshold
                if confidence_threshold is not None
                else settings.query_router_confidence_threshold
            ),
            allow_rule_fallback=(
                allow_rule_fallback
                if allow_rule_fallback is not None
                else settings.query_router_allow_rule_fallback
            ),
            max_retries=settings.query_router_max_retries,
        )

        agent = QueryRouterAgent(provider=resolved_provider, config=cfg)
        plan = agent.route(query)

        grounded_ids: list[str] = []
        if plan.intent != "unsupported":
            grounded_ids = cls._resolve_workspace_decision_ids(
                db,
                workspace_id=workspace_id,
                explicit_ids=[*plan.decision_ids, *(explicit_decision_ids or [])],
                entities=plan.entities,
            )

        db.add(
            AuditLog(
                workspace_id=workspace_id,
                actor_user_id=actor_user_id,
                action="query.routed",
                resource_type="query_router",
                resource_id=None,
                details={
                    "intent": plan.intent,
                    "spec_intent_code": plan.spec_intent_code,
                    "confidence": plan.confidence,
                    "required_retrieval_sources": list(plan.required_retrieval_sources),
                    "entity_count": len(plan.entities),
                    "decision_id_count": len(grounded_ids),
                    "used_rule_fallback": plan.used_rule_fallback,
                    "provider_name": plan.provider_name,
                },
            )
        )
        db.commit()

        logger.info(
            "query_routed",
            workspace_id=workspace_id,
            intent=plan.intent,
            spec_intent_code=plan.spec_intent_code,
            confidence=plan.confidence,
            sources=list(plan.required_retrieval_sources),
            used_rule_fallback=plan.used_rule_fallback,
        )

        return QueryRouteResponse(
            workspace_id=workspace_id,
            intent=plan.intent,
            spec_intent_code=plan.spec_intent_code,
            confidence=plan.confidence,
            normalized_query=plan.normalized_query,
            entities=plan.entities,
            decision_ids=grounded_ids,
            time_references=plan.time_references,
            required_retrieval_sources=list(plan.required_retrieval_sources),
            reasoning_requirements=ReasoningRequirementsResponse(
                **plan.reasoning_requirements.model_dump()
            ),
            provider_name=plan.provider_name,
            model_name=plan.model_name,
            router_version=plan.router_version,
            used_rule_fallback=plan.used_rule_fallback,
        )


__all__ = [
    "QueryRouterCredentialsError",
    "QueryRouterNotFoundError",
    "QueryRouterOutputError",
    "QueryRouterProviderError",
    "QueryRouterService",
]
