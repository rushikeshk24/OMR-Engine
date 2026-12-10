from datetime import datetime

from connectors import ConnectorSyncError, TranscriptValidationError
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from sqlalchemy.orm import Session

from app.db.postgres import get_db
from app.models.workspace import User
from app.schemas.sources import (
    SourceConnectorResponse,
    SourceConnectRequest,
    SourceConnectResponse,
    SourceOAuthCallbackRequest,
    SourceSyncRequest,
    SourceSyncResponse,
    TranscriptUploadResponse,
)
from app.services.rbac import get_current_user, require_capability
from app.services.sources import (
    MissingOAuthCredentialsError,
    SourceConfigurationError,
    SourceNotFoundError,
    SourceService,
    _serialize_connection,
)
from app.tasks.ingestion import sync_source_task

router = APIRouter(prefix="/sources", tags=["sources"])


@router.get("", response_model=list[SourceConnectorResponse])
def list_sources(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[SourceConnectorResponse]:
    """List connectors and sync status for the caller's workspace (spec.md §9)."""
    return SourceService.list_sources(db, workspace_id=current_user.workspace_id)


@router.post("/{source_type}/connect", response_model=SourceConnectResponse)
def connect_source(
    source_type: str,
    payload: SourceConnectRequest | None = None,
    current_user: User = Depends(require_capability("manage_sources")),
    db: Session = Depends(get_db),
) -> SourceConnectResponse:
    """Start read-only OAuth flow or register a meeting transcript source (spec.md §9)."""
    try:
        return SourceService.start_connect(
            db,
            workspace_id=current_user.workspace_id,
            user_id=current_user.id,
            source_type=source_type,
            payload=payload,
        )
    except SourceConfigurationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except MissingOAuthCredentialsError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc


@router.get("/{source_type}/callback", response_model=SourceConnectorResponse)
def oauth_callback_get(
    source_type: str,
    code: str = Query(..., min_length=1),
    state: str = Query(..., min_length=1),
    redirect_uri: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> SourceConnectorResponse:
    """Handle OAuth redirect callback, verify CSRF state, and store Fernet-encrypted tokens."""
    try:
        return SourceService.complete_oauth_callback(
            db,
            source_type=source_type,
            code=code,
            state=state,
            redirect_uri=redirect_uri,
        )
    except (SourceConfigurationError, SourceNotFoundError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except MissingOAuthCredentialsError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    except ConnectorSyncError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc


@router.post("/{source_type}/callback", response_model=SourceConnectorResponse)
def oauth_callback_post(
    source_type: str,
    payload: SourceOAuthCallbackRequest,
    db: Session = Depends(get_db),
) -> SourceConnectorResponse:
    """Handle programmatic OAuth code/state completion with CSRF validation."""
    try:
        return SourceService.complete_oauth_callback(
            db,
            source_type=source_type,
            code=payload.code,
            state=payload.state,
            redirect_uri=payload.redirect_uri,
        )
    except (SourceConfigurationError, SourceNotFoundError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except MissingOAuthCredentialsError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    except ConnectorSyncError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc


@router.post("/meetings/upload", response_model=TranscriptUploadResponse)
async def upload_meeting_transcript(
    file: UploadFile = File(...),
    title: str | None = Form(default=None),
    meeting_date: datetime | None = Form(default=None),
    connection_id: str | None = Form(default=None),
    current_user: User = Depends(require_capability("manage_sources")),
    db: Session = Depends(get_db),
) -> TranscriptUploadResponse:
    """Upload a .txt or .vtt meeting transcript and ingest it via CollectorService."""
    raw_bytes = await file.read()
    try:
        return SourceService.ingest_transcript_upload(
            db,
            workspace_id=current_user.workspace_id,
            user_id=current_user.id,
            filename=file.filename or "",
            raw_bytes=raw_bytes,
            title=title,
            meeting_date=meeting_date,
            connection_id=connection_id,
        )
    except TranscriptValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except SourceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/{source_id}/sync", response_model=SourceSyncResponse)
def trigger_source_sync(
    source_id: str,
    payload: SourceSyncRequest | None = None,
    current_user: User = Depends(require_capability("manage_sources")),
    db: Session = Depends(get_db),
) -> SourceSyncResponse:
    """Trigger initial or incremental sync for a workspace source via Celery/Redis (spec.md §9)."""
    incremental = payload.incremental if payload is not None else True
    try:
        conn, sync_state, sync_mode = SourceService.prepare_sync(
            db,
            workspace_id=current_user.workspace_id,
            user_id=current_user.id,
            connection_id=source_id,
            incremental=incremental,
        )
    except SourceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except SourceConfigurationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    task = sync_source_task.delay(
        workspace_id=current_user.workspace_id,
        connection_id=conn.id,
        incremental=incremental,
        actor_user_id=current_user.id,
    )
    return SourceSyncResponse(
        status="queued",
        task_id=str(task.id),
        sync_mode=sync_mode,
        synced_at=sync_state.last_synced_at,
        items_ingested=conn.items_ingested,
        source=_serialize_connection(conn, sync_state),
    )
