from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.db.postgres import get_db
from app.models.workspace import User
from app.schemas.classification import (
    AsyncClassificationResponse,
    ClassificationResultResponse,
    ClassificationRunRequest,
    ClassificationRunSummary,
)
from app.services.classifier_service import ClassificationNotFoundError, ClassifierService
from app.services.rbac import get_current_user, require_capability
from app.tasks.classification import classify_clean_items_task

router = APIRouter(prefix="/classification", tags=["classification"])


def _to_response(row) -> ClassificationResultResponse:
    return ClassificationResultResponse(
        id=row.id,
        workspace_id=row.workspace_id,
        clean_item_id=row.clean_item_id,
        is_decision_relevant=row.is_decision_relevant,
        relevance_score=row.relevance_score,
        classification_label=row.classification_label,
        reasoning=row.reasoning,
        detected_signals=dict(row.detected_signals or {}),
        classifier_version=row.classifier_version,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


@router.post("/run", response_model=ClassificationRunSummary)
def run_classification(
    payload: ClassificationRunRequest | None = None,
    current_user: User = Depends(require_capability("manage_sources")),
    db: Session = Depends(get_db),
) -> ClassificationRunSummary:
    """Run Classifier Agent synchronously on workspace CleanItems."""
    req = payload or ClassificationRunRequest()
    try:
        return ClassifierService.classify_workspace_batch(
            db,
            workspace_id=current_user.workspace_id,
            clean_item_ids=req.clean_item_ids,
            limit=req.limit,
            force=req.force,
            relevance_threshold=req.relevance_threshold,
            classifier_version=req.classifier_version,
            actor_user_id=current_user.id,
        )
    except ClassificationNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post(
    "/run/async",
    response_model=AsyncClassificationResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def run_classification_async(
    payload: ClassificationRunRequest | None = None,
    current_user: User = Depends(require_capability("manage_sources")),
) -> AsyncClassificationResponse:
    """Enqueue Classifier Agent task onto Celery/Redis."""
    req = payload or ClassificationRunRequest()
    task = classify_clean_items_task.delay(
        workspace_id=current_user.workspace_id,
        clean_item_ids=req.clean_item_ids,
        limit=req.limit,
        force=req.force,
        relevance_threshold=req.relevance_threshold,
        classifier_version=req.classifier_version,
        actor_user_id=current_user.id,
    )
    return AsyncClassificationResponse(
        status="queued",
        task_id=str(task.id),
        workspace_id=current_user.workspace_id,
    )


@router.get("/results", response_model=list[ClassificationResultResponse])
def list_classifications(
    is_decision_relevant: bool | None = Query(default=None),
    label: str | None = Query(default=None),
    min_score: float | None = Query(default=None, ge=0.0, le=1.0),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ClassificationResultResponse]:
    """List classification results isolated to the authenticated user's workspace."""
    rows = ClassifierService.list_classifications(
        db,
        workspace_id=current_user.workspace_id,
        is_decision_relevant=is_decision_relevant,
        label=label,
        min_score=min_score,
        limit=limit,
        offset=offset,
    )
    return [_to_response(row) for row in rows]


@router.get("/results/{classification_id}", response_model=ClassificationResultResponse)
def get_classification(
    classification_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ClassificationResultResponse:
    """Fetch one ClassificationResult isolated to the authenticated user's workspace."""
    try:
        row = ClassifierService.get_classification(
            db,
            workspace_id=current_user.workspace_id,
            classification_id=classification_id,
        )
        return _to_response(row)
    except ClassificationNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
