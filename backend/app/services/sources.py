import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import jwt
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.core.config import get_settings
from app.core.security import (
    create_oauth_state_token,
    decrypt_secret,
    encrypt_secret,
    verify_oauth_state_token,
)
from app.models.governance import AuditLog
from app.models.ingestion import Connection, RawItem, SyncState, WebhookEvent
from app.models.workspace import Workspace
from app.schemas.ingestion import RawItemIngest
from app.schemas.sources import (
    GoogleOrgConnectRequest,
    GoogleOrgConnectResponse,
    SlackChannelResponse,
    SourceConnectorResponse,
    SourceConnectRequest,
    SourceConnectResponse,
    SourceDisconnectResponse,
    SourceScopeUpdateRequest,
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
    ORG_DELEGATED_SCOPES,
    BaseGoogleWorkspaceClient,
    BaseSlackClient,
    ConnectorCredentialsError,
    HttpxGoogleWorkspaceClient,
    HttpxSlackClient,
    SlackConnector,
    parse_service_account_info,
    parse_transcript_upload,
    verify_slack_signature,
)

SOURCE_DISPLAY_NAMES: dict[str, str] = {
    "slack": "Slack",
    "gmail": "Gmail",
    "drive": "Google Drive",
    "meet": "Google Meet",
    "meetings": "Meeting Transcripts",
}


class SourceNotFoundError(LookupError):
    """Raised when a connection does not exist in the caller's workspace."""


class SourceConfigurationError(ValueError):
    """Raised on unsupported source type, missing credentials/token, or invalid state/scope."""


class MissingOAuthCredentialsError(RuntimeError):
    """Raised when required provider credentials/secrets are not configured in .env."""


class SlackWebhookSignatureError(PermissionError):
    """Raised when a Slack Events API request fails HMAC signature verification."""


def get_slack_client() -> BaseSlackClient:
    """Factory for Slack Web API client (overridable via FastAPI dependency or monkeypatch)."""
    return HttpxSlackClient()


def get_google_workspace_client() -> BaseGoogleWorkspaceClient:
    """Factory for Google Workspace client (overridable via FastAPI dependency or monkeypatch)."""
    return HttpxGoogleWorkspaceClient()


def _serialize_connection(conn: Connection, sync_state: SyncState | None) -> SourceConnectorResponse:
    return SourceConnectorResponse(
        id=conn.id,
        workspace_id=conn.workspace_id,
        type=conn.type,
        name=conn.name,
        owner_type=conn.owner_type,
        connected_by=conn.connected_by,
        auth_mode=conn.auth_mode,
        status=conn.status,
        scope_summary=conn.scope_summary,
        scope=dict(conn.scope or {}),
        channels_or_labels=list(conn.channels_or_labels or []),
        excluded_channels_or_labels=list(conn.excluded_channels_or_labels or []),
        last_sync=conn.last_sync,
        last_sync_at=conn.last_sync_at or conn.last_sync,
        items_ingested=conn.items_ingested,
        has_credentials=bool(conn.encrypted_credentials or conn.encrypted_token),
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
    if source_type in {"gmail", "drive", "meet"}:
        return settings.google_client_id.strip(), settings.google_client_secret.strip()
    return "", ""


def _default_redirect_uri(source_type: str, override: str | None = None) -> str:
    settings = get_settings()
    if override:
        raw = override.strip()
        parsed = urlparse(raw)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc or parsed.username or parsed.password:
            raise SourceConfigurationError("Invalid OAuth redirect_uri format")
        allowed_origins = {
            f"{urlparse(u).scheme}://{urlparse(u).netloc}".lower()
            for u in [
                settings.oauth_redirect_base_url,
                settings.app_base_url,
                *settings.cors_origin_list,
            ]
            if u and urlparse(u).netloc
        }
        candidate_origin = f"{parsed.scheme}://{parsed.netloc}".lower()
        if candidate_origin not in allowed_origins:
            raise SourceConfigurationError(
                f"Untrusted OAuth redirect_uri origin '{candidate_origin}' is not in configured workspace origins"
            )
        return raw
    base = settings.oauth_redirect_base_url.rstrip("/")
    return f"{base}/sources/{source_type}/callback"


def _decrypt_connection_payload(conn: Connection) -> dict[str, Any]:
    raw_cipher = conn.encrypted_credentials or conn.encrypted_token
    if not raw_cipher:
        return {}
    return dict(json.loads(decrypt_secret(raw_cipher)))


def _load_service_account_credentials(
    sa_input: dict[str, Any] | str | None, *, use_env_credentials: bool
) -> dict[str, Any]:
    if sa_input is not None:
        try:
            return parse_service_account_info(sa_input)
        except ConnectorCredentialsError as exc:
            raise SourceConfigurationError(str(exc)) from exc

    if use_env_credentials:
        settings = get_settings()
        if settings.google_service_account_json.strip():
            try:
                return parse_service_account_info(settings.google_service_account_json.strip())
            except ConnectorCredentialsError as exc:
                raise MissingOAuthCredentialsError(str(exc)) from exc
        if settings.google_service_account_file.strip():
            sa_path = Path(settings.google_service_account_file.strip())
            if not sa_path.is_file():
                raise MissingOAuthCredentialsError(
                    f"GOOGLE_SERVICE_ACCOUNT_FILE does not exist at '{sa_path}'."
                )
            try:
                return parse_service_account_info(sa_path.read_text(encoding="utf-8"))
            except ConnectorCredentialsError as exc:
                raise MissingOAuthCredentialsError(str(exc)) from exc

    raise MissingOAuthCredentialsError(
        "Missing Google Workspace service account credentials. Configure "
        "GOOGLE_SERVICE_ACCOUNT_JSON or GOOGLE_SERVICE_ACCOUNT_FILE in .env (see .env.example)."
    )


def _normalize_scope_dict(source_type: str, payload: SourceScopeUpdateRequest) -> dict[str, Any]:
    scope = {
        "channel_ids": [c.strip() for c in payload.channel_ids if c and c.strip()],
        "exclude_private": bool(payload.exclude_private),
        "users": [u.strip().lower() for u in payload.users if u and u.strip()],
        "groups": [g.strip().lower() for g in payload.groups if g and g.strip()],
        "gmail_labels": [lbl.strip() for lbl in payload.gmail_labels if lbl and lbl.strip()],
        "drive_folders": [f.strip() for f in payload.drive_folders if f and f.strip()],
        "include_meet_transcripts": bool(payload.include_meet_transcripts),
    }
    if source_type == "slack":
        return scope
    return scope


def _format_scope_summary(source_type: str, scope: dict[str, Any]) -> str:
    if source_type == "slack":
        ch_cnt = len(scope.get("channel_ids") or [])
        priv = "public only" if scope.get("exclude_private", True) else "public + private"
        return f"Slack org scope ({ch_cnt} channels, {priv})"
    if source_type in {"gmail", "drive", "meet"}:
        u_cnt = len(scope.get("users") or [])
        g_cnt = len(scope.get("groups") or [])
        return f"Google scope ({u_cnt} users, {g_cnt} groups)"
    return "Transcript upload (.txt/.vtt)"


def _record_audit(
    db: Session,
    *,
    workspace_id: str,
    user_id: str | None,
    action: str,
    resource_id: str,
    details: dict[str, Any] | None = None,
    ip_address: str | None = None,
) -> None:
    db.add(
        AuditLog(
            workspace_id=workspace_id,
            actor_user_id=user_id,
            action=action,
            resource_type="connection",
            resource_id=resource_id,
            details=details or {},
            ip_address=ip_address,
        )
    )


class SourceService:
    """Manages workspace-owned source connections, scopes, encrypted creds, webhooks, and syncs."""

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
    def _upsert_workspace_connection(
        db: Session,
        *,
        workspace_id: str,
        source_type: str,
        user_id: str,
        name: str | None = None,
        auth_mode: str = "admin_oauth",
    ) -> tuple[Connection, SyncState]:
        conn = db.scalar(
            select(Connection)
            .options(joinedload(Connection.sync_states))
            .where(Connection.workspace_id == workspace_id, Connection.type == source_type)
        )
        if conn is None:
            conn = Connection(
                workspace_id=workspace_id,
                type=source_type,
                name=name or SOURCE_DISPLAY_NAMES[source_type],
                owner_type="workspace",
                connected_by=user_id,
                auth_mode=auth_mode,
                status="disconnected",
                scope={},
            )
            db.add(conn)
            db.flush()
        else:
            conn.owner_type = "workspace"
            conn.connected_by = user_id
            conn.auth_mode = auth_mode
            if name:
                conn.name = name
        sync_state = _get_or_create_sync_state(db, conn.id)
        return conn, sync_state

    @staticmethod
    def start_connect(
        db: Session,
        *,
        workspace_id: str,
        user_id: str,
        source_type: str,
        payload: SourceConnectRequest | None = None,
        ip_address: str | None = None,
    ) -> SourceConnectResponse:
        normalized = source_type.strip().lower()
        if normalized not in SOURCE_DISPLAY_NAMES:
            raise SourceConfigurationError(
                f"Unsupported source type '{source_type}'. "
                "Supported types: slack, gmail, drive, meet, meetings."
            )

        req = payload or SourceConnectRequest()
        default_mode = "bot_token" if normalized == "slack" else (req.auth_mode or "admin_oauth")
        conn, sync_state = SourceService._upsert_workspace_connection(
            db,
            workspace_id=workspace_id,
            source_type=normalized,
            user_id=user_id,
            name=req.name,
            auth_mode=default_mode,
        )
        if req.channels_or_labels:
            conn.channels_or_labels = req.channels_or_labels
        if req.excluded_channels_or_labels:
            conn.excluded_channels_or_labels = req.excluded_channels_or_labels

        if normalized == "meetings":
            conn.status = "connected"
            conn.scope_summary = "Transcript upload (.txt/.vtt)"
            sync_state.last_error = None
            _record_audit(
                db,
                workspace_id=workspace_id,
                user_id=user_id,
                action="sources.connected",
                resource_id=conn.id,
                details={"type": normalized, "auth_mode": conn.auth_mode},
                ip_address=ip_address,
            )
            db.commit()
            db.refresh(conn)
            db.refresh(sync_state)
            return SourceConnectResponse(
                status="connected",
                message="Meeting transcript upload source is ready.",
                source=_serialize_connection(conn, sync_state),
            )

        if normalized == "slack":
            existing_scope = dict(conn.scope or {})
            existing_scope.setdefault("exclude_private", req.exclude_private)
            if req.channels_or_labels:
                existing_scope["channel_ids"] = list(req.channels_or_labels)
            if req.team_id:
                existing_scope["team_id"] = req.team_id.strip()
            conn.scope = existing_scope

            settings = get_settings()
            bot_token = (req.bot_token or "").strip()
            if not bot_token and req.use_env_bot_token:
                bot_token = settings.slack_bot_token.strip()
                if not bot_token:
                    msg = (
                        "Missing SLACK_BOT_TOKEN in environment. Set SLACK_BOT_TOKEN in .env "
                        "(see .env.example) before installing Slack."
                    )
                    sync_state.status = "error"
                    sync_state.last_error = msg
                    db.commit()
                    raise MissingOAuthCredentialsError(msg)

            if bot_token:
                cred_json = json.dumps(
                    {
                        "auth_mode": "bot_token",
                        "bot_token": bot_token,
                        "access_token": bot_token,
                        "team_id": req.team_id,
                        "scope": ",".join(CONNECTOR_REGISTRY["slack"].readonly_scopes),
                    }
                )
                ciphertext = encrypt_secret(cred_json)
                conn.encrypted_token = ciphertext
                conn.encrypted_credentials = ciphertext
                conn.auth_mode = "bot_token"
                conn.status = "connected"
                conn.scope_summary = _format_scope_summary("slack", conn.scope)
                sync_state.last_error = None
                _record_audit(
                    db,
                    workspace_id=workspace_id,
                    user_id=user_id,
                    action="sources.connected",
                    resource_id=conn.id,
                    details={"type": "slack", "auth_mode": "bot_token"},
                    ip_address=ip_address,
                )
                db.commit()
                db.refresh(conn)
                db.refresh(sync_state)
                return SourceConnectResponse(
                    status="connected",
                    message="Slack workspace bot token stored encrypted.",
                    source=_serialize_connection(conn, sync_state),
                )

        if normalized not in CONNECTOR_REGISTRY:
            raise SourceConfigurationError(
                "Use POST /sources/google/connect-org to configure Google Meet transcripts."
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

        _record_audit(
            db,
            workspace_id=workspace_id,
            user_id=user_id,
            action="sources.oauth_started",
            resource_id=conn.id,
            details={"type": normalized, "auth_mode": conn.auth_mode},
            ip_address=ip_address,
        )
        db.commit()
        db.refresh(conn)
        db.refresh(sync_state)

        return SourceConnectResponse(
            status="pending_oauth",
            authorization_url=auth_url,
            state=state_token,
            message=f"Redirect admin to {SOURCE_DISPLAY_NAMES[normalized]} read-only OAuth consent.",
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

        auth_mode = "bot_token" if normalized == "slack" else "admin_oauth"
        token_payload = json.dumps(
            {
                "auth_mode": auth_mode,
                "access_token": bundle.access_token,
                "bot_token": bundle.access_token if normalized == "slack" else None,
                "refresh_token": bundle.refresh_token,
                "token_type": bundle.token_type,
                "scope": bundle.scope,
            }
        )
        ciphertext = encrypt_secret(token_payload)
        conn.encrypted_token = ciphertext
        conn.encrypted_credentials = ciphertext
        conn.owner_type = "workspace"
        conn.auth_mode = auth_mode
        conn.status = "connected"
        conn.scope_summary = f"Read-only ({bundle.scope})"
        sync_state.last_error = None

        _record_audit(
            db,
            workspace_id=workspace_id,
            user_id=user_id,
            action="sources.oauth_completed",
            resource_id=conn.id,
            details={"type": normalized, "auth_mode": auth_mode},
        )
        db.commit()
        db.refresh(conn)
        db.refresh(sync_state)
        return _serialize_connection(conn, sync_state)

    @staticmethod
    def connect_google_org(
        db: Session,
        *,
        workspace_id: str,
        user_id: str,
        payload: GoogleOrgConnectRequest,
        ip_address: str | None = None,
    ) -> GoogleOrgConnectResponse:
        services = list(dict.fromkeys(payload.services)) or ["gmail", "drive"]
        if payload.auth_mode == "admin_oauth":
            primary_service = "gmail" if "gmail" in services else "drive"
            oauth_res = SourceService.start_connect(
                db,
                workspace_id=workspace_id,
                user_id=user_id,
                source_type=primary_service,
                payload=SourceConnectRequest(
                    auth_mode="admin_oauth",
                    redirect_uri=payload.redirect_uri,
                    channels_or_labels=(
                        payload.scope.gmail_labels
                        if primary_service == "gmail"
                        else payload.scope.drive_folders
                    ),
                ),
                ip_address=ip_address,
            )
            return GoogleOrgConnectResponse(
                status=oauth_res.status,
                auth_mode="admin_oauth",
                authorization_url=oauth_res.authorization_url,
                state=oauth_res.state,
                message=oauth_res.message,
                source=oauth_res.source,
                sources=[oauth_res.source],
            )

        sa_info = _load_service_account_credentials(
            payload.service_account_json, use_env_credentials=payload.use_env_credentials
        )
        settings = get_settings()
        delegated_admin = (
            (payload.delegated_admin_email or "").strip()
            or settings.google_delegated_subject.strip()
            or None
        )
        encrypted_sa = encrypt_secret(
            json.dumps(
                {
                    "auth_mode": "org_delegated",
                    "service_account": sa_info,
                    "delegated_admin_email": delegated_admin,
                }
            )
        )
        marker_ciphertext = encrypt_secret(
            json.dumps(
                {
                    "auth_mode": "org_delegated",
                    "client_email": sa_info["client_email"],
                }
            )
        )

        configured: list[SourceConnectorResponse] = []
        for svc in services:
            conn, sync_state = SourceService._upsert_workspace_connection(
                db,
                workspace_id=workspace_id,
                source_type=svc,
                user_id=user_id,
                auth_mode="org_delegated",
            )
            scope_dict = _normalize_scope_dict(svc, payload.scope)
            conn.scope = scope_dict
            if svc == "gmail":
                conn.channels_or_labels = list(scope_dict["gmail_labels"])
            elif svc in {"drive", "meet"}:
                conn.channels_or_labels = list(scope_dict["drive_folders"])
            if payload.scope.excluded_channels_or_labels is not None:
                conn.excluded_channels_or_labels = list(payload.scope.excluded_channels_or_labels)

            conn.encrypted_credentials = encrypted_sa
            conn.encrypted_token = marker_ciphertext
            conn.status = "connected"
            conn.scope_summary = _format_scope_summary(svc, scope_dict)
            sync_state.last_error = None

            _record_audit(
                db,
                workspace_id=workspace_id,
                user_id=user_id,
                action="sources.google_org_connected",
                resource_id=conn.id,
                details={
                    "type": svc,
                    "auth_mode": "org_delegated",
                    "user_count": len(scope_dict["users"]),
                    "group_count": len(scope_dict["groups"]),
                },
                ip_address=ip_address,
            )
            db.flush()
            db.refresh(conn)
            db.refresh(sync_state)
            configured.append(_serialize_connection(conn, sync_state))

        db.commit()
        return GoogleOrgConnectResponse(
            status="connected",
            auth_mode="org_delegated",
            message="Google Workspace domain-wide delegation configured with encrypted service account.",
            source=configured[0],
            sources=configured,
        )

    @staticmethod
    def list_slack_channels(
        db: Session,
        *,
        workspace_id: str,
        exclude_private: bool = False,
        slack_client: BaseSlackClient | None = None,
    ) -> list[SlackChannelResponse]:
        conn = db.scalar(
            select(Connection).where(Connection.workspace_id == workspace_id, Connection.type == "slack")
        )
        if conn is None or not (conn.encrypted_credentials or conn.encrypted_token):
            raise SourceConfigurationError(
                "Slack is not connected for this workspace. Connect Slack first."
            )
        creds = _decrypt_connection_payload(conn)
        bot_token = str(creds.get("bot_token") or creds.get("access_token") or "")
        connector = SlackConnector(client=slack_client or get_slack_client())
        channels = connector.list_channels(access_token=bot_token, exclude_private=exclude_private)
        return [
            SlackChannelResponse(
                id=ch.id,
                name=ch.name,
                is_private=ch.is_private,
                num_members=ch.num_members,
                topic=ch.topic,
            )
            for ch in channels
        ]

    @staticmethod
    def update_scope(
        db: Session,
        *,
        workspace_id: str,
        user_id: str,
        connection_id: str,
        payload: SourceScopeUpdateRequest,
        ip_address: str | None = None,
    ) -> SourceConnectorResponse:
        conn, sync_state = SourceService.get_workspace_connection(
            db, workspace_id=workspace_id, connection_id=connection_id
        )
        existing = dict(conn.scope or {})
        updated_scope = _normalize_scope_dict(conn.type, payload)
        if "team_id" in existing and "team_id" not in updated_scope:
            updated_scope["team_id"] = existing["team_id"]
        conn.scope = updated_scope

        if conn.type == "slack":
            conn.channels_or_labels = list(updated_scope["channel_ids"])
        elif conn.type == "gmail":
            conn.channels_or_labels = list(updated_scope["gmail_labels"])
        elif conn.type in {"drive", "meet"}:
            conn.channels_or_labels = list(updated_scope["drive_folders"])

        if payload.excluded_channels_or_labels is not None:
            conn.excluded_channels_or_labels = list(payload.excluded_channels_or_labels)

        conn.scope_summary = _format_scope_summary(conn.type, updated_scope)
        _record_audit(
            db,
            workspace_id=workspace_id,
            user_id=user_id,
            action="sources.scope_updated",
            resource_id=conn.id,
            details={"type": conn.type, "scope": updated_scope},
            ip_address=ip_address,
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
        ip_address: str | None = None,
    ) -> tuple[Connection, SyncState, str]:
        conn, sync_state = SourceService.get_workspace_connection(
            db, workspace_id=workspace_id, connection_id=connection_id
        )

        if conn.type in {"slack", "gmail", "drive", "meet"} and not (
            conn.encrypted_credentials or conn.encrypted_token
        ):
            raise SourceConfigurationError(
                f"Source '{conn.name}' has no credentials stored. Complete connect first."
            )

        sync_mode = "incremental" if (incremental and sync_state.cursor) else "initial"
        sync_state.status = "queued"
        sync_state.sync_mode = sync_mode
        sync_state.last_error = None

        _record_audit(
            db,
            workspace_id=workspace_id,
            user_id=user_id,
            action="sources.sync_triggered",
            resource_id=conn.id,
            details={"sync_mode": sync_mode},
            ip_address=ip_address,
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
        slack_client: BaseSlackClient | None = None,
        google_client: BaseGoogleWorkspaceClient | None = None,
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
                conn.last_sync_at = now
                db.commit()
                db.refresh(conn)
                db.refresh(sync_state)
                return conn, sync_state, 0

            if not (conn.encrypted_credentials or conn.encrypted_token):
                raise ConnectorCredentialsError(
                    f"Missing encrypted credentials for connection '{conn.id}'"
                )

            creds = _decrypt_connection_payload(conn)
            cursor = sync_state.cursor if incremental else None
            scope_dict = dict(conn.scope or {})
            collected_items: list[dict[str, Any]] = []
            next_cursor: str | None = cursor

            if conn.type in {"gmail", "drive", "meet"} and (
                conn.auth_mode == "org_delegated" or creds.get("auth_mode") == "org_delegated"
            ):
                sa_info = parse_service_account_info(creds.get("service_account") or {})
                gclient = google_client or get_google_workspace_client()
                target_users = list(scope_dict.get("users") or [])
                groups = list(scope_dict.get("groups") or [])
                if groups:
                    dir_subject = creds.get("delegated_admin_email") or (
                        target_users[0] if target_users else ""
                    )
                    if not dir_subject:
                        raise SourceConfigurationError(
                            "delegated_admin_email or at least one user is required to resolve Google groups."
                        )
                    dir_token = gclient.mint_delegated_access_token(
                        sa_info,
                        subject_email=dir_subject,
                        scopes=ORG_DELEGATED_SCOPES,
                    )
                    for grp in groups:
                        target_users.extend(gclient.list_group_members(dir_token, group_email=grp))

                target_users = list(dict.fromkeys(u.strip().lower() for u in target_users if u))
                if not target_users:
                    raise SourceConfigurationError(
                        "No users or groups in scope for Google org_delegated sync."
                    )

                gmail_labels = list(scope_dict.get("gmail_labels") or conn.channels_or_labels or [])
                drive_folders = list(scope_dict.get("drive_folders") or conn.channels_or_labels or [])
                excluded = list(conn.excluded_channels_or_labels or [])
                include_meet = bool(scope_dict.get("include_meet_transcripts", True))

                for uemail in target_users:
                    user_token = gclient.mint_delegated_access_token(
                        sa_info,
                        subject_email=uemail,
                        scopes=ORG_DELEGATED_SCOPES,
                    )
                    if conn.type == "gmail":
                        res = gclient.fetch_gmail_for_user(
                            user_token,
                            user_email=uemail,
                            included_labels=gmail_labels,
                            excluded_labels=excluded,
                            cursor=cursor,
                        )
                        collected_items.extend(res.items)
                        next_cursor = res.next_cursor or next_cursor
                    elif conn.type == "drive":
                        res = gclient.fetch_drive_for_user(
                            user_token,
                            user_email=uemail,
                            included_folders=drive_folders,
                            excluded_names=excluded,
                            cursor=cursor,
                        )
                        collected_items.extend(res.items)
                        next_cursor = res.next_cursor or next_cursor
                        if include_meet:
                            meet_res = gclient.fetch_meet_transcripts_for_user(
                                user_token,
                                user_email=uemail,
                                included_folders=drive_folders,
                                cursor=cursor,
                            )
                            collected_items.extend(meet_res.items)
                    elif conn.type == "meet":
                        meet_res = gclient.fetch_meet_transcripts_for_user(
                            user_token,
                            user_email=uemail,
                            included_folders=drive_folders,
                            cursor=cursor,
                        )
                        collected_items.extend(meet_res.items)
                        next_cursor = meet_res.next_cursor or next_cursor

            elif conn.type == "slack":
                bot_token = str(creds.get("bot_token") or creds.get("access_token") or "")
                channel_ids = list(scope_dict.get("channel_ids") or conn.channels_or_labels or [])
                exclude_private = bool(scope_dict.get("exclude_private", True))
                slack_conn = SlackConnector(client=slack_client or get_slack_client())
                batch = slack_conn.fetch_items(
                    access_token=bot_token,
                    included_scopes=channel_ids,
                    excluded_scopes=list(conn.excluded_channels_or_labels or []),
                    cursor=cursor,
                    exclude_private=exclude_private,
                )
                collected_items = batch.items
                next_cursor = batch.next_cursor

            elif conn.type in CONNECTOR_REGISTRY:
                access_token = str(creds.get("access_token") or "")
                connector = CONNECTOR_REGISTRY[conn.type]
                included = (
                    list(scope_dict.get("gmail_labels") or conn.channels_or_labels or [])
                    if conn.type == "gmail"
                    else list(scope_dict.get("drive_folders") or conn.channels_or_labels or [])
                )
                batch = connector.fetch_items(
                    access_token=access_token,
                    included_scopes=included,
                    excluded_scopes=list(conn.excluded_channels_or_labels or []),
                    cursor=cursor,
                )
                collected_items = batch.items
                next_cursor = batch.next_cursor
            else:
                raise SourceConfigurationError(f"Unsupported connector type '{conn.type}'")

            ingested_count = 0
            if collected_items:
                validated = [RawItemIngest.model_validate(item) for item in collected_items]
                result = CollectorService.ingest_batch(
                    db,
                    workspace_id=workspace_id,
                    items=validated,
                    connection_id=conn.id,
                    actor_user_id=actor_user_id,
                )
                ingested_count = result.ingested_count

            now = datetime.now(UTC)
            if next_cursor:
                sync_state.cursor = next_cursor
            sync_state.status = "completed"
            sync_state.last_synced_at = now
            sync_state.last_items_synced = ingested_count
            sync_state.last_error = None
            conn.status = "connected"
            conn.last_sync = now
            conn.last_sync_at = now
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
    def handle_slack_webhook(
        db: Session,
        *,
        raw_body: bytes,
        timestamp: str | None,
        signature: str | None,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        settings = get_settings()
        signing_secret = settings.slack_signing_secret.strip()
        if not signing_secret:
            raise MissingOAuthCredentialsError(
                "Missing SLACK_SIGNING_SECRET in environment. Configure SLACK_SIGNING_SECRET in .env "
                "(see .env.example) to accept Slack webhook events."
            )

        if not verify_slack_signature(
            signing_secret=signing_secret,
            timestamp=timestamp,
            signature=signature,
            raw_body=raw_body,
        ):
            raise SlackWebhookSignatureError("Invalid or expired Slack request signature")

        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise SourceConfigurationError("Invalid JSON payload in Slack webhook") from exc

        if payload.get("type") == "url_verification":
            return {"challenge": payload.get("challenge")}

        if payload.get("type") != "event_callback":
            return {"ok": True, "ignored": "unsupported_event_type", "ingested_count": 0}

        team_id = str(payload.get("team_id") or "").strip()
        conns = list(
            db.scalars(
                select(Connection).where(
                    Connection.type == "slack",
                    Connection.status == "connected",
                )
            ).all()
        )
        conn: Connection | None = None
        if workspace_id:
            conn = next((c for c in conns if c.workspace_id == workspace_id), None)
        elif team_id:
            conn = next(
                (c for c in conns if str((c.scope or {}).get("team_id") or "") == team_id),
                None,
            )
        if conn is None and len(conns) == 1 and not team_id:
            conn = conns[0]
        if conn is None:
            raise SourceNotFoundError("No connected Slack workspace matched webhook team_id")

        event_id = str(payload.get("event_id") or "").strip()
        event = payload.get("event") or {}
        if not event_id:
            ts_val = str(event.get("ts") or "")
            ch_val = str(event.get("channel") or "")
            event_id = f"{ch_val}/{ts_val}" if ch_val and ts_val else ""

        if event_id:
            existing_evt = db.scalar(
                select(WebhookEvent).where(
                    WebhookEvent.workspace_id == conn.workspace_id,
                    WebhookEvent.source == "slack",
                    WebhookEvent.event_id == event_id,
                )
            )
            if existing_evt is not None:
                return {"ok": True, "duplicate": True, "ingested_count": 0}

            try:
                with db.begin_nested():
                    db.add(
                        WebhookEvent(
                            workspace_id=conn.workspace_id,
                            connection_id=conn.id,
                            source="slack",
                            event_id=event_id,
                        )
                    )
                    db.flush()
            except IntegrityError:
                return {"ok": True, "duplicate": True, "ingested_count": 0}

        if event.get("type") != "message" or event.get("subtype") or event.get("bot_id"):
            db.commit()
            return {"ok": True, "ignored": "non_user_message", "ingested_count": 0}

        channel_id = str(event.get("channel") or "").strip()
        channel_type = str(event.get("channel_type") or "channel").strip().lower()
        text_body = str(event.get("text") or "").strip()
        ts = str(event.get("ts") or "").strip()
        if not channel_id or not text_body or not ts:
            db.commit()
            return {"ok": True, "ignored": "incomplete_message", "ingested_count": 0}

        scope = dict(conn.scope or {})
        exclude_private = bool(scope.get("exclude_private", True))
        if exclude_private and channel_type in {"group", "im", "mpim"}:
            db.commit()
            return {"ok": True, "ignored": "out_of_scope_private", "ingested_count": 0}

        allowed_channels = {
            c.lstrip("#").lower()
            for c in (scope.get("channel_ids") or conn.channels_or_labels or [])
            if c
        }
        if allowed_channels and channel_id.lower() not in allowed_channels:
            db.commit()
            return {"ok": True, "ignored": "out_of_scope_channel", "ingested_count": 0}

        try:
            source_dt = datetime.fromtimestamp(float(ts), tz=UTC)
        except ValueError:
            source_dt = datetime.now(UTC)

        is_private = channel_type in {"group", "im", "mpim"}
        acl_list = (
            [f"channel_id:{channel_id}"]
            if is_private
            else ["workspace:public", f"channel_id:{channel_id}"]
        )
        raw_payload = RawItemIngest(
            source="slack",
            source_id=f"{channel_id}/{ts}",
            author=event.get("user"),
            channel_or_subject=channel_id,
            access_scope=acl_list,
            raw_text=text_body,
            source_timestamp=source_dt,
            source_metadata={
                "channel_id": channel_id,
                "channel_type": channel_type,
                "is_private": is_private,
                "event_id": event_id,
                "thread_ts": event.get("thread_ts"),
            },
        )
        result = CollectorService.ingest_batch(
            db,
            workspace_id=conn.workspace_id,
            items=[raw_payload],
            connection_id=conn.id,
            actor_user_id=conn.connected_by,
        )
        conn.last_sync = datetime.now(UTC)
        conn.last_sync_at = conn.last_sync
        db.commit()
        return {
            "ok": True,
            "duplicate": result.duplicate_count > 0,
            "ingested_count": result.ingested_count,
            "item_ids": result.item_ids,
        }

    @staticmethod
    def disconnect_source(
        db: Session,
        *,
        workspace_id: str,
        user_id: str,
        connection_id: str,
        delete_data: bool = False,
        slack_client: BaseSlackClient | None = None,
        google_client: BaseGoogleWorkspaceClient | None = None,
        ip_address: str | None = None,
    ) -> SourceDisconnectResponse:
        conn, sync_state = SourceService.get_workspace_connection(
            db, workspace_id=workspace_id, connection_id=connection_id
        )

        tokens_revoked = False
        creds = _decrypt_connection_payload(conn) if (conn.encrypted_credentials or conn.encrypted_token) else {}
        if conn.type == "slack":
            tok = str(creds.get("bot_token") or creds.get("access_token") or "")
            if tok:
                (slack_client or get_slack_client()).revoke_token(tok)
                tokens_revoked = True
        elif conn.type in {"gmail", "drive", "meet"}:
            gclient = google_client or get_google_workspace_client()
            tok = str(creds.get("refresh_token") or creds.get("access_token") or "")
            if tok:
                gclient.revoke_token(tok)
                tokens_revoked = True
            elif creds.get("auth_mode") == "org_delegated":
                tokens_revoked = True
        else:
            tokens_revoked = True

        conn.encrypted_token = None
        conn.encrypted_credentials = None
        conn.status = "disconnected"
        sync_state.cursor = None
        sync_state.status = "disconnected"
        sync_state.last_error = None

        ws = db.get(Workspace, workspace_id)
        delete_on_disconnect = bool((ws.settings or {}).get("delete_on_disconnect")) if ws else False
        retention_days = ws.retention_days if ws else 365

        deleted_items = 0
        if delete_data or delete_on_disconnect or retention_days <= 0:
            deletion_policy = "immediate_purge"
            rows = list(
                db.scalars(
                    select(RawItem).where(
                        RawItem.workspace_id == workspace_id,
                        RawItem.connection_id == conn.id,
                    )
                ).all()
            )
            for row in rows:
                db.delete(row)
                deleted_items += 1
            conn.items_ingested = max(0, conn.items_ingested - deleted_items)
        else:
            deletion_policy = "retention_window"
            cutoff = datetime.now(UTC) - timedelta(days=retention_days)
            expired_rows = list(
                db.scalars(
                    select(RawItem).where(
                        RawItem.workspace_id == workspace_id,
                        RawItem.connection_id == conn.id,
                        RawItem.source_timestamp < cutoff,
                    )
                ).all()
            )
            for row in expired_rows:
                db.delete(row)
                deleted_items += 1
            if deleted_items:
                conn.items_ingested = max(0, conn.items_ingested - deleted_items)

        db.flush()
        retained_items = int(
            db.scalar(
                select(func.count(RawItem.id)).where(
                    RawItem.workspace_id == workspace_id,
                    RawItem.connection_id == conn.id,
                )
            )
            or 0
        )

        _record_audit(
            db,
            workspace_id=workspace_id,
            user_id=user_id,
            action="sources.disconnected",
            resource_id=conn.id,
            details={
                "type": conn.type,
                "tokens_revoked": tokens_revoked,
                "deletion_policy": deletion_policy,
                "deleted_items_count": deleted_items,
                "retained_items_count": retained_items,
            },
            ip_address=ip_address,
        )
        db.commit()
        db.refresh(conn)
        db.refresh(sync_state)

        return SourceDisconnectResponse(
            status="disconnected",
            connection_id=conn.id,
            tokens_revoked=tokens_revoked,
            deletion_policy=deletion_policy,
            deleted_items_count=deleted_items,
            retained_items_count=retained_items,
            source=_serialize_connection(conn, sync_state),
        )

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
            conn, sync_state = SourceService._upsert_workspace_connection(
                db,
                workspace_id=workspace_id,
                source_type="meetings",
                user_id=user_id,
                name="Meeting Transcripts",
                auth_mode="admin_oauth",
            )
            conn.scope_summary = "Transcript upload (.txt/.vtt)"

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
        conn.last_sync_at = now
        db.commit()

        return TranscriptUploadResponse(
            connection_id=conn.id,
            file_name=str(normalized_dict["source_metadata"]["file_name"]),
            ingested_count=result.ingested_count,
            duplicate_count=result.duplicate_count,
            item_ids=result.item_ids,
        )
