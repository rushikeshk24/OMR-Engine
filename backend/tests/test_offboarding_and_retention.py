from datetime import UTC, datetime, timedelta

import pytest
from connectors import FakeSlackClient
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.decision import Decision
from app.models.ingestion import CleanItem, Connection, RawItem
from app.models.workspace import Workspace
from app.schemas.ingestion import RawItemIngest
from app.services.collector import CollectorService
from app.services.rbac import bootstrap_workspace_and_admin
from app.services.sources import get_slack_client


def _login(client: TestClient, email: str, password: str) -> str:
    resp = client.post("/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


def test_offboarding_revokes_api_and_sse_immediately_and_preserves_org_knowledge(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin_token = _login(client, "elena@acmecorp.com", "StrongAdminPassword!1")
    admin_headers = {"Authorization": f"Bearer {admin_token}"}
    ws_id = client.get("/auth/me", headers=admin_headers).json()["workspace_id"]

    # Invite employee and capture invite URL via EmailSender dependency override
    captured_tokens: list[str] = []
    from app.routers.members import get_email_sender
    from app.services.email_sender import ConsoleEmailSender

    sender = ConsoleEmailSender(
        on_send=lambda payload: captured_tokens.append(payload.invite_url.rstrip("/").split("/")[-1])
    )
    client.app.dependency_overrides[get_email_sender] = lambda: sender  # type: ignore[attr-defined]
    try:
        inv = client.post(
            "/members/invite",
            headers=admin_headers,
            json={"invites": [{"email": "maya@acmecorp.com", "role": "EMPLOYEE"}]},
        )
        assert inv.status_code == 201, inv.text
        raw_invite_token = captured_tokens[0]
    finally:
        client.app.dependency_overrides.pop(get_email_sender, None)  # type: ignore[attr-defined]

    accept = client.post(
        f"/invitations/{raw_invite_token}/accept",
        json={"name": "Maya Lin", "password": "MayaPassword!1"},
    )
    assert accept.status_code == 200, accept.text
    emp_token = accept.json()["access_token"]
    emp_headers = {"Authorization": f"Bearer {emp_token}"}
    emp_membership_id = next(
        m["id"]
        for m in client.get("/members", headers=admin_headers).json()["members"]
        if m["email"] == "maya@acmecorp.com"
    )

    # Seed public organizational memory authored/seen while employee was active
    raw = RawItem(
        workspace_id=ws_id,
        source="slack",
        source_id="slk-offboard-1",
        author="Maya Lin",
        channel_or_subject="#eng-arch",
        raw_text="Decision: Standardize on Postgres 16 for immutable organizational memory.",
        content_hash="hash-offboard-1",
        access_scope=["workspace:public"],
        acl_scope={"visibility": "org", "person_ids": [], "group_ids": []},
    )
    db_session.add(raw)
    db_session.flush()
    db_session.add(
        CleanItem(
            workspace_id=ws_id,
            raw_item_id=raw.id,
            source="slack",
            source_id="slk-offboard-1",
            cleaned_text=raw.raw_text,
            source_content_hash="hash-offboard-1",
            clean_hash="clean-offboard-1",
            offset_map=[],
            redaction_summary={"total": 0},
        )
    )
    db_session.add(
        Decision(
            workspace_id=ws_id,
            title="Standardize on Postgres 16",
            summary="Use Postgres 16 for ACID audit trails and organizational memory.",
            status="active",
            confidence=0.92,
            decided_at=datetime.now(UTC),
            rationale=["ACID compliance"],
            decided_by=["Maya Lin"],
            evidence=[
                {
                    "source": "slack",
                    "source_id": "slk-offboard-1",
                    "quote": "Standardize on Postgres 16",
                    "acl_scope": {"visibility": "org", "person_ids": [], "group_ids": []},
                }
            ],
        )
    )
    db_session.commit()

    # Employee currently can access API endpoints
    assert client.get("/auth/me", headers=emp_headers).status_code == 200
    assert len(client.get("/decisions", headers=emp_headers).json()) == 1

    # Admin deactivates employee -> existing JWT MUST immediately fail across REST AND SSE
    deact = client.patch(
        f"/members/{emp_membership_id}",
        headers=admin_headers,
        json={"status": "deactivated"},
    )
    assert deact.status_code == 200
    assert deact.json()["status"] == "deactivated"

    for method, path, kwargs in [
        ("GET", "/auth/me", {}),
        ("GET", "/decisions", {}),
        ("GET", "/graph/nodes", {}),
        ("POST", "/impact", {"json": {"query": "Postgres 16"}}),
        ("POST", "/ask", {"json": {"query": "Why Postgres 16?"}}),
        ("POST", "/ask/stream", {"json": {"query": "Why Postgres 16?"}}),
        (
            "POST",
            "/ask",
            {"json": {"query": "Why Postgres 16?"}, "headers": {"Accept": "text/event-stream"}},
        ),
    ]:
        extra_headers = dict(kwargs.pop("headers", {}))
        res = client.request(
            method,
            path,
            headers={**emp_headers, **extra_headers},
            **kwargs,
        )
        assert res.status_code == 401, f"{method} {path} unexpectedly returned {res.status_code}"

    # Deactivated user cannot log in again
    bad_login = client.post(
        "/auth/login",
        json={"email": "maya@acmecorp.com", "password": "MayaPassword!1"},
    )
    assert bad_login.status_code == 401

    # Organizational knowledge is RETAINED after offboarding (for remaining members)
    remaining_decisions = client.get("/decisions", headers=admin_headers).json()
    assert len(remaining_decisions) == 1
    assert remaining_decisions[0]["title"] == "Standardize on Postgres 16"
    assert db_session.scalar(select(RawItem).where(RawItem.id == raw.id)) is not None

    # Reactivating member bumps token_version so old JWT STILL stays invalid
    react = client.patch(
        f"/members/{emp_membership_id}",
        headers=admin_headers,
        json={"status": "active"},
    )
    assert react.status_code == 200
    assert client.get("/auth/me", headers=emp_headers).status_code == 401
    new_tok = _login(client, "maya@acmecorp.com", "MayaPassword!1")
    assert client.get("/decisions", headers={"Authorization": f"Bearer {new_tok}"}).status_code == 200

    # Permanently removing member still preserves workspace organizational knowledge
    rem = client.delete(f"/members/{emp_membership_id}", headers=admin_headers)
    assert rem.status_code == 200
    assert client.get("/auth/me", headers={"Authorization": f"Bearer {new_tok}"}).status_code == 401
    assert len(client.get("/decisions", headers=admin_headers).json()) == 1


def test_disconnect_applies_retention_window_and_immediate_purge_without_cross_workspace_loss(
    client: TestClient, db_session: Session
) -> None:
    admin_token = _login(client, "elena@acmecorp.com", "StrongAdminPassword!1")
    admin_headers = {"Authorization": f"Bearer {admin_token}"}
    ws_id = client.get("/auth/me", headers=admin_headers).json()["workspace_id"]

    # Second workspace data must remain untouched
    other_ws, _ = bootstrap_workspace_and_admin(
        db_session,
        workspace_name="Other Safe Corp",
        admin_name="Other Admin",
        admin_email="other@safe.com",
        admin_password="OtherPassword!1",
        domain="safe.com",
    )
    other_conn = Connection(
        workspace_id=other_ws.id,
        type="slack",
        name="Other Slack",
        owner_type="workspace",
        auth_mode="bot_token",
        status="connected",
    )
    db_session.add(other_conn)
    db_session.flush()
    CollectorService.ingest_batch(
        db_session,
        workspace_id=other_ws.id,
        connection_id=other_conn.id,
        items=[
            RawItemIngest.model_validate(
                {
                    "source": "slack",
                    "source_id": "other-1",
                    "raw_text": "Other org retained record.",
                    "access_scope": ["workspace:public"],
                    "source_timestamp": datetime.now(UTC) - timedelta(days=500),
                }
            )
        ],
    )

    fake_slack = FakeSlackClient()
    client.app.dependency_overrides[get_slack_client] = lambda: fake_slack  # type: ignore[attr-defined]
    try:
        conn = client.post(
            "/sources/slack/connect",
            headers=admin_headers,
            json={"bot_token": "xoxb-retention-test"},
        ).json()["source"]
        conn_id = conn["id"]

        old_ts = datetime.now(UTC) - timedelta(days=120)
        recent_ts = datetime.now(UTC) - timedelta(days=5)
        CollectorService.ingest_batch(
            db_session,
            workspace_id=ws_id,
            connection_id=conn_id,
            items=[
                RawItemIngest.model_validate(
                    {
                        "source": "slack",
                        "source_id": "slk-expired",
                        "raw_text": "Expired decision item beyond 30d window.",
                        "access_scope": ["workspace:public"],
                        "source_timestamp": old_ts,
                    }
                ),
                RawItemIngest.model_validate(
                    {
                        "source": "slack",
                        "source_id": "slk-recent",
                        "raw_text": "Recent decision item inside 30d window.",
                        "access_scope": ["workspace:public"],
                        "source_timestamp": recent_ts,
                    }
                ),
            ],
        )

        # Configure 30-day retention policy via API
        patch_ws = client.patch(
            "/workspaces/me",
            headers=admin_headers,
            json={"retention_days": 30},
        )
        assert patch_ws.status_code == 200

        # Case 1: Disconnect with retention_window keeps recent item and purges expired item
        disc_ret = client.delete(f"/sources/{conn_id}", headers=admin_headers)
        assert disc_ret.status_code == 200, disc_ret.text
        ret_body = disc_ret.json()
        assert ret_body["tokens_revoked"] is True
        assert ret_body["deletion_policy"] == "retention_window"
        assert ret_body["deleted_items_count"] == 1
        assert ret_body["retained_items_count"] == 1
        assert "xoxb-retention-test" in fake_slack.revoked_tokens

        remaining_ids = {
            r.source_id
            for r in db_session.scalars(
                select(RawItem).where(RawItem.workspace_id == ws_id)
            ).all()
        }
        assert remaining_ids == {"slk-recent"}

        # Case 2: Reconnect and disconnect with workspace delete_on_disconnect=True -> immediate_purge
        reconn = client.post(
            "/sources/slack/connect",
            headers=admin_headers,
            json={"bot_token": "xoxb-purge-test"},
        )
        assert reconn.status_code == 200
        ws_row = db_session.get(Workspace, ws_id)
        assert ws_row is not None
        ws_row.settings = {"delete_on_disconnect": True}
        db_session.commit()

        disc_purge = client.post(f"/sources/{conn_id}/disconnect", headers=admin_headers)
        assert disc_purge.status_code == 200, disc_purge.text
        purge_body = disc_purge.json()
        assert purge_body["deletion_policy"] == "immediate_purge"
        assert purge_body["deleted_items_count"] == 1
        assert purge_body["retained_items_count"] == 0
        assert (
            db_session.scalar(select(RawItem).where(RawItem.workspace_id == ws_id)) is None
        )
        # Other workspace data remained intact
        assert (
            db_session.scalar(select(RawItem).where(RawItem.workspace_id == other_ws.id))
            is not None
        )
    finally:
        client.app.dependency_overrides.pop(get_slack_client, None)  # type: ignore[attr-defined]
