import json
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from agents.extractor import (
    AnthropicClaudeProvider,
    DeterministicTestExtractorProvider,
    ExtractorAgent,
    ExtractorCredentialsError,
    ExtractorOutputError,
)
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.decision import DecisionCandidate
from app.models.ingestion import CleanItem, RawItem
from app.services.extractor_service import (
    ExtractionEligibilityError,
    ExtractorService,
)
from app.services.rbac import bootstrap_workspace_and_admin
from app.tasks.extraction import extract_decision_candidates_task


def _login(client: TestClient, email: str, password: str) -> str:
    resp = client.post("/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


def _seed_clean_and_classify(
    client: TestClient,
    headers: dict[str, str],
    *,
    source: str,
    source_id: str,
    raw_text: str,
    author: str | None = None,
    channel_or_subject: str | None = None,
    url: str | None = None,
) -> tuple[str, str]:
    ingest_resp = client.post(
        "/ingestion/collect",
        headers=headers,
        json={
            "items": [
                {
                    "source": source,
                    "source_id": source_id,
                    "author": author,
                    "channel_or_subject": channel_or_subject,
                    "url": url,
                    "raw_text": raw_text,
                    "source_timestamp": datetime(2026, 6, 15, 10, 30, tzinfo=UTC).isoformat(),
                }
            ]
        },
    )
    assert ingest_resp.status_code == 200, ingest_resp.text
    clean_resp = client.post("/cleaning/run", headers=headers)
    assert clean_resp.status_code == 200, clean_resp.text
    cls_resp = client.post("/classification/run", headers=headers)
    assert cls_resp.status_code == 200, cls_resp.text
    raw_ids = ingest_resp.json()["item_ids"]
    clean_ids = clean_resp.json()["clean_item_ids"]
    return raw_ids[-1], clean_ids[-1]


def test_extractor_complete_missing_fields_and_multiple_alternatives() -> None:
    complete_text = (
        "Final decision on 2026-06-14 by Elena Rostova and Marcus Vance: "
        "Adopt Stripe Billing over Chargebee and Custom Ledger for usage metering. "
        "Rationale: Idempotent webhook retries cut integration time by 6 weeks. "
        "Chargebee was rejected due to multi-currency tax limitations. "
        "Custom Ledger was rejected because maintenance would require two FTEs."
    )
    quote_main = "Adopt Stripe Billing over Chargebee and Custom Ledger for usage metering."
    quote_alt = "Chargebee was rejected due to multi-currency tax limitations."

    provider_complete = DeterministicTestExtractorProvider(
        responder=lambda **_: {
            "title": "Adopt Stripe Billing for usage metering",
            "summary": "Selected Stripe Billing over Chargebee and Custom Ledger.",
            "rationale": ["Idempotent webhook retries cut integration time by 6 weeks."],
            "options_considered": [
                {"name": "Stripe Billing", "selected": True, "rejected_because": None},
                {
                    "name": "Chargebee",
                    "selected": False,
                    "rejected_because": "Multi-currency tax limitations.",
                },
                {
                    "name": "Custom Ledger",
                    "selected": False,
                    "rejected_because": "Requires two FTEs for maintenance.",
                },
            ],
            "decided_by": ["Elena Rostova", "Marcus Vance"],
            "decided_at": "2026-06-14",
            "status": "active",
            "confidence": 0.94,
            "evidence": [
                {"claim": "title", "quote": quote_main},
                {"claim": "rejected_option", "quote": quote_alt},
            ],
        }
    )
    agent = ExtractorAgent(provider=provider_complete)
    offset_map = [
        {
            "clean_start": 0,
            "clean_end": len(complete_text),
            "raw_start": 0,
            "raw_end": len(complete_text),
            "kind": "verbatim",
        }
    ]
    res = agent.extract(
        cleaned_text=complete_text,
        offset_map=offset_map,
        source="slack",
        source_id="slack-msg-1",
        author="Elena Rostova",
        channel_or_subject="#billing-arch",
        url="https://slack.example/archives/C1/p1",
        source_timestamp="2026-06-14T09:00:00+00:00",
    )
    assert res.status == "extracted"
    assert res.candidate is not None
    assert len(res.candidate.options_considered) == 3
    assert [o.selected for o in res.candidate.options_considered] == [True, False, False]
    assert res.candidate.decided_by == ["Elena Rostova", "Marcus Vance"]
    assert res.candidate.decided_at == "2026-06-14"
    assert len(res.candidate.evidence) == 2
    assert res.candidate.evidence[0].raw_start == complete_text.index(quote_main)
    assert res.candidate.evidence[0].source_id == "slack-msg-1"
    assert res.candidate.evidence[0].author == "Elena Rostova"

    # Missing rationale, owner, and date should stay empty/null rather than fabricated
    minimal_text = "We decided to switch our local cache from Memcached to Redis."
    provider_minimal = DeterministicTestExtractorProvider(
        responder=lambda **_: {
            "title": "Switch local cache to Redis",
            "summary": "Switched local cache from Memcached to Redis.",
            "rationale": [],
            "options_considered": [{"name": "Redis", "selected": True, "rejected_because": None}],
            "decided_by": [],
            "decided_at": None,
            "status": "active",
            "confidence": 0.72,
            "evidence": [{"claim": "summary", "quote": minimal_text}],
        }
    )
    res_min = ExtractorAgent(provider=provider_minimal).extract(
        cleaned_text=minimal_text,
        offset_map=[
            {
                "clean_start": 0,
                "clean_end": len(minimal_text),
                "raw_start": 0,
                "raw_end": len(minimal_text),
                "kind": "verbatim",
            }
        ],
        source="slack",
        source_id="slack-msg-2",
    )
    assert res_min.status == "extracted"
    assert res_min.candidate is not None
    assert res_min.candidate.rationale == []
    assert res_min.candidate.decided_by == []
    assert res_min.candidate.decided_at is None


def test_extractor_rejects_unsupported_claims_and_invalid_provider_outputs() -> None:
    text = "Team approved PostgreSQL 16 for ACID transaction guarantees."
    offset_map = [
        {
            "clean_start": 0,
            "clean_end": len(text),
            "raw_start": 0,
            "raw_end": len(text),
            "kind": "verbatim",
        }
    ]

    # Fabricated quote not present verbatim in cleaned_text -> rejected_unsupported
    bad_evidence_provider = DeterministicTestExtractorProvider(
        responder=lambda **_: {
            "title": "Approve PostgreSQL 16",
            "summary": "Approved PostgreSQL 16.",
            "rationale": ["ACID guarantees"],
            "options_considered": [],
            "decided_by": [],
            "decided_at": None,
            "status": "active",
            "confidence": 0.85,
            "evidence": [{"claim": "title", "quote": "This exact sentence does not exist in text."}],
        }
    )
    rejected = ExtractorAgent(provider=bad_evidence_provider).extract(
        cleaned_text=text, offset_map=offset_map, source="drive", source_id="doc-1"
    )
    assert rejected.status == "rejected_unsupported"
    assert rejected.candidate is None
    assert "no evidence spans matched" in (rejected.rejection_reason or "").lower()

    # Mixed grounded + fabricated span -> keeps grounded span only
    mixed_provider = DeterministicTestExtractorProvider(
        responder=lambda **_: {
            "title": "Approve PostgreSQL 16",
            "summary": "Approved PostgreSQL 16.",
            "rationale": ["ACID guarantees"],
            "options_considered": [],
            "decided_by": [],
            "decided_at": None,
            "status": "active",
            "confidence": 0.9,
            "evidence": [
                {"claim": "title", "quote": "Team approved PostgreSQL 16"},
                {"claim": "fabricated", "quote": "Quoted text never stated"},
            ],
        }
    )
    mixed = ExtractorAgent(provider=mixed_provider).extract(
        cleaned_text=text, offset_map=offset_map, source="drive", source_id="doc-2"
    )
    assert mixed.status == "extracted"
    assert mixed.candidate is not None
    assert len(mixed.candidate.evidence) == 1
    assert mixed.candidate.evidence[0].quote == "Team approved PostgreSQL 16"

    # Invalid schema output -> raises ExtractorOutputError
    invalid_schema_provider = DeterministicTestExtractorProvider(
        responder=lambda **_: {"title": "", "confidence": 3.5}
    )
    with pytest.raises(ExtractorOutputError):
        ExtractorAgent(provider=invalid_schema_provider).extract(
            cleaned_text=text, offset_map=offset_map, source="drive", source_id="doc-3"
        )


def test_anthropic_provider_credentials_and_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    missing_provider = AnthropicClaudeProvider(api_key="")
    with pytest.raises(ExtractorCredentialsError, match="ANTHROPIC_API_KEY"):
        missing_provider.extract_raw(cleaned_text="Decision approved.", source="slack")

    attempts = {"count": 0}
    sample_json = json.dumps(
        {
            "title": "Adopt OpenFeature",
            "summary": "Adopted OpenFeature standard.",
            "rationale": ["Vendor portability"],
            "options_considered": [],
            "decided_by": ["Platform Team"],
            "decided_at": "2026-06-15",
            "status": "active",
            "confidence": 0.91,
            "evidence": [{"claim": "title", "quote": "Adopt OpenFeature"}],
        }
    )

    class _FakeClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        def __enter__(self) -> "_FakeClient":
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def post(self, url: str, headers: dict[str, str], json: dict[str, Any]) -> httpx.Response:
            attempts["count"] += 1
            req = httpx.Request("POST", url)
            if attempts["count"] == 1:
                return httpx.Response(503, request=req, json={"error": "overloaded"})
            return httpx.Response(
                200,
                request=req,
                json={"content": [{"type": "text", "text": sample_json}]},
            )

    monkeypatch.setattr("agents.extractor.provider.httpx.Client", _FakeClient)
    monkeypatch.setattr("agents.extractor.provider.time.sleep", lambda *_: None)

    retrying_provider = AnthropicClaudeProvider(api_key="test-key-placeholder", max_retries=2)
    payload = retrying_provider.extract_raw(cleaned_text="Adopt OpenFeature", source="drive")
    assert attempts["count"] == 2
    assert payload["title"] == "Adopt OpenFeature"

    class _InvalidJsonClient(_FakeClient):
        def post(self, url: str, headers: dict[str, str], json: dict[str, Any]) -> httpx.Response:
            return httpx.Response(
                200,
                request=httpx.Request("POST", url),
                json={"content": [{"type": "text", "text": "not-json{{"}]},
            )

    monkeypatch.setattr("agents.extractor.provider.httpx.Client", _InvalidJsonClient)
    with pytest.raises(ExtractorOutputError):
        retrying_provider.extract_raw(cleaned_text="Adopt OpenFeature", source="drive")


def test_extractor_service_evidence_raw_offsets_idempotency_and_gating(
    client: TestClient, db_session: Session
) -> None:
    admin_token = _login(client, "elena@acmecorp.com", "StrongAdminPassword!1")
    h_admin = {"Authorization": f"Bearer {admin_token}"}
    user_resp = client.get("/auth/me", headers=h_admin)
    workspace_id = user_resp.json()["workspace_id"]

    # Raw text intentionally contains PII before the decision sentence so raw_start != clean_start
    raw_decision = (
        "Contact elena@acmecorp.com or +1 (415) 555-0199.\n"
        "Final decision: We approved PostgreSQL 16 over MySQL because JSONB indexing cuts latency.\n"
        "On Fri, Jun 12, 2026 wrote:\n> old quoted thread"
    )
    raw_id, clean_relevant_id = _seed_clean_and_classify(
        client,
        h_admin,
        source="gmail",
        source_id="email-pg16-01",
        author="Elena Rostova",
        channel_or_subject="DB Engine Decision",
        raw_text=raw_decision,
    )
    _, clean_noise_id = _seed_clean_and_classify(
        client,
        h_admin,
        source="slack",
        source_id="slack-noise-01",
        raw_text="Good morning team! Happy Friday everyone!",
    )

    raw_row = db_session.get(RawItem, raw_id)
    clean_row = db_session.get(CleanItem, clean_relevant_id)
    assert raw_row is not None and clean_row is not None
    raw_text_before = raw_row.raw_text
    clean_text_before = clean_row.cleaned_text

    # Noise / non-relevant item cannot be explicitly extracted
    noise_provider = DeterministicTestExtractorProvider(responder=lambda **_: {})
    with pytest.raises(ExtractionEligibilityError):
        ExtractorService.extract_clean_item(
            db_session,
            workspace_id=workspace_id,
            clean_item_id=clean_noise_id,
            provider=noise_provider,
        )

    quote = "We approved PostgreSQL 16 over MySQL because JSONB indexing cuts latency."
    test_provider = DeterministicTestExtractorProvider(
        model_name="test-extractor-v1",
        responder=lambda **_: {
            "title": "Approve PostgreSQL 16 over MySQL",
            "summary": "Selected PostgreSQL 16 for JSONB indexing performance.",
            "rationale": ["JSONB indexing cuts latency"],
            "options_considered": [
                {"name": "PostgreSQL 16", "selected": True, "rejected_because": None},
                {"name": "MySQL", "selected": False, "rejected_because": "Lacks JSONB indexing fit"},
            ],
            "decided_by": ["Elena Rostova"],
            "decided_at": "2026-06-15",
            "status": "active",
            "confidence": 0.93,
            "evidence": [{"claim": "title", "quote": quote}],
        },
    )

    # First batch run only processes the relevant item, ignores noise item
    summary_1 = ExtractorService.extract_workspace_batch(
        db_session,
        workspace_id=workspace_id,
        provider=test_provider,
    )
    assert summary_1.processed_count == 1
    assert summary_1.extracted_count == 1
    assert summary_1.rejected_count == 0
    assert summary_1.skipped_count == 0

    cand = db_session.scalar(
        select(DecisionCandidate).where(DecisionCandidate.id == summary_1.candidate_ids[0])
    )
    assert cand is not None
    assert cand.raw_item_id == raw_id
    assert len(cand.evidence) == 1
    ev = cand.evidence[0]
    assert clean_row.cleaned_text[ev["clean_start"] : ev["clean_end"]] == quote
    assert raw_row.raw_text[ev["raw_start"] : ev["raw_end"]] == quote
    assert ev["raw_start"] > ev["clean_start"]  # shifted due to PII redaction before quote

    # Second run is idempotent -> skipped
    _, action_2 = ExtractorService.extract_clean_item(
        db_session,
        workspace_id=workspace_id,
        clean_item_id=clean_relevant_id,
        provider=test_provider,
    )
    assert action_2 == "skipped"

    # Version change triggers re-extraction and updates existing record in place
    row_v2, action_3 = ExtractorService.extract_clean_item(
        db_session,
        workspace_id=workspace_id,
        clean_item_id=clean_relevant_id,
        extractor_version="2.0.0",
        provider=test_provider,
    )
    assert action_3 == "updated"
    assert row_v2.id == cand.id
    assert row_v2.extractor_version == "2.0.0"

    # Verify RawItem and CleanItem were never modified
    db_session.refresh(raw_row)
    db_session.refresh(clean_row)
    assert raw_row.raw_text == raw_text_before
    assert clean_row.cleaned_text == clean_text_before


def test_extraction_api_rbac_workspace_isolation_missing_key_and_celery(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin_token = _login(client, "elena@acmecorp.com", "StrongAdminPassword!1")
    h_a = {"Authorization": f"Bearer {admin_token}"}
    ws_a_id = client.get("/auth/me", headers=h_a).json()["workspace_id"]

    _, clean_a_id = _seed_clean_and_classify(
        client,
        h_a,
        source="drive",
        source_id="adr-025-doc",
        raw_text="Decision ADR-025: Adopt Neo4j 5 over Amazon Neptune for Cypher graph traversal.",
    )

    # Without ANTHROPIC_API_KEY, /extraction/run must return 503 with setup hint
    monkeypatch.setattr(get_settings(), "extractor_provider", "anthropic")
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "")
    missing_resp = client.post("/extraction/run", headers=h_a)
    assert missing_resp.status_code == 503
    assert "ANTHROPIC_API_KEY" in missing_resp.json()["detail"]

    # Seed an extracted candidate via test provider to verify listing/detail/RBAC/isolation
    provider_a = DeterministicTestExtractorProvider(
        responder=lambda **_: {
            "title": "Adopt Neo4j 5 for knowledge graph",
            "summary": "Selected Neo4j 5 over Amazon Neptune.",
            "rationale": ["Native Cypher traversal"],
            "options_considered": [{"name": "Neo4j 5", "selected": True, "rejected_because": None}],
            "decided_by": ["Architecture Group"],
            "decided_at": "2026-06-15",
            "status": "active",
            "confidence": 0.92,
            "evidence": [
                {
                    "claim": "title",
                    "quote": "Adopt Neo4j 5 over Amazon Neptune for Cypher graph traversal.",
                }
            ],
        }
    )
    summary = ExtractorService.extract_workspace_batch(
        db_session,
        workspace_id=ws_a_id,
        clean_item_ids=[clean_a_id],
        provider=provider_a,
    )
    cand_a_id = summary.candidate_ids[0]

    # Editor & Viewer RBAC
    for name, email, role in [
        ("Priya Extract", "priya.ext@acmecorp.com", "Editor"),
        ("Devon Extract", "devon.ext@acmecorp.com", "Viewer"),
    ]:
        client.post(
            "/workspaces/members",
            headers=h_a,
            json={"name": name, "email": email, "password": "RolePassword!1", "role_name": role},
        )
        tok = _login(client, email, "RolePassword!1")
        h_role = {"Authorization": f"Bearer {tok}"}
        assert client.get("/extraction/candidates", headers=h_role).status_code == 200
        assert client.get(f"/extraction/candidates/{cand_a_id}", headers=h_role).status_code == 200
        assert client.post("/extraction/run", headers=h_role).status_code == 403
        assert client.post("/extraction/run/async", headers=h_role).status_code == 403

    # Workspace B isolation + Celery async dispatch & task execution
    ws_b, _ = bootstrap_workspace_and_admin(
        db_session,
        workspace_name="Extractor WS B",
        admin_name="Admin B",
        admin_email="adminb.ext@wsb.com",
        admin_password="AdminBPassword!1",
    )
    tok_b = _login(client, "adminb.ext@wsb.com", "AdminBPassword!1")
    h_b = {"Authorization": f"Bearer {tok_b}"}

    assert client.get("/extraction/candidates", headers=h_b).json() == []
    assert client.get(f"/extraction/candidates/{cand_a_id}", headers=h_b).status_code == 404

    _, clean_b_id = _seed_clean_and_classify(
        client,
        h_b,
        source="slack",
        source_id="slack-ws-b-1",
        raw_text="Approved ADR-030: Standardize on FastAPI over Flask because async validation speeds up delivery.",
    )

    monkeypatch.setattr(
        "app.routers.extraction.extract_decision_candidates_task.delay",
        lambda **kwargs: SimpleNamespace(id="ext-task-001"),
    )
    async_resp = client.post("/extraction/run/async", headers=h_b)
    assert async_resp.status_code == 202
    assert async_resp.json()["task_id"] == "ext-task-001"

    provider_b = DeterministicTestExtractorProvider(
        responder=lambda **_: {
            "title": "Standardize on FastAPI over Flask",
            "summary": "Adopted FastAPI over Flask for async validation.",
            "rationale": ["Async validation speeds up delivery"],
            "options_considered": [
                {"name": "FastAPI", "selected": True, "rejected_because": None},
                {"name": "Flask", "selected": False, "rejected_because": None},
            ],
            "decided_by": [],
            "decided_at": None,
            "status": "active",
            "confidence": 0.88,
            "evidence": [
                {
                    "claim": "title",
                    "quote": "Approved ADR-030: Standardize on FastAPI over Flask because async validation speeds up delivery.",
                }
            ],
        }
    )

    class _Ctx:
        def __enter__(self) -> Session:
            return db_session

        def __exit__(self, *args: object) -> None:
            return None

    monkeypatch.setattr("app.tasks.extraction.get_session_factory", lambda: (lambda: _Ctx()))
    monkeypatch.setattr(
        "app.services.extractor_service.build_default_provider",
        lambda **kwargs: provider_b,
    )
    task_out = extract_decision_candidates_task.run(workspace_id=ws_b.id, clean_item_ids=[clean_b_id])
    assert task_out["processed_count"] == 1
    assert task_out["extracted_count"] == 1
    assert len(client.get("/extraction/candidates", headers=h_b).json()) == 1
