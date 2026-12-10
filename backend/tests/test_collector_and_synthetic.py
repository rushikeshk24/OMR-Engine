from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from data.synthetic_generator import generate_synthetic_items
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.governance import AuditLog
from app.models.ingestion import Connection, RawItem
from app.schemas.ingestion import RawItemIngest
from app.services.collector import CollectorService, CollectorValidationError
from app.services.rbac import bootstrap_workspace_and_admin
from app.tasks.ingestion import collect_batch_task, ingest_synthetic_dataset_task


def _login(client: TestClient, email: str, password: str) -> str:
    resp = client.post("/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


def test_raw_item_validation_rejects_invalid_inputs() -> None:
    with pytest.raises(ValidationError):
        RawItemIngest(source="notion", source_id="id_1", raw_text="valid text")  # type: ignore[arg-type]

    with pytest.raises(ValidationError):
        RawItemIngest(source="slack", source_id="   ", raw_text="valid text")

    with pytest.raises(ValidationError):
        RawItemIngest(source="slack", source_id="C123/1", raw_text="   ")

    item = RawItemIngest(
        source="SLACK",  # type: ignore[arg-type]
        source_id=" C123/100 ",
        raw_text=" Decided to use Postgres ",
        access_scope=["workspace:public", "workspace:public", "channel:#arch"],
        source_timestamp=datetime(2026, 3, 18, 10, 0),
    )
    assert item.source == "slack"
    assert item.source_id == "C123/100"
    assert item.access_scope == ["workspace:public", "channel:#arch"]
    assert item.source_timestamp is not None and item.source_timestamp.tzinfo == UTC


def test_collector_persistence_idempotency_and_connection_counter(
    client: TestClient, db_session: Session
) -> None:
    token = _login(client, "elena@acmecorp.com", "StrongAdminPassword!1")
    headers = {"Authorization": f"Bearer {token}"}

    me = client.get("/auth/me", headers=headers).json()
    ws_id = me["workspace_id"]

    conn = Connection(
        workspace_id=ws_id,
        type="slack",
        name="Slack",
        status="connected",
        channels_or_labels=["#vendor-eval"],
    )
    db_session.add(conn)
    db_session.commit()
    db_session.refresh(conn)

    payload = {
        "connection_id": conn.id,
        "items": [
            {
                "source": "slack",
                "source_id": "C123/1710248280",
                "author": "Marcus Vance",
                "channel_or_subject": "#vendor-eval",
                "raw_text": "Adopted Stripe Billing over Vendor Y for EU residency.",
                "source_metadata": {"thread_ts": "1710248280"},
            }
        ],
    }

    first = client.post("/ingestion/collect", headers=headers, json=payload)
    assert first.status_code == 200, first.text
    assert first.json()["ingested_count"] == 1
    assert first.json()["duplicate_count"] == 0

    # Duplicate by same (source, source_id)
    dup_by_id = client.post("/ingestion/collect", headers=headers, json=payload)
    assert dup_by_id.status_code == 200
    assert dup_by_id.json()["ingested_count"] == 0
    assert dup_by_id.json()["duplicate_count"] == 1

    # Duplicate by same content_hash under different source_id
    dup_by_hash_payload = {
        "items": [
            {
                "source": "slack",
                "source_id": "C123/1710249999",
                "raw_text": "Adopted   Stripe Billing over Vendor Y for EU residency.",
            }
        ]
    }
    dup_by_hash = client.post("/ingestion/collect", headers=headers, json=dup_by_hash_payload)
    assert dup_by_hash.status_code == 200
    assert dup_by_hash.json()["ingested_count"] == 0
    assert dup_by_hash.json()["duplicate_count"] == 1

    db_session.refresh(conn)
    assert conn.items_ingested == 1
    assert conn.last_sync is not None

    rows = db_session.scalars(select(RawItem).where(RawItem.workspace_id == ws_id)).all()
    assert len(rows) == 1
    assert rows[0].source_metadata == {"thread_ts": "1710248280"}

    audits = db_session.scalars(
        select(AuditLog).where(AuditLog.workspace_id == ws_id, AuditLog.action == "ingestion.collected")
    ).all()
    assert len(audits) == 3


def test_workspace_isolation_and_rbac(client: TestClient, db_session: Session) -> None:
    admin_token = _login(client, "elena@acmecorp.com", "StrongAdminPassword!1")
    admin_headers = {"Authorization": f"Bearer {admin_token}"}

    # Create a Viewer in Workspace A
    viewer_resp = client.post(
        "/workspaces/members",
        headers=admin_headers,
        json={
            "name": "Devon Brooks",
            "email": "devon@acmecorp.com",
            "password": "ViewerPassword!1",
            "role_name": "Viewer",
        },
    )
    assert viewer_resp.status_code == 201
    viewer_token = _login(client, "devon@acmecorp.com", "ViewerPassword!1")
    viewer_headers = {"Authorization": f"Bearer {viewer_token}"}

    sample_item = {
        "source": "gmail",
        "source_id": "msg_shared_001",
        "author": "David Chen",
        "channel_or_subject": "Re: Vendor X Contract",
        "raw_text": "Signed 12-month contract with Vendor X due to SOC 2 isolation.",
    }

    # Viewer cannot trigger ingestion (403)
    assert (
        client.post("/ingestion/collect", headers=viewer_headers, json={"items": [sample_item]}).status_code
        == 403
    )

    # Workspace A Admin ingests item
    resp_a = client.post("/ingestion/collect", headers=admin_headers, json={"items": [sample_item]})
    assert resp_a.status_code == 200
    assert resp_a.json()["ingested_count"] == 1

    # Workspace B Admin can ingest the exact same source_id & content_hash without colliding
    ws_b, _ = bootstrap_workspace_and_admin(
        db_session,
        workspace_name="Beta Corp",
        admin_name="Beta Admin",
        admin_email="admin@betacorp.com",
        admin_password="BetaPassword!1",
    )
    token_b = _login(client, "admin@betacorp.com", "BetaPassword!1")
    headers_b = {"Authorization": f"Bearer {token_b}"}

    resp_b = client.post("/ingestion/collect", headers=headers_b, json={"items": [sample_item]})
    assert resp_b.status_code == 200
    assert resp_b.json()["ingested_count"] == 1

    # Workspace B only sees its own item, and cannot use Workspace A's connection_id
    items_b = client.get("/ingestion/raw-items", headers=headers_b).json()
    assert len(items_b) == 1
    assert items_b[0]["workspace_id"] == ws_b.id

    conn_a = Connection(workspace_id=client.get("/auth/me", headers=admin_headers).json()["workspace_id"], type="slack", name="Slack A")
    db_session.add(conn_a)
    db_session.commit()
    with pytest.raises(CollectorValidationError):
        CollectorService.ingest_batch(
            db_session,
            workspace_id=ws_b.id,
            items=[RawItemIngest.model_validate(sample_item)],
            connection_id=conn_a.id,
        )


def test_synthetic_generator_and_collector_integration(client: TestClient) -> None:
    generated = generate_synthetic_items(count=15, seed=42)
    assert len(generated) == 15
    sources_seen = {item["source"] for item in generated}
    assert sources_seen == {"slack", "gmail", "drive", "meetings"}
    for item in generated:
        validated = RawItemIngest.model_validate(item)
        assert validated.source_metadata.get("synthetic") is True

    token = _login(client, "elena@acmecorp.com", "StrongAdminPassword!1")
    headers = {"Authorization": f"Bearer {token}"}

    first = client.post("/ingestion/synthetic", headers=headers, json={"count": 12, "seed": 42})
    assert first.status_code == 200, first.text
    assert first.json()["ingested_count"] == 12
    assert first.json()["duplicate_count"] == 0

    second = client.post("/ingestion/synthetic", headers=headers, json={"count": 12, "seed": 42})
    assert second.status_code == 200, second.text
    assert second.json()["ingested_count"] == 0
    assert second.json()["duplicate_count"] == 12

    listed = client.get("/ingestion/raw-items?source=slack", headers=headers)
    assert listed.status_code == 200
    assert len(listed.json()) == 3


def test_celery_tasks_and_async_endpoint(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 1. Mocked broker dispatch test for POST /ingestion/collect/async
    monkeypatch.setattr(
        "app.routers.ingestion.collect_batch_task.delay",
        lambda **kwargs: SimpleNamespace(id="mock-task-001"),
    )
    token = _login(client, "elena@acmecorp.com", "StrongAdminPassword!1")
    headers = {"Authorization": f"Bearer {token}"}
    ws_id = client.get("/auth/me", headers=headers).json()["workspace_id"]

    queued = client.post(
        "/ingestion/collect/async",
        headers=headers,
        json={
            "items": [
                {
                    "source": "drive",
                    "source_id": "doc_async_1",
                    "raw_text": "Decided to adopt Celery with Redis broker.",
                }
            ]
        },
    )
    assert queued.status_code == 202
    assert queued.json()["task_id"] == "mock-task-001"

    # 2. Direct Celery task function execution wired to the isolated test DB session
    class _Ctx:
        def __enter__(self) -> Session:
            return db_session

        def __exit__(self, *args: object) -> None:
            return None

    monkeypatch.setattr("app.tasks.ingestion.get_session_factory", lambda: (lambda: _Ctx()))

    task_res = collect_batch_task.run(
        workspace_id=ws_id,
        items=[
            {
                "source": "drive",
                "source_id": "doc_task_direct_1",
                "raw_text": "Approved RFC-099 for read-only ingestion workers.",
            }
        ],
    )
    assert task_res["ingested_count"] == 1

    syn_res = ingest_synthetic_dataset_task.run(workspace_id=ws_id, count=4, seed=7)
    assert syn_res["ingested_count"] == 4
