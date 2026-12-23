import json
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai import (
    AIProviderError,
    MissingCredentials,
    RegistryAnswerProvider,
    RegistryEmbeddingProvider,
    RegistrySemanticVerifierProvider,
    build_chat_provider,
    build_embedding_provider_from_registry,
    infer_embedding_dimensions,
    load_workspace_ai_settings,
    resolve_capability_selection,
)
from app.core.config import get_settings
from app.db.chroma_client import get_or_create_org_chunks_collection, resolve_chroma_collection_name
from app.db.neo4j_client import get_neo4j_driver
from app.models.decision import Decision
from app.models.governance import AuditLog, QueryLog
from app.models.ingestion import CleanItem, RawItem
from app.models.workspace import User, Workspace
from app.schemas.ask import (
    AskClaimLinkResponse,
    AskClaimVerificationResponse,
    AskEvidenceItemResponse,
    AskResponse,
    AskVerificationSummaryResponse,
)
from app.security.acl import (
    AclUserContext,
    can_view_decision,
    can_view_evidence,
    load_clean_acl_map,
    resolve_user_acl,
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
    for mod in (
        "agents.citation_verifier",
        "agents.retrieval",
        "agents.query_router",
        "agents.graph_builder",
        "agents.embedder",
    ):
        try:
            __import__(mod)
        except ModuleNotFoundError:
            repo_root = Path(__file__).resolve().parents[3]
            if str(repo_root) not in sys.path:
                sys.path.insert(0, str(repo_root))
            break


_ensure_agents_importable()

from agents.citation_verifier import (  # noqa: E402
    AnthropicSemanticVerifierProvider,
    BaseSemanticVerifierProvider,
    CitationVerifierAgent,
    CitationVerifierConfig,
    ClaimVerificationInput,
    OllamaSemanticVerifierProvider,
    SourceRecordSnapshot,
)
from agents.citation_verifier import (  # noqa: E402
    CitationVerifierCredentialsError as CitationVerifierCredentialsError,
)
from agents.citation_verifier import (  # noqa: E402
    CitationVerifierOutputError as CitationVerifierOutputError,
)
from agents.citation_verifier import (  # noqa: E402
    CitationVerifierProviderError as CitationVerifierProviderError,
)
from agents.embedder import ChromaVectorRepository  # noqa: E402
from agents.graph_builder import Neo4jGraphRepository  # noqa: E402
from agents.ollama import resolve_ollama_model  # noqa: E402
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
    OllamaAnswerProvider,
    RetrievalConfig,
    RetrievalUnavailableError,
    WorkspaceGraphRetriever,
    WorkspaceVectorRetriever,
)


class AskNotFoundError(LookupError):
    """Raised when a workspace cannot be found during /ask."""


class AskStreamCancelledError(RuntimeError):
    """Raised internally when a streaming client disconnects mid-pipeline."""


def format_sse_event(event: str, data: Any) -> str:
    """Serialize an event name and JSON-compatible payload as a compliant SSE frame."""
    payload = data if isinstance(data, str) else json.dumps(data, default=str)
    lines = [f"event: {event}"]
    for ln in payload.splitlines() or [""]:
        lines.append(f"data: {ln}")
    return "\n".join(lines) + "\n\n"


def _confidence_label(score: float) -> str:
    if score >= 0.75:
        return "High"
    if score >= 0.45:
        return "Medium"
    return "Low"


def _build_reasoning_chain(
    *,
    plan: QueryRoutingPlan,
    bundle: Any,
    synthesized: Any,
) -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = [
        {
            "step": 1,
            "label": "Intent & Retrieval",
            "summary": (
                f"Classified intent as '{plan.intent}' ({plan.spec_intent_code}); "
                f"retrieved {len(bundle.decisions_included)} decisions and "
                f"{len(bundle.chunks_included)} document chunks."
            ),
        }
    ]
    if synthesized.supporting_decisions or synthesized.key_findings:
        dec_titles = [d.get("title") or d.get("decision_id") for d in synthesized.supporting_decisions[:3]]
        summary_txt = "; ".join(synthesized.key_findings[:2]) or ", ".join(str(t) for t in dec_titles)
        steps.append(
            {
                "step": 2,
                "label": "Evidence & Trade-offs",
                "summary": summary_txt or "Consolidated supporting organizational decisions.",
            }
        )
    if synthesized.limitations:
        steps.append(
            {
                "step": len(steps) + 1,
                "label": "Caveats & Coverage",
                "summary": "; ".join(synthesized.limitations[:2]),
            }
        )
    steps.append(
        {
            "step": len(steps) + 1,
            "label": "Citation Verification",
            "summary": "Cross-checking synthesized claims against exact workspace source spans.",
        }
    )
    return steps


def build_default_answer_provider() -> BaseAnswerProvider:
    settings = get_settings()
    provider_name = settings.answer_provider.strip().lower()
    if provider_name == "ollama":
        return OllamaAnswerProvider(
            base_url=settings.ollama_base_url,
            model_name=resolve_ollama_model(settings.answer_model, settings.ollama_model),
            max_retries=settings.answer_max_retries,
            timeout_seconds=max(90.0, settings.ollama_timeout_seconds),
        )
    if provider_name == "anthropic":
        return AnthropicAnswerProvider(
            api_key=settings.anthropic_api_key,
            model_name=settings.answer_model,
            max_retries=settings.answer_max_retries,
        )
    try:
        chat = build_chat_provider(capability="answer_synthesis", settings=settings)
    except AIProviderError as exc:
        from app.ai.agent_bridges import _map_to_agent_error

        raise _map_to_agent_error(exc, kind="answer") from exc
    return RegistryAnswerProvider(chat, max_retries=settings.answer_max_retries)


def build_default_verifier_provider() -> BaseSemanticVerifierProvider:
    settings = get_settings()
    provider_name = settings.citation_verifier_provider.strip().lower()
    if provider_name == "ollama":
        return OllamaSemanticVerifierProvider(
            base_url=settings.ollama_base_url,
            model_name=resolve_ollama_model(
                settings.citation_verifier_model, settings.ollama_model
            ),
            max_retries=settings.citation_verifier_max_retries,
            timeout_seconds=settings.ollama_timeout_seconds,
        )
    if provider_name == "anthropic":
        return AnthropicSemanticVerifierProvider(
            api_key=settings.anthropic_api_key,
            model_name=settings.citation_verifier_model,
            max_retries=settings.citation_verifier_max_retries,
        )
    try:
        chat = build_chat_provider(capability="citation_verification", settings=settings)
    except AIProviderError as exc:
        from app.ai.agent_bridges import _map_to_agent_error

        raise _map_to_agent_error(exc, kind="verifier") from exc
    return RegistrySemanticVerifierProvider(
        chat, max_retries=settings.citation_verifier_max_retries
    )


_ORIG_BUILD_DEFAULT_ANSWER_PROVIDER = build_default_answer_provider
_ORIG_BUILD_DEFAULT_VERIFIER_PROVIDER = build_default_verifier_provider
_ORIG_BUILD_DEFAULT_EMBEDDING_PROVIDER = build_default_embedding_provider
_ORIG_GET_OR_CREATE_COLLECTION = get_or_create_org_chunks_collection


class AskService:
    """Orchestrates Query Routing -> Hybrid Retrieval -> Context -> Synthesis -> Citation Verifier."""

    @staticmethod
    def _load_source_snapshots(
        db: Session,
        *,
        workspace_id: str,
        source_ids: set[str],
        effective_scope: set[str] | None,
        user_acl: AclUserContext | None = None,
    ) -> dict[str, SourceRecordSnapshot]:
        """Load workspace-isolated, ACL-checked CleanItem/RawItem snapshots without mutating records."""
        if not source_ids:
            return {}

        rows = db.execute(
            select(CleanItem, RawItem)
            .outerjoin(
                RawItem,
                (CleanItem.raw_item_id == RawItem.id)
                & (RawItem.workspace_id == workspace_id),
            )
            .where(
                CleanItem.workspace_id == workspace_id,
                CleanItem.source_id.in_(sorted(source_ids)),
            )
        ).all()

        snapshots: dict[str, SourceRecordSnapshot] = {}
        for clean_row, raw_row in rows:
            item_scope = [str(s) for s in (clean_row.access_scope or []) if s]
            acl_val = clean_row.acl_scope or item_scope
            if user_acl is not None:
                if not can_view_evidence(user_acl, acl_val, workspace_id=workspace_id):
                    continue
            elif effective_scope is not None and item_scope:
                if not (set(item_scope) & effective_scope):
                    # Unauthorized per ACL: never expose source text
                    continue
            snapshots[clean_row.source_id] = SourceRecordSnapshot(
                workspace_id=clean_row.workspace_id,
                source=clean_row.source,
                source_id=clean_row.source_id,
                cleaned_text=clean_row.cleaned_text,
                raw_text=raw_row.raw_text if raw_row is not None else None,
                offset_map=list(clean_row.offset_map or []),
                access_scope=item_scope,
                available=True,
            )
        return snapshots

    @staticmethod
    def resolve_effective_acl_scope(
        *,
        workspace: Workspace,
        user: User | None,
        requested_scope: list[str] | None,
    ) -> set[str] | None:
        """Preserve explicit legacy scope requests without any Admin super-reader bypass."""
        del workspace, user
        if requested_scope is not None:
            return {s.strip() for s in requested_scope if s and s.strip()}
        return None

    @classmethod
    def validate_stream_prerequisites(
        cls,
        db: Session,
        *,
        workspace_id: str,
        user: User | None = None,
        requested_provider: str | None = None,
        requested_model: str | None = None,
        router_provider: BaseQueryRouterProvider | None = None,
        allow_rule_router_fallback: bool | None = None,
    ) -> None:
        """Validate workspace existence and required router credentials before opening SSE stream."""
        del cls
        if db.get(Workspace, workspace_id) is None:
            raise AskNotFoundError(f"Workspace '{workspace_id}' not found")
        if router_provider is None:
            settings = get_settings()
            allow_fb = (
                allow_rule_router_fallback
                if allow_rule_router_fallback is not None
                else settings.query_router_allow_rule_fallback
            )
            ws_ai = load_workspace_ai_settings(db, workspace_id)
            if ws_ai is not None or requested_provider or requested_model:
                if not allow_fb:
                    build_chat_provider(
                        db=db,
                        workspace_id=workspace_id,
                        capability="query_routing",
                        user_id=user.id if user else None,
                        requested_provider=requested_provider,
                        requested_model=requested_model,
                        settings=settings,
                    )
                return
            router_provider_name = settings.query_router_provider.strip().lower()
            if (
                router_provider_name == "anthropic"
                and not settings.anthropic_api_key.strip()
                and not allow_fb
            ):
                raise QueryRouterCredentialsError(
                    "Missing ANTHROPIC_API_KEY. Set ANTHROPIC_API_KEY in .env (see .env.example) "
                    "to run query routing with Claude."
                )
            if (
                router_provider_name == "ollama"
                and not settings.ollama_base_url.strip()
                and not allow_fb
            ):
                raise QueryRouterCredentialsError(
                    "Missing OLLAMA_BASE_URL. Set OLLAMA_BASE_URL in .env to run query routing with Ollama."
                )
            if router_provider_name in {"openai", "gemini"} and not allow_fb:
                build_chat_provider(
                    db=db,
                    workspace_id=workspace_id,
                    capability="query_routing",
                    user_id=user.id if user else None,
                    settings=settings,
                )

    @classmethod
    def _execute_pipeline(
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
        verifier_provider: BaseSemanticVerifierProvider | None = None,
        neo4j_driver: Any = None,
        chroma_collection: Any = None,
        allow_rule_router_fallback: bool | None = None,
        explicit_claims: list[ClaimVerificationInput] | None = None,
        requested_provider: str | None = None,
        requested_model: str | None = None,
        emit: Callable[[str, Any], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> AskResponse:
        def _check_cancelled() -> None:
            if cancel_event is not None and cancel_event.is_set():
                raise AskStreamCancelledError("Ask request was cancelled by client disconnect.")

        def _emit(event_name: str, payload: Any) -> None:
            _check_cancelled()
            if emit is not None:
                emit(event_name, payload)

        start_perf = time.perf_counter()
        workspace = db.get(Workspace, workspace_id)
        if workspace is None:
            raise AskNotFoundError(f"Workspace '{workspace_id}' not found")

        effective_scope = cls.resolve_effective_acl_scope(
            workspace=workspace, user=user, requested_scope=allowed_access_scope
        )
        user_acl = (
            resolve_user_acl(db, user, explicit_legacy_scope=effective_scope)
            if user is not None
            else AclUserContext(
                user_id="",
                workspace_id=workspace_id,
                legacy_scopes=frozenset(effective_scope) if effective_scope is not None else None,
            )
        )

        # 1. Route query using QueryRouterService
        _emit("stage", {"stage": "routing", "status": "started"})
        route_resp = QueryRouterService.route_query(
            db,
            workspace_id=workspace_id,
            query=query,
            explicit_decision_ids=explicit_decision_ids,
            actor_user_id=user.id if user else None,
            provider=router_provider,
            allow_rule_fallback=allow_rule_router_fallback,
            requested_provider=requested_provider,
            requested_model=requested_model,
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
        _emit(
            "stage",
            {
                "stage": "routing",
                "status": "completed",
                "intent": plan.intent,
                "spec_intent_code": plan.spec_intent_code,
                "required_retrieval_sources": list(plan.required_retrieval_sources),
            },
        )

        # 2. Configure retrievers cleanly & retrieve
        _emit("stage", {"stage": "retrieval", "status": "started"})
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
            if embedding_provider is not None:
                resolved_emb_provider = embedding_provider
            elif build_default_embedding_provider is not _ORIG_BUILD_DEFAULT_EMBEDDING_PROVIDER:
                resolved_emb_provider = build_default_embedding_provider()
            else:
                ws_ai_emb = load_workspace_ai_settings(db, workspace_id)
                if ws_ai_emb is None and settings.embedding_provider.strip().lower() == "voyage":
                    resolved_emb_provider = build_default_embedding_provider()
                else:
                    resolved_emb_provider = RegistryEmbeddingProvider(
                        build_embedding_provider_from_registry(
                            db=db, workspace_id=workspace_id, settings=settings
                        ),
                        db=db,
                        workspace_id=workspace_id,
                        user_id=user.id if user else None,
                    )

            if chroma_collection is not None:
                target_col = chroma_collection
            elif get_or_create_org_chunks_collection is not _ORIG_GET_OR_CREATE_COLLECTION:
                target_col = get_or_create_org_chunks_collection()
            else:
                ws_ai_col = load_workspace_ai_settings(db, workspace_id)
                emb_p, emb_m = resolve_capability_selection(
                    db, workspace_id=workspace_id, capability="embeddings", settings=settings
                )
                emb_d = infer_embedding_dimensions(emb_p, emb_m, settings)
                col_name = (
                    (ws_ai_col.active_embedding_collection if ws_ai_col else None)
                    or resolve_chroma_collection_name(
                        settings, provider_name=emb_p, model_name=emb_m, dimensions=emb_d
                    )
                )
                target_col = get_or_create_org_chunks_collection(
                    collection_name=col_name,
                    provider_name=emb_p,
                    model_name=emb_m,
                    dimensions=emb_d,
                )
            chroma_repo = ChromaVectorRepository(collection=target_col)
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
            user_acl=user_acl,
            allowed_access_scope=effective_scope,
        )

        # 3. Authoritative SQL ACL check + PostgreSQL rationale enrichment BEFORE ContextBuilder / LLM
        rationales_by_dec: dict[str, list[str]] = {}
        pg_ev_by_dec: dict[str, list[dict[str, Any]]] = {}
        dec_ids = [d.decision_id for d in retrieval_res.decisions]
        if dec_ids:
            pg_decs = list(
                db.execute(
                    select(Decision.id, Decision.rationale, Decision.evidence).where(
                        Decision.workspace_id == workspace_id,
                        Decision.id.in_(dec_ids),
                    )
                ).all()
            )
            rationales_by_dec = {did: list(rat or []) for did, rat, _ in pg_decs}
            pg_ev_by_dec = {did: list(ev or []) for did, _, ev in pg_decs}

        all_ret_src_ids = (
            {ch.source_id for ch in retrieval_res.chunks if ch.source_id}
            | {
                ev.source_id
                for d in retrieval_res.decisions
                for ev in d.evidence_refs
                if ev.source_id
            }
            | {
                str(ev.get("source_id") or "")
                for evs in pg_ev_by_dec.values()
                for ev in evs
                if ev.get("source_id")
            }
        )
        clean_acl_map = load_clean_acl_map(
            db, workspace_id=workspace_id, source_ids=all_ret_src_ids
        )

        retrieval_res.chunks = [
            ch
            for ch in retrieval_res.chunks
            if can_view_evidence(
                user_acl,
                clean_acl_map.get(ch.source_id) or ch.acl_scope or ch.access_scope,
                workspace_id=workspace_id,
            )
        ]

        filtered_decisions = []
        for dec in retrieval_res.decisions:
            had_graph_refs = bool(dec.evidence_refs)
            dec.evidence_refs = [
                ev
                for ev in dec.evidence_refs
                if can_view_evidence(
                    user_acl,
                    clean_acl_map.get(ev.source_id) or ev.access_scope,
                    workspace_id=workspace_id,
                )
            ]
            pg_evs = pg_ev_by_dec.get(dec.decision_id)
            if pg_evs and not can_view_decision(
                user_acl, pg_evs, clean_acl_by_source=clean_acl_map
            ):
                continue
            if had_graph_refs and not dec.evidence_refs:
                continue
            filtered_decisions.append(dec)
        retrieval_res.decisions = filtered_decisions

        retrieval_res.evidence_items = [
            ev
            for ev in retrieval_res.evidence_items
            if can_view_evidence(
                user_acl,
                clean_acl_map.get(ev.source_id) or ev.access_scope,
                workspace_id=workspace_id,
            )
        ]

        # 4. Build token-bounded ContextBundle
        bundle = ContextBuilder(config=ret_cfg).build(
            workspace_id=workspace_id,
            retrieval=retrieval_res,
            decision_rationales=rationales_by_dec,
            user_acl=user_acl,
            allowed_access_scope=effective_scope,
        )
        _emit(
            "stage",
            {
                "stage": "retrieval",
                "status": "completed",
                "sources_queried": retrieval_res.sources_queried,
                "decisions_included": len(bundle.decisions_included),
                "chunks_included": len(bundle.chunks_included),
                "partial_failures": retrieval_res.partial_failures,
                "truncated": bundle.truncated,
            },
        )

        # 5. Synthesize grounded answer (streams incremental tokens only if provider supports it)
        if answer_provider is not None:
            resolved_ans_provider = answer_provider
        elif build_default_answer_provider is not _ORIG_BUILD_DEFAULT_ANSWER_PROVIDER and not (
            requested_provider or requested_model
        ):
            resolved_ans_provider = build_default_answer_provider()
        else:
            try:
                ans_chat = build_chat_provider(
                    db=db,
                    workspace_id=workspace_id,
                    capability="answer_synthesis",
                    user_id=user.id if user else None,
                    requested_provider=requested_provider,
                    requested_model=requested_model,
                    settings=settings,
                )
            except MissingCredentials as exc:
                raise AnswerSynthesisCredentialsError(str(exc)) from exc
            resolved_ans_provider = RegistryAnswerProvider(
                ans_chat,
                db=db,
                workspace_id=workspace_id,
                user_id=user.id if user else None,
                max_retries=settings.answer_max_retries,
            )
        can_stream_tokens = bool(
            emit is not None
            and getattr(resolved_ans_provider, "supports_token_streaming", False)
            and plan.intent != "unsupported"
            and (bundle.decisions_included or bundle.chunks_included)
        )
        _emit(
            "stage",
            {
                "stage": "synthesizing",
                "status": "started",
                "streamed_incrementally": can_stream_tokens,
            },
        )
        if can_stream_tokens:
            for tok in resolved_ans_provider.stream_tokens(
                query=plan.normalized_query,
                intent=plan.intent,
                formatted_context=bundle.formatted_context,
            ):
                _emit("token", tok)

        synthesized = AnswerSynthesizer(
            provider=resolved_ans_provider, config=ret_cfg
        ).synthesize(
            plan=plan,
            retrieval=retrieval_res,
            context=bundle,
        )
        _emit(
            "stage",
            {
                "stage": "synthesizing",
                "status": "completed",
                "insufficient_evidence": synthesized.insufficient_evidence,
                "streamed_incrementally": can_stream_tokens,
            },
        )
        _emit("chain", _build_reasoning_chain(plan=plan, bundle=bundle, synthesized=synthesized))

        # 6. Verify every claim citation against exact workspace CleanItem/RawItem spans & semantics
        _emit("stage", {"stage": "verifying", "status": "started"})
        cited_src_ids = (
            {ev.source_id for ev in synthesized.evidence if ev.source_id}
            | {cl.source_id for cl in synthesized.claim_links if cl.source_id}
            | {c.source_id for c in (explicit_claims or []) if c.source_id}
        )
        snapshots = cls._load_source_snapshots(
            db,
            workspace_id=workspace_id,
            source_ids=cited_src_ids,
            effective_scope=effective_scope,
            user_acl=user_acl,
        )
        if verifier_provider is not None:
            resolved_ver_provider = verifier_provider
        elif build_default_verifier_provider is not _ORIG_BUILD_DEFAULT_VERIFIER_PROVIDER and not (
            requested_provider or requested_model
        ):
            resolved_ver_provider = build_default_verifier_provider()
        else:
            try:
                ver_chat = build_chat_provider(
                    db=db,
                    workspace_id=workspace_id,
                    capability="citation_verification",
                    user_id=user.id if user else None,
                    requested_provider=requested_provider,
                    requested_model=requested_model,
                    settings=settings,
                )
            except MissingCredentials as exc:
                raise CitationVerifierCredentialsError(str(exc)) from exc
            resolved_ver_provider = RegistrySemanticVerifierProvider(
                ver_chat,
                db=db,
                workspace_id=workspace_id,
                user_id=user.id if user else None,
                max_retries=settings.citation_verifier_max_retries,
            )
        ver_cfg = CitationVerifierConfig(
            verifier_version=settings.citation_verifier_version,
            provider_name=resolved_ver_provider.provider_name,
            model_name=resolved_ver_provider.model_name,
            support_confidence_threshold=settings.citation_verifier_support_threshold,
            partial_confidence_threshold=settings.citation_verifier_partial_threshold,
            max_retries=settings.citation_verifier_max_retries,
        )
        verification = CitationVerifierAgent(
            provider=resolved_ver_provider, config=ver_cfg
        ).verify_answer(
            workspace_id=workspace_id,
            synthesized=synthesized,
            evidence_catalog=synthesized.evidence,
            snapshots_by_source_id=snapshots,
            explicit_claims=explicit_claims,
        )

        _emit(
            "stage",
            {
                "stage": "verifying",
                "status": "completed",
                "verification_status": verification.citation_verification_status,
                "verified_claims": verification.summary.verified_count,
                "partially_supported_claims": verification.summary.partially_supported_count,
                "unsupported_claims": verification.summary.unsupported_count,
                "invalid_reference_claims": verification.summary.invalid_reference_count,
                "unverifiable_claims": verification.summary.unverifiable_count,
            },
        )

        for idx, ev in enumerate(verification.verified_evidence, start=1):
            _emit(
                "citation",
                {
                    "index": idx,
                    "source": ev.source,
                    "source_id": ev.source_id,
                    "author": ev.author,
                    "timestamp": ev.timestamp,
                    "snippet": ev.quote,
                    "url": ev.url,
                    "decision_id": ev.decision_id,
                    "raw_start": ev.raw_start,
                    "raw_end": ev.raw_end,
                    "verified": True,
                },
            )

        _emit(
            "verification",
            {
                "verification_status": verification.citation_verification_status,
                "verification_explanation": verification.verification_explanation,
                "verified_answer": verification.verified_answer,
                "verification_summary": verification.summary.model_dump(),
                "claim_verifications": [c.model_dump() for c in verification.claim_results],
                "unsupported_claims": [c.model_dump() for c in verification.unsupported_claims],
                "partially_supported_claims": [
                    c.model_dump() for c in verification.partially_supported_claims
                ],
                "unverifiable_claims": [c.model_dump() for c in verification.unverifiable_claims],
                "invalid_reference_claims": [
                    c.model_dump() for c in verification.invalid_reference_claims
                ],
            },
        )

        effective_conf = (
            verification.summary.verified_confidence
            if verification.summary.total_claims > 0
            else synthesized.confidence
        )
        _emit(
            "confidence",
            {
                "score": effective_conf,
                "label": _confidence_label(effective_conf),
            },
        )
        if not can_stream_tokens:
            # Emit full verified answer once when provider returns completed answer (no fake token chunking)
            _emit("token", verification.verified_answer)

        verified_link_keys = {
            (r.claim, r.source_id, r.quote)
            for r in verification.claim_results
            if r.status == "verified"
        }

        _check_cancelled()
        latency_ms = int((time.perf_counter() - start_perf) * 1000.0)
        qlog = QueryLog(
            workspace_id=workspace_id,
            user_id=user.id if user else None,
            question=plan.normalized_query,
            intent=synthesized.intent,
            confidence=effective_conf,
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
                    "verified_evidence_count": len(verification.verified_evidence),
                    "verification_status": verification.citation_verification_status,
                    "verified_claims": verification.summary.verified_count,
                    "partially_supported_claims": verification.summary.partially_supported_count,
                    "unsupported_claims": verification.summary.unsupported_count,
                    "invalid_reference_claims": verification.summary.invalid_reference_count,
                    "unverifiable_claims": verification.summary.unverifiable_count,
                    "streamed_incrementally": can_stream_tokens,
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
            verification_status=verification.citation_verification_status,
            verified_claims=verification.summary.verified_count,
            unsupported_claims=verification.summary.unsupported_count,
            sources_queried=retrieval_res.sources_queried,
            partial_failures=retrieval_res.partial_failures,
            latency_ms=latency_ms,
        )

        response = AskResponse(
            workspace_id=workspace_id,
            query_id=qlog.id,
            answer=synthesized.answer,
            verified_answer=verification.verified_answer,
            intent=synthesized.intent,
            spec_intent_code=plan.spec_intent_code,
            confidence=synthesized.confidence,
            key_findings=synthesized.key_findings,
            supporting_decisions=synthesized.supporting_decisions,
            evidence=[
                AskEvidenceItemResponse(**ev.model_dump()) for ev in synthesized.evidence
            ],
            verified_evidence=[
                AskEvidenceItemResponse(**ev.model_dump()) for ev in verification.verified_evidence
            ],
            claim_links=[
                AskClaimLinkResponse(
                    claim=cl.claim,
                    source_id=cl.source_id,
                    quote=cl.quote,
                    decision_id=cl.decision_id,
                    raw_start=cl.raw_start,
                    raw_end=cl.raw_end,
                    verified_by_verifier=(cl.claim, cl.source_id, cl.quote) in verified_link_keys,
                )
                for cl in synthesized.claim_links
            ],
            claim_verifications=[
                AskClaimVerificationResponse(**cr.model_dump()) for cr in verification.claim_results
            ],
            unsupported_claims=[
                AskClaimVerificationResponse(**cr.model_dump())
                for cr in verification.unsupported_claims
            ],
            partially_supported_claims=[
                AskClaimVerificationResponse(**cr.model_dump())
                for cr in verification.partially_supported_claims
            ],
            unverifiable_claims=[
                AskClaimVerificationResponse(**cr.model_dump())
                for cr in verification.unverifiable_claims
            ],
            invalid_reference_claims=[
                AskClaimVerificationResponse(**cr.model_dump())
                for cr in verification.invalid_reference_claims
            ],
            sources=synthesized.sources,
            limitations=synthesized.limitations,
            insufficient_evidence=synthesized.insufficient_evidence,
            citation_verification_status=verification.citation_verification_status,
            verification_status=verification.citation_verification_status,
            verification_explanation=verification.verification_explanation,
            verification_summary=AskVerificationSummaryResponse(**verification.summary.model_dump()),
            required_retrieval_sources=list(plan.required_retrieval_sources),
            sources_queried=retrieval_res.sources_queried,
            partial_failures=retrieval_res.partial_failures,
            provider_name=synthesized.provider_name,
            model_name=synthesized.model_name,
            verifier_provider_name=verification.provider_name,
            verifier_model_name=verification.model_name,
            latency_ms=latency_ms,
        )
        _emit(
            "answer",
            {
                **response.model_dump(),
                "streamed_incrementally": can_stream_tokens,
            },
        )
        _emit(
            "done",
            {
                "query_id": qlog.id,
                "verification_status": response.verification_status,
                "streamed_incrementally": can_stream_tokens,
            },
        )
        return response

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
        verifier_provider: BaseSemanticVerifierProvider | None = None,
        neo4j_driver: Any = None,
        chroma_collection: Any = None,
        allow_rule_router_fallback: bool | None = None,
        explicit_claims: list[ClaimVerificationInput] | None = None,
        requested_provider: str | None = None,
        requested_model: str | None = None,
    ) -> AskResponse:
        return cls._execute_pipeline(
            db,
            workspace_id=workspace_id,
            user=user,
            query=query,
            explicit_decision_ids=explicit_decision_ids,
            allowed_access_scope=allowed_access_scope,
            top_k=top_k,
            router_provider=router_provider,
            embedding_provider=embedding_provider,
            answer_provider=answer_provider,
            verifier_provider=verifier_provider,
            neo4j_driver=neo4j_driver,
            chroma_collection=chroma_collection,
            allow_rule_router_fallback=allow_rule_router_fallback,
            explicit_claims=explicit_claims,
            requested_provider=requested_provider,
            requested_model=requested_model,
        )


__all__ = [
    "AnswerSynthesisCredentialsError",
    "AnswerSynthesisError",
    "AnswerSynthesisOutputError",
    "AskNotFoundError",
    "AskService",
    "AskStreamCancelledError",
    "EmbeddingCredentialsError",
    "EmbeddingDimensionError",
    "EmbeddingProviderError",
    "QueryRouterCredentialsError",
    "QueryRouterOutputError",
    "QueryRouterProviderError",
    "RetrievalUnavailableError",
    "format_sse_event",
]
