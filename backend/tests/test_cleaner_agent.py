import re
from types import SimpleNamespace

import pytest
from agents.cleaner import CleanerAgent, CleanerConfig, PiiPattern, map_clean_span_to_raw
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.ingestion import CleanItem, RawItem
from app.models.workspace import Workspace
from app.services.cleaner_service import CleanerService
from app.services.rbac import bootstrap_workspace_and_admin
from app.tasks.cleaning import clean_raw_items_task


def _login(client: TestClient, email: str, password: str) -> str:
    resp = client.post("/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


def test_pii_redaction_and_custom_patterns_preserve_dates_and_metrics() -> None:
    raw = (
        "2026-03-16 Decision: Adopt Stripe Billing (SLA 99.95%, v2.1.0).\n"
        "Contact elena.rostova@acmecorp.com or +1 (415) 555-0192.\n"
        "SSN 123-45-6789 and token sk-test_secret_token_9876543210 must be scrubbed.\n"
        "Employee badge EMP-90214 should also be redacted."
    )
    agent = CleanerAgent(
        CleanerConfig(
            custom_patterns=[
                PiiPattern(
                    name="employee_badge",
                    pattern=re.compile(r"\bEMP-\d{5}\b"),
                    placeholder="[REDACTED_BADGE]",
                )
            ]
        )
    )
    res = agent.clean_text(raw, author="Elena Rostova <elena.rostova@acmecorp.com>")

    assert res.status == "cleaned"
    assert "2026-03-16" in res.cleaned_text
    assert "99.95%" in res.cleaned_text
    assert "v2.1.0" in res.cleaned_text
    assert "elena.rostova@acmecorp.com" not in res.cleaned_text
    assert "+1 (415) 555-0192" not in res.cleaned_text
    assert "123-45-6789" not in res.cleaned_text
    assert "sk-test_secret_token_9876543210" not in res.cleaned_text
    assert "EMP-90214" not in res.cleaned_text
    assert "[REDACTED_EMAIL]" in res.cleaned_text
    assert "[REDACTED_PHONE]" in res.cleaned_text
    assert "[REDACTED_SSN]" in res.cleaned_text
    assert "[REDACTED_SECRET]" in res.cleaned_text
    assert "[REDACTED_BADGE]" in res.cleaned_text
    assert res.cleaned_author == "Elena Rostova <[REDACTED_EMAIL]>"
    assert res.redaction_summary["total_pii_redacted"] == 5


def test_signature_quoted_reply_and_repeated_line_removal() -> None:
    raw = (
        "We chose Stripe Billing over Vendor Y because of EU residency.\n"
        "We chose Stripe Billing over Vendor Y because of EU residency.\n"
        "> Earlier quote from Vendor Y rep\n"
        "> Quoted pricing table\n"
        "On Mon, Mar 16, 2026 at 10:00 AM Marcus wrote:\n"
        "Old thread body that should be stripped.\n"
        "\n"
        "Best regards,\n"
        "Marcus Vance\n"
        "VP Engineering"
    )
    agent = CleanerAgent()
    res = agent.clean_text(raw)

    assert res.cleaned_text == "We chose Stripe Billing over Vendor Y because of EU residency."
    assert res.redaction_summary["repeated_lines_removed"] == 1
    assert res.redaction_summary["quotes_removed"] >= 4

    # Also verify explicit `-- ` email signature at tail
    with_sig = (
        "Approved ADR-019 for PostgreSQL 16.\n"
        "-- \n"
        "Priya Nair\n"
        "Staff Engineer"
    )
    sig_res = agent.clean_text(with_sig)
    assert sig_res.cleaned_text == "Approved ADR-019 for PostgreSQL 16."
    assert sig_res.redaction_summary["signatures_removed"] == 3


def test_empty_and_malformed_content_handled_safely() -> None:
    agent = CleanerAgent()
    for bad in ("", "   \n\t\r\n  ", "> only quoted text\n> nothing else"):
        res = agent.clean_text(bad)
        assert res.status == "empty"
        assert res.cleaned_text == ""
        assert res.offset_map == []


def test_provenance_offset_mapping_after_redaction_and_noise_removal() -> None:
    raw = (
        "> Quoted line ignored\n"
        "Reach david@acmecorp.com before signing.\n"
        "Decision: Adopt Stripe Billing because Vendor Y lacked Frankfurt EU residency.\n"
        "-- \n"
        "Sent from my iPhone"
    )
    agent = CleanerAgent()
    res = agent.clean_text(raw)

    quote = "Adopt Stripe Billing because Vendor Y lacked Frankfurt EU residency."
    c_start = res.cleaned_text.index(quote)
    c_end = c_start + len(quote)

    mapped = map_clean_span_to_raw(res.offset_map, c_start, c_end)
    assert mapped is not None
    r_start, r_end = mapped
    assert raw[r_start:r_end] == quote


def test_cleaner_persistence_immutability_idempotency_and_span_api(
    client: TestClient, db_session: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    token = _login(client, "elena@acmecorp.com", "StrongAdminPassword!1")
    headers = {"Authorization": f"Bearer {token}"}

    secret_email = "private.person@acmecorp.com"
    secret_phone = "(415) 555-8899"
    original_raw_text = (
        f"Contact {secret_email} or {secret_phone}.\n"
        "Final Decision: Standardize on Postgres 16 for immutable audit logs.\n"
        "Best regards,\n"
        "Elena"
    )

    ingest_resp = client.post(
        "/ingestion/collect",
        headers=headers,
        json={
            "items": [
                {
                    "source": "gmail",
                    "source_id": "gmail_clean_test_1",
                    "author": f"Elena <{secret_email}>",
                    "channel_or_subject": "Audit Log Storage",
                    "url": "https://mail.google.com/mail/u/0/#inbox/gmail_clean_test_1",
                    "raw_text": original_raw_text,
                }
            ]
        },
    )
    assert ingest_resp.status_code == 200
    raw_id = ingest_resp.json()["item_ids"][0]

    # Clear captured stdout/stderr before cleaning run
    capsys.readouterr()

    clean_run_1 = client.post("/cleaning/run", headers=headers, json={"raw_item_ids": [raw_id]})
    assert clean_run_1.status_code == 200, clean_run_1.text
    assert clean_run_1.json()["created_count"] == 1
    assert clean_run_1.json()["skipped_count"] == 0
    clean_id = clean_run_1.json()["clean_item_ids"][0]

    # Assert sensitive PII never appeared in structured logs
    captured = capsys.readouterr()
    combined_logs = captured.out + captured.err
    assert secret_email not in combined_logs
    assert secret_phone not in combined_logs

    # Assert original RawItem was NOT modified
    raw_row = db_session.get(RawItem, raw_id)
    assert raw_row is not None
    assert raw_row.raw_text == original_raw_text

    # Fetch CleanItem and check metadata, provenance, redactions
    detail = client.get(f"/cleaning/clean-items/{clean_id}", headers=headers)
    assert detail.status_code == 200
    body = detail.json()
    assert body["raw_item_id"] == raw_id
    assert body["url"] == "https://mail.google.com/mail/u/0/#inbox/gmail_clean_test_1"
    assert secret_email not in body["cleaned_text"]
    assert secret_phone not in body["cleaned_text"]
    assert "Best regards" not in body["cleaned_text"]
    assert "[REDACTED_EMAIL]" in body["cleaned_text"]
    assert "[REDACTED_PHONE]" in body["cleaned_text"]

    # Resolve span API maps back to exact substring in immutable RawItem.raw_text
    phrase = "Standardize on Postgres 16 for immutable audit logs."
    c_start = body["cleaned_text"].index(phrase)
    c_end = c_start + len(phrase)
    resolved = client.get(
        f"/cleaning/clean-items/{clean_id}/resolve-span",
        headers=headers,
        params={"clean_start": c_start, "clean_end": c_end},
    )
    assert resolved.status_code == 200
    r_data = resolved.json()
    assert raw_row.raw_text[r_data["raw_start"] : r_data["raw_end"]] == phrase

    # Idempotent second run creates 0 new records and skips 1
    clean_run_2 = client.post("/cleaning/run", headers=headers, json={})
    assert clean_run_2.status_code == 200
    assert clean_run_2.json()["processed_count"] == 0

    clean_run_dup = client.post("/cleaning/run", headers=headers, json={"raw_item_ids": [raw_id]})
    assert clean_run_dup.status_code == 200
    assert clean_run_dup.json()["created_count"] == 0
    assert clean_run_dup.json()["skipped_count"] == 1


def test_cleaner_workspace_isolation_auto_redact_toggle_and_celery_task(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin_a_token = _login(client, "elena@acmecorp.com", "StrongAdminPassword!1")
    h_a = {"Authorization": f"Bearer {admin_a_token}"}

    ingest_a = client.post(
        "/ingestion/collect",
        headers=h_a,
        json={
            "items": [
                {
                    "source": "slack",
                    "source_id": "C_ISO/100",
                    "raw_text": "Notify ops@acmecorp.com about checkout decision.",
                }
            ]
        },
    )
    raw_a_id = ingest_a.json()["item_ids"][0]
    clean_a_id = client.post("/cleaning/run", headers=h_a).json()["clean_item_ids"][0]

    # Workspace B with auto_redact_pii=False
    ws_b, _ = bootstrap_workspace_and_admin(
        db_session,
        workspace_name="NoRedact Org",
        admin_name="Bob Admin",
        admin_email="bob@noredact.com",
        admin_password="BobPassword!1",
    )
    ws_b_row = db_session.get(Workspace, ws_b.id)
    assert ws_b_row is not None
    ws_b_row.auto_redact_pii = False
    db_session.commit()

    tok_b = _login(client, "bob@noredact.com", "BobPassword!1")
    h_b = {"Authorization": f"Bearer {tok_b}"}

    # Workspace B cannot see or resolve Workspace A's CleanItem or RawItem
    assert client.get("/cleaning/clean-items", headers=h_b).json() == []
    assert client.get(f"/cleaning/clean-items/{clean_a_id}", headers=h_b).status_code == 404
    assert (
        client.post("/cleaning/run", headers=h_b, json={"raw_item_ids": [raw_a_id]}).json()[
            "processed_count"
        ]
        == 0
    )

    # Workspace B ingests item and cleans via Celery task directly
    ingest_b = client.post(
        "/ingestion/collect",
        headers=h_b,
        json={
            "items": [
                {
                    "source": "slack",
                    "source_id": "C_B/100",
                    "raw_text": "Contact bob@noredact.com on pricing.\n> old quote",
                }
            ]
        },
    )
    assert ingest_b.status_code == 200

    # Mock delay on async endpoint
    monkeypatch.setattr(
        "app.routers.cleaning.clean_raw_items_task.delay",
        lambda **kwargs: SimpleNamespace(id="clean-task-001"),
    )
    async_resp = client.post("/cleaning/run/async", headers=h_b)
    assert async_resp.status_code == 202
    assert async_resp.json()["task_id"] == "clean-task-001"

    class _Ctx:
        def __enter__(self) -> Session:
            return db_session

        def __exit__(self, *args: object) -> None:
            return None

    monkeypatch.setattr("app.tasks.cleaning.get_session_factory", lambda: (lambda: _Ctx()))
    task_res = clean_raw_items_task.run(workspace_id=ws_b.id)
    assert task_res["created_count"] == 1

    clean_b = db_session.scalar(select(CleanItem).where(CleanItem.workspace_id == ws_b.id))
    assert clean_b is not None
    assert clean_b.cleaned_text == "Contact bob@noredact.com on pricing."
    assert clean_b.redaction_summary["quotes_removed"] == 1
    assert clean_b.redaction_summary["pii_redacted"] is False

    # Viewer in Workspace A cannot trigger /cleaning/run (403)
    client.post(
        "/workspaces/members",
        headers=h_a,
        json={
            "name": "Viewer One",
            "email": "viewer1@acmecorp.com",
            "password": "ViewerPassword!1",
            "role_name": "Viewer",
        },
    )
    v_tok = _login(client, "viewer1@acmecorp.com", "ViewerPassword!1")
    h_v = {"Authorization": f"Bearer {v_tok}"}
    assert client.post("/cleaning/run", headers=h_v).status_code == 403
    assert client.get("/cleaning/clean-items", headers=h_v).status_code == 200
    assert isinstance(CleanerService.list_clean_items(db_session, workspace_id=ws_b.id), list)
