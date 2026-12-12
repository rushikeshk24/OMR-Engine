import sys
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.db.postgres import get_db
from app.models.workspace import User
from app.schemas.ingestion import (
    AsyncIngestResponse,
    CollectorIngestBatchRequest,
    CollectorIngestResult,
    RawItemIngest,
    RawItemResponse,
    SyntheticIngestRequest,
)
from app.security.acl import resolve_user_acl
from app.services.collector import CollectorService, CollectorValidationError
from app.services.rbac import get_current_user, require_admin
from app.tasks.ingestion import collect_batch_task, ingest_synthetic_dataset_task

router = APIRouter(prefix="/ingestion", tags=["ingestion"])


def _generate_synthetic(count: int, seed: int, include_restricted: bool = False):
    try:
        from data.synthetic_generator import generate_synthetic_items
    except ModuleNotFoundError:
        repo_root = Path(__file__).resolve().parents[3]
        if str(repo_root) not in sys.path:
            sys.path.insert(0, str(repo_root))
        from data.synthetic_generator import generate_synthetic_items
    return generate_synthetic_items(count=count, seed=seed, include_restricted=include_restricted)


@router.post("/collect", response_model=CollectorIngestResult)
def collect_items(
    payload: CollectorIngestBatchRequest,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> CollectorIngestResult:
    """Collect and persist normalized source items idempotently to `raw_items`."""
    try:
        return CollectorService.ingest_batch(
            db,
            workspace_id=current_user.workspace_id,
            items=payload.items,
            connection_id=payload.connection_id,
            actor_user_id=current_user.id,
        )
    except CollectorValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post(
    "/collect/async",
    response_model=AsyncIngestResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def collect_items_async(
    payload: CollectorIngestBatchRequest,
    current_user: User = Depends(require_admin),
) -> AsyncIngestResponse:
    """Enqueue normalized source items onto Celery/Redis for background collection."""
    serialized = [item.model_dump(mode="json") for item in payload.items]
    task = collect_batch_task.delay(
        workspace_id=current_user.workspace_id,
        items=serialized,
        connection_id=payload.connection_id,
        actor_user_id=current_user.id,
    )
    return AsyncIngestResponse(
        status="queued",
        task_id=str(task.id),
        workspace_id=current_user.workspace_id,
        item_count=len(payload.items),
    )


@router.post("/synthetic", response_model=CollectorIngestResult | AsyncIngestResponse)
def ingest_synthetic(
    payload: SyntheticIngestRequest,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> CollectorIngestResult | AsyncIngestResponse:
    """Generate synthetic organizational data and ingest it through the Collector path."""
    if payload.async_mode:
        task = ingest_synthetic_dataset_task.delay(
            workspace_id=current_user.workspace_id,
            count=payload.count,
            seed=payload.seed,
            include_restricted=payload.include_restricted,
            connection_id=payload.connection_id,
            actor_user_id=current_user.id,
        )
        return AsyncIngestResponse(
            status="queued",
            task_id=str(task.id),
            workspace_id=current_user.workspace_id,
            item_count=payload.count,
        )

    raw_records = _generate_synthetic(
        count=payload.count,
        seed=payload.seed,
        include_restricted=payload.include_restricted,
    )
    items = [RawItemIngest.model_validate(item) for item in raw_records]
    try:
        return CollectorService.ingest_batch(
            db,
            workspace_id=current_user.workspace_id,
            items=items,
            connection_id=payload.connection_id,
            actor_user_id=current_user.id,
        )
    except CollectorValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/raw-items", response_model=list[RawItemResponse])
def list_raw_items(
    source: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[RawItemResponse]:
    """List raw ingested items isolated to the authenticated user's workspace and ACL."""
    user_acl = resolve_user_acl(db, current_user)
    rows = CollectorService.list_raw_items(
        db,
        workspace_id=current_user.workspace_id,
        source=source,
        limit=limit,
        offset=offset,
        user_acl=user_acl,
    )
    return [
        RawItemResponse(
            id=row.id,
            workspace_id=row.workspace_id,
            connection_id=row.connection_id,
            source=row.source,
            source_id=row.source_id,
            author=row.author,
            channel_or_subject=row.channel_or_subject,
            url=row.url,
            raw_text=row.raw_text,
            content_hash=row.content_hash,
            access_scope=row.access_scope,
            source_metadata=row.source_metadata,
            source_timestamp=row.source_timestamp,
            created_at=row.created_at,
        )
        for row in rows
    ]
