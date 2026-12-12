import json
from types import SimpleNamespace

import pytest
from connectors.base import ConnectorSyncError, ConnectorSyncResult, OAuthTokenBundle
from connectors.transcript_parser import MAX_TRANSCRIPT_BYTES
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import create_oauth_state_token, decrypt_secret
from app.models.ingestion import Connection, RawItem, SyncState
from app.services.rbac import bootstrap_workspace_and_admin
from app.tasks.ingestion import sync_source_task


def _login(client: TestClient, email: str, password: str) -> str:
    resp = client.post("/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


def test_source_connect_missing_credentials_and_meetings_creation(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = _login(client, "elena@acmecorp.com", "StrongAdminPassword!1")
    headers = {"Authorization": f"Bearer {token}"}

    # Ensure OAuth credentials are empty -> 503 with .env.example guidance
    settings = get_settings()
    monkeypatch.setattr(settings, "slack_client_id", "")
    monkeypatch.setattr(settings, "slack_client_secret", "")

    missing_resp = client.post("/sources/slack/connect", headers=headers)
    assert missing_resp.status_code == 503
    assert ".env.example" in missing_resp.json()["detail"]

    # Meetings source needs no external OAuth credentials
    meet_resp = client.post("/sources/meetings/connect", headers=headers)
    assert meet_resp.status_code == 200, meet_resp.text
    assert meet_resp.json()["status"] == "connected"
    assert meet_resp.json()["source"]["type"] == "meetings"

    # GET /sources lists workspace connectors without leaking raw tokens
    listed = client.get("/sources", headers=headers)
    assert listed.status_code == 200
    types = {s["type"] for s in listed.json()}
    assert {"slack", "meetings"}.issubset(types)
    for row in listed.json():
        assert "encrypted_token" not in row
        assert "access_token" not in row


def test_oauth_state_csrf_validation_and_encrypted_token_storage(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = _login(client, "elena@acmecorp.com", "StrongAdminPassword!1")
    headers = {"Authorization": f"Bearer {token}"}

    settings = get_settings()
    monkeypatch.setattr(settings, "slack_client_id", "slack_client_test_id")
    monkeypatch.setattr(settings, "slack_client_secret", "slack_client_test_secret")

    start = client.post(
        "/sources/slack/connect",
        headers=headers,
        json={"channels_or_labels": ["#vendor-eval", "#arch-rfc"]},
    )
    assert start.status_code == 200, start.text
    body = start.json()
    assert body["status"] == "pending_oauth"
    assert "channels%3Ahistory" in body["authorization_url"]
    state = body["state"]
    conn_id = body["source"]["id"]

    # Tampered state must fail CSRF verification
    tampered = client.post(
        "/sources/slack/callback",
        json={"code": "auth_code_123", "state": f"{state}tampered"},
    )
    assert tampered.status_code == 400

    # State minted for gmail must be rejected on slack callback
    wrong_type_state = create_oauth_state_token(
        workspace_id=body["source"]["workspace_id"],
        user_id="usr_1",
        source_type="gmail",
        connection_id=conn_id,
    )
    mismatch = client.post(
        "/sources/slack/callback",
        json={"code": "auth_code_123", "state": wrong_type_state},
    )
    assert mismatch.status_code == 400

    # Mock provider code exchange ONLY (no real provider call)
    monkeypatch.setattr(
        "connectors.slack_connector.SlackConnector.exchange_code",
        lambda self, **kwargs: OAuthTokenBundle(
            access_token="xoxb-secret-access-token",
            refresh_token="xoxe-secret-refresh-token",
            scope="channels:history,channels:read,users:read",
        ),
    )

    done = client.post(
        "/sources/slack/callback",
        json={"code": "auth_code_123", "state": state},
    )
    assert done.status_code == 200, done.text
    done_json = done.json()
    assert done_json["status"] == "connected"
    assert done_json["has_credentials"] is True
    assert "xoxb-secret-access-token" not in json.dumps(done_json)

    conn_row = db_session.get(Connection, conn_id)
    assert conn_row is not None and conn_row.encrypted_token is not None
    assert "xoxb-secret-access-token" not in conn_row.encrypted_token
    decrypted = json.loads(decrypt_secret(conn_row.encrypted_token))
    assert decrypted["access_token"] == "xoxb-secret-access-token"
    assert decrypted["refresh_token"] == "xoxe-secret-refresh-token"


def test_sync_initial_incremental_error_and_celery_task(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = _login(client, "elena@acmecorp.com", "StrongAdminPassword!1")
    headers = {"Authorization": f"Bearer {token}"}

    settings = get_settings()
    monkeypatch.setattr(settings, "google_client_id", "google_test_id")
    monkeypatch.setattr(settings, "google_client_secret", "google_test_secret")

    start = client.post("/sources/gmail/connect", headers=headers)
    assert start.status_code == 200
    state = start.json()["state"]
    conn_id = start.json()["source"]["id"]
    ws_id = start.json()["source"]["workspace_id"]

    # Sync before OAuth completes -> 400
    not_ready = client.post(f"/sources/{conn_id}/sync", headers=headers)
    assert not_ready.status_code == 400

    monkeypatch.setattr(
        "connectors.gmail_connector.GmailConnector.exchange_code",
        lambda self, **kwargs: OAuthTokenBundle(
            access_token="ya29.test-gmail-token",
            refresh_token="1//test-refresh",
            scope="https://www.googleapis.com/auth/gmail.readonly",
        ),
    )
    assert (
        client.post("/sources/gmail/callback", json={"code": "code_1", "state": state}).status_code
        == 200
    )

    # Mock Celery delay dispatch on HTTP endpoint
    monkeypatch.setattr(
        "app.routers.sources.sync_source_task.delay",
        lambda **kwargs: SimpleNamespace(id="sync-task-001"),
    )
    queued = client.post(f"/sources/{conn_id}/sync", headers=headers)
    assert queued.status_code == 200
    assert queued.json()["status"] == "queued"
    assert queued.json()["sync_mode"] == "initial"
    assert queued.json()["task_id"] == "sync-task-001"

    # Run Celery sync_source_task directly against test DB session
    class _Ctx:
        def __enter__(self) -> Session:
            return db_session

        def __exit__(self, *args: object) -> None:
            return None

    monkeypatch.setattr("app.tasks.ingestion.get_session_factory", lambda: (lambda: _Ctx()))

    seen_cursors: list[str | None] = []

    def _fake_fetch(self, **kwargs):
        seen_cursors.append(kwargs.get("cursor"))
        if kwargs.get("cursor") is None:
            return ConnectorSyncResult(
                items=[
                    {
                        "source": "gmail",
                        "source_id": "msg_initial_1",
                        "author": "finance@acmecorp.com",
                        "channel_or_subject": "Vendor X decision",
                        "raw_text": "Approved Vendor X for Q3 metering due to SOC 2.",
                    }
                ],
                next_cursor="hist_100",
            )
        return ConnectorSyncResult(
            items=[
                {
                    "source": "gmail",
                    "source_id": "msg_inc_2",
                    "author": "legal@acmecorp.com",
                    "channel_or_subject": "EU SLA",
                    "raw_text": "Confirmed Frankfurt data residency SLA 99.95%.",
                }
            ],
            next_cursor="hist_200",
        )

    monkeypatch.setattr("connectors.gmail_connector.GmailConnector.fetch_items", _fake_fetch)

    res_initial = sync_source_task.run(workspace_id=ws_id, connection_id=conn_id, incremental=True)
    assert res_initial["status"] == "completed"
    assert res_initial["sync_mode"] == "initial"
    assert res_initial["items_ingested"] == 1
    assert res_initial["cursor"] == "hist_100"

    # Second run automatically runs incremental using stored cursor="hist_100"
    res_inc = sync_source_task.run(workspace_id=ws_id, connection_id=conn_id, incremental=True)
    assert res_inc["sync_mode"] == "incremental"
    assert res_inc["items_ingested"] == 1
    assert res_inc["cursor"] == "hist_200"
    assert seen_cursors == [None, "hist_100"]

    raw_rows = db_session.scalars(select(RawItem).where(RawItem.workspace_id == ws_id)).all()
    assert len(raw_rows) == 2

    # Failure captures error state without exposing secret token
    def _failing_fetch(self, **kwargs):
        raise ConnectorSyncError("Provider rate limit exceeded (429)")

    monkeypatch.setattr("connectors.gmail_connector.GmailConnector.fetch_items", _failing_fetch)
    with pytest.raises(ConnectorSyncError):
        sync_source_task.run(workspace_id=ws_id, connection_id=conn_id, incremental=True)

    state_row = db_session.scalar(select(SyncState).where(SyncState.connection_id == conn_id))
    assert state_row is not None
    assert state_row.status == "error"
    assert "429" in (state_row.last_error or "")


def test_transcript_uploads_validation_and_deduplication(
    client: TestClient, db_session: Session
) -> None:
    token = _login(client, "elena@acmecorp.com", "StrongAdminPassword!1")
    headers = {"Authorization": f"Bearer {token}"}

    # Reject invalid extension
    bad_ext = client.post(
        "/sources/meetings/upload",
        headers=headers,
        files={"file": ("notes.pdf", b"Some text", "application/pdf")},
    )
    assert bad_ext.status_code == 400

    # Reject oversized file (> 5 MB)
    too_big = client.post(
        "/sources/meetings/upload",
        headers=headers,
        files={"file": ("huge.txt", b"a" * (MAX_TRANSCRIPT_BYTES + 1), "text/plain")},
    )
    assert too_big.status_code == 400

    # Valid .vtt transcript upload
    vtt_bytes = (
        b"WEBVTT\n\n"
        b"1\n"
        b"00:00:01.000 --> 00:00:05.000\n"
        b"<v Elena Rostova>We chose Stripe Billing over Vendor Y for EU residency.</v>\n\n"
        b"2\n"
        b"00:00:06.000 --> 00:00:10.000\n"
        b"Marcus Vance: Confirmed 18% 2-year volume discount.\n"
    )
    up1 = client.post(
        "/sources/meetings/upload",
        headers=headers,
        files={"file": ("arch-sync.vtt", vtt_bytes, "text/vtt")},
        data={"title": "Architecture Sync"},
    )
    assert up1.status_code == 200, up1.text
    assert up1.json()["ingested_count"] == 1
    assert up1.json()["duplicate_count"] == 0

    # Duplicate upload deduplicates safely
    up2 = client.post(
        "/sources/meetings/upload",
        headers=headers,
        files={"file": ("arch-sync.vtt", vtt_bytes, "text/vtt")},
        data={"title": "Architecture Sync"},
    )
    assert up2.status_code == 200
    assert up2.json()["ingested_count"] == 0
    assert up2.json()["duplicate_count"] == 1

    # Valid .txt transcript upload
    txt_resp = client.post(
        "/sources/meetings/upload",
        headers=headers,
        files={"file": ("pricing.txt", b"Priya Nair: Approved hybrid pricing model.", "text/plain")},
    )
    assert txt_resp.status_code == 200
    assert txt_resp.json()["ingested_count"] == 1

    items = db_session.scalars(select(RawItem).where(RawItem.source == "meetings")).all()
    assert len(items) == 2
    vtt_row = next(r for r in items if r.source_metadata.get("file_ext") == ".vtt")
    assert set(vtt_row.source_metadata["speakers"]) == {"Elena Rostova", "Marcus Vance"}
    assert vtt_row.source_metadata["cue_count"] == 2


def test_sources_rbac_and_workspace_isolation(client: TestClient, db_session: Session) -> None:
    admin_token = _login(client, "elena@acmecorp.com", "StrongAdminPassword!1")
    admin_headers = {"Authorization": f"Bearer {admin_token}"}

    meet = client.post("/sources/meetings/connect", headers=admin_headers).json()["source"]
    conn_a_id = meet["id"]

    # Create Editor and Viewer in Workspace A
    for name, email, role in [
        ("Priya Nair", "priya@acmecorp.com", "Editor"),
        ("Devon Brooks", "devon@acmecorp.com", "Viewer"),
    ]:
        r = client.post(
            "/workspaces/members",
            headers=admin_headers,
            json={"name": name, "email": email, "password": "RolePassword!1", "role_name": role},
        )
        assert r.status_code == 201

    for email in ("priya@acmecorp.com", "devon@acmecorp.com"):
        tok = _login(client, email, "RolePassword!1")
        h = {"Authorization": f"Bearer {tok}"}
        assert client.get("/sources", headers=h).status_code == 403
        assert client.post("/sources/meetings/connect", headers=h).status_code == 403
        assert client.post(f"/sources/{conn_a_id}/sync", headers=h).status_code == 403
        assert (
            client.post(
                "/sources/meetings/upload",
                headers=h,
                files={"file": ("m.txt", b"hello", "text/plain")},
            ).status_code
            == 403
        )

    # Workspace B cannot see or sync Workspace A's connection
    bootstrap_workspace_and_admin(
        db_session,
        workspace_name="Other Org",
        admin_name="Other Admin",
        admin_email="other@otherorg.com",
        admin_password="OtherPassword!1",
    )
    tok_b = _login(client, "other@otherorg.com", "OtherPassword!1")
    h_b = {"Authorization": f"Bearer {tok_b}"}
    assert client.get("/sources", headers=h_b).json() == []
    assert client.post(f"/sources/{conn_a_id}/sync", headers=h_b).status_code == 404
