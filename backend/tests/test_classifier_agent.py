from types import SimpleNamespace

import pytest
from agents.classifier import (
    ClassifierAgent,
    ClassifierConfig,
    LLMClassifierProvider,
)
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.ingestion import ClassificationResult, CleanItem
from app.services.rbac import bootstrap_workspace_and_admin
from app.tasks.classification import classify_clean_items_task


def _login(client: TestClient, email: str, password: str) -> str:
    resp = client.post("/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


def test_classifier_decision_rationale_alternatives_and_rejected_options() -> None:
    agent = ClassifierAgent()
    text = (
        "Final decision: We chose Stripe Billing (Vendor X) over Vendor Y for Q3 usage metering. "
        "Rationale: Native idempotent webhooks save 6 engineering weeks. "
        "Vendor Y was rejected because it lacked Frankfurt EU data residency, despite quoting 12% lower fees. "
        "Owner: Marcus Vance."
    )
    res = agent.classify(cleaned_text=text, channel_or_subject="#vendor-eval", source="slack")
    assert res.is_decision_relevant is True
    assert 0.8 <= res.relevance_score <= 1.0
    assert res.classification_label == "decision_with_rationale"
    cats = res.detected_signals["categories"]
    assert "decisions_and_approvals" in cats
    assert "rationale" in cats
    assert "alternatives" in cats
    assert "rejected_options" in cats
    assert "ownership" in cats


def test_classifier_conflicts_reversals_and_irrelevant_messages() -> None:
    agent = ClassifierAgent()

    conflict_res = agent.classify(
        cleaned_text=(
            "Security raised an objection and disagreed with extending webhook v1; "
            "this conflicts with the old compliance SLA and remains disputed."
        ),
        source="slack",
    )
    assert conflict_res.is_decision_relevant is True
    assert conflict_res.classification_label == "conflict_or_disputed"
    assert "conflicts" in conflict_res.detected_signals["categories"]

    reversal_res = agent.classify(
        cleaned_text=(
            "ADR-021 supersedes ADR-008: we are reversing the 2025 decision to use in-house "
            "feature flags and adopting OpenFeature instead."
        ),
        source="drive",
    )
    assert reversal_res.is_decision_relevant is True
    assert reversal_res.classification_label == "decision_reversal"
    assert "reversals" in reversal_res.detected_signals["categories"]

    for noise_msg in (
        "Good morning team! Happy Friday, have a great weekend!",
        "Hey can we reschedule our 1:1 and send a new calendar invite / Zoom link?",
        "Sounds good!",
        "Running 5 minutes late, out of office after 4pm.",
    ):
        noise_res = agent.classify(cleaned_text=noise_msg, source="slack")
        assert noise_res.is_decision_relevant is False
        assert noise_res.relevance_score < 0.55


def test_classifier_empty_malformed_boundaries_and_llm_provider() -> None:
    with pytest.raises(ValueError):
        ClassifierConfig(relevance_threshold=1.5)
    with pytest.raises(ValueError):
        ClassifierConfig(classifier_version="   ")

    agent = ClassifierAgent()
    for bad in ("", "   \n\t  ", "???", "!!! --- ..."):
        res = agent.classify(cleaned_text=bad)
        assert res.is_decision_relevant is False
        assert 0.0 <= res.relevance_score <= 1.0
        assert res.relevance_score < 0.55

    empty_res = agent.classify(cleaned_text="   ")
    assert empty_res.relevance_score == 0.0
    assert empty_res.classification_label == "empty"

    # LLM provider abstraction must fail loudly if unconfigured (no fabricated output)
    unconfigured_llm = LLMClassifierProvider(model_name="claude-haiku-mock")
    with pytest.raises(RuntimeError):
        unconfigured_llm.classify(cleaned_text="Decided to adopt Postgres 16.")

    # Configured callable works cleanly and clamps score boundaries
    configured_llm = LLMClassifierProvider(
        model_name="claude-small",
        invoke_fn=lambda **kwargs: {
            "relevance_score": 1.4,
            "classification_label": "decision_made",
            "reasoning": "Mocked small-model classification callable.",
            "detected_signals": {"llm": True},
        },
    )
    llm_agent = ClassifierAgent(provider=configured_llm)
    llm_out = llm_agent.classify(cleaned_text="Adopted Postgres 16.")
    assert llm_out.relevance_score == 1.0
    assert llm_out.is_decision_relevant is True
    assert llm_out.strategy == "llm:claude-small"


def test_classification_persistence_idempotency_and_version_upgrade(
    client: TestClient, db_session: Session
) -> None:
    token = _login(client, "elena@acmecorp.com", "StrongAdminPassword!1")
    headers = {"Authorization": f"Bearer {token}"}

    # Ingest 2 items (1 decision + 1 casual greeting), then clean both
    ing = client.post(
        "/ingestion/collect",
        headers=headers,
        json={
            "items": [
                {
                    "source": "slack",
                    "source_id": "C_CLS/1",
                    "raw_text": (
                        "Decision: Adopted Stripe Billing over Vendor Y because it provides "
                        "Frankfurt EU residency."
                    ),
                },
                {
                    "source": "slack",
                    "source_id": "C_CLS/2",
                    "raw_text": "Good morning team! Happy Friday!",
                },
            ]
        },
    )
    assert ing.status_code == 200
    clean_run = client.post("/cleaning/run", headers=headers)
    assert clean_run.status_code == 200
    clean_ids = clean_run.json()["clean_item_ids"]
    assert len(clean_ids) == 2

    # First classification run (v1.0.0)
    r1 = client.post("/classification/run", headers=headers)
    assert r1.status_code == 200, r1.text
    s1 = r1.json()
    assert s1["processed_count"] == 2
    assert s1["created_count"] == 2
    assert s1["relevant_count"] == 1

    # Idempotent repeat run (v1.0.0) processes 0 pending items
    r2 = client.post("/classification/run", headers=headers)
    assert r2.status_code == 200
    assert r2.json()["processed_count"] == 0

    # Explicit IDs with same version -> skipped
    r2_explicit = client.post(
        "/classification/run",
        headers=headers,
        json={"clean_item_ids": clean_ids},
    )
    assert r2_explicit.status_code == 200
    assert r2_explicit.json()["skipped_count"] == 2
    assert r2_explicit.json()["created_count"] == 0

    # Version bump (v2.0.0) re-classifies existing CleanItems & updates rows without duplicating
    r3 = client.post(
        "/classification/run",
        headers=headers,
        json={"classifier_version": "2.0.0"},
    )
    assert r3.status_code == 200, r3.text
    assert r3.json()["processed_count"] == 2
    assert r3.json()["updated_count"] == 2

    all_rows = db_session.scalars(select(ClassificationResult)).all()
    assert len(all_rows) == 2
    assert all(row.classifier_version == "2.0.0" for row in all_rows)

    # Filter relevant results via GET /classification/results
    relevant = client.get("/classification/results?is_decision_relevant=true", headers=headers)
    assert relevant.status_code == 200
    assert len(relevant.json()) == 1
    assert relevant.json()[0]["classification_label"] == "decision_with_rationale"

    # Verify CleanItem text wasn't altered
    c_item = db_session.get(CleanItem, clean_ids[0])
    assert c_item is not None and "Adopted Stripe Billing" in c_item.cleaned_text


def test_classification_workspace_isolation_rbac_and_celery_task(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin_token = _login(client, "elena@acmecorp.com", "StrongAdminPassword!1")
    h_a = {"Authorization": f"Bearer {admin_token}"}

    client.post(
        "/ingestion/collect",
        headers=h_a,
        json={
            "items": [
                {
                    "source": "drive",
                    "source_id": "doc_ws_a_1",
                    "raw_text": "Approved ADR-019 PostgreSQL 16 storage due to ACID compliance.",
                }
            ]
        },
    )
    clean_a_id = client.post("/cleaning/run", headers=h_a).json()["clean_item_ids"][0]
    cls_a_id = client.post("/classification/run", headers=h_a).json()["classification_ids"][0]

    # Editor & Viewer RBAC in Workspace A
    for name, email, role in [
        ("Priya Nair", "priya.cls@acmecorp.com", "Editor"),
        ("Devon Brooks", "devon.cls@acmecorp.com", "Viewer"),
    ]:
        client.post(
            "/workspaces/members",
            headers=h_a,
            json={"name": name, "email": email, "password": "RolePassword!1", "role_name": role},
        )
        tok = _login(client, email, "RolePassword!1")
        h_role = {"Authorization": f"Bearer {tok}"}
        assert client.get("/classification/results", headers=h_role).status_code == 200
        assert client.post("/classification/run", headers=h_role).status_code == 403
        assert client.post("/classification/run/async", headers=h_role).status_code == 403

    # Workspace B isolation + Celery async task
    ws_b, _ = bootstrap_workspace_and_admin(
        db_session,
        workspace_name="Classifier WS B",
        admin_name="Admin B",
        admin_email="adminb@wsb.com",
        admin_password="AdminBPassword!1",
    )
    tok_b = _login(client, "adminb@wsb.com", "AdminBPassword!1")
    h_b = {"Authorization": f"Bearer {tok_b}"}

    assert client.get("/classification/results", headers=h_b).json() == []
    assert client.get(f"/classification/results/{cls_a_id}", headers=h_b).status_code == 404
    assert (
        client.post(
            "/classification/run",
            headers=h_b,
            json={"clean_item_ids": [clean_a_id]},
        ).json()["processed_count"]
        == 0
    )

    client.post(
        "/ingestion/collect",
        headers=h_b,
        json={
            "items": [
                {
                    "source": "gmail",
                    "source_id": "msg_ws_b_1",
                    "raw_text": "Selected Redis + Celery for async queues instead of RabbitMQ.",
                }
            ]
        },
    )
    client.post("/cleaning/run", headers=h_b)

    monkeypatch.setattr(
        "app.routers.classification.classify_clean_items_task.delay",
        lambda **kwargs: SimpleNamespace(id="cls-task-001"),
    )
    async_resp = client.post("/classification/run/async", headers=h_b)
    assert async_resp.status_code == 202
    assert async_resp.json()["task_id"] == "cls-task-001"

    class _Ctx:
        def __enter__(self) -> Session:
            return db_session

        def __exit__(self, *args: object) -> None:
            return None

    monkeypatch.setattr("app.tasks.classification.get_session_factory", lambda: (lambda: _Ctx()))
    task_out = classify_clean_items_task.run(workspace_id=ws_b.id)
    assert task_out["created_count"] == 1
    assert task_out["relevant_count"] == 1
