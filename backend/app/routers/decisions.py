from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.db.postgres import get_db
from app.models.decision import Decision, ReviewQueueItem
from app.models.workspace import User
from app.schemas.linking import DecisionPatchRequest, DecisionResponse, ReviewQueueItemResponse
from app.services.linker_service import LinkerService, LinkingNotFoundError
from app.services.rbac import get_current_user, require_capability

router = APIRouter(tags=["decisions"])


def _to_decision_response(row: Decision) -> DecisionResponse:
    return DecisionResponse(
        id=row.id,
        workspace_id=row.workspace_id,
        title=row.title,
        summary=row.summary,
        rationale=list(row.rationale or []),
        options_considered=list(row.options_considered or []),
        decided_by=list(row.decided_by or []),
        decided_at=row.decided_at,
        status=row.status,
        confidence=row.confidence,
        tags=list(row.tags or []),
        evidence=list(row.evidence or []),
        dependencies=list(row.dependencies or []),
        history=list(row.history or []),
        cluster_key=row.cluster_key,
        linker_version=row.linker_version,
        candidate_ids=list(row.candidate_ids or []),
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _to_rq_response(row: ReviewQueueItem) -> ReviewQueueItemResponse:
    return ReviewQueueItemResponse(
        id=row.id,
        workspace_id=row.workspace_id,
        decision_id=row.decision_id,
        title=row.title,
        reason=row.reason,
        source=row.source,
        source_label=row.source_label,
        confidence=row.confidence,
        status=row.status,
        created_at=row.created_at,
    )


@router.get("/decisions", response_model=list[DecisionResponse])
def list_decisions(
    status_filter: str | None = Query(default=None, alias="status"),
    tag: str | None = Query(default=None),
    q: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[DecisionResponse]:
    """List workspace Decisions produced by the Reasoning Linker."""
    rows = LinkerService.list_decisions(
        db,
        workspace_id=current_user.workspace_id,
        status_filter=status_filter,
        tag=tag,
        q=q,
        limit=limit,
        offset=offset,
    )
    return [_to_decision_response(r) for r in rows]


@router.get("/decisions/{decision_id}", response_model=DecisionResponse)
def get_decision(
    decision_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DecisionResponse:
    """Get a single workspace Decision with full history, dependencies, and evidence."""
    try:
        row = LinkerService.get_decision(
            db, workspace_id=current_user.workspace_id, decision_id=decision_id
        )
    except LinkingNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return _to_decision_response(row)


@router.patch("/decisions/{decision_id}", response_model=DecisionResponse)
def patch_decision(
    decision_id: str,
    payload: DecisionPatchRequest,
    current_user: User = Depends(require_capability("verify_and_edit_decisions")),
    db: Session = Depends(get_db),
) -> DecisionResponse:
    """Approve, edit, or reject a Decision and resolve pending review queue items."""
    try:
        row = LinkerService.patch_decision(
            db,
            workspace_id=current_user.workspace_id,
            decision_id=decision_id,
            actor_user_id=current_user.id,
            action=payload.action,
            status_val=payload.status,
            title=payload.title,
            summary=payload.summary,
            rationale=payload.rationale,
        )
    except LinkingNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return _to_decision_response(row)


@router.get("/review-queue", response_model=list[ReviewQueueItemResponse])
def list_review_queue(
    status_filter: str | None = Query(default="pending", alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ReviewQueueItemResponse]:
    """List ReviewQueueItem entries for uncertain merges, conflicts, or low confidence."""
    rows = LinkerService.list_review_queue(
        db,
        workspace_id=current_user.workspace_id,
        status_filter=status_filter,
        limit=limit,
        offset=offset,
    )
    return [_to_rq_response(r) for r in rows]
