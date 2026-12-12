from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.db.postgres import get_db
from app.models.workspace import User
from app.schemas.cleaning import (
    AsyncCleanResponse,
    CleanItemResponse,
    CleanRunRequest,
    CleanRunResult,
    SpanResolutionResponse,
)
from app.security.acl import resolve_user_acl
from app.services.cleaner_service import (
    CleanerAccessDeniedError,
    CleanerNotFoundError,
    CleanerService,
)
from app.services.rbac import get_current_user, require_admin
from app.tasks.cleaning import clean_raw_items_task

router = APIRouter(prefix="/cleaning", tags=["cleaning"])


def _to_response(row) -> CleanItemResponse:
    return CleanItemResponse(
        id=row.id,
        workspace_id=row.workspace_id,
        raw_item_id=row.raw_item_id,
        connection_id=row.connection_id,
        source=row.source,
        source_id=row.source_id,
        author=row.author,
        channel_or_subject=row.channel_or_subject,
        url=row.url,
        cleaned_text=row.cleaned_text,
        source_content_hash=row.source_content_hash,
        clean_hash=row.clean_hash,
        access_scope=list(row.access_scope or []),
        source_metadata=dict(row.source_metadata or {}),
        source_timestamp=row.source_timestamp,
        offset_map=list(row.offset_map or []),
        redaction_summary=dict(row.redaction_summary or {}),
        cleaner_version=row.cleaner_version,
        status=row.status,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


@router.post("/run", response_model=CleanRunResult)
def run_cleaning(
    payload: CleanRunRequest | None = None,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> CleanRunResult:
    """Run Cleaner & PII Redaction Agent synchronously on workspace RawItems."""
    req = payload or CleanRunRequest()
    try:
        return CleanerService.clean_workspace_batch(
            db,
            workspace_id=current_user.workspace_id,
            raw_item_ids=req.raw_item_ids,
            limit=req.limit,
            force=req.force,
            actor_user_id=current_user.id,
        )
    except CleanerNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post(
    "/run/async",
    response_model=AsyncCleanResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def run_cleaning_async(
    payload: CleanRunRequest | None = None,
    current_user: User = Depends(require_admin),
) -> AsyncCleanResponse:
    """Enqueue Cleaner & PII Redaction task onto Celery/Redis."""
    req = payload or CleanRunRequest()
    task = clean_raw_items_task.delay(
        workspace_id=current_user.workspace_id,
        raw_item_ids=req.raw_item_ids,
        limit=req.limit,
        force=req.force,
        actor_user_id=current_user.id,
    )
    return AsyncCleanResponse(
        status="queued",
        task_id=str(task.id),
        workspace_id=current_user.workspace_id,
    )


@router.get("/clean-items", response_model=list[CleanItemResponse])
def list_clean_items(
    source: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[CleanItemResponse]:
    """List cleaned items isolated to the authenticated user's workspace and ACL."""
    user_acl = resolve_user_acl(db, current_user)
    rows = CleanerService.list_clean_items(
        db,
        workspace_id=current_user.workspace_id,
        source=source,
        status=status_filter,
        limit=limit,
        offset=offset,
        user_acl=user_acl,
    )
    return [_to_response(row) for row in rows]


@router.get("/clean-items/{clean_item_id}", response_model=CleanItemResponse)
def get_clean_item(
    clean_item_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CleanItemResponse:
    """Fetch a single CleanItem with its provenance offset map if caller passes ACL."""
    user_acl = resolve_user_acl(db, current_user)
    try:
        row = CleanerService.get_clean_item(
            db,
            workspace_id=current_user.workspace_id,
            clean_item_id=clean_item_id,
            user_acl=user_acl,
        )
        return _to_response(row)
    except CleanerAccessDeniedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except CleanerNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get("/clean-items/{clean_item_id}/resolve-span", response_model=SpanResolutionResponse)
def resolve_clean_span(
    clean_item_id: str,
    clean_start: int = Query(..., ge=0),
    clean_end: int = Query(..., gt=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SpanResolutionResponse:
    """Translate character offsets in `cleaned_text` back to `RawItem.raw_text` offsets."""
    user_acl = resolve_user_acl(db, current_user)
    try:
        row, mapped = CleanerService.resolve_raw_span(
            db,
            workspace_id=current_user.workspace_id,
            clean_item_id=clean_item_id,
            clean_start=clean_start,
            clean_end=clean_end,
            user_acl=user_acl,
        )
    except CleanerAccessDeniedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except CleanerNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    if mapped is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Clean span did not map to any raw text range",
        )
    return SpanResolutionResponse(
        clean_item_id=row.id,
        raw_item_id=row.raw_item_id,
        clean_start=clean_start,
        clean_end=clean_end,
        raw_start=mapped[0],
        raw_end=mapped[1],
    )
