import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import jwt
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.core.config import get_settings
from app.core.security import (
    create_oauth_state_token,
    decrypt_secret,
    encrypt_secret,
    verify_oauth_state_token,
)
from app.models.governance import AuditLog
from app.models.ingestion import Connection, SyncState
from app.schemas.ingestion import RawItemIngest
from app.schemas.sources import (
    SourceConnectorResponse,
    SourceConnectRequest,
    SourceConnectResponse,
    SyncStateSummary,
    TranscriptUploadResponse,
)
from app.services.collector import CollectorService


def _ensure_connectors_importable() -> None:
    try:
        import connectors  # noqa: F401
    except ModuleNotFoundError:
        repo_root = Path(__file__).resolve().parents[3]
        if str(repo_root) not in sys.path:
            sys.path.insert(0, str(repo_root))


_ensure_connectors_importable()

from connectors import (  # noqa: E402
    CONNECTOR_REGISTRY,
    ConnectorCredentialsError,
    parse_transcript_upload,
)

SOURCE_DISPLAY_NAMES: dict[str, str] = {
    "slack": "Slack",
    "gmail": "Gmail",
    "drive": "Google Drive",
    "meetings": "Meeting Transcripts",
}


class SourceNotFoundError(LookupError):
    """Raised when a connection does not exist in the caller's workspace."""


class SourceConfigurationError(ValueError):
    """Raised on unsupported source type, missing OAuth token, or invalid OAuth state."""


class MissingOAuthCredentialsError(RuntimeError):
    """Raised when provider OAuth client credentials are not configured in .env."""


def _serialize_connection(conn: Connection, sync_state: SyncState | None) -> SourceConnectorResponse:
    return SourceConnectorResponse(
        id=conn.id,
        workspace_id=conn.workspace_id,
        type=conn.type,
        name=conn.name,
        status=conn.status,
        scope_summary=conn.scope_summary,
        channels_or_labels=list(conn.channels_or_labels or []),
        excluded_channels_or_labels=list(conn.excluded_channels_or_labels or []),
        last_sync=conn.last_sync,
        items_ingested=conn.items_ingested,
        has_credentials=bool(conn.encrypted_token),
        sync_state=(
            SyncStateSummary(
                status=sync_state.status,
                sync_mode=sync_state.sync_mode,
                cursor=sync_state.cursor,
                last_items_synced=sync_state.last_items_synced,
                last_synced_at=sync_state.last_synced_at,
                last_error=sync_state.last_error,
            )
            if sync_state is not None
            else None
        ),
    )


def _get_or_create_sync_state(db: Session, connection_id: str) -> SyncState:
    state = db.scalar(select(SyncState).where(SyncState.connection_id == connection_id))
    if state is None:
        state = SyncState(connection_id=connection_id, status="idle", sync_mode="initial")
        db.add(state)
        db.flush()
    return state


def _oauth_credentials_for(source_type: str) -> tuple[str, str]:
    settings = get_settings()
    if source_type == "slack":
        return settings.slack_client_id.strip(), settings.slack_client_secret.strip()
    if source_type in {"gmail", "drive"}:
        return settings.google_client_id.strip(), settings.google_client_secret.strip()
    return "", ""


def _default_redirect_uri(source_type: str, override: str | None = None) -> str:
    if override:
        return override
    base = get_settings().oauth_redirect_base_url.rstrip("/")
    return f"{base}/sources/{source_type}/callback"


class SourceService:
    """Manages source connections, OAuth CSRF state, encrypted tokens, and sync orchestration."""

    @staticmethod
    def list_sources(db: Session, *, workspace_id: str) -> list[SourceConnectorResponse]:
        rows = db.scalars(
            select(Connection)
            .options(joinedload(Connection.sync_states))
            .where(Connection.workspace_id == workspace_id)
            .order_by(Connection.created_at)
        ).unique().all()
        return [
            _serialize_connection(row, row.sync_states[0] if row.sync_states else None)
            for row in rows
        ]

    @staticmethod
    def get_workspace_connection(
        db: Session, *, workspace_id: str, connection_id: str
    ) -> tuple[Connection, SyncState]:
        conn = db.scalar(
            select(Connection)
            .options(joinedload(Connection.sync_states))
            .where(Connection.id == connection_id, Connection.workspace_id == workspace_id)
        )
        if conn is None:
            raise SourceNotFoundError(f"Source connection '{connection_id}' not found")
        sync_state = conn.sync_states[0] if conn.sync_states else _get_or_create_sync_state(db, conn.id)
        return conn, sync_state

    @staticmethod
    def start_connect(
        db: Session,
        *,
        workspace_id: str,
        user_id: str,
        source_type: str,
        payload: SourceConnectRequest | None = None,
    ) -> SourceConnectResponse:
        normalized = source_type.strip().lower()
        if normalized not in SOURCE_DISPLAY_NAMES:
            raise SourceConfigurationError(
                f"Unsupported source type '{source_type}'. Supported types: slack, gmail, drive, meetings."
            )

        req = payload or SourceConnectRequest()
        conn = db.scalar(
            select(Connection)
            .options(joinedload(Connection.sync_states))
            .where(Connection.workspace_id == workspace_id, Connection.type == normalized)
        )
        if conn is None:
            conn = Connection(
                workspace_id=workspace_id,
                type=normalized,
                name=req.name or SOURCE_DISPLAY_NAMES[normalized],
                status="disconnected",
                scope_summary="Read-only OAuth" if normalized != "meetings" else "Transcript upload (.txt/.vtt)",
                channels_or_labels=req.channels_or_labels,
                excluded_channels_or_labels=req.excluded_channels_or_labels,
            )
            db.add(conn)
            db.flush()
        else:
            if req.name:
                conn.name = req.name
            if req.channels_or_labels:
                conn.channels_or_labels = req.channels_or_labels
            if req.excluded_channels_or_labels:
                conn.excluded_channels_or_labels = req.excluded_channels_or_labels

        sync_state = _get_or_create_sync_state(db, conn.id)

        if normalized == "meetings":
            conn.status = "connected"
            sync_state.last_error = None
            db.add(
                AuditLog(
                    workspace_id=workspace_id,
                    actor_user_id=user_id,
                    action="sources.connected",
                    resource_type="connection",
                    resource_id=conn.id,
                    details={"type": normalized},
                )
            )
            db.commit()
            db.refresh(conn)
            db.refresh(sync_state)
            return SourceConnectResponse(
                status="connected",
                message="Meeting transcript upload source is ready.",
                source=_serialize_connection(conn, sync_state),
            )

        connector = CONNECTOR_REGISTRY[normalized]
        client_id, client_secret = _oauth_credentials_for(normalized)
        if not client_id or not client_secret:
            env_hint = (
                "SLACK_CLIENT_ID and SLACK_CLIENT_SECRET"
                if normalized == "slack"
                else "GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET"
            )
            msg = (
                f"Missing {env_hint} in environment. Configure them in .env based on .env.example "
                f"before starting {SOURCE_DISPLAY_NAMES[normalized]} OAuth."
            )
            sync_state.status = "error"
            sync_state.last_error = msg
            db.commit()
            raise MissingOAuthCredentialsError(msg)

        state_token = create_oauth_state_token(
            workspace_id=workspace_id,
            user_id=user_id,
            source_type=normalized,
            connection_id=conn.id,
        )
        redirect_uri = _default_redirect_uri(normalized, req.redirect_uri)
        auth_url = connector.build_authorization_url(
            client_id=client_id,
            redirect_uri=redirect_uri,
            state=state_token,
        )
        conn.scope_summary = f"Read-only ({', '.join(connector.readonly_scopes)})"
        sync_state.last_error = None

        db.add(
            AuditLog(
                workspace_id=workspace_id,
                actor_user_id=user_id,
                action="sources.oauth_started",
                resource_type="connection",
                resource_id=conn.id,
                details={"type": normalized},
            )
        )
        db.commit()
        db.refresh(conn)
        db.refresh(sync_state)

        return SourceConnectResponse(
            status="pending_oauth",
            authorization_url=auth_url,
            state=state_token,
            message=f"Redirect user to {SOURCE_DISPLAY_NAMES[normalized]} read-only OAuth consent.",
            source=_serialize_connection(conn, sync_state),
        )

    @staticmethod
    def complete_oauth_callback(
        db: Session,
        *,
        source_type: str,
        code: str,
        state: str,
        redirect_uri: str | None = None,
    ) -> SourceConnectorResponse:
        normalized = source_type.strip().lower()
        if normalized not in CONNECTOR_REGISTRY:
            raise SourceConfigurationError(f"OAuth callback not supported for '{source_type}'")

        try:
            claims = verify_oauth_state_token(state, expected_source_type=normalized)
        except (jwt.PyJWTError, ValueError) as exc:
            raise SourceConfigurationError(f"Invalid OAuth state: {exc}") from exc

        workspace_id = str(claims["workspace_id"])
        connection_id = str(claims["connection_id"])
        user_id = str(claims.get("user_id", "")) or None

        conn, sync_state = SourceService.get_workspace_connection(
            db, workspace_id=workspace_id, connection_id=connection_id
        )

        client_id, client_secret = _oauth_credentials_for(normalized)
        if not client_id or not client_secret:
            raise MissingOAuthCredentialsError(
                f"Missing OAuth client credentials for '{normalized}' in .env (see .env.example)."
            )

        connector = CONNECTOR_REGISTRY[normalized]
        bundle = connector.exchange_code(
            client_id=client_id,
            client_secret=client_secret,
            code=code,
            redirect_uri=_default_redirect_uri(normalized, redirect_uri),
        )

        token_payload = json.dumps(
            {
                "access_token": bundle.access_token,
                "refresh_token": bundle.refresh_token,
                "token_type": bundle.token_type,
                "scope": bundle.scope,
            }
        )
        conn.encrypted_token = encrypt_secret(token_payload)
        conn.status = "connected"
        conn.scope_summary = f"Read-only ({bundle.scope})"
        sync_state.last_error = None

        db.add(
            AuditLog(
                workspace_id=workspace_id,
                actor_user_id=user_id,
                action="sources.oauth_completed",
                resource_type="connection",
                resource_id=conn.id,
                details={"type": normalized},
            )
        )
        db.commit()
        db.refresh(conn)
        db.refresh(sync_state)
        return _serialize_connection(conn, sync_state)

    @staticmethod
    def prepare_sync(
        db: Session,
        *,
        workspace_id: str,
        user_id: str,
        connection_id: str,
        incremental: bool = True,
    ) -> tuple[Connection, SyncState, str]:
        conn, sync_state = SourceService.get_workspace_connection(
            db, workspace_id=workspace_id, connection_id=connection_id
        )

        if conn.type in CONNECTOR_REGISTRY and not conn.encrypted_token:
            raise SourceConfigurationError(
                f"Source '{conn.name}' has no OAuth credentials stored. Complete OAuth connect first."
            )

        sync_mode = "incremental" if (incremental and sync_state.cursor) else "initial"
        sync_state.status = "queued"
        sync_state.sync_mode = sync_mode
        sync_state.last_error = None

        db.add(
            AuditLog(
                workspace_id=workspace_id,
                actor_user_id=user_id,
                action="sources.sync_triggered",
                resource_type="connection",
                resource_id=conn.id,
                details={"sync_mode": sync_mode},
            )
        )
        db.commit()
        db.refresh(conn)
        db.refresh(sync_state)
        return conn, sync_state, sync_mode

    @staticmethod
    def execute_sync(
        db: Session,
        *,
        workspace_id: str,
        connection_id: str,
        incremental: bool = True,
        actor_user_id: str | None = None,
    ) -> tuple[Connection, SyncState, int]:
        conn, sync_state = SourceService.get_workspace_connection(
            db, workspace_id=workspace_id, connection_id=connection_id
        )
        sync_mode = "incremental" if (incremental and sync_state.cursor) else "initial"
        sync_state.status = "syncing"
        sync_state.sync_mode = sync_mode
        sync_state.last_error = None
        db.commit()

        try:
            if conn.type == "meetings":
                now = datetime.now(UTC)
                sync_state.status = "completed"
                sync_state.last_synced_at = now
                sync_state.last_items_synced = 0
                conn.last_sync = now
                db.commit()
                db.refresh(conn)
                db.refresh(sync_state)
                return conn, sync_state, 0

            if conn.type not in CONNECTOR_REGISTRY:
                raise SourceConfigurationError(f"Unsupported connector type '{conn.type}'")

            if not conn.encrypted_token:
                raise ConnectorCredentialsError(
                    f"Missing encrypted OAuth token for connection '{conn.id}'"
                )

            token_data = json.loads(decrypt_secret(conn.encrypted_token))
            access_token = token_data.get("access_token", "")
            connector = CONNECTOR_REGISTRY[conn.type]
            cursor = sync_state.cursor if incremental else None

            batch = connector.fetch_items(
                access_token=access_token,
                included_scopes=list(conn.channels_or_labels or []),
                excluded_scopes=list(conn.excluded_channels_or_labels or []),
                cursor=cursor,
            )

            ingested_count = 0
            if batch.items:
                validated = [RawItemIngest.model_validate(item) for item in batch.items]
                result = CollectorService.ingest_batch(
                    db,
                    workspace_id=workspace_id,
                    items=validated,
                    connection_id=conn.id,
                    actor_user_id=actor_user_id,
                )
                ingested_count = result.ingested_count

            now = datetime.now(UTC)
            if batch.next_cursor:
                sync_state.cursor = batch.next_cursor
            sync_state.status = "completed"
            sync_state.last_synced_at = now
            sync_state.last_items_synced = ingested_count
            sync_state.last_error = None
            conn.status = "connected"
            conn.last_sync = now
            db.commit()
            db.refresh(conn)
            db.refresh(sync_state)
            return conn, sync_state, ingested_count
        except Exception as exc:
            db.rollback()
            conn, sync_state = SourceService.get_workspace_connection(
                db, workspace_id=workspace_id, connection_id=connection_id
            )
            sync_state.status = "error"
            sync_state.last_error = str(exc)[:1000]
            db.commit()
            raise

    @staticmethod
    def ingest_transcript_upload(
        db: Session,
        *,
        workspace_id: str,
        user_id: str,
        filename: str,
        raw_bytes: bytes,
        title: str | None = None,
        meeting_date: datetime | None = None,
        connection_id: str | None = None,
    ) -> TranscriptUploadResponse:
        normalized_dict = parse_transcript_upload(
            filename=filename,
            raw_bytes=raw_bytes,
            title=title,
            meeting_date=meeting_date,
        )

        if connection_id:
            conn, sync_state = SourceService.get_workspace_connection(
                db, workspace_id=workspace_id, connection_id=connection_id
            )
        else:
            conn = db.scalar(
                select(Connection)
                .options(joinedload(Connection.sync_states))
                .where(Connection.workspace_id == workspace_id, Connection.type == "meetings")
            )
            if conn is None:
                conn = Connection(
                    workspace_id=workspace_id,
                    type="meetings",
                    name="Meeting Transcripts",
                    status="connected",
                    scope_summary="Transcript upload (.txt/.vtt)",
                )
                db.add(conn)
                db.flush()
            sync_state = _get_or_create_sync_state(db, conn.id)

        conn.status = "connected"
        item = RawItemIngest.model_validate(normalized_dict)
        result = CollectorService.ingest_batch(
            db,
            workspace_id=workspace_id,
            items=[item],
            connection_id=conn.id,
            actor_user_id=user_id,
        )

        now = datetime.now(UTC)
        sync_state.status = "completed"
        sync_state.sync_mode = "incremental"
        sync_state.last_synced_at = now
        sync_state.last_items_synced = result.ingested_count
        sync_state.last_error = None
        conn.last_sync = now
        db.commit()

        return TranscriptUploadResponse(
            connection_id=conn.id,
            file_name=str(normalized_dict["source_metadata"]["file_name"]),
            ingested_count=result.ingested_count,
            duplicate_count=result.duplicate_count,
            item_ids=result.item_ids,
        )
