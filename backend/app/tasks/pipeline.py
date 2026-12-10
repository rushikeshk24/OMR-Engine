from typing import Any

from app.db.postgres import get_session_factory
from app.services.orchestrator_service import OrchestratorService, PipelineNotFoundError
from app.worker import celery_app


@celery_app.task(
    name="orgmind.pipeline.process_raw_items",
    bind=True,
    autoretry_for=(Exception,),
    dont_autoretry_for=(PipelineNotFoundError, ValueError),
    retry_backoff=True,
    max_retries=3,
)
def process_raw_items_task(
    self,
    *,
    workspace_id: str,
    raw_item_ids: list[str] | None = None,
    run_id: str | None = None,
    limit: int = 100,
    force: bool = False,
    idempotency_key: str | None = None,
    retry_stages: list[str] | None = None,
    actor_user_id: str | None = None,
) -> dict[str, Any]:
    """Execute or resume the LangGraph multi-agent pipeline in background worker."""
    with get_session_factory()() as db:
        run_row = OrchestratorService.execute_run(
            db,
            workspace_id=workspace_id,
            run_id=run_id,
            raw_item_ids=raw_item_ids,
            limit=limit,
            force=force,
            idempotency_key=idempotency_key,
            retry_stages=retry_stages,
            actor_user_id=actor_user_id,
        )
        return {
            "run_id": run_row.id,
            "workspace_id": run_row.workspace_id,
            "pipeline_status": run_row.pipeline_status,
            "completed_stages": list(run_row.completed_stages or []),
            "graph_build_status": run_row.graph_build_status,
            "embedding_status": run_row.embedding_status,
            "retry_count": run_row.retry_count,
        }
