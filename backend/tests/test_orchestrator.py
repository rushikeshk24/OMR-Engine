from types import SimpleNamespace
from typing import Any

import pytest
from agents.embedder import DeterministicTestEmbeddingProvider
from agents.extractor import DeterministicTestExtractorProvider
from agents.orchestrator import (
    OrchestratorConfig,
    OrgMindPipelineOrchestrator,
    PermanentStageError,
    PipelineState,
    RecoverableStageError,
    StagePorts,
)
from fastapi.testclient import TestClient
from neo4j.exceptions import ServiceUnavailable
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.ingestion import RawItem
from app.models.pipeline import PipelineCheckpoint
from app.services.orchestrator_service import OrchestratorService
from app.services.rbac import bootstrap_workspace_and_admin
from app.tasks.pipeline import process_raw_items_task


def _login(client: TestClient, email: str, password: str) -> str:
    resp = client.post("/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


class _LocalFakeNeo4j:
    def __init__(self, *, fail_times: int = 0) -> None:
        self.nodes: dict[str, dict[str, Any]] = {}
        self.edges: dict[tuple[str, str, str], dict[str, Any]] = {}
        self.fail_times = fail_times

    def session(self):
        store = self

        class _Tx:
            def run(self, cypher: str, **params: Any):
                if "MERGE (n:" in cypher:
                    label = cypher.split("MERGE (n:")[1].split(" ")[0]
                    created = 0
                    for row in params["rows"]:
                        if row["id"] not in store.nodes:
                            created += 1
                        store.nodes[row["id"]] = {
                            "labels": [label],
                            "props": {**row["props"], "workspace_id": params["workspace_id"]},
                        }
                    return SimpleNamespace(
                        consume=lambda c=created: SimpleNamespace(
                            counters=SimpleNamespace(nodes_created=c, relationships_created=0)
                        )
                    )
                if "MERGE (a)-[r:" in cypher:
                    rel = cypher.split("MERGE (a)-[r:")[1].split("]")[0]
                    created = 0
                    for row in params["rows"]:
                        k = (row["from_id"], rel, row["to_id"])
                        if k not in store.edges:
                            created += 1
                        store.edges[k] = {"rel": rel, "workspace_id": params["workspace_id"]}
                    return SimpleNamespace(
                        consume=lambda c=created: SimpleNamespace(
                            counters=SimpleNamespace(nodes_created=0, relationships_created=c)
                        )
                    )
                return []

        class _Sess:
            def __enter__(self):
                return self

            def __exit__(self, *args: object):
                return None

            def execute_write(self, fn):
                if store.fail_times > 0:
                    store.fail_times -= 1
                    raise ServiceUnavailable("Transient Neo4j failure")
                return fn(_Tx())

        return _Sess()


class _LocalFakeChroma:
    def __init__(self, *, fail_times: int = 0) -> None:
        self.rows: dict[str, dict[str, Any]] = {}
        self.fail_times = fail_times

    def _check(self) -> None:
        if self.fail_times > 0:
            self.fail_times -= 1
            raise ConnectionError("Transient Chroma failure")

    def get(self, *, where: dict[str, Any] | None = None, include: list[str] | None = None):
        self._check()
        ids = []
        metas = []
        ws_id = None
        clean_id = None
        if where and "$and" in where:
            for item in where["$and"]:
                if "workspace_id" in item:
                    ws_id = item["workspace_id"]
                if "clean_item_id" in item:
                    clean_id = item["clean_item_id"]
        for k, v in self.rows.items():
            m = v["metadata"]
            if ws_id and m.get("workspace_id") != ws_id:
                continue
            if clean_id and m.get("clean_item_id") != clean_id:
                continue
            ids.append(k)
            metas.append(m)
        return {"ids": ids, "metadatas": metas}

    def upsert(self, *, ids, embeddings, documents, metadatas):
        self._check()
        for k, doc, meta in zip(ids, documents, metadatas, strict=True):
            self.rows[k] = {"document": doc, "metadata": dict(meta)}

    def delete(self, *, ids):
        self._check()
        for k in ids:
            self.rows.pop(k, None)


def test_langgraph_routing_noise_failures_retries_and_resume() -> None:
    calls: list[str] = []

    def _clean(st: PipelineState) -> dict[str, Any]:
        calls.append("cleaner")
        return {
            "clean_item_ids": ["cln-1"],
            "non_empty_clean_item_ids": ["cln-1"],
            "counts": {"processed": 1},
        }

    # 1. Noise content skips extractor, linker, and graph_builder -> goes straight to embedder
    noise_ports = StagePorts(
        run_cleaner=_clean,
        run_classifier=lambda _: (
            calls.append("classifier"),
            {"classification_ids": ["cls-1"], "relevant_clean_item_ids": [], "counts": {"relevant": 0}},
        )[1],
        run_extractor=lambda _: (calls.append("extractor"), {})[1],
        run_linker=lambda _: (calls.append("linker"), {})[1],
        run_graph_builder=lambda _: (calls.append("graph_builder"), {})[1],
        run_embedder=lambda _: (calls.append("embedder"), {"chunk_ids": ["chk-1"], "counts": {"chunks": 1}})[1],
    )
    res_noise = OrgMindPipelineOrchestrator(
        ports=noise_ports,
        config=OrchestratorConfig(max_stage_retries=2, retry_base_delay_seconds=0.0),
    ).run({"run_id": "r-noise", "workspace_id": "ws-1", "raw_item_ids": ["raw-1"]})
    assert res_noise["pipeline_status"] == "completed"
    assert calls == ["cleaner", "classifier", "embedder"]
    assert res_noise["graph_build_status"] == "skipped"
    assert res_noise["embedding_status"] == "completed"

    # 2. Extraction permanent failure halts linker/graph immediately with 0 wasted retries
    calls.clear()
    perm_ports = StagePorts(
        run_cleaner=_clean,
        run_classifier=lambda _: {"classification_ids": ["cls-1"], "relevant_clean_item_ids": ["cln-1"], "counts": {}},
        run_extractor=lambda _: (
            calls.append("extractor"),
            (_ for _ in ()).throw(PermanentStageError("Invalid output", stage="extractor")),
        )[1],
        run_linker=lambda _: (calls.append("linker"), {})[1],
        run_graph_builder=lambda _: (calls.append("graph_builder"), {})[1],
        run_embedder=lambda _: (calls.append("embedder"), {})[1],
    )
    res_perm = OrgMindPipelineOrchestrator(
        ports=perm_ports,
        config=OrchestratorConfig(max_stage_retries=3, retry_base_delay_seconds=0.0),
    ).run({"run_id": "r-perm", "workspace_id": "ws-1", "raw_item_ids": ["raw-1"]})
    assert res_perm["pipeline_status"] == "failed"
    assert res_perm["retry_count"] == 0
    assert calls == ["cleaner", "extractor"]

    # 3. Linker failure terminates safely without running graph builder
    calls.clear()
    lnk_fail_ports = StagePorts(
        run_cleaner=_clean,
        run_classifier=lambda _: {"classification_ids": ["cls-1"], "relevant_clean_item_ids": ["cln-1"], "counts": {}},
        run_extractor=lambda _: {"decision_candidate_ids": ["cand-1"], "extracted_candidate_ids": ["cand-1"], "counts": {}},
        run_linker=lambda _: (
            calls.append("linker"),
            (_ for _ in ()).throw(RecoverableStageError("DB lock", stage="linker")),
        )[1],
        run_graph_builder=lambda _: (calls.append("graph_builder"), {})[1],
        run_embedder=lambda _: (calls.append("embedder"), {})[1],
    )
    res_lnk = OrgMindPipelineOrchestrator(
        ports=lnk_fail_ports,
        config=OrchestratorConfig(max_stage_retries=2, retry_base_delay_seconds=0.0),
    ).run({"run_id": "r-lnk", "workspace_id": "ws-1", "raw_item_ids": ["raw-1"]})
    assert res_lnk["pipeline_status"] == "failed"
    assert res_lnk["retry_count"] == 1
    assert "graph_builder" not in calls

    # 4. Partial failure on Graph Builder lets Embedder finish -> safe Resume runs ONLY graph_builder
    calls.clear()
    attempts_graph = {"n": 0}

    def _flaky_graph(_: PipelineState) -> dict[str, Any]:
        calls.append("graph_builder")
        attempts_graph["n"] += 1
        if attempts_graph["n"] <= 2:
            raise RecoverableStageError("Neo4j unreachable", stage="graph_builder")
        return {"counts": {"nodes": 3}}

    partial_ports = StagePorts(
        run_cleaner=_clean,
        run_classifier=lambda _: (calls.append("classifier"), {"classification_ids": ["cls-1"], "relevant_clean_item_ids": ["cln-1"], "counts": {}})[1],
        run_extractor=lambda _: (calls.append("extractor"), {"decision_candidate_ids": ["cand-1"], "extracted_candidate_ids": ["cand-1"], "counts": {}})[1],
        run_linker=lambda _: (calls.append("linker"), {"decision_ids": ["dec-1"], "link_ids": [], "counts": {}})[1],
        run_graph_builder=_flaky_graph,
        run_embedder=lambda _: (calls.append("embedder"), {"chunk_ids": ["chk-1"], "counts": {}})[1],
    )
    orch = OrgMindPipelineOrchestrator(
        ports=partial_ports,
        config=OrchestratorConfig(max_stage_retries=2, retry_base_delay_seconds=0.0),
    )
    first_run = orch.run({"run_id": "r-resume", "workspace_id": "ws-1", "raw_item_ids": ["raw-1"]})
    assert first_run["pipeline_status"] == "partial_failed"
    assert first_run["graph_build_status"] == "failed"
    assert first_run["embedding_status"] == "completed"
    assert set(first_run["completed_stages"]) == {"cleaner", "classifier", "extractor", "linker", "embedder"}

    # Resume with same completed_stages -> upstream stages skipped cleanly, graph_builder succeeds
    calls.clear()
    resumed = orch.run({**first_run, "graph_build_status": "pending", "_retry_stages": ["graph_builder"]})
    assert resumed["pipeline_status"] == "completed"
    assert resumed["graph_build_status"] == "completed"
    assert calls == ["graph_builder"]


def test_orchestrator_full_pipeline_mixed_items_retries_and_postgres_checkpoints(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    tok = _login(client, "elena@acmecorp.com", "StrongAdminPassword!1")
    h_admin = {"Authorization": f"Bearer {tok}"}
    ws_id = client.get("/auth/me", headers=h_admin).json()["workspace_id"]

    dec_text = "Approved Stripe Billing over Chargebee for Q3 metering because native webhooks save 6 engineering weeks."
    noise_text = "Good morning team! Happy Friday everyone, let us grab lunch!"
    ing = client.post(
        "/ingestion/collect",
        headers=h_admin,
        json={
            "items": [
                {"source": "slack", "source_id": "orch-dec-1", "raw_text": dec_text},
                {"source": "slack", "source_id": "orch-noise-2", "raw_text": noise_text},
            ]
        },
    )
    assert ing.status_code == 200
    raw_ids = ing.json()["item_ids"]

    ext_prov = DeterministicTestExtractorProvider(
        responder=lambda **_: {
            "title": "Adopt Stripe Billing for Q3 metering",
            "summary": "Selected Stripe Billing over Chargebee for webhook support.",
            "rationale": ["Native webhooks save 6 engineering weeks"],
            "options_considered": [
                {"name": "Stripe Billing", "selected": True, "rejected_because": None},
                {"name": "Chargebee", "selected": False, "rejected_because": "Tax gap"},
            ],
            "decided_by": ["Elena Rostova"],
            "decided_at": "2026-06-15",
            "status": "active",
            "confidence": 0.92,
            "evidence": [{"claim": "title", "quote": dec_text}],
        }
    )
    emb_prov = DeterministicTestEmbeddingProvider(dimensions=16)
    fake_neo4j = _LocalFakeNeo4j(fail_times=1)  # 1 transient failure recovered on retry
    fake_chroma = _LocalFakeChroma(fail_times=1)  # 1 transient failure recovered on retry

    monkeypatch.setattr(get_settings(), "orchestrator_retry_base_delay_seconds", 0.0)
    monkeypatch.setattr(get_settings(), "graph_builder_max_retries", 2)
    monkeypatch.setattr(get_settings(), "embedder_max_retries", 2)

    run_row = OrchestratorService.execute_run(
        db_session,
        workspace_id=ws_id,
        raw_item_ids=raw_ids,
        idempotency_key="run-full-001",
        extractor_provider=ext_prov,
        embedding_provider=emb_prov,
        neo4j_driver=fake_neo4j,
        chroma_collection=fake_chroma,
    )
    assert run_row.pipeline_status == "completed"
    assert len(run_row.clean_item_ids) == 2
    assert len(run_row.relevant_clean_item_ids) == 1  # noise filtered out
    assert len(run_row.decision_ids) == 1
    assert len(run_row.chunk_ids) == 2  # BOTH decision + noise item indexed in ChromaDB!
    assert run_row.graph_build_status == "completed"
    assert run_row.embedding_status == "completed"
    assert len(fake_neo4j.nodes) > 0
    assert len(fake_chroma.rows) == 2

    # Verify durable LangGraph checkpoint rows written in PostgreSQL/SQLite without leaking raw text
    cps = list(
        db_session.scalars(
            select(PipelineCheckpoint).where(PipelineCheckpoint.thread_id == f"{ws_id}:{run_row.id}")
        ).all()
    )
    assert len(cps) >= 1
    assert dec_text not in str([c.checkpoint_blob for c in cps])

    # Idempotent repeated execution with same idempotency_key returns existing completed run cleanly
    again = OrchestratorService.execute_run(
        db_session,
        workspace_id=ws_id,
        raw_item_ids=raw_ids,
        idempotency_key="run-full-001",
    )
    assert again.id == run_row.id

    # Missing embedding credentials during API run cleanly marks embedder failed (no fake vectors!)
    raw_extra = RawItem(
        workspace_id=ws_id,
        source="drive",
        source_id="orch-cred-3",
        raw_text="General architectural retrospective notes on Q3 velocity.",
        content_hash="orch-cred-h3",
    )
    db_session.add(raw_extra)
    db_session.commit()

    monkeypatch.setattr(get_settings(), "embedding_provider", "openai")
    monkeypatch.setattr(get_settings(), "openai_api_key", "")
    monkeypatch.setattr("app.services.embedder_service.get_or_create_org_chunks_collection", lambda: fake_chroma)
    fail_run = OrchestratorService.execute_run(
        db_session,
        workspace_id=ws_id,
        raw_item_ids=[raw_extra.id],
    )
    assert fail_run.pipeline_status == "partial_failed"
    assert fail_run.embedding_status == "failed"
    assert "OPENAI_API_KEY" in str(fail_run.errors)
    assert fail_run.retry_count == 0  # Permanent credential error NOT retried

    # Provide test embedding provider on resume -> skips cleaner/classifier, completes embedder
    resumed_row = OrchestratorService.resume_run(
        db_session,
        workspace_id=ws_id,
        run_id=fail_run.id,
        retry_stages=["embedder"],
        embedding_provider=emb_prov,
        chroma_collection=fake_chroma,
    )
    assert resumed_row.pipeline_status == "completed"
    assert resumed_row.embedding_status == "completed"
    assert len(fake_chroma.rows) == 3


def test_pipeline_api_monitoring_rbac_isolation_and_celery(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.services.orchestrator_service.check_neo4j_health", lambda: (True, None))
    monkeypatch.setattr("app.services.orchestrator_service.check_chroma_health", lambda: (True, None))
    monkeypatch.setattr("app.services.orchestrator_service.celery_app.control.ping", lambda **_: [{"celery@worker": {"ok": "pong"}}])

    tok_a = _login(client, "elena@acmecorp.com", "StrongAdminPassword!1")
    h_a = {"Authorization": f"Bearer {tok_a}"}
    ws_a_id = client.get("/auth/me", headers=h_a).json()["workspace_id"]

    # Check GET /agents/status distinguishes missing credentials honestly
    monkeypatch.setattr(get_settings(), "extractor_provider", "anthropic")
    monkeypatch.setattr(get_settings(), "embedding_provider", "openai")
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "")
    monkeypatch.setattr(get_settings(), "openai_api_key", "")
    st_resp = client.get("/agents/status", headers=h_a)
    assert st_resp.status_code == 200
    st_body = st_resp.json()
    assert st_body["pipeline_state"] == "degraded"
    by_id = {a["id"]: a for a in st_body["agents"]}
    assert by_id["extractor"]["config_status"] == "missing_credentials"
    assert by_id["embedder"]["config_status"] == "missing_credentials"
    assert by_id["orchestrator"]["availability"] == "available"
    assert set(by_id.keys()) == {
        "cleaner",
        "classifier",
        "extractor",
        "linker",
        "graph_builder",
        "embedder",
        "orchestrator",
    }

    # Run synchronous empty pipeline over HTTP
    run_resp = client.post("/pipeline/run", headers=h_a, json={"idempotency_key": "api-empty-1"})
    assert run_resp.status_code == 200, run_resp.text
    run_id = run_resp.json()["id"]
    assert run_resp.json()["pipeline_status"] == "completed"

    # RBAC: Editor & Viewer can inspect /pipeline/runs and /agents/status, cannot POST /run or /resume
    for name, email, role in [
        ("Priya Orch", "priya.orch@acmecorp.com", "Editor"),
        ("Devon Orch", "devon.orch@acmecorp.com", "Viewer"),
    ]:
        client.post(
            "/workspaces/members",
            headers=h_a,
            json={"name": name, "email": email, "password": "RolePassword!1", "role_name": role},
        )
        tok = _login(client, email, "RolePassword!1")
        h_role = {"Authorization": f"Bearer {tok}"}
        assert client.get("/pipeline/runs", headers=h_role).status_code == 200
        assert client.get(f"/pipeline/runs/{run_id}", headers=h_role).status_code == 200
        assert client.get("/agents/status", headers=h_role).status_code == 200
        assert client.post("/pipeline/run", headers=h_role).status_code == 403
        assert client.post("/pipeline/run/async", headers=h_role).status_code == 403
        assert client.post(f"/pipeline/runs/{run_id}/resume", headers=h_role).status_code == 403

    # Workspace B isolation + Celery async dispatch & task execution
    ws_b, _ = bootstrap_workspace_and_admin(
        db_session,
        workspace_name="Orchestrator WS B",
        admin_name="Admin B",
        admin_email="adminb.orch@wsb.com",
        admin_password="AdminBPassword!1",
    )
    tok_b = _login(client, "adminb.orch@wsb.com", "AdminBPassword!1")
    h_b = {"Authorization": f"Bearer {tok_b}"}

    assert client.get("/pipeline/runs", headers=h_b).json() == []
    assert client.get(f"/pipeline/runs/{run_id}", headers=h_b).status_code == 404

    monkeypatch.setattr(
        "app.routers.pipeline.process_raw_items_task.delay",
        lambda **kwargs: SimpleNamespace(id="pipe-task-001"),
    )
    async_resp = client.post("/pipeline/run/async", headers=h_b, json={"idempotency_key": "ws-b-async-1"})
    assert async_resp.status_code == 202
    queued_run_id = async_resp.json()["run_id"]
    assert async_resp.json()["task_id"] == "pipe-task-001"

    class _Ctx:
        def __enter__(self) -> Session:
            return db_session

        def __exit__(self, *args: object) -> None:
            return None

    monkeypatch.setattr("app.tasks.pipeline.get_session_factory", lambda: (lambda: _Ctx()))
    task_out = process_raw_items_task.run(workspace_id=ws_b.id, run_id=queued_run_id)
    assert task_out["run_id"] == queued_run_id
    assert task_out["pipeline_status"] == "completed"
    # Verify Workspace A run unaffected and Workspace B now shows 1 completed run
    assert len(client.get("/pipeline/runs", headers=h_b).json()) == 1
    assert client.get(f"/pipeline/runs/{queued_run_id}", headers=h_a).status_code == 404
    assert ws_a_id != ws_b.id
