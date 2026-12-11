import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import structlog
from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.chroma_client import check_chroma_health, resolve_embedding_target
from app.db.neo4j_client import check_neo4j_health
from app.models.decision import Decision, DecisionCandidate
from app.models.governance import AuditLog
from app.models.ingestion import ClassificationResult, CleanItem, RawItem
from app.models.pipeline import PipelineRun
from app.models.workspace import Workspace
from app.schemas.pipeline import (
    AgentLogEntryResponse,
    AgentsStatusResponse,
    AgentStageMetricResponse,
)
from app.services.classifier_service import ClassifierService
from app.services.cleaner_service import CleanerService
from app.services.embedder_service import EmbedderService
from app.services.extractor_service import ExtractorService
from app.services.graph_builder_service import GraphBuilderService
from app.services.linker_service import LinkerService
from app.services.orchestrator_checkpoint import PostgresCheckpointSaver
from app.worker import celery_app

logger = structlog.get_logger(__name__)


def _ensure_agents_importable() -> None:
    try:
        import agents.orchestrator  # noqa: F401
    except ModuleNotFoundError:
        repo_root = Path(__file__).resolve().parents[3]
        if str(repo_root) not in sys.path:
            sys.path.insert(0, str(repo_root))


_ensure_agents_importable()

from agents.ollama import check_ollama_health, resolve_ollama_model  # noqa: E402
from agents.orchestrator import (  # noqa: E402
    OrchestratorConfig,
    OrgMindPipelineOrchestrator,
    PipelineState,
    StagePorts,
)


def _utcnow() -> datetime:
    return datetime.now(UTC)


class PipelineNotFoundError(LookupError):
    """Raised when a workspace or PipelineRun cannot be found."""


class PipelineConflictError(ValueError):
    """Raised when attempting an invalid pipeline state transition or cross-workspace op."""


class OrchestratorService:
    """Connects all Phase 3 agents via LangGraph StateGraph and durable PostgreSQL state."""

    @staticmethod
    def _build_ports(
        db: Session,
        *,
        run_row: PipelineRun,
        actor_user_id: str | None = None,
        extractor_provider: Any = None,
        embedding_provider: Any = None,
        neo4j_driver: Any = None,
        chroma_collection: Any = None,
    ) -> StagePorts:
        workspace_id = run_row.workspace_id

        def _sync_run_row(state: PipelineState) -> None:
            run_row.clean_item_ids = list(state.get("clean_item_ids") or [])
            run_row.relevant_clean_item_ids = list(state.get("relevant_clean_item_ids") or [])
            run_row.classification_ids = list(state.get("classification_ids") or [])
            run_row.decision_candidate_ids = list(state.get("decision_candidate_ids") or [])
            run_row.decision_ids = list(state.get("decision_ids") or [])
            run_row.link_ids = list(state.get("link_ids") or [])
            run_row.chunk_ids = list(state.get("chunk_ids") or [])
            run_row.completed_stages = list(state.get("completed_stages") or [])
            run_row.stage_statuses = dict(state.get("stage_statuses") or {})
            run_row.graph_build_status = state.get("graph_build_status") or run_row.graph_build_status
            run_row.embedding_status = state.get("embedding_status") or run_row.embedding_status
            run_row.current_stage = state.get("current_stage") or run_row.current_stage
            run_row.pipeline_status = state.get("pipeline_status") or run_row.pipeline_status
            run_row.retry_count = int(state.get("retry_count") or 0)
            run_row.errors = list(state.get("errors") or [])
            run_row.execution_metadata = dict(state.get("execution_metadata") or {})
            if run_row.pipeline_status in {"completed", "failed", "partial_failed"}:
                run_row.completed_at = _utcnow()
            db.commit()

        def _run_cleaner(state: PipelineState) -> dict[str, Any]:
            raw_ids = list(state.get("raw_item_ids") or [])
            if not raw_ids:
                return {
                    "clean_item_ids": [],
                    "non_empty_clean_item_ids": [],
                    "counts": {"processed": 0, "created": 0, "non_empty": 0},
                }
            res = CleanerService.clean_workspace_batch(
                db,
                workspace_id=workspace_id,
                raw_item_ids=raw_ids,
                force=bool(state.get("force", False)),
                actor_user_id=actor_user_id,
            )
            non_empty_ids = list(
                db.scalars(
                    select(CleanItem.id).where(
                        CleanItem.workspace_id == workspace_id,
                        CleanItem.id.in_(res.clean_item_ids),
                        CleanItem.status != "empty",
                    )
                ).all()
            )
            return {
                "clean_item_ids": list(res.clean_item_ids),
                "non_empty_clean_item_ids": non_empty_ids,
                "counts": {
                    "processed": res.processed_count,
                    "created": res.created_count,
                    "skipped": res.skipped_count,
                    "empty": res.empty_count,
                    "non_empty": len(non_empty_ids),
                },
            }

        def _run_classifier(state: PipelineState) -> dict[str, Any]:
            target_clean_ids = list(state.get("non_empty_clean_item_ids") or [])
            if not target_clean_ids:
                return {
                    "classification_ids": [],
                    "relevant_clean_item_ids": [],
                    "counts": {"processed": 0, "relevant": 0},
                }
            res = ClassifierService.classify_workspace_batch(
                db,
                workspace_id=workspace_id,
                clean_item_ids=target_clean_ids,
                force=bool(state.get("force", False)),
                actor_user_id=actor_user_id,
            )
            relevant_clean_ids = list(
                db.scalars(
                    select(ClassificationResult.clean_item_id).where(
                        ClassificationResult.workspace_id == workspace_id,
                        ClassificationResult.clean_item_id.in_(target_clean_ids),
                        ClassificationResult.is_decision_relevant.is_(True),
                    )
                ).all()
            )
            return {
                "classification_ids": list(res.classification_ids),
                "relevant_clean_item_ids": relevant_clean_ids,
                "counts": {
                    "processed": res.processed_count,
                    "created": res.created_count,
                    "relevant": len(relevant_clean_ids),
                },
            }

        def _run_extractor(state: PipelineState) -> dict[str, Any]:
            rel_ids = list(state.get("relevant_clean_item_ids") or [])
            if not rel_ids:
                return {
                    "decision_candidate_ids": [],
                    "extracted_candidate_ids": [],
                    "counts": {"processed": 0, "extracted": 0, "rejected": 0},
                }
            res = ExtractorService.extract_workspace_batch(
                db,
                workspace_id=workspace_id,
                clean_item_ids=rel_ids,
                force=bool(state.get("force", False)),
                actor_user_id=actor_user_id,
                provider=extractor_provider,
            )
            extracted_ids = list(
                db.scalars(
                    select(DecisionCandidate.id).where(
                        DecisionCandidate.workspace_id == workspace_id,
                        DecisionCandidate.clean_item_id.in_(rel_ids),
                        DecisionCandidate.extraction_status == "extracted",
                    )
                ).all()
            )
            return {
                "decision_candidate_ids": list(res.candidate_ids),
                "extracted_candidate_ids": extracted_ids,
                "counts": {
                    "processed": res.processed_count,
                    "extracted": res.extracted_count,
                    "rejected": res.rejected_count,
                    "skipped": res.skipped_count,
                },
            }

        def _run_linker(state: PipelineState) -> dict[str, Any]:
            # Link all extracted workspace candidates so cross-item supersessions/clusters resolve cleanly
            res = LinkerService.link_workspace(
                db,
                workspace_id=workspace_id,
                force=bool(state.get("force", False)),
                actor_user_id=actor_user_id,
            )
            return {
                "decision_ids": list(res.decision_ids),
                "link_ids": list(res.link_ids),
                "counts": {
                    "evaluated": res.candidates_evaluated,
                    "decisions_created": res.decisions_created,
                    "decisions_updated": res.decisions_updated,
                    "links_created": res.links_created,
                    "review_queued": res.review_queue_queued,
                },
            }

        def _run_graph_builder(state: PipelineState) -> dict[str, Any]:
            dec_ids = list(state.get("decision_ids") or [])
            res = GraphBuilderService.build_workspace_graph(
                db,
                workspace_id=workspace_id,
                decision_ids=dec_ids or None,
                actor_user_id=actor_user_id,
                driver=neo4j_driver,
            )
            return {
                "counts": {
                    "decisions_processed": res.decisions_processed,
                    "nodes_upserted": res.nodes_upserted,
                    "nodes_created": res.nodes_created,
                    "relationships_upserted": res.relationships_upserted,
                    "relationships_created": res.relationships_created,
                },
            }

        def _run_embedder(state: PipelineState) -> dict[str, Any]:
            clean_ids = list(state.get("non_empty_clean_item_ids") or [])
            if not clean_ids:
                return {
                    "chunk_ids": [],
                    "counts": {"items_processed": 0, "chunks_upserted": 0},
                }
            res = EmbedderService.embed_workspace(
                db,
                workspace_id=workspace_id,
                clean_item_ids=clean_ids,
                force=bool(state.get("force", False)),
                actor_user_id=actor_user_id,
                provider=embedding_provider,
                collection=chroma_collection,
            )
            return {
                "chunk_ids": list(res.chunk_ids),
                "counts": {
                    "items_processed": res.items_processed,
                    "items_updated": res.items_updated,
                    "items_skipped": res.items_skipped,
                    "chunks_upserted": res.chunks_upserted,
                    "chunks_deleted": res.chunks_deleted,
                },
            }

        return StagePorts(
            run_cleaner=_run_cleaner,
            run_classifier=_run_classifier,
            run_extractor=_run_extractor,
            run_linker=_run_linker,
            run_graph_builder=_run_graph_builder,
            run_embedder=_run_embedder,
            on_stage_transition=_sync_run_row,
        )

    @classmethod
    def _resolve_raw_item_ids(
        cls,
        db: Session,
        *,
        workspace_id: str,
        raw_item_ids: list[str] | None,
        limit: int,
        force: bool,
    ) -> list[str]:
        if raw_item_ids:
            found = list(
                db.scalars(
                    select(RawItem.id).where(
                        RawItem.workspace_id == workspace_id,
                        RawItem.id.in_(raw_item_ids),
                    )
                ).all()
            )
            if len(found) != len(set(raw_item_ids)):
                raise PipelineNotFoundError(
                    f"One or more raw_item_ids were not found in workspace '{workspace_id}'"
                )
            return found

        if force:
            return list(
                db.scalars(
                    select(RawItem.id)
                    .where(RawItem.workspace_id == workspace_id)
                    .order_by(RawItem.created_at.asc())
                    .limit(limit)
                ).all()
            )

        cleaned_subq = select(CleanItem.raw_item_id).where(CleanItem.workspace_id == workspace_id)
        return list(
            db.scalars(
                select(RawItem.id)
                .where(
                    RawItem.workspace_id == workspace_id,
                    RawItem.id.not_in(cleaned_subq),
                )
                .order_by(RawItem.created_at.asc())
                .limit(limit)
            ).all()
        )

    @classmethod
    def create_queued_run(
        cls,
        db: Session,
        *,
        workspace_id: str,
        raw_item_ids: list[str] | None = None,
        limit: int = 100,
        force: bool = False,
        idempotency_key: str | None = None,
        actor_user_id: str | None = None,
    ) -> tuple[PipelineRun, bool]:
        """Create or reuse a queued PipelineRun record before Celery dispatch."""
        workspace = db.get(Workspace, workspace_id)
        if workspace is None:
            raise PipelineNotFoundError(f"Workspace '{workspace_id}' not found")

        if idempotency_key:
            existing = db.scalar(
                select(PipelineRun).where(
                    PipelineRun.workspace_id == workspace_id,
                    PipelineRun.idempotency_key == idempotency_key,
                )
            )
            if existing is not None:
                return existing, False

        target_raw_ids = cls._resolve_raw_item_ids(
            db,
            workspace_id=workspace_id,
            raw_item_ids=raw_item_ids,
            limit=limit,
            force=force,
        )
        run_row = PipelineRun(
            workspace_id=workspace_id,
            actor_user_id=actor_user_id,
            trigger_mode="async",
            idempotency_key=idempotency_key,
            force=force,
            raw_item_ids=target_raw_ids,
            pipeline_status="queued",
            current_stage="queued",
            execution_metadata={
                "orchestrator_version": get_settings().orchestrator_version,
            },
        )
        db.add(run_row)
        db.commit()
        db.refresh(run_row)
        return run_row, True

    @classmethod
    def execute_run(
        cls,
        db: Session,
        *,
        workspace_id: str,
        run_id: str | None = None,
        raw_item_ids: list[str] | None = None,
        limit: int = 100,
        force: bool = False,
        idempotency_key: str | None = None,
        actor_user_id: str | None = None,
        retry_stages: list[str] | None = None,
        extractor_provider: Any = None,
        embedding_provider: Any = None,
        neo4j_driver: Any = None,
        chroma_collection: Any = None,
    ) -> PipelineRun:
        """Execute or resume the compiled LangGraph orchestration pipeline synchronously."""
        workspace = db.get(Workspace, workspace_id)
        if workspace is None:
            raise PipelineNotFoundError(f"Workspace '{workspace_id}' not found")

        run_row: PipelineRun | None = None
        if run_id:
            run_row = db.scalar(
                select(PipelineRun).where(
                    PipelineRun.id == run_id,
                    PipelineRun.workspace_id == workspace_id,
                )
            )
            if run_row is None:
                raise PipelineNotFoundError(
                    f"PipelineRun '{run_id}' not found in workspace '{workspace_id}'"
                )
        elif idempotency_key:
            existing = db.scalar(
                select(PipelineRun).where(
                    PipelineRun.workspace_id == workspace_id,
                    PipelineRun.idempotency_key == idempotency_key,
                )
            )
            if existing is not None and not force and existing.pipeline_status == "completed":
                return existing
            run_row = existing

        if run_row is None:
            target_raw_ids = cls._resolve_raw_item_ids(
                db,
                workspace_id=workspace_id,
                raw_item_ids=raw_item_ids,
                limit=limit,
                force=force,
            )
            run_row = PipelineRun(
                workspace_id=workspace_id,
                actor_user_id=actor_user_id,
                trigger_mode="sync",
                idempotency_key=idempotency_key,
                force=force,
                raw_item_ids=target_raw_ids,
                pipeline_status="running",
                current_stage="cleaner",
                started_at=_utcnow(),
                execution_metadata={
                    "orchestrator_version": get_settings().orchestrator_version,
                },
            )
            db.add(run_row)
            db.commit()
            db.refresh(run_row)
        else:
            if run_row.started_at is None:
                run_row.started_at = _utcnow()
            run_row.pipeline_status = "running"
            run_row.completed_at = None
            db.commit()

        settings = get_settings()
        cfg = OrchestratorConfig(
            orchestrator_version=settings.orchestrator_version,
            max_stage_retries=settings.orchestrator_max_stage_retries,
            retry_base_delay_seconds=settings.orchestrator_retry_base_delay_seconds,
            batch_limit=limit,
        )
        ports = cls._build_ports(
            db,
            run_row=run_row,
            actor_user_id=actor_user_id or run_row.actor_user_id,
            extractor_provider=extractor_provider,
            embedding_provider=embedding_provider,
            neo4j_driver=neo4j_driver,
            chroma_collection=chroma_collection,
        )
        checkpointer = PostgresCheckpointSaver(db=db)
        orchestrator = OrgMindPipelineOrchestrator(
            ports=ports,
            config=cfg,
            checkpointer=checkpointer,
        )

        # Avoid repeating completed stages on resume unless force=True or listed in retry_stages
        effective_completed = (
            []
            if force
            else [st for st in (run_row.completed_stages or []) if st not in set(retry_stages or [])]
        )

        initial_state: PipelineState = {
            "run_id": run_row.id,
            "workspace_id": workspace_id,
            "raw_item_ids": list(run_row.raw_item_ids or []),
            "clean_item_ids": list(run_row.clean_item_ids or []),
            "non_empty_clean_item_ids": [
                cid
                for cid in (run_row.clean_item_ids or [])
                if cid
                in set(
                    db.scalars(
                        select(CleanItem.id).where(
                            CleanItem.workspace_id == workspace_id,
                            CleanItem.status != "empty",
                        )
                    ).all()
                )
            ],
            "relevant_clean_item_ids": list(run_row.relevant_clean_item_ids or []),
            "classification_ids": list(run_row.classification_ids or []),
            "decision_candidate_ids": list(run_row.decision_candidate_ids or []),
            "extracted_candidate_ids": list(
                db.scalars(
                    select(DecisionCandidate.id).where(
                        DecisionCandidate.workspace_id == workspace_id,
                        DecisionCandidate.id.in_(run_row.decision_candidate_ids or []),
                        DecisionCandidate.extraction_status == "extracted",
                    )
                ).all()
            )
            if run_row.decision_candidate_ids
            else [],
            "decision_ids": list(run_row.decision_ids or []),
            "link_ids": list(run_row.link_ids or []),
            "chunk_ids": list(run_row.chunk_ids or []),
            "completed_stages": effective_completed,
            "stage_statuses": dict(run_row.stage_statuses or {}),
            "graph_build_status": "pending"
            if ("graph_builder" in (retry_stages or []) or "graph_builder" not in effective_completed)
            else run_row.graph_build_status,
            "embedding_status": "pending"
            if ("embedder" in (retry_stages or []) or "embedder" not in effective_completed)
            else run_row.embedding_status,
            "current_stage": run_row.current_stage,
            "pipeline_status": "running",
            "retry_count": int(run_row.retry_count or 0),
            "errors": [
                e for e in (run_row.errors or []) if e.get("stage") not in set(retry_stages or [])
            ],
            "execution_metadata": dict(run_row.execution_metadata or {}),
            "force": force,
            "_retry_stages": list(retry_stages or []),
        }

        final_state = orchestrator.run(initial_state)

        db.add(
            AuditLog(
                workspace_id=workspace_id,
                actor_user_id=actor_user_id or run_row.actor_user_id,
                action=f"pipeline.{final_state.get('pipeline_status', 'completed')}",
                resource_type="pipeline_run",
                resource_id=run_row.id,
                details={
                    "pipeline_status": final_state.get("pipeline_status"),
                    "completed_stages": final_state.get("completed_stages"),
                    "graph_build_status": final_state.get("graph_build_status"),
                    "embedding_status": final_state.get("embedding_status"),
                    "retry_count": final_state.get("retry_count"),
                },
            )
        )
        db.commit()
        db.refresh(run_row)

        logger.info(
            "pipeline_run_finished",
            workspace_id=workspace_id,
            run_id=run_row.id,
            pipeline_status=run_row.pipeline_status,
            completed_stages=run_row.completed_stages,
            graph_build_status=run_row.graph_build_status,
            embedding_status=run_row.embedding_status,
            retry_count=run_row.retry_count,
        )
        return run_row

    @classmethod
    def resume_run(
        cls,
        db: Session,
        *,
        workspace_id: str,
        run_id: str,
        retry_stages: list[str] | None = None,
        force: bool = False,
        actor_user_id: str | None = None,
        extractor_provider: Any = None,
        embedding_provider: Any = None,
        neo4j_driver: Any = None,
        chroma_collection: Any = None,
    ) -> PipelineRun:
        run_row = cls.get_run(db, workspace_id=workspace_id, run_id=run_id)
        if run_row.pipeline_status == "completed" and not force and not retry_stages:
            return run_row
        run_row.trigger_mode = "resume"
        db.commit()
        return cls.execute_run(
            db,
            workspace_id=workspace_id,
            run_id=run_id,
            force=force,
            retry_stages=retry_stages,
            actor_user_id=actor_user_id,
            extractor_provider=extractor_provider,
            embedding_provider=embedding_provider,
            neo4j_driver=neo4j_driver,
            chroma_collection=chroma_collection,
        )

    @staticmethod
    def list_runs(
        db: Session,
        *,
        workspace_id: str,
        pipeline_status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[PipelineRun]:
        stmt = select(PipelineRun).where(PipelineRun.workspace_id == workspace_id)
        if pipeline_status:
            stmt = stmt.where(PipelineRun.pipeline_status == pipeline_status.strip())
        stmt = stmt.order_by(desc(PipelineRun.created_at)).offset(offset).limit(limit)
        return list(db.scalars(stmt).all())

    @staticmethod
    def get_run(db: Session, *, workspace_id: str, run_id: str) -> PipelineRun:
        row = db.scalar(
            select(PipelineRun).where(
                PipelineRun.id == run_id,
                PipelineRun.workspace_id == workspace_id,
            )
        )
        if row is None:
            raise PipelineNotFoundError(
                f"PipelineRun '{run_id}' not found in workspace '{workspace_id}'"
            )
        return row

    @classmethod
    def get_agents_status(
        cls, db: Session, *, workspace_id: str
    ) -> AgentsStatusResponse:
        """Compute honest operational status distinguishing config, availability, and live execution."""
        settings = get_settings()
        neo4j_ok, _ = check_neo4j_health()
        chroma_ok, _ = check_chroma_health()
        try:
            ping_res = celery_app.control.ping(timeout=1.5)
            celery_ok = bool(ping_res)
        except Exception:
            celery_ok = False

        raw_count = int(
            db.scalar(select(func.count(RawItem.id)).where(RawItem.workspace_id == workspace_id)) or 0
        )
        clean_count = int(
            db.scalar(select(func.count(CleanItem.id)).where(CleanItem.workspace_id == workspace_id))
            or 0
        )
        cls_count = int(
            db.scalar(
                select(func.count(ClassificationResult.id)).where(
                    ClassificationResult.workspace_id == workspace_id
                )
            )
            or 0
        )
        cand_count = int(
            db.scalar(
                select(func.count(DecisionCandidate.id)).where(
                    DecisionCandidate.workspace_id == workspace_id
                )
            )
            or 0
        )
        dec_count = int(
            db.scalar(select(func.count(Decision.id)).where(Decision.workspace_id == workspace_id))
            or 0
        )

        recent_runs = list(
            db.scalars(
                select(PipelineRun)
                .where(PipelineRun.workspace_id == workspace_id)
                .order_by(desc(PipelineRun.created_at))
                .limit(20)
            ).all()
        )
        recent_audits = list(
            db.scalars(
                select(AuditLog)
                .where(AuditLog.workspace_id == workspace_id)
                .order_by(desc(AuditLog.created_at))
                .limit(20)
            ).all()
        )

        ext_provider_name = settings.extractor_provider.strip().lower()
        if ext_provider_name == "ollama":
            ext_ollama_model = resolve_ollama_model(
                settings.extractor_model, settings.ollama_model
            )
            if not settings.ollama_base_url.strip():
                ext_cfg_status, ext_availability = "missing_credentials", "degraded"
            else:
                ollama_ok, _ = check_ollama_health(
                    base_url=settings.ollama_base_url,
                    model_name=ext_ollama_model,
                    timeout_seconds=1.5,
                )
                ext_cfg_status = "configured"
                ext_availability = "available" if ollama_ok else "unavailable"
        else:
            has_anthropic = bool(settings.anthropic_api_key.strip())
            ext_cfg_status = "configured" if has_anthropic else "missing_credentials"
            ext_availability = "available" if has_anthropic else "degraded"

        emb_provider_name, emb_model_name, _ = resolve_embedding_target(settings)
        if emb_provider_name == "ollama":
            if not settings.ollama_base_url.strip():
                emb_cfg_status = "missing_credentials"
                emb_availability = "degraded" if chroma_ok else "unavailable"
            else:
                ollama_emb_ok, _ = check_ollama_health(
                    base_url=settings.ollama_base_url,
                    model_name=emb_model_name,
                    timeout_seconds=1.5,
                )
                emb_cfg_status = "configured"
                emb_availability = (
                    "available"
                    if (chroma_ok and ollama_emb_ok)
                    else ("degraded" if chroma_ok else "unavailable")
                )
        else:
            has_emb_key = (
                (emb_provider_name == "openai" and bool(settings.openai_api_key.strip()))
                or (emb_provider_name == "voyage" and bool(settings.voyage_api_key.strip()))
            )
            emb_cfg_status = "configured" if has_emb_key else "missing_credentials"
            emb_availability = (
                ("available" if chroma_ok else "unavailable")
                if has_emb_key
                else ("degraded" if chroma_ok else "unavailable")
            )

        # Compute stage metrics honestly from recent PipelineRun records
        stage_defs = [
            ("cleaner", "Cleaner & PII Agent", "not_required", "available", clean_count),
            ("classifier", "Classifier Agent", "not_required", "available", cls_count),
            (
                "extractor",
                "Decision Extractor",
                ext_cfg_status,
                ext_availability,
                cand_count,
            ),
            ("linker", "Reasoning Linker", "not_required", "available", dec_count),
            (
                "graph_builder",
                "Graph Builder (Neo4j)",
                "configured",
                "available" if neo4j_ok else "unavailable",
                dec_count,
            ),
            (
                "embedder",
                "Embedder (ChromaDB)",
                emb_cfg_status,
                emb_availability,
                clean_count,
            ),
            (
                "orchestrator",
                "LangGraph Orchestrator",
                "configured",
                "available",
                len(recent_runs),
            ),
        ]

        agent_metrics: list[AgentStageMetricResponse] = []
        for sid, name, cfg_status, availability, count in stage_defs:
            failures = 0
            last_success_at: datetime | None = None
            last_error: str | None = None
            latencies: list[float] = []

            for r in recent_runs:
                if sid == "orchestrator":
                    if r.pipeline_status == "completed" and last_success_at is None:
                        last_success_at = r.completed_at or r.updated_at
                    elif r.pipeline_status in {"failed", "partial_failed"}:
                        failures += 1
                        if last_error is None and r.errors:
                            last_error = r.errors[-1].get("message")
                else:
                    st_info = (r.stage_statuses or {}).get(sid) or {}
                    if st_info.get("status") == "completed":
                        if isinstance(st_info.get("duration_ms"), (int, float)):
                            latencies.append(float(st_info["duration_ms"]))
                        if last_success_at is None:
                            last_success_at = r.updated_at
                    elif st_info.get("status") == "failed":
                        failures += 1
                        if last_error is None:
                            err_obj = st_info.get("error") or {}
                            last_error = err_obj.get("message")

            ui_status = "healthy"
            if availability == "unavailable":
                ui_status = "error"
            elif availability == "degraded" or cfg_status == "missing_credentials" or failures > 0:
                ui_status = "degraded"

            avg_latency = round(sum(latencies) / len(latencies), 2) if latencies else 0.0
            agent_metrics.append(
                AgentStageMetricResponse(
                    id=sid,
                    name=name,
                    status=ui_status,
                    config_status=cfg_status,
                    availability=availability,
                    throughput=f"{count} processed",
                    latency_ms=avg_latency,
                    processed_count=count,
                    recent_failures=failures,
                    last_success_at=last_success_at,
                    last_error=last_error,
                )
            )

        logs: list[AgentLogEntryResponse] = []
        for a in recent_audits:
            action = a.action or "event"
            lvl = "error" if "failed" in action else ("warn" if "partial" in action else "info")
            logs.append(
                AgentLogEntryResponse(
                    id=a.id,
                    timestamp=a.created_at.isoformat(),
                    agent=a.resource_type,
                    level=lvl,
                    message=action,
                    source=a.resource_id,
                )
            )

        overall = "running"
        if not neo4j_ok or not chroma_ok:
            overall = "degraded"
        elif any(m.status in {"degraded", "error"} for m in agent_metrics):
            overall = "degraded"

        return AgentsStatusResponse(
            workspace_id=workspace_id,
            pipeline_state=overall,
            total_items_ingested=raw_count,
            celery_worker_available=celery_ok,
            neo4j_available=neo4j_ok,
            chromadb_available=chroma_ok,
            agents=agent_metrics,
            logs=logs,
        )
