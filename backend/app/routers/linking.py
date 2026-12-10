from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.postgres import get_db
from app.models.decision import DecisionLink
from app.models.workspace import User
from app.schemas.linking import (
    AsyncLinkingResponse,
    DecisionLinkResponse,
    LinkingRunRequest,
    LinkingRunSummary,
)
from app.services.linker_service import LinkerService, LinkingNotFoundError
from app.services.rbac import get_current_user, require_capability
from app.tasks.linking import link_decision_candidates_task

router = APIRouter(prefix="/linking", tags=["linking"])


def _to_link_response(row: DecisionLink) -> DecisionLinkResponse:
    return DecisionLinkResponse(
        id=row.id,
        workspace_id=row.workspace_id,
        source_candidate_id=row.source_candidate_id,
        target_candidate_id=row.target_candidate_id,
        source_decision_id=row.source_decision_id,
        target_decision_id=row.target_decision_id,
        relationship_type=row.relationship_type,
        confidence=row.confidence,
        evidence=list(row.evidence or []),
        detection_reason=row.detection_reason,
        score_breakdown=dict(row.score_breakdown or {}),
        graph_payload=dict(row.graph_payload or {}),
        linker_version=row.linker_version,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


@router.post("/run", response_model=LinkingRunSummary)
def run_linking(
    payload: LinkingRunRequest | None = None,
    current_user: User = Depends(require_capability("manage_sources")),
    db: Session = Depends(get_db),
) -> LinkingRunSummary:
    """Run Reasoning Linker Agent synchronously across workspace DecisionCandidates."""
    req = payload or LinkingRunRequest()
    try:
        return LinkerService.link_workspace(
            db,
            workspace_id=current_user.workspace_id,
            candidate_ids=req.candidate_ids,
            force=req.force,
            linker_version=req.linker_version,
            duplicate_merge_threshold=req.duplicate_merge_threshold,
            uncertain_lower_threshold=req.uncertain_lower_threshold,
            related_threshold=req.related_threshold,
            time_window_days=req.time_window_days,
            actor_user_id=current_user.id,
        )
    except LinkingNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post(
    "/run/async",
    response_model=AsyncLinkingResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def run_linking_async(
    payload: LinkingRunRequest | None = None,
    current_user: User = Depends(require_capability("manage_sources")),
) -> AsyncLinkingResponse:
    """Enqueue Reasoning Linker Agent task onto Celery/Redis."""
    req = payload or LinkingRunRequest()
    task = link_decision_candidates_task.delay(
        workspace_id=current_user.workspace_id,
        candidate_ids=req.candidate_ids,
        force=req.force,
        linker_version=req.linker_version,
        duplicate_merge_threshold=req.duplicate_merge_threshold,
        uncertain_lower_threshold=req.uncertain_lower_threshold,
        related_threshold=req.related_threshold,
        time_window_days=req.time_window_days,
        actor_user_id=current_user.id,
    )
    return AsyncLinkingResponse(
        status="queued",
        task_id=str(task.id),
        workspace_id=current_user.workspace_id,
    )


@router.get("/links", response_model=list[DecisionLinkResponse])
def list_decision_links(
    relationship_type: str | None = Query(default=None),
    candidate_id: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[DecisionLinkResponse]:
    """List persisted DecisionLink relationships isolated to the authenticated workspace."""
    rows = LinkerService.list_links(
        db,
        workspace_id=current_user.workspace_id,
        relationship_type=relationship_type,
        candidate_id=candidate_id,
        limit=limit,
        offset=offset,
    )
    return [_to_link_response(r) for r in rows]


@router.get("/links/{link_id}", response_model=DecisionLinkResponse)
def get_decision_link(
    link_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DecisionLinkResponse:
    """Fetch a single workspace-scoped DecisionLink."""
    row = db.scalar(
        select(DecisionLink).where(
            DecisionLink.id == link_id,
            DecisionLink.workspace_id == current_user.workspace_id,
        )
    )
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"DecisionLink '{link_id}' not found in workspace",
        )
    return _to_link_response(row)
