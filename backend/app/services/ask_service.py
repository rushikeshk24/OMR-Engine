import sys
import time
from pathlib import Path
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.chroma_client import get_or_create_org_chunks_collection
from app.db.neo4j_client import get_neo4j_driver
from app.models.decision import Decision
from app.models.governance import AuditLog, QueryLog
from app.models.workspace import User, Workspace
from app.schemas.ask import (
    AskClaimLinkResponse,
    AskEvidenceItemResponse,
    AskResponse,
)
from app.services.embedder_service import (
    EmbeddingCredentialsError,
    EmbeddingDimensionError,
    EmbeddingProviderError,
    build_default_embedding_provider,
)
from app.services.query_router_service import (
    QueryRouterCredentialsError,
    QueryRouterOutputError,
    QueryRouterProviderError,
    QueryRouterService,
)

logger = structlog.get_logger(__name__)


def _ensure_agents_importable() -> None:
    for mod in ("agents.retrieval", "agents.query_router", "agents.graph_builder", "agents.embedder"):
        try:
            __import__(mod)
        except ModuleNotFoundError:
            repo_root = Path(__file__).resolve().parents[3]
            if str(repo_root) not in sys.path:
                sys.path.insert(0, str(repo_root))
            break


_ensure_agents_importable()

from agents.embedder import ChromaVectorRepository  # noqa: E402
from agents.graph_builder import Neo4jGraphRepository  # noqa: E402
from agents.query_router import (  # noqa: E402
    BaseQueryRouterProvider,
    QueryRoutingPlan,
    ReasoningRequirements,
)
from agents.retrieval import (  # noqa: E402
    AnswerSynthesisCredentialsError,
    AnswerSynthesisError,
    AnswerSynthesisOutputError,
    AnswerSynthesizer,
    AnthropicAnswerProvider,
    BaseAnswerProvider,
    ContextBuilder,
    HybridRetriever,
    RetrievalConfig,
    RetrievalUnavailableError,
    WorkspaceGraphRetriever,
    WorkspaceVectorRetriever,
)


class AskNotFoundError(LookupError):
    """Raised when a workspace cannot be found during /ask."""


def build_default_answer_provider() -> BaseAnswerProvider:
    settings = get_settings()
    if settings.answer_provider.strip().lower() != "anthropic":
        raise AnswerSynthesisError(
            f"Unsupported answer_provider '{settings.answer_provider}'. Expected 'anthropic'."
        )
    return AnthropicAnswerProvider(
        api_key=settings.anthropic_api_key,
        model_name=settings.answer_model,
        max_retries=settings.answer_max_retries,
    )


class AskService:
    """Orchestrates Query Routing -> Hybrid GraphRAG Retrieval -> Context -> Answer Synthesis."""

    @staticmethod
    def resolve_effective_acl_scope(
        *,
        workspace: Workspace,
        user: User | None,
        requested_scope: list[str] | None,
    ) -> set[str] | None:
        """Compute ACL filter passed to ChromaVectorRepository to block unauthorized sources."""
        if requested_scope is not None:
            return {s.strip() for s in requested_scope if s and s.strip()}
        if workspace.mirror_source_permissions and user is not None:
            role_name = user.role.name if user.role else "Viewer"
            if role_name != "Admin":
                # Without explicit granted channel scopes, non-admins see workspace-public sources only
                return set()
        return None

    @classmethod
    def answer_question(
        cls,
        db: Session,
        *,
        workspace_id: str,
        user: User | None,
        query: str,
        explicit_decision_ids: list[str] | None = None,
        allowed_access_scope: list[str] | None = None,
        top_k: int | None = None,
        router_provider: BaseQueryRouterProvider | None = None,
        embedding_provider: Any = None,
        answer_provider: BaseAnswerProvider | None = None,
        neo4j_driver: Any = None,
        chroma_collection: Any = None,
        allow_rule_router_fallback: bool | None = None,
    ) -> AskResponse:
        start_perf = time.perf_counter()
        workspace = db.get(Workspace, workspace_id)
        if workspace is None:
            raise AskNotFoundError(f"Workspace '{workspace_id}' not found")

        effective_scope = cls.resolve_effective_acl_scope(
            workspace=workspace, user=user, requested_scope=allowed_access_scope
        )

        # 1. Route query using QueryRouterService
        route_resp = QueryRouterService.route_query(
            db,
            workspace_id=workspace_id,
            query=query,
            explicit_decision_ids=explicit_decision_ids,
            actor_user_id=user.id if user else None,
            provider=router_provider,
            allow_rule_fallback=allow_rule_router_fallback,
        )
        req_obj = (
            route_resp.reasoning_requirements
            if isinstance(route_resp.reasoning_requirements, dict)
            else route_resp.reasoning_requirements.model_dump()
        )
        plan = QueryRoutingPlan(
            intent=route_resp.intent,  # type: ignore[arg-type]
            spec_intent_code=route_resp.spec_intent_code,  # type: ignore[arg-type]
            confidence=route_resp.confidence,
            normalized_query=route_resp.normalized_query,
            entities=route_resp.entities,
            decision_ids=route_resp.decision_ids,
            time_references=route_resp.time_references,
            required_retrieval_sources=route_resp.required_retrieval_sources,  # type: ignore[arg-type]
            reasoning_requirements=ReasoningRequirements(**req_obj),
            provider_name=route_resp.provider_name,
            model_name=route_resp.model_name,
            router_version=route_resp.router_version,
            used_rule_fallback=route_resp.used_rule_fallback,
        )

        # 2. Configure retrievers cleanly (never fabricate production embeddings!)
        settings = get_settings()
        ret_cfg = RetrievalConfig(
            vector_top_k=top_k if top_k is not None else settings.retrieval_vector_top_k,
            vector_similarity_threshold=settings.retrieval_similarity_threshold,
            max_context_tokens=settings.retrieval_max_context_tokens,
            answer_provider=settings.answer_provider,
            answer_model=settings.answer_model,
            answer_max_retries=settings.answer_max_retries,
        )

        graph_ret = None
        if "graph" in plan.required_retrieval_sources:
            graph_repo = Neo4jGraphRepository(driver=neo4j_driver or get_neo4j_driver())
            graph_ret = WorkspaceGraphRetriever(repository=graph_repo, config=ret_cfg)

        vector_ret = None
        if "vector" in plan.required_retrieval_sources:
            resolved_emb_provider = embedding_provider or build_default_embedding_provider()
            chroma_repo = ChromaVectorRepository(
                collection=chroma_collection or get_or_create_org_chunks_collection()
            )
            vector_ret = WorkspaceVectorRetriever(
                repository=chroma_repo,
                embedding_provider=resolved_emb_provider,
                config=ret_cfg,
            )

        hybrid = HybridRetriever(
            graph_retriever=graph_ret,
            vector_retriever=vector_ret,
            config=ret_cfg,
        )
        retrieval_res = hybrid.retrieve(
            workspace_id=workspace_id,
            plan=plan,
            allowed_access_scope=effective_scope,
        )

        # 3. Enrich retrieved Decisions with PostgreSQL rationale strings (scoped to workspace)
        rationales_by_dec: dict[str, list[str]] = {}
        if retrieval_res.decisions:
            dec_ids = [d.decision_id for d in retrieval_res.decisions]
            pg_decs = list(
                db.execute(
                    select(Decision.id, Decision.rationale).where(
                        Decision.workspace_id == workspace_id,
                        Decision.id.in_(dec_ids),
                    )
                ).all()
            )
            rationales_by_dec = {did: list(rat or []) for did, rat in pg_decs}

        # 4. Build token-bounded ContextBundle
        bundle = ContextBuilder(config=ret_cfg).build(
            workspace_id=workspace_id,
            retrieval=retrieval_res,
            decision_rationales=rationales_by_dec,
            allowed_access_scope=effective_scope,
        )

        # 5. Synthesize grounded answer (short-circuits on insufficient evidence before LLM call)
        resolved_ans_provider = answer_provider or build_default_answer_provider()
        synthesized = AnswerSynthesizer(
            provider=resolved_ans_provider, config=ret_cfg
        ).synthesize(
            plan=plan,
            retrieval=retrieval_res,
            context=bundle,
        )

        latency_ms = int((time.perf_counter() - start_perf) * 1000.0)
        qlog = QueryLog(
            workspace_id=workspace_id,
            user_id=user.id if user else None,
            question=plan.normalized_query,
            intent=synthesized.intent,
            confidence=synthesized.confidence,
            latency_ms=latency_ms,
        )
        db.add(qlog)
        db.flush()

        db.add(
            AuditLog(
                workspace_id=workspace_id,
                actor_user_id=user.id if user else None,
                action="query.answered",
                resource_type="query_answer",
                resource_id=qlog.id,
                details={
                    "intent": synthesized.intent,
                    "confidence": synthesized.confidence,
                    "insufficient_evidence": synthesized.insufficient_evidence,
                    "sources_queried": retrieval_res.sources_queried,
                    "partial_failures": retrieval_res.partial_failures,
                    "evidence_count": len(synthesized.evidence),
                    "latency_ms": latency_ms,
                },
            )
        )
        db.commit()

        logger.info(
            "query_answered",
            workspace_id=workspace_id,
            query_id=qlog.id,
            intent=synthesized.intent,
            confidence=synthesized.confidence,
            insufficient_evidence=synthesized.insufficient_evidence,
            sources_queried=retrieval_res.sources_queried,
            partial_failures=retrieval_res.partial_failures,
            latency_ms=latency_ms,
        )

        return AskResponse(
            workspace_id=workspace_id,
            query_id=qlog.id,
            answer=synthesized.answer,
            intent=synthesized.intent,
            spec_intent_code=plan.spec_intent_code,
            confidence=synthesized.confidence,
            key_findings=synthesized.key_findings,
            supporting_decisions=synthesized.supporting_decisions,
            evidence=[
                AskEvidenceItemResponse(**ev.model_dump()) for ev in synthesized.evidence
            ],
            claim_links=[
                AskClaimLinkResponse(**cl.model_dump()) for cl in synthesized.claim_links
            ],
            sources=synthesized.sources,
            limitations=synthesized.limitations,
            insufficient_evidence=synthesized.insufficient_evidence,
            citation_verification_status=synthesized.citation_verification_status,
            required_retrieval_sources=list(plan.required_retrieval_sources),
            sources_queried=retrieval_res.sources_queried,
            partial_failures=retrieval_res.partial_failures,
            provider_name=synthesized.provider_name,
            model_name=synthesized.model_name,
            latency_ms=latency_ms,
        )


__all__ = [
    "AnswerSynthesisCredentialsError",
    "AnswerSynthesisError",
    "AnswerSynthesisOutputError",
    "AskNotFoundError",
    "AskService",
    "EmbeddingCredentialsError",
    "EmbeddingDimensionError",
    "EmbeddingProviderError",
    "QueryRouterCredentialsError",
    "QueryRouterOutputError",
    "QueryRouterProviderError",
    "RetrievalUnavailableError",
]
