import hashlib
import hmac
import json
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic.config import Config
from connectors import FakeGoogleWorkspaceClient, FakeSlackClient, SlackChannel
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from alembic import command
from app.core.config import get_settings
from app.core.security import decrypt_secret
from app.models.ingestion import Connection, RawItem
from app.services.rbac import bootstrap_workspace_and_admin
from app.services.sources import get_slack_client
from app.tasks.ingestion import sync_source_task

BACKEND_ROOT = Path(__file__).resolve().parents[1]


def _login(client: TestClient, email: str, password: str) -> str:
    resp = client.post("/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


def _sign_slack(secret: str, ts: str, body: bytes) -> str:
    digest = hmac.new(
        secret.encode("utf-8"),
        b"v0:" + ts.encode("utf-8") + b":" + body,
        hashlib.sha256,
    ).hexdigest()
    return f"v0={digest}"


class _SessionCtx:
    def __init__(self, session: Session) -> None:
        self._session = session

    def __enter__(self) -> Session:
        return self._session

    def __exit__(self, *args: object) -> None:
        return None


def test_slack_org_install_channels_scope_backfill_and_encryption(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin_token = _login(client, "elena@acmecorp.com", "StrongAdminPassword!1")
    admin_headers = {"Authorization": f"Bearer {admin_token}"}
    ws_id = client.get("/auth/me", headers=admin_headers).json()["workspace_id"]

    settings = get_settings()
    monkeypatch.setattr(settings, "slack_bot_token", "")
    missing_bot = client.post(
        "/sources/slack/connect",
        headers=admin_headers,
        json={"use_env_bot_token": True},
    )
    assert missing_bot.status_code == 503
    assert "SLACK_BOT_TOKEN" in missing_bot.json()["detail"]

    fake_slack = FakeSlackClient(
        channels=[
            SlackChannel(id="C_PUB1", name="arch-rfc", is_private=False, num_members=12),
            SlackChannel(id="C_PUB2", name="random-chat", is_private=False, num_members=50),
            SlackChannel(id="C_PRIV1", name="exec-pricing", is_private=True, num_members=3),
        ],
        messages_by_channel={
            "C_PUB1": [
                {"ts": "1700000100.000100", "user": "U_ELENA", "text": "Approved Stripe Billing."},
            ],
            "C_PUB2": [
                {"ts": "1700000200.000100", "user": "U_DEVON", "text": "Lunch order anyone?"},
            ],
            "C_PRIV1": [
                {"ts": "1700000300.000100", "user": "U_ELENA", "text": "Confidential margin target 42%."},
            ],
        },
        members_by_channel={"C_PRIV1": ["U_ELENA", "U_MARCUS"]},
    )
    client.app.dependency_overrides[get_slack_client] = lambda: fake_slack  # type: ignore[attr-defined]
    monkeypatch.setattr("app.services.sources.get_slack_client", lambda: fake_slack)
    monkeypatch.setattr("app.tasks.ingestion.get_session_factory", lambda: (lambda: _SessionCtx(db_session)))

    try:
        conn_resp = client.post(
            "/sources/slack/connect",
            headers=admin_headers,
            json={
                "bot_token": "xoxb-super-secret-bot-token",
                "team_id": "T_ACME_01",
                "exclude_private": True,
            },
        )
        assert conn_resp.status_code == 200, conn_resp.text
        conn_json = conn_resp.json()
        assert conn_json["status"] == "connected"
        assert conn_json["source"]["auth_mode"] == "bot_token"
        assert conn_json["source"]["owner_type"] == "workspace"
        assert "xoxb-super-secret-bot-token" not in json.dumps(conn_json)
        conn_id = conn_json["source"]["id"]

        # Verify Fernet encryption at rest
        conn_row = db_session.get(Connection, conn_id)
        assert conn_row is not None
        assert conn_row.encrypted_credentials is not None
        assert "xoxb-super-secret-bot-token" not in conn_row.encrypted_credentials
        assert json.loads(decrypt_secret(conn_row.encrypted_credentials))["bot_token"] == "xoxb-super-secret-bot-token"

        # List channels endpoint
        ch_resp = client.get("/sources/slack/channels", headers=admin_headers)
        assert ch_resp.status_code == 200
        assert {c["id"] for c in ch_resp.json()} == {"C_PUB1", "C_PUB2", "C_PRIV1"}
        assert "xoxb-super-secret-bot-token" not in ch_resp.text

        # Configure scope: ONLY C_PUB1, exclude_private=True
        scope_resp = client.put(
            f"/sources/{conn_id}/scope",
            headers=admin_headers,
            json={"channel_ids": ["C_PUB1"], "exclude_private": True},
        )
        assert scope_resp.status_code == 200
        assert scope_resp.json()["scope"]["channel_ids"] == ["C_PUB1"]

        # Run backfill sync -> collects ONLY C_PUB1 (NOT C_PUB2, NOT C_PRIV1)
        backfill = sync_source_task.run(workspace_id=ws_id, connection_id=conn_id, incremental=False)
        assert backfill["status"] == "completed"
        assert backfill["items_ingested"] == 1
        rows = db_session.scalars(select(RawItem).where(RawItem.workspace_id == ws_id)).all()
        assert [r.source_id for r in rows] == ["C_PUB1/1700000100.000100"]

        # Update scope to allow C_PRIV1 (exclude_private=False) and verify private ACL captured
        scope_priv = client.put(
            f"/sources/{conn_id}/scope",
            headers=admin_headers,
            json={"channel_ids": ["C_PRIV1"], "exclude_private": False},
        )
        assert scope_priv.status_code == 200
        sync_priv = sync_source_task.run(workspace_id=ws_id, connection_id=conn_id, incremental=False)
        assert sync_priv["items_ingested"] == 1
        priv_item = db_session.scalar(
            select(RawItem).where(RawItem.source_id == "C_PRIV1/1700000300.000100")
        )
        assert priv_item is not None
        assert priv_item.source_metadata["is_private"] is True
        assert priv_item.source_metadata["channel_members"] == ["U_ELENA", "U_MARCUS"]
    finally:
        client.app.dependency_overrides.pop(get_slack_client, None)  # type: ignore[attr-defined]


def test_slack_webhook_signature_scope_and_idempotency(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin_token = _login(client, "elena@acmecorp.com", "StrongAdminPassword!1")
    admin_headers = {"Authorization": f"Bearer {admin_token}"}
    ws_id = client.get("/auth/me", headers=admin_headers).json()["workspace_id"]

    conn = client.post(
        "/sources/slack/connect",
        headers=admin_headers,
        json={"bot_token": "xoxb-wh-token", "team_id": "T_WH_01"},
    ).json()["source"]
    client.put(
        f"/sources/{conn['id']}/scope",
        headers=admin_headers,
        json={"channel_ids": ["C_ALLOWED"], "exclude_private": True},
    )

    settings = get_settings()
    monkeypatch.setattr(settings, "slack_signing_secret", "")
    missing_sig_resp = client.post("/sources/slack/events", json={"type": "url_verification"})
    assert missing_sig_resp.status_code == 503

    secret = "slack_signing_secret_test_value"
    monkeypatch.setattr(settings, "slack_signing_secret", secret)
    now_str = str(int(time.time()))

    # 1. URL verification requires valid signature
    challenge_body = json.dumps({"type": "url_verification", "challenge": "abc-xyz"}).encode("utf-8")
    bad_sig = client.post(
        "/sources/slack/events",
        content=challenge_body,
        headers={
            "Content-Type": "application/json",
            "X-Slack-Request-Timestamp": now_str,
            "X-Slack-Signature": "v0=invalid",
        },
    )
    assert bad_sig.status_code == 401

    good_challenge = client.post(
        "/sources/slack/events",
        content=challenge_body,
        headers={
            "Content-Type": "application/json",
            "X-Slack-Request-Timestamp": now_str,
            "X-Slack-Signature": _sign_slack(secret, now_str, challenge_body),
        },
    )
    assert good_challenge.status_code == 200
    assert good_challenge.json() == {"challenge": "abc-xyz"}

    # 2. In-scope message ingested, duplicate event_id ignored idempotently
    event_body = json.dumps(
        {
            "type": "event_callback",
            "team_id": "T_WH_01",
            "event_id": "Ev_001",
            "event": {
                "type": "message",
                "channel": "C_ALLOWED",
                "channel_type": "channel",
                "user": "U_ELENA",
                "text": "Migrating event bus to Kafka.",
                "ts": "1700000999.000100",
            },
        }
    ).encode("utf-8")
    sig = _sign_slack(secret, now_str, event_body)
    ev1 = client.post(
        "/sources/slack/events",
        content=event_body,
        headers={"Content-Type": "application/json", "X-Slack-Request-Timestamp": now_str, "X-Slack-Signature": sig},
    )
    assert ev1.status_code == 200
    assert ev1.json()["ingested_count"] == 1
    assert ev1.json()["duplicate"] is False

    # Re-delivery of exact same webhook event
    ev2 = client.post(
        "/sources/slack/events",
        content=event_body,
        headers={"Content-Type": "application/json", "X-Slack-Request-Timestamp": now_str, "X-Slack-Signature": sig},
    )
    assert ev2.status_code == 200
    assert ev2.json()["duplicate"] is True
    assert ev2.json()["ingested_count"] == 0

    # 3. Out-of-scope channel & private channel webhooks are NOT collected
    for evt_id, ch, ctype in [
        ("Ev_002", "C_OTHER", "channel"),
        ("Ev_003", "C_ALLOWED", "group"),
    ]:
        out_body = json.dumps(
            {
                "type": "event_callback",
                "team_id": "T_WH_01",
                "event_id": evt_id,
                "event": {
                    "type": "message",
                    "channel": ch,
                    "channel_type": ctype,
                    "user": "U_ELENA",
                    "text": "Should not be stored.",
                    "ts": f"1700001{evt_id[-3:]}.000100",
                },
            }
        ).encode("utf-8")
        out_resp = client.post(
            "/sources/slack/events",
            content=out_body,
            headers={
                "Content-Type": "application/json",
                "X-Slack-Request-Timestamp": now_str,
                "X-Slack-Signature": _sign_slack(secret, now_str, out_body),
            },
        )
        assert out_resp.status_code == 200
        assert out_resp.json()["ingested_count"] == 0

    assert len(db_session.scalars(select(RawItem).where(RawItem.workspace_id == ws_id)).all()) == 1


def test_google_org_delegated_meet_scope_and_admin_oauth_fallback(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin_token = _login(client, "elena@acmecorp.com", "StrongAdminPassword!1")
    admin_headers = {"Authorization": f"Bearer {admin_token}"}
    ws_id = client.get("/auth/me", headers=admin_headers).json()["workspace_id"]

    settings = get_settings()
    monkeypatch.setattr(settings, "google_service_account_json", "")
    monkeypatch.setattr(settings, "google_service_account_file", "")
    monkeypatch.setattr(settings, "google_client_id", "")
    monkeypatch.setattr(settings, "google_client_secret", "")

    # Missing service account env returns 503
    missing_sa = client.post(
        "/sources/google/connect-org",
        headers=admin_headers,
        json={"auth_mode": "org_delegated"},
    )
    assert missing_sa.status_code == 503
    assert "GOOGLE_SERVICE_ACCOUNT_JSON" in missing_sa.json()["detail"]

    # admin_oauth fallback returns 503 when OAuth env missing, or authorization_url when present
    monkeypatch.setattr(settings, "google_client_id", "g_demo_id")
    monkeypatch.setattr(settings, "google_client_secret", "g_demo_secret")
    fallback_resp = client.post(
        "/sources/google/connect-org",
        headers=admin_headers,
        json={"auth_mode": "admin_oauth", "services": ["gmail"]},
    )
    assert fallback_resp.status_code == 200
    assert fallback_resp.json()["auth_mode"] == "admin_oauth"
    assert fallback_resp.json()["status"] == "pending_oauth"
    assert fallback_resp.json()["authorization_url"]

    # Configure fake Google Workspace client and org_delegated mode
    fake_google = FakeGoogleWorkspaceClient(
        group_members={"eng@acmecorp.com": ["marcus@acmecorp.com"]},
        gmail_by_user={
            "elena@acmecorp.com": [
                {
                    "source_id": "gm-elena-arch",
                    "author": "elena@acmecorp.com",
                    "channel_or_subject": "DB Engine RFC",
                    "raw_text": "PostgreSQL 16 chosen for ACID guarantees.",
                    "labels": ["Architecture"],
                },
                {
                    "source_id": "gm-elena-personal",
                    "author": "elena@acmecorp.com",
                    "channel_or_subject": "Dentist appointment",
                    "raw_text": "Reminder for 3pm Tuesday.",
                    "labels": ["PERSONAL"],
                },
            ],
            "outsider@acmecorp.com": [
                {
                    "source_id": "gm-outsider-1",
                    "author": "outsider@acmecorp.com",
                    "channel_or_subject": "Out of scope email",
                    "raw_text": "Should never be collected.",
                    "labels": ["Architecture"],
                }
            ],
        },
        drive_by_user={
            "marcus@acmecorp.com": [
                {
                    "source_id": "drv-arch-1",
                    "author": "marcus@acmecorp.com",
                    "channel_or_subject": "ADR-010 Zero Trust",
                    "raw_text": "Enforce JWT + workspace ACL checks inside DB retrieval.",
                    "folder_id": "folder-arch",
                },
                {
                    "source_id": "drv-hr-1",
                    "author": "marcus@acmecorp.com",
                    "channel_or_subject": "HR Compensation Sheet",
                    "raw_text": "Out of scope HR folder document.",
                    "folder_id": "folder-hr",
                },
            ]
        },
        meet_by_user={
            "elena@acmecorp.com": [
                {
                    "source_id": "meet:conf-900",
                    "author": "elena@acmecorp.com",
                    "channel_or_subject": "Architecture Review Weekly",
                    "raw_text": "Elena: Let's ship Phase 9 connectors first.",
                    "folder_id": "folder-arch",
                    "attendees": ["elena@acmecorp.com", "marcus@acmecorp.com"],
                }
            ]
        },
    )
    monkeypatch.setattr("app.services.sources.get_google_workspace_client", lambda: fake_google)
    monkeypatch.setattr("app.tasks.ingestion.get_session_factory", lambda: (lambda: _SessionCtx(db_session)))

    sa_payload = {
        "client_email": "orgmind-delegated@acme.iam.gserviceaccount.com",
        "private_key": "-----BEGIN PRIVATE KEY-----\nFAKE_KEY\n-----END PRIVATE KEY-----\n",
        "token_uri": "https://oauth2.googleapis.com/token",
    }
    org_conn = client.post(
        "/sources/google/connect-org",
        headers=admin_headers,
        json={
            "auth_mode": "org_delegated",
            "service_account_json": sa_payload,
            "delegated_admin_email": "elena@acmecorp.com",
            "services": ["gmail", "drive", "meet"],
            "scope": {
                "users": ["elena@acmecorp.com"],
                "groups": ["eng@acmecorp.com"],
                "gmail_labels": ["Architecture"],
                "drive_folders": ["folder-arch"],
                "include_meet_transcripts": True,
            },
        },
    )
    assert org_conn.status_code == 200, org_conn.text
    org_json = org_conn.json()
    assert org_json["auth_mode"] == "org_delegated"
    assert "FAKE_KEY" not in org_conn.text
    sources_by_type = {s["type"]: s for s in org_json["sources"]}
    assert {"gmail", "drive", "meet"}.issubset(sources_by_type.keys())

    # Sync Gmail & Drive (with Meet transcripts) via task
    gmail_res = sync_source_task.run(
        workspace_id=ws_id, connection_id=sources_by_type["gmail"]["id"], incremental=False
    )
    drive_res = sync_source_task.run(
        workspace_id=ws_id, connection_id=sources_by_type["drive"]["id"], incremental=False
    )
    assert gmail_res["items_ingested"] == 1
    assert drive_res["items_ingested"] == 2  # drv-arch-1 + meet:conf-900

    # Outsider was NEVER impersonated; out-of-scope labels/folders were NEVER stored
    impersonated_users = {u for u, _ in fake_google.impersonated_calls}
    assert impersonated_users == {"elena@acmecorp.com", "marcus@acmecorp.com"}
    collected_ids = {
        r.source_id for r in db_session.scalars(select(RawItem).where(RawItem.workspace_id == ws_id)).all()
    }
    assert collected_ids == {"gm-elena-arch", "drv-arch-1", "meet:conf-900"}

    meet_row = db_session.scalar(select(RawItem).where(RawItem.source == "meet"))
    assert meet_row is not None
    assert meet_row.source_metadata["attendees"] == ["elena@acmecorp.com", "marcus@acmecorp.com"]


def test_source_rbac_disconnect_retention_and_migration_0010(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    admin_token = _login(client, "elena@acmecorp.com", "StrongAdminPassword!1")
    admin_headers = {"Authorization": f"Bearer {admin_token}"}
    ws_id = client.get("/auth/me", headers=admin_headers).json()["workspace_id"]

    # Create employee
    emp_resp = client.post(
        "/workspaces/members",
        headers=admin_headers,
        json={
            "name": "Sam Employee",
            "email": "sam@acmecorp.com",
            "password": "SamPassword!1",
            "role_name": "Viewer",
        },
    )
    assert emp_resp.status_code == 201
    emp_tok = _login(client, "sam@acmecorp.com", "SamPassword!1")
    emp_headers = {"Authorization": f"Bearer {emp_tok}"}

    fake_slack = FakeSlackClient()
    client.app.dependency_overrides[get_slack_client] = lambda: fake_slack  # type: ignore[attr-defined]
    try:
        conn = client.post(
            "/sources/slack/connect",
            headers=admin_headers,
            json={"bot_token": "xoxb-disconnect-tok"},
        ).json()["source"]
        conn_id = conn["id"]

        # Employee blocked (403) across ALL source endpoints
        assert client.get("/sources", headers=emp_headers).status_code == 403
        assert client.get("/sources/slack/channels", headers=emp_headers).status_code == 403
        assert client.post("/sources/slack/connect", headers=emp_headers).status_code == 403
        assert (
            client.post("/sources/google/connect-org", headers=emp_headers, json={}).status_code
            == 403
        )
        assert client.put(f"/sources/{conn_id}/scope", headers=emp_headers, json={}).status_code == 403
        assert client.post(f"/sources/{conn_id}/sync", headers=emp_headers).status_code == 403
        assert client.delete(f"/sources/{conn_id}", headers=emp_headers).status_code == 403

        # Other workspace gets 404
        bootstrap_workspace_and_admin(
            db_session,
            workspace_name="Other Org 9",
            admin_name="Other Admin",
            admin_email="admin@other9.example.com",
            admin_password="OtherPassword!1",
        )
        other_tok = _login(client, "admin@other9.example.com", "OtherPassword!1")
        other_headers = {"Authorization": f"Bearer {other_tok}"}
        assert client.put(f"/sources/{conn_id}/scope", headers=other_headers, json={}).status_code == 404
        assert client.delete(f"/sources/{conn_id}", headers=other_headers).status_code == 404

        # Insert 1 old (>365d) item and 1 recent item for retention window disconnect test
        now = datetime.now(UTC)
        db_session.add(
            RawItem(
                workspace_id=ws_id,
                connection_id=conn_id,
                source="slack",
                source_id="C1/old",
                raw_text="Expired decision message.",
                content_hash=hashlib.sha256(b"old-msg").hexdigest(),
                access_scope=["workspace:public"],
                source_metadata={},
                source_timestamp=now - timedelta(days=400),
            )
        )
        db_session.add(
            RawItem(
                workspace_id=ws_id,
                connection_id=conn_id,
                source="slack",
                source_id="C1/recent",
                raw_text="Recent decision message.",
                content_hash=hashlib.sha256(b"recent-msg").hexdigest(),
                access_scope=["workspace:public"],
                source_metadata={},
                source_timestamp=now - timedelta(days=5),
            )
        )
        db_session.commit()

        # Disconnect applying retention_days (365): prunes expired item, keeps recent item
        disc1 = client.delete(f"/sources/{conn_id}", headers=admin_headers)
        assert disc1.status_code == 200, disc1.text
        d1 = disc1.json()
        assert d1["tokens_revoked"] is True
        assert d1["deletion_policy"] == "retention_window"
        assert d1["deleted_items_count"] == 1
        assert d1["retained_items_count"] == 1
        assert d1["source"]["has_credentials"] is False
        assert fake_slack.revoked_tokens == ["xoxb-disconnect-tok"]

        # Immediate delete on disconnect removes remaining item
        disc2 = client.delete(f"/sources/{conn_id}?delete_data=true", headers=admin_headers)
        assert disc2.status_code == 200
        assert disc2.json()["deletion_policy"] == "immediate_purge"
        assert disc2.json()["deleted_items_count"] == 1
        assert disc2.json()["retained_items_count"] == 0
    finally:
        client.app.dependency_overrides.pop(get_slack_client, None)  # type: ignore[attr-defined]

    # Migration 0010 up/down verification on a copy starting at 0009_org_roles_invites
    db_file = tmp_path / "mig_0010_copy.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    cfg = Config(str(BACKEND_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)

    command.upgrade(cfg, "0009_org_roles_invites")
    eng = create_engine(db_url, connect_args={"check_same_thread": False})
    now_iso = datetime.now(UTC).isoformat()
    with eng.begin() as conn_sql:
        conn_sql.execute(
            text(
                "INSERT INTO workspaces (id, name, domain, data_residency, retention_days, "
                "exclude_direct_messages, auto_redact_pii, mirror_source_permissions, settings, created_at) "
                "VALUES ('ws-mig', 'Mig WS', 'mig.example.com', 'eu-central', 365, 1, 1, 1, '{}', :ts)"
            ),
            {"ts": now_iso},
        )
        conn_sql.execute(
            text(
                "INSERT INTO connections (id, workspace_id, type, name, status, encrypted_token, "
                "channels_or_labels, excluded_channels_or_labels, last_sync, items_ingested, created_at) "
                "VALUES ('c-mig', 'ws-mig', 'gmail', 'Gmail Legacy', 'connected', 'enc-blob', '[]', '[]', :ts, 3, :ts)"
            ),
            {"ts": now_iso},
        )

    command.upgrade(cfg, "head")
    with eng.begin() as conn_sql:
        row = conn_sql.execute(
            text("SELECT owner_type, auth_mode, encrypted_credentials, last_sync_at FROM connections WHERE id = 'c-mig'")
        ).one()
        assert row[0] == "workspace"
        assert row[1] == "admin_oauth"
        assert row[2] == "enc-blob"
        assert row[3] is not None

    command.downgrade(cfg, "0009_org_roles_invites")
    with eng.begin() as conn_sql:
        cnt = conn_sql.execute(text("SELECT COUNT(*) FROM connections")).scalar()
        assert cnt == 1
    eng.dispose()


def test_httpx_slack_pagination_429_retry_and_connector_verify_script(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import httpx
    from connectors.slack_connector import HttpxSlackClient

    from scripts.verify_connectors import run_connector_readiness_checks

    calls: list[tuple[str, str | None]] = []
    rate_limit_once = {"done": False}
    orig_client = httpx.Client

    def _handler(request: httpx.Request) -> httpx.Response:
        cursor = request.url.params.get("cursor")
        calls.append((request.url.path, cursor))
        if request.url.path.endswith("/conversations.list"):
            if not cursor:
                return httpx.Response(
                    200,
                    json={
                        "ok": True,
                        "channels": [{"id": "C1", "name": "general", "is_private": False}],
                        "response_metadata": {"next_cursor": "cur-2"},
                    },
                )
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "channels": [{"id": "C2", "name": "eng", "is_private": False}],
                    "response_metadata": {"next_cursor": ""},
                },
            )
        if request.url.path.endswith("/conversations.history"):
            if not rate_limit_once["done"]:
                rate_limit_once["done"] = True
                return httpx.Response(429, headers={"Retry-After": "0.01"}, json={"ok": False})
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "messages": [{"ts": "1700000001.0001", "user": "U1", "text": "Approved DB."}],
                    "response_metadata": {"next_cursor": ""},
                },
            )
        raise AssertionError(f"Unexpected path {request.url}")

    transport = httpx.MockTransport(_handler)

    def _mock_client(*args: object, **kwargs: object) -> httpx.Client:
        kwargs["transport"] = transport
        return orig_client(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr("connectors.slack_connector.httpx.Client", _mock_client)

    slack = HttpxSlackClient()
    channels = slack.list_channels("xoxb-fake")
    assert [c.id for c in channels] == ["C1", "C2"]
    msgs = slack.fetch_messages("xoxb-fake", channel_id="C1", limit=10)
    assert len(msgs) == 1
    assert rate_limit_once["done"] is True

    # Offline readiness script checks invariants + reports BLOCKED when creds absent
    settings = get_settings()
    monkeypatch.setattr(settings, "slack_bot_token", "")
    monkeypatch.setattr(settings, "slack_signing_secret", "")
    monkeypatch.setattr(settings, "google_service_account_json", "")
    monkeypatch.setattr(settings, "google_client_id", "")
    checks = {c.name: c for c in run_connector_readiness_checks(execute_live=False)}
    assert checks["slack.hmac_signature_check"].status == "PASS"
    assert checks["connectors.ssrf_guard"].status == "PASS"
    assert checks["slack.live_credentials"].status == "BLOCKED"
    assert checks["google.live_credentials"].status == "BLOCKED"
