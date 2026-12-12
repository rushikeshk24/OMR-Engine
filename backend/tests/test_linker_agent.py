from types import SimpleNamespace
from typing import Any

import pytest
from agents.extractor import DeterministicTestExtractorProvider
from agents.linker import CandidateInput, LinkerConfig, ReasoningLinkerAgent
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.decision import DecisionCandidate
from app.services.extractor_service import ExtractorService
from app.services.rbac import bootstrap_workspace_and_admin
from app.tasks.linking import link_decision_candidates_task


def _login(client: TestClient, email: str, password: str) -> str:
    resp = client.post("/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


def _cand(
    cid: str,
    *,
    title: str,
    summary: str,
    rationale: list[str] | None = None,
    options: list[dict[str, Any]] | None = None,
    decided_by: list[str] | None = None,
    decided_at: str = "2026-06-15",
    status: str = "active",
    confidence: float = 0.90,
    source: str = "slack",
    source_id: str | None = None,
    channel: str | None = "#eng-arch",
    quote: str | None = None,
) -> CandidateInput:
    sid = source_id or f"src-{cid}"
    return CandidateInput(
        id=cid,
        workspace_id="ws-unit",
        title=title,
        summary=summary,
        rationale=rationale or [],
        options_considered=options or [],
        decided_by=decided_by or ["Elena Rostova"],
        decided_at=decided_at,
        decision_status=status,
        confidence=confidence,
        evidence=[
            {
                "claim": "title",
                "quote": quote or title,
                "raw_start": 0,
                "raw_end": len(quote or title),
                "source": source,
                "source_id": sid,
            }
        ],
        source=source,
        source_id=sid,
        channel_or_subject=channel,
        author="Elena Rostova",
        url=None,
        source_timestamp=f"{decided_at}T10:00:00+00:00",
        raw_item_id=f"raw-{cid}",
        clean_item_id=f"clean-{cid}",
        clean_hash=f"hash-{cid}",
        created_at=f"{decided_at}T10:05:00+00:00",
    )


def test_linker_duplicates_and_same_entity_different_decisions() -> None:
    agent = ReasoningLinkerAgent()

    # Duplicate decision reported in Slack and Gmail within 2 days -> should cluster into 1 Decision
    dup_slack = _cand(
        "c1",
        title="Adopt Stripe Billing for Q3 subscription metering",
        summary="Selected Stripe Billing over Chargebee for Q3 subscription metering.",
        rationale=["Native idempotent webhooks save 6 engineering weeks"],
        options=[
            {"name": "Stripe Billing", "selected": True, "rejected_because": None},
            {"name": "Chargebee", "selected": False, "rejected_because": "Lacked EU residency"},
        ],
        decided_at="2026-06-10",
        source="slack",
        source_id="slack-100",
        channel="#payments-arch",
    )
    dup_gmail = _cand(
        "c2",
        title="Adopt Stripe Billing for Q3 subscription metering",
        summary="Confirmed adopting Stripe Billing for Q3 subscription metering with idempotent webhooks.",
        rationale=["Native idempotent webhooks save 6 engineering weeks", "Meets EU residency SLA"],
        options=[{"name": "Stripe Billing", "selected": True, "rejected_because": None}],
        decided_at="2026-06-11",
        source="gmail",
        source_id="gmail-200",
        channel="Q3 Metering Decision",
    )
    # Same entity ("Stripe Billing") but a completely distinct decision (webhook retries vs invoice tax format)
    distinct_same_entity = _cand(
        "c3",
        title="Configure Stripe Billing webhook retry timeouts",
        summary="Set Stripe Billing webhook exponential retry timeout limit to 45 seconds.",
        rationale=["Prevents transient gateway timeout alerts during traffic spikes"],
        options=[{"name": "Stripe Billing", "selected": False, "rejected_because": None}],
        decided_at="2026-06-12",
        source="drive",
        source_id="drive-300",
        channel="Runbook Update",
    )

    res = agent.link([dup_slack, dup_gmail, distinct_same_entity])

    # Expect 2 Decision clusters: {c1, c2} merged and {c3} kept distinct!
    assert len(res.clusters) == 2
    merged = next(c for c in res.clusters if len(c.candidate_ids) == 2)
    separate = next(c for c in res.clusters if len(c.candidate_ids) == 1)
    assert set(merged.candidate_ids) == {"c1", "c2"}
    assert separate.candidate_ids == ["c3"]
    assert merged.status == "active"
    assert separate.status == "active"

    # Merged evidence preserves every supporting source without dropping anything
    merged_sources = {(ev["source"], ev["source_id"]) for ev in merged.merged_evidence}
    assert merged_sources == {("slack", "slack-100"), ("gmail", "gmail-200")}
    assert len(merged.merged_rationale) == 2
    assert any(h["action"] == "corroborated" for h in merged.history)

    # Pair relationships: duplicate_merge between c1-c2, related (NOT merge) for c3
    rel_types = {(r.source_candidate_id, r.target_candidate_id): r.relationship_type for r in res.relationships}
    assert rel_types[("c1", "c2")] == "duplicate_merge"
    assert rel_types[("c1", "c3")] == "related"
    assert rel_types[("c2", "c3")] == "related"
    assert any(e["relation"] == "SUPERSEDES" or e["relation"] == "ABOUT" for e in res.graph_ready_edges)


def test_linker_supersession_and_conflicting_disputed_decisions() -> None:
    agent = ReasoningLinkerAgent()

    # Earlier decision superseded by later ADR replacement
    earlier = _cand(
        "s1",
        title="Use In-House Feature Flags service",
        summary="Build and maintain In-House Feature Flags service for rollout control.",
        rationale=["No external vendor contract needed"],
        options=[{"name": "In-House Feature Flags", "selected": True, "rejected_because": None}],
        decided_at="2026-04-01",
    )
    later = _cand(
        "s2",
        title="ADR-021 supersedes In-House Feature Flags with OpenFeature",
        summary="Reversing our In-House Feature Flags decision and adopting OpenFeature instead.",
        rationale=["Standardized SDK removes maintenance burden"],
        options=[
            {"name": "OpenFeature", "selected": True, "rejected_because": None},
            {
                "name": "In-House Feature Flags",
                "selected": False,
                "rejected_because": "High internal maintenance overhead",
            },
        ],
        decided_at="2026-06-15",
    )

    sup_res = agent.link([earlier, later])
    assert len(sup_res.clusters) == 2
    cl_by_cid = {cl.candidate_ids[0]: cl for cl in sup_res.clusters}
    assert cl_by_cid["s1"].status == "superseded"
    assert cl_by_cid["s1"].superseded_by_cluster_key == cl_by_cid["s2"].cluster_key
    assert cl_by_cid["s2"].status == "active"
    assert cl_by_cid["s1"].cluster_key in cl_by_cid["s2"].supersedes_cluster_keys
    assert any(r.relationship_type == "supersedes" for r in sup_res.relationships)
    assert any(h["action"] == "superseded" for h in cl_by_cid["s1"].history)

    # Conflicting / contradictory decisions without confirmed replacement -> disputed + review queue
    conflict_a = _cand(
        "d1",
        title="Use PostgreSQL JSONB for analytics event reporting warehouse",
        summary="Selected PostgreSQL JSONB for analytics event reporting queries.",
        rationale=["Unified relational storage"],
        options=[{"name": "PostgreSQL", "selected": True, "rejected_because": None}],
        decided_at="2026-06-14",
    )
    conflict_b = _cand(
        "d2",
        title="Objection on PostgreSQL JSONB analytics event reporting warehouse",
        summary="Data team disagrees and blocked PostgreSQL for analytics event reporting; favors ClickHouse.",
        rationale=["Columnar scans needed for analytics event volume"],
        options=[{"name": "ClickHouse", "selected": True, "rejected_because": None}],
        decided_at="2026-06-15",
        status="disputed",
    )

    conf_res = agent.link([conflict_a, conflict_b])
    assert len(conf_res.clusters) == 2
    assert all(c.status == "disputed" for c in conf_res.clusters)
    assert all(c.needs_review is True for c in conf_res.clusters)
    assert any(r.relationship_type == "conflicts_with" for r in conf_res.relationships)


def test_linker_uncertain_relationship_does_not_automerge() -> None:
    # Tune thresholds cleanly so borderline pair falls into uncertain_lower_threshold..duplicate_merge_threshold
    cfg = LinkerConfig(
        duplicate_merge_threshold=0.88,
        uncertain_lower_threshold=0.40,
        min_action_similarity_for_merge=0.15,
    )
    agent = ReasoningLinkerAgent(config=cfg)

    cand_a = _cand(
        "u1",
        title="Adopt Kafka for checkout event streaming",
        summary="Use Kafka to stream checkout domain events.",
        rationale=["Replayable durable log"],
        options=[{"name": "Kafka", "selected": True, "rejected_because": None}],
        decided_at="2026-06-01",
        source="slack",
        channel="#checkout-eng",
    )
    cand_b = _cand(
        "u2",
        title="Standardize Kafka event streaming across fulfillment services",
        summary="Adopting Kafka event streaming for fulfillment reliability and replay.",
        rationale=["Replayable durable event log across microservices"],
        options=[{"name": "Kafka", "selected": True, "rejected_because": None}],
        decided_at="2026-06-10",
        source="drive",
        channel="Architecture Notes",
    )

    res = agent.link([cand_a, cand_b])
    # Must NOT auto-merge; kept distinct and marked needs_review
    assert len(res.clusters) == 2
    assert any(r.relationship_type == "uncertain_merge" for r in res.relationships)
    assert all(c.needs_review is True for c in res.clusters)


def _ingest_clean_classify_extract(
    client: TestClient,
    db_session: Session,
    *,
    headers: dict[str, str],
    workspace_id: str,
    source: str,
    source_id: str,
    raw_text: str,
    extraction_payload: dict[str, Any],
    decided_at: str | None = None,
) -> str:
    r_ing = client.post(
        "/ingestion/collect",
        headers=headers,
        json={
            "items": [
                {
                    "source": source,
                    "source_id": source_id,
                    "author": "Elena Rostova",
                    "channel_or_subject": "#arch-decisions",
                    "raw_text": raw_text,
                    "source_timestamp": f"{decided_at or '2026-06-15'}T10:00:00+00:00",
                }
            ]
        },
    )
    assert r_ing.status_code == 200, r_ing.text
    r_cln = client.post("/cleaning/run", headers=headers)
    assert r_cln.status_code == 200, r_cln.text
    clean_id = r_cln.json()["clean_item_ids"][-1]
    r_cls = client.post("/classification/run", headers=headers)
    assert r_cls.status_code == 200, r_cls.text

    prov = DeterministicTestExtractorProvider(responder=lambda **_: extraction_payload)
    cand, _ = ExtractorService.extract_clean_item(
        db_session,
        workspace_id=workspace_id,
        clean_item_id=clean_id,
        provider=prov,
    )
    db_session.commit()
    return cand.id


def test_linker_service_persistence_review_queue_idempotency_and_version_upgrade(
    client: TestClient, db_session: Session
) -> None:
    tok = _login(client, "elena@acmecorp.com", "StrongAdminPassword!1")
    h_admin = {"Authorization": f"Bearer {tok}"}
    ws_id = client.get("/auth/me", headers=h_admin).json()["workspace_id"]

    # Seed two duplicate candidates and one low-confidence/conflicting candidate -> full DB pipeline
    txt1 = "Approved PostgreSQL 16 over MySQL because JSONB indexing speeds up API queries."
    cid1 = _ingest_clean_classify_extract(
        client,
        db_session,
        headers=h_admin,
        workspace_id=ws_id,
        source="slack",
        source_id="slack-pg-1",
        raw_text=txt1,
        decided_at="2026-06-10",
        extraction_payload={
            "title": "Approve PostgreSQL 16 over MySQL",
            "summary": "Approved PostgreSQL 16 over MySQL for JSONB indexing.",
            "rationale": ["JSONB indexing speeds up API queries"],
            "options_considered": [{"name": "PostgreSQL 16", "selected": True, "rejected_because": None}],
            "decided_by": ["Elena Rostova"],
            "decided_at": "2026-06-10",
            "status": "active",
            "confidence": 0.92,
            "evidence": [{"claim": "title", "quote": txt1}],
        },
    )

    txt2 = "Email confirmed: Approved PostgreSQL 16 over MySQL because JSONB indexing speeds up API queries."
    cid2 = _ingest_clean_classify_extract(
        client,
        db_session,
        headers=h_admin,
        workspace_id=ws_id,
        source="gmail",
        source_id="gmail-pg-2",
        raw_text=txt2,
        decided_at="2026-06-11",
        extraction_payload={
            "title": "Approve PostgreSQL 16 over MySQL",
            "summary": "Confirmed PostgreSQL 16 over MySQL for JSONB indexing speed.",
            "rationale": ["JSONB indexing speeds up API queries"],
            "options_considered": [{"name": "PostgreSQL 16", "selected": True, "rejected_because": None}],
            "decided_by": ["Marcus Vance"],
            "decided_at": "2026-06-11",
            "status": "active",
            "confidence": 0.90,
            "evidence": [{"claim": "title", "quote": txt2}],
        },
    )

    # Later low-confidence uncertain/disputed candidate on unrelated cache choice
    txt3 = (
        "Decision disputed: Team disagreed whether to adopt Redis Sentinel or Valkey "
        "for cache failover because split-brain risks remain unresolved."
    )
    cid3 = _ingest_clean_classify_extract(
        client,
        db_session,
        headers=h_admin,
        workspace_id=ws_id,
        source="slack",
        source_id="slack-cache-3",
        raw_text=txt3,
        decided_at="2026-06-14",
        extraction_payload={
            "title": "Disputed Redis Sentinel vs Valkey failover",
            "summary": "Unresolved disagreement over Redis Sentinel failover reliability.",
            "rationale": ["Failover behavior remains disputed"],
            "options_considered": [{"name": "Redis Sentinel", "selected": False, "rejected_because": None}],
            "decided_by": [],
            "decided_at": "2026-06-14",
            "status": "disputed",
            "confidence": 0.58,
            "evidence": [{"claim": "title", "quote": txt3}],
        },
    )

    run1 = client.post("/linking/run", headers=h_admin)
    assert run1.status_code == 200, run1.text
    s1 = run1.json()
    assert s1["candidates_evaluated"] == 3
    assert s1["decisions_created"] == 2  # {cid1, cid2} merged + {cid3} disputed
    assert s1["links_created"] >= 1
    assert s1["review_queue_queued"] == 1
    assert s1["graph_ready_edge_count"] > 0

    # Verify DecisionCandidates remain intact
    assert len(list(db_session.scalars(select(DecisionCandidate).where(DecisionCandidate.workspace_id == ws_id)).all())) == 3

    # Verify Decisions + ReviewQueue via REST endpoints
    decs = client.get("/decisions", headers=h_admin).json()
    assert len(decs) == 2
    merged_dec = next(d for d in decs if d["status"] == "active")
    assert set(merged_dec["candidate_ids"]) == {cid1, cid2}
    rq = client.get("/review-queue", headers=h_admin).json()
    assert len(rq) == 1
    assert rq[0]["decision_id"] == next(d["id"] for d in decs if d["status"] == "disputed")

    # Idempotency check: second run skips unchanged decisions & links
    run2 = client.post("/linking/run", headers=h_admin).json()
    assert run2["decisions_created"] == 0
    assert run2["decisions_updated"] == 0
    assert run2["decisions_skipped"] == 2
    assert run2["review_queue_queued"] == 0

    # Version upgrade triggers re-evaluation cleanly without duplicating Decisions or ReviewQueueItems
    run_v2 = client.post(
        "/linking/run",
        headers=h_admin,
        json={"linker_version": "2.0.0"},
    ).json()
    assert run_v2["decisions_updated"] == 2
    assert len(client.get("/decisions", headers=h_admin).json()) == 2
    assert len(client.get("/review-queue", headers=h_admin).json()) == 1

    # DecisionLinks endpoint filterable by candidate_id & relationship_type
    links = client.get(f"/linking/links?candidate_id={cid1}", headers=h_admin).json()
    assert any(lk["relationship_type"] == "duplicate_merge" for lk in links)
    detail_link = client.get(f"/linking/links/{links[0]['id']}", headers=h_admin)
    assert detail_link.status_code == 200
    assert cid3 not in detail_link.json()["source_candidate_id"]


def test_linking_rbac_workspace_isolation_patch_and_celery_task(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    tok_a = _login(client, "elena@acmecorp.com", "StrongAdminPassword!1")
    h_a = {"Authorization": f"Bearer {tok_a}"}
    ws_a_id = client.get("/auth/me", headers=h_a).json()["workspace_id"]

    txt_a = "Approved ADR-050: Adopt Neo4j 5 over Neptune due to native Cypher support."
    _ingest_clean_classify_extract(
        client,
        db_session,
        headers=h_a,
        workspace_id=ws_a_id,
        source="drive",
        source_id="drive-ws-a-1",
        raw_text=txt_a,
        extraction_payload={
            "title": "Adopt Neo4j 5 for knowledge graph",
            "summary": "Adopted Neo4j 5 due to native Cypher support.",
            "rationale": ["Native Cypher support"],
            "options_considered": [{"name": "Neo4j 5", "selected": True, "rejected_because": None}],
            "decided_by": ["Elena Rostova"],
            "decided_at": "2026-06-15",
            "status": "disputed",
            "confidence": 0.60,
            "evidence": [{"claim": "title", "quote": txt_a}],
        },
    )
    summary_a = client.post("/linking/run", headers=h_a).json()
    dec_a_id = summary_a["decision_ids"][0]

    # Editor vs Viewer RBAC
    for name, email, role in [
        ("Priya Linker", "priya.lnk@acmecorp.com", "Editor"),
        ("Devon Linker", "devon.lnk@acmecorp.com", "Viewer"),
    ]:
        client.post(
            "/workspaces/members",
            headers=h_a,
            json={"name": name, "email": email, "password": "RolePassword!1", "role_name": role},
        )
        role_tok = _login(client, email, "RolePassword!1")
        h_role = {"Authorization": f"Bearer {role_tok}"}

        assert client.get("/decisions", headers=h_role).status_code == 200
        assert client.get(f"/decisions/{dec_a_id}", headers=h_role).status_code == 200
        assert client.get("/review-queue", headers=h_role).status_code == 200
        assert client.get("/linking/links", headers=h_role).status_code == 200
        assert client.post("/linking/run", headers=h_role).status_code == 403
        assert client.post("/linking/run/async", headers=h_role).status_code == 403

        patch_resp = client.patch(
            f"/decisions/{dec_a_id}",
            headers=h_role,
            json={"action": "approve"},
        )
        # Under v2 RBAC (Editor/Viewer -> EMPLOYEE), only ADMIN may mutate review queue items
        assert patch_resp.status_code == 403

    admin_patch = client.patch(
        f"/decisions/{dec_a_id}",
        headers=h_a,
        json={"action": "approve"},
    )
    assert admin_patch.status_code == 200
    assert admin_patch.json()["status"] == "active"
    assert client.get("/review-queue", headers=h_a).json() == []

    # Workspace B isolation + Celery async dispatch & task execution
    ws_b, _ = bootstrap_workspace_and_admin(
        db_session,
        workspace_name="Linker WS B",
        admin_name="Admin B",
        admin_email="adminb.lnk@wsb.com",
        admin_password="AdminBPassword!1",
    )
    tok_b = _login(client, "adminb.lnk@wsb.com", "AdminBPassword!1")
    h_b = {"Authorization": f"Bearer {tok_b}"}

    assert client.get("/decisions", headers=h_b).json() == []
    assert client.get(f"/decisions/{dec_a_id}", headers=h_b).status_code == 404
    assert client.get("/review-queue", headers=h_b).json() == []

    txt_b = "Approved ADR-060: Selected Celery with Redis over RabbitMQ because ops overhead is lower."
    _ingest_clean_classify_extract(
        client,
        db_session,
        headers=h_b,
        workspace_id=ws_b.id,
        source="slack",
        source_id="slack-ws-b-1",
        raw_text=txt_b,
        extraction_payload={
            "title": "Use Celery with Redis for background jobs",
            "summary": "Adopted Celery + Redis over RabbitMQ.",
            "rationale": ["Simpler ops footprint"],
            "options_considered": [{"name": "Celery with Redis", "selected": True, "rejected_because": None}],
            "decided_by": ["Admin B"],
            "decided_at": "2026-06-15",
            "status": "active",
            "confidence": 0.91,
            "evidence": [{"claim": "title", "quote": txt_b}],
        },
    )

    monkeypatch.setattr(
        "app.routers.linking.link_decision_candidates_task.delay",
        lambda **kwargs: SimpleNamespace(id="lnk-task-001"),
    )
    async_resp = client.post("/linking/run/async", headers=h_b)
    assert async_resp.status_code == 202
    assert async_resp.json()["task_id"] == "lnk-task-001"

    class _Ctx:
        def __enter__(self) -> Session:
            return db_session

        def __exit__(self, *args: object) -> None:
            return None

    monkeypatch.setattr("app.tasks.linking.get_session_factory", lambda: (lambda: _Ctx()))
    task_out = link_decision_candidates_task.run(workspace_id=ws_b.id)
    assert task_out["candidates_evaluated"] == 1
    assert task_out["decisions_created"] == 1
    assert len(client.get("/decisions", headers=h_b).json()) == 1
