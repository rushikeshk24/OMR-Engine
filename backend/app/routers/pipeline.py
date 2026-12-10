from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.db.postgres import get_db
from app.models.pipeline import PipelineRun
from app.models.workspace import User
from app.schemas.pipeline import (
    AgentsStatusResponse,
    AsyncPipelineRunResponse,
    PipelineResumeRequest,
    PipelineRunRequest,
    PipelineRunResponse,
)
from app.services.orchestrator_service import OrchestratorService, PipelineNotFoundError
from app.services.rbac import get_current_user, require_capability
from app.tasks.pipeline import process_raw_items_task

router = APIRouter(tags=["orchestration"])


def _to_run_response(row: PipelineRun) -> PipelineRunResponse:
    return PipelineRunResponse(
        id=row.id,
        workspace_id=row.workspace_id,
        trigger_mode=row.trigger_mode,
        idempotency_key=row.idempotency_key,
        force=row.force,
        raw_item_ids=list(row.raw_item_ids or []),
        clean_item_ids=list(row.clean_item_ids or []),
        relevant_clean_item_ids=list(row.relevant_clean_item_ids or []),
        classification_ids=list(row.classification_ids or []),
        decision_candidate_ids=list(row.decision_candidate_ids or []),
        decision_ids=list(row.decision_ids or []),
        link_ids=list(row.link_ids or []),
        chunk_ids=list(row.chunk_ids or []),
        completed_stages=list(row.completed_stages or []),
        stage_statuses=dict(row.stage_statuses or {}),
        graph_build_status=row.graph_build_status,
        embedding_status=row.embedding_status,
        current_stage=row.current_stage,
        pipeline_status=row.pipeline_status,
        retry_count=row.retry_count,
        errors=list(row.errors or []),
        execution_metadata=dict(row.execution_metadata or {}),
        started_at=row.started_at,
        completed_at=row.completed_at,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


@router.post("/pipeline/run", response_model=PipelineRunResponse)
def run_pipeline(
    payload: PipelineRunRequest | None = None,
    current_user: User = Depends(require_capability("manage_sources")),
    db: Session = Depends(get_db),
) -> PipelineRunResponse:
    """Execute the LangGraph multi-agent processing pipeline synchronously."""
    req = payload or PipelineRunRequest()
    try:
        row = OrchestratorService.execute_run(
            db,
            workspace_id=current_user.workspace_id,
            raw_item_ids=req.raw_item_ids,
            limit=req.limit,
            force=req.force,
            idempotency_key=req.idempotency_key,
            actor_user_id=current_user.id,
        )
    except PipelineNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return _to_run_response(row)


@router.post(
    "/pipeline/run/async",
    response_model=AsyncPipelineRunResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def run_pipeline_async(
    payload: PipelineRunRequest | None = None,
    current_user: User = Depends(require_capability("manage_sources")),
    db: Session = Depends(get_db),
) -> AsyncPipelineRunResponse:
    """Create a durable PipelineRun record and dispatch LangGraph orchestration to Celery."""
    req = payload or PipelineRunRequest()
    try:
        run_row, is_new = OrchestratorService.create_queued_run(
            db,
            workspace_id=current_user.workspace_id,
            raw_item_ids=req.raw_item_ids,
            limit=req.limit,
            force=req.force,
            idempotency_key=req.idempotency_key,
            actor_user_id=current_user.id,
        )
    except PipelineNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    if is_new or run_row.pipeline_status in {"queued", "failed", "partial_failed"}:
        task = process_raw_items_task.delay(
            workspace_id=current_user.workspace_id,
            run_id=run_row.id,
            limit=req.limit,
            force=req.force,
            actor_user_id=current_user.id,
        )
        task_id = str(task.id)
    else:
        task_id = "idempotent-reuse"

    return AsyncPipelineRunResponse(
        status="queued" if run_row.pipeline_status != "completed" else "completed",
        run_id=run_row.id,
        task_id=task_id,
        workspace_id=current_user.workspace_id,
    )


@router.post("/pipeline/runs/{run_id}/resume", response_model=PipelineRunResponse)
def resume_pipeline_run(
    run_id: str,
    payload: PipelineResumeRequest | None = None,
    current_user: User = Depends(require_capability("manage_sources")),
    db: Session = Depends(get_db),
) -> PipelineRunResponse:
    """Resume a failed or partial PipelineRun without repeating completed stages."""
    req = payload or PipelineResumeRequest()
    try:
        row = OrchestratorService.resume_run(
            db,
            workspace_id=current_user.workspace_id,
            run_id=run_id,
            retry_stages=req.retry_stages,
            force=req.force,
            actor_user_id=current_user.id,
        )
    except PipelineNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return _to_run_response(row)


@router.get("/pipeline/runs", response_model=list[PipelineRunResponse])
def list_pipeline_runs(
    pipeline_status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[PipelineRunResponse]:
    """List workspace-isolated pipeline execution runs."""
    rows = OrchestratorService.list_runs(
        db,
        workspace_id=current_user.workspace_id,
        pipeline_status=pipeline_status,
        limit=limit,
        offset=offset,
    )
    return [_to_run_response(r) for r in rows]


@router.get("/pipeline/runs/{run_id}", response_model=PipelineRunResponse)
def get_pipeline_run(
    run_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PipelineRunResponse:
    """Inspect stage statuses and artifacts for a workspace pipeline run."""
    try:
        row = OrchestratorService.get_run(
            db, workspace_id=current_user.workspace_id, run_id=run_id
        )
    except PipelineNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return _to_run_response(row)


@router.get("/agents/status", response_model=AgentsStatusResponse)
def get_agents_status(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AgentsStatusResponse:
    """Report operational status across all OrgMind agents and infrastructure dependencies."""
    return OrchestratorService.get_agents_status(db, workspace_id=current_user.workspace_id)
