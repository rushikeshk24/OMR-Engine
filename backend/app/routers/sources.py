from datetime import datetime
from typing import Any

from connectors import (
    BaseGoogleWorkspaceClient,
    BaseSlackClient,
    ConnectorSyncError,
    TranscriptValidationError,
)
from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
    status,
)
from sqlalchemy.orm import Session

from app.db.postgres import get_db
from app.models.workspace import User
from app.schemas.sources import (
    GoogleOrgConnectRequest,
    GoogleOrgConnectResponse,
    SlackChannelResponse,
    SourceConnectorResponse,
    SourceConnectRequest,
    SourceConnectResponse,
    SourceDisconnectResponse,
    SourceOAuthCallbackRequest,
    SourceScopeUpdateRequest,
    SourceSyncRequest,
    SourceSyncResponse,
    TranscriptUploadResponse,
)
from app.services.rbac import require_admin
from app.services.sources import (
    MissingOAuthCredentialsError,
    SlackWebhookSignatureError,
    SourceConfigurationError,
    SourceNotFoundError,
    SourceService,
    _serialize_connection,
    get_google_workspace_client,
    get_slack_client,
)
from app.tasks.ingestion import sync_source_task

router = APIRouter(prefix="/sources", tags=["sources"])


@router.get("", response_model=list[SourceConnectorResponse])
def list_sources(
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[SourceConnectorResponse]:
    """List workspace-owned connectors and sync status (ADMIN only, no tokens returned)."""
    return SourceService.list_sources(db, workspace_id=current_user.workspace_id)


@router.get("/slack/channels", response_model=list[SlackChannelResponse])
def list_slack_channels(
    exclude_private: bool = Query(default=False),
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
    slack_client: BaseSlackClient = Depends(get_slack_client),
) -> list[SlackChannelResponse]:
    """List Slack workspace channels using the encrypted workspace bot token (ADMIN only)."""
    try:
        return SourceService.list_slack_channels(
            db,
            workspace_id=current_user.workspace_id,
            exclude_private=exclude_private,
            slack_client=slack_client,
        )
    except SourceConfigurationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except MissingOAuthCredentialsError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    except ConnectorSyncError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc


@router.post("/slack/events")
async def slack_events_webhook(
    request: Request,
    workspace_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Slack Events API webhook with HMAC-SHA256 signing-secret verification & idempotency."""
    raw_body = await request.body()
    timestamp = request.headers.get("X-Slack-Request-Timestamp")
    signature = request.headers.get("X-Slack-Signature")
    try:
        return SourceService.handle_slack_webhook(
            db,
            raw_body=raw_body,
            timestamp=timestamp,
            signature=signature,
            workspace_id=workspace_id,
        )
    except MissingOAuthCredentialsError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    except SlackWebhookSignatureError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc
    except SourceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except SourceConfigurationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/google/connect-org", response_model=GoogleOrgConnectResponse)
def connect_google_org(
    payload: GoogleOrgConnectRequest,
    request: Request,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> GoogleOrgConnectResponse:
    """Configure workspace Google Workspace delegation (`org_delegated`) or `admin_oauth` fallback."""
    ip_address = request.client.host if request.client else None
    try:
        return SourceService.connect_google_org(
            db,
            workspace_id=current_user.workspace_id,
            user_id=current_user.id,
            payload=payload,
            ip_address=ip_address,
        )
    except SourceConfigurationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except MissingOAuthCredentialsError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc


@router.put("/{source_id}/scope", response_model=SourceConnectorResponse)
def update_source_scope(
    source_id: str,
    payload: SourceScopeUpdateRequest,
    request: Request,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> SourceConnectorResponse:
    """Set selected Slack channels, Google users/groups, Gmail labels, or Drive folders (ADMIN)."""
    ip_address = request.client.host if request.client else None
    try:
        return SourceService.update_scope(
            db,
            workspace_id=current_user.workspace_id,
            user_id=current_user.id,
            connection_id=source_id,
            payload=payload,
            ip_address=ip_address,
        )
    except SourceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except SourceConfigurationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/{source_type}/connect", response_model=SourceConnectResponse)
def connect_source(
    source_type: str,
    request: Request,
    payload: SourceConnectRequest | None = None,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> SourceConnectResponse:
    """Start read-only OAuth flow, store workspace Slack bot token, or ready meetings (ADMIN)."""
    ip_address = request.client.host if request.client else None
    try:
        return SourceService.start_connect(
            db,
            workspace_id=current_user.workspace_id,
            user_id=current_user.id,
            source_type=source_type,
            payload=payload,
            ip_address=ip_address,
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
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> TranscriptUploadResponse:
    """Upload a .txt or .vtt meeting transcript and ingest it via CollectorService (ADMIN)."""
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
    request: Request,
    payload: SourceSyncRequest | None = None,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> SourceSyncResponse:
    """Trigger initial backfill or incremental sync within scope via Celery/Redis (ADMIN)."""
    incremental = payload.incremental if payload is not None else True
    ip_address = request.client.host if request.client else None
    try:
        conn, sync_state, sync_mode = SourceService.prepare_sync(
            db,
            workspace_id=current_user.workspace_id,
            user_id=current_user.id,
            connection_id=source_id,
            incremental=incremental,
            ip_address=ip_address,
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


@router.delete("/{source_id}", response_model=SourceDisconnectResponse)
def disconnect_source(
    source_id: str,
    request: Request,
    delete_data: bool = Query(default=False),
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
    slack_client: BaseSlackClient = Depends(get_slack_client),
    google_client: BaseGoogleWorkspaceClient = Depends(get_google_workspace_client),
) -> SourceDisconnectResponse:
    """Disconnect a workspace source, revoke tokens, and apply workspace retention/deletion rules."""
    ip_address = request.client.host if request.client else None
    try:
        return SourceService.disconnect_source(
            db,
            workspace_id=current_user.workspace_id,
            user_id=current_user.id,
            connection_id=source_id,
            delete_data=delete_data,
            slack_client=slack_client,
            google_client=google_client,
            ip_address=ip_address,
        )
    except SourceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/{source_id}/disconnect", response_model=SourceDisconnectResponse)
def disconnect_source_post(
    source_id: str,
    request: Request,
    delete_data: bool = Query(default=False),
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
    slack_client: BaseSlackClient = Depends(get_slack_client),
    google_client: BaseGoogleWorkspaceClient = Depends(get_google_workspace_client),
) -> SourceDisconnectResponse:
    """POST alias to disconnect a workspace source, revoke tokens, and apply retention rules."""
    return disconnect_source(
        source_id=source_id,
        request=request,
        delete_data=delete_data,
        current_user=current_user,
        db=db,
        slack_client=slack_client,
        google_client=google_client,
    )
