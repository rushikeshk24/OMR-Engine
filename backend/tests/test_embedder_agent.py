import json
import math
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from agents.cleaner import CleanerAgent
from agents.embedder import (
    ChromaVectorRepository,
    CleanItemEmbedInput,
    DeterministicTestEmbeddingProvider,
    EmbedderAgent,
    EmbedderConfig,
    EmbedderPersistenceError,
    EmbeddingCredentialsError,
    EmbeddingDimensionError,
    OpenAIEmbeddingProvider,
    VoyageEmbeddingProvider,
    chunk_clean_item,
    make_chunk_id,
)
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.decision import Decision, DecisionCandidate
from app.models.ingestion import ClassificationResult, CleanItem, RawItem
from app.services.rbac import bootstrap_workspace_and_admin
from app.tasks.embedding import embed_clean_items_task


def _login(client: TestClient, email: str, password: str) -> str:
    resp = client.post("/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


class _FakeChromaCollection:
    """In-memory Chroma 1.5 test collection validating scalar/non-empty list metadata and $and where syntax."""

    def __init__(self, *, fail_times: int = 0) -> None:
        self.rows: dict[str, dict[str, Any]] = {}
        self.failures_remaining = fail_times

    def _maybe_fail(self) -> None:
        if self.failures_remaining > 0:
            self.failures_remaining -= 1
            raise ConnectionError("Simulated transient Chroma error")

    @staticmethod
    def _validate_metadata(meta: dict[str, Any]) -> None:
        for k, v in meta.items():
            if v is None:
                raise ValueError(f"Metadata '{k}' cannot be None")
            if isinstance(v, list) and len(v) == 0:
                raise ValueError(f"Metadata list '{k}' must be non-empty")

    @staticmethod
    def _matches_where(meta: dict[str, Any], where: dict[str, Any] | None) -> bool:
        if not where:
            return True
        if "$and" in where:
            return all(_FakeChromaCollection._matches_where(meta, sub) for sub in where["$and"])
        if "$or" in where:
            return any(_FakeChromaCollection._matches_where(meta, sub) for sub in where["$or"])
        if len(where) != 1:
            raise ValueError("ChromaDB where dict must have exactly one operator")
        k, cond = next(iter(where.items()))
        val = meta.get(k)
        if isinstance(cond, dict) and "$contains" in cond:
            return isinstance(val, list) and cond["$contains"] in val
        return val == cond

    def upsert(
        self,
        *,
        ids: list[str],
        embeddings: list[list[float]],
        documents: list[str],
        metadatas: list[dict[str, Any]],
    ) -> None:
        self._maybe_fail()
        for cid, emb, doc, meta in zip(ids, embeddings, documents, metadatas, strict=True):
            self._validate_metadata(meta)
            self.rows[cid] = {"embedding": emb, "document": doc, "metadata": dict(meta)}

    def get(
        self, *, where: dict[str, Any] | None = None, include: list[str] | None = None
    ) -> dict[str, Any]:
        self._maybe_fail()
        matched_ids = []
        matched_metas = []
        matched_docs = []
        for cid, rec in self.rows.items():
            if self._matches_where(rec["metadata"], where):
                matched_ids.append(cid)
                matched_metas.append(dict(rec["metadata"]))
                matched_docs.append(rec["document"])
        out: dict[str, Any] = {"ids": matched_ids}
        if include and "metadatas" in include:
            out["metadatas"] = matched_metas
        if include and "documents" in include:
            out["documents"] = matched_docs
        return out

    def delete(self, *, ids: list[str]) -> None:
        self._maybe_fail()
        for cid in ids:
            self.rows.pop(cid, None)

    def query(
        self,
        *,
        query_embeddings: list[list[float]],
        n_results: int,
        where: dict[str, Any] | None = None,
        include: list[str] | None = None,
    ) -> dict[str, Any]:
        self._maybe_fail()
        q = query_embeddings[0]
        scored = []
        for cid, rec in self.rows.items():
            if not self._matches_where(rec["metadata"], where):
                continue
            v = rec["embedding"]
            dot = sum(a * b for a, b in zip(q, v, strict=True))
            dist = round(1.0 - dot, 6)
            scored.append((dist, cid, rec))
        scored.sort(key=lambda x: x[0])
        top = scored[:n_results]
        return {
            "ids": [[item[1] for item in top]],
            "documents": [[item[2]["document"] for item in top]],
            "metadatas": [[dict(item[2]["metadata"]) for item in top]],
            "distances": [[item[0] for item in top]],
        }


def test_chunker_overlap_boundaries_deterministic_ids_and_raw_offsets() -> None:
    cfg = EmbedderConfig(
        chunk_target_tokens=300,
        chunk_min_tokens=300,
        chunk_max_tokens=500,
        chunk_overlap_tokens=60,
        embedding_dimensions=32,
    )
    # Empty text -> 0 chunks
    empty_item = CleanItemEmbedInput(
        id="clean-empty",
        workspace_id="ws-1",
        raw_item_id="raw-empty",
        source="slack",
        source_id="s-0",
        cleaned_text="   \n\t ",
        clean_hash="h0",
    )
    assert chunk_clean_item(empty_item, config=cfg) == []

    # Short doc with PII redacted beforehand -> single chunk with aligned raw offset
    raw_short = (
        "Contact elena@acmecorp.com before proceeding.\n"
        "Approved Stripe Billing over Chargebee for Q3 metering due to webhooks."
    )
    cleaned_short = CleanerAgent().clean_text(raw_short)
    short_item = CleanItemEmbedInput(
        id="clean-short",
        workspace_id="ws-1",
        raw_item_id="raw-short",
        source="slack",
        source_id="s-1",
        cleaned_text=cleaned_short.cleaned_text,
        clean_hash="h1",
        offset_map=[seg.__dict__ for seg in cleaned_short.offset_map],
        decision_ids=["dec-1"],
        access_scope=["channel:C1"],
    )
    short_chunks = chunk_clean_item(short_item, config=cfg)
    assert len(short_chunks) == 1
    assert short_chunks[0].chunk_id == make_chunk_id("ws-1", "slack", "s-1", 0)
    assert make_chunk_id("ws-1", "slack", "s-1", 0) != make_chunk_id("ws-2", "slack", "s-1", 0)
    assert short_chunks[0].raw_start is not None and short_chunks[0].raw_end is not None
    assert "Approved Stripe Billing" in raw_short[short_chunks[0].raw_start : short_chunks[0].raw_end]

    # Large ~950-token multi-paragraph document -> multiple chunks between 300-500 tokens with overlap
    sentences = [
        f"Decision note {i}: We selected PostgreSQL 16 over MySQL because JSONB indexing cuts reporting query latency by 45 percent."
        for i in range(48)
    ]
    large_text = "\n\n".join(" ".join(sentences[i : i + 6]) for i in range(0, len(sentences), 6))
    large_item = CleanItemEmbedInput(
        id="clean-large",
        workspace_id="ws-1",
        raw_item_id="raw-large",
        source="drive",
        source_id="doc-99",
        cleaned_text=large_text,
        clean_hash="h-large",
        offset_map=[
            {
                "clean_start": 0,
                "clean_end": len(large_text),
                "raw_start": 0,
                "raw_end": len(large_text),
                "kind": "verbatim",
            }
        ],
    )
    large_chunks = chunk_clean_item(large_item, config=cfg)
    assert len(large_chunks) >= 3
    for i, ch in enumerate(large_chunks):
        assert ch.text.strip() != ""
        assert ch.token_count <= cfg.chunk_max_tokens
        if i < len(large_chunks) - 1:
            assert ch.token_count >= cfg.chunk_min_tokens
            # Verify overlap: next chunk starts before current chunk ends
            assert large_chunks[i + 1].clean_start < ch.clean_end


def test_embedding_providers_credentials_dimensions_and_retries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(EmbeddingCredentialsError, match="OPENAI_API_KEY"):
        OpenAIEmbeddingProvider(api_key="", model_name="text-embedding-3-small", dimensions=4).embed_texts(
            ["hello"]
        )
    with pytest.raises(EmbeddingCredentialsError, match="VOYAGE_API_KEY"):
        VoyageEmbeddingProvider(api_key="", model_name="voyage-3", dimensions=4).embed_texts(["hello"])

    # Deterministic test provider returns exact dimension and normalized unit vector
    det = DeterministicTestEmbeddingProvider(dimensions=16)
    vecs = det.embed_texts(["Adopted Stripe Billing", "Adopted Stripe Billing"])
    assert len(vecs) == 2 and len(vecs[0]) == 16
    assert vecs[0] == vecs[1]
    assert math.isclose(math.sqrt(sum(v * v for v in vecs[0])), 1.0, rel_tol=1e-4)

    # Mocked OpenAI HTTP 503 retry -> 200 success
    attempts = {"count": 0}

    class _RetryingClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        def __enter__(self) -> "_RetryingClient":
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def post(self, url: str, headers: dict[str, str], json: dict[str, Any]) -> httpx.Response:
            attempts["count"] += 1
            req = httpx.Request("POST", url)
            if attempts["count"] == 1:
                return httpx.Response(503, request=req, json={"error": "busy"})
            return httpx.Response(
                200,
                request=req,
                json={"data": [{"index": 0, "embedding": [0.5, 0.5, 0.5, 0.5]}]},
            )

    monkeypatch.setattr("agents.embedder.embedding_provider.httpx.Client", _RetryingClient)
    monkeypatch.setattr("agents.embedder.embedding_provider.time.sleep", lambda *_: None)

    prov_ok = OpenAIEmbeddingProvider(
        api_key="test-key", model_name="text-embedding-3-small", dimensions=4, max_retries=2
    )
    out = prov_ok.embed_texts(["hello"])
    assert attempts["count"] == 2
    assert out == [[0.5, 0.5, 0.5, 0.5]]

    # Dimension validation rejects mismatched vector size
    prov_bad_dims = OpenAIEmbeddingProvider(
        api_key="test-key", model_name="text-embedding-3-small", dimensions=8, max_retries=1
    )
    with pytest.raises(EmbeddingDimensionError, match="expected 8"):
        prov_bad_dims.embed_texts(["hello"])


def test_embedder_incremental_updates_deletion_acl_and_chroma_retries() -> None:
    col = _FakeChromaCollection()
    cfg = EmbedderConfig(
        chunk_target_tokens=30,
        chunk_min_tokens=20,
        chunk_max_tokens=45,
        chunk_overlap_tokens=10,
        embedding_dimensions=16,
        max_retries=2,
        retry_base_delay_seconds=0.0,
    )
    repo = ChromaVectorRepository(collection=col, config=cfg)
    prov = DeterministicTestEmbeddingProvider(dimensions=16)
    agent = EmbedderAgent(provider=prov, repository=repo, config=cfg)

    long_v1 = " ".join([f"Sentence {i} discusses adopting PostgreSQL 16 indexing." for i in range(18)])
    item_v1 = CleanItemEmbedInput(
        id="clean-1",
        workspace_id="ws-a",
        raw_item_id="raw-1",
        source="slack",
        source_id="src-1",
        cleaned_text=long_v1,
        clean_hash="hash-v1",
        author="Elena",
        channel_or_subject="#eng",
        url="https://slack/1",
        source_timestamp="2026-06-15T10:00:00+00:00",
        decision_ids=["dec-1"],
        access_scope=["channel:eng-private"],
    )

    res1 = agent.embed_items(workspace_id="ws-a", items=[item_v1])
    assert res1.items_processed == 1
    assert res1.chunks_upserted >= 2
    assert len(col.rows) == res1.chunks_upserted

    # Repeat indexing is idempotent -> skipped
    res2 = agent.embed_items(workspace_id="ws-a", items=[item_v1])
    assert res2.items_skipped == 1
    assert res2.chunks_upserted == 0

    # Content shrinks to 1 chunk + hash changes -> updates chunk 0 and deletes obsolete chunks
    short_v2 = "Updated decision: Adopt PostgreSQL 16."
    item_v2 = CleanItemEmbedInput(
        id="clean-1",
        workspace_id="ws-a",
        raw_item_id="raw-1",
        source="slack",
        source_id="src-1",
        cleaned_text=short_v2,
        clean_hash="hash-v2",
        decision_ids=["dec-1"],
        access_scope=["channel:eng-private"],
    )
    res3 = agent.embed_items(workspace_id="ws-a", items=[item_v2])
    assert res3.items_updated == 1
    assert res3.chunks_upserted == 1
    assert res3.chunks_deleted == res1.chunks_upserted - 1
    assert len(col.rows) == 1

    # ACL filtering blocks unauthorized access_scope and cross-workspace retrieval
    q_vec = prov.embed_texts(["PostgreSQL 16"])[0]
    assert (
        repo.query_chunks(
            workspace_id="ws-a", query_embedding=q_vec, allowed_access_scope={"channel:public"}
        )
        == []
    )
    assert len(
        repo.query_chunks(
            workspace_id="ws-a", query_embedding=q_vec, allowed_access_scope={"channel:eng-private"}
        )
    ) == 1
    assert repo.query_chunks(workspace_id="ws-b", query_embedding=q_vec) == []

    # Transient Chroma failure recovers on retry, exceeding max_retries raises EmbedderPersistenceError
    flaky_col = _FakeChromaCollection(fail_times=1)
    flaky_repo = ChromaVectorRepository(collection=flaky_col, config=cfg)
    assert flaky_repo.get_stats(workspace_id="ws-a").total_chunks == 0

    broken_col = _FakeChromaCollection(fail_times=5)
    broken_repo = ChromaVectorRepository(collection=broken_col, config=cfg)
    with pytest.raises(EmbedderPersistenceError):
        broken_repo.get_stats(workspace_id="ws-a")


def test_embedding_api_missing_credentials_rbac_isolation_delete_and_celery(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_col = _FakeChromaCollection()
    monkeypatch.setattr(
        "app.services.embedder_service.get_or_create_org_chunks_collection", lambda: fake_col
    )

    tok_a = _login(client, "elena@acmecorp.com", "StrongAdminPassword!1")
    h_a = {"Authorization": f"Bearer {tok_a}"}
    ws_a_id = client.get("/auth/me", headers=h_a).json()["workspace_id"]

    # Missing OPENAI_API_KEY returns 503 clearly
    monkeypatch.setattr(get_settings(), "embedding_provider", "openai")
    monkeypatch.setattr(get_settings(), "embedding_dimensions", 1536)
    monkeypatch.setattr(get_settings(), "openai_api_key", "")
    missing_resp = client.post("/embedding/run", headers=h_a)
    assert missing_resp.status_code == 503
    assert "OPENAI_API_KEY" in missing_resp.json()["detail"]

    # Seed CleanItem + linked Decision in Workspace A
    raw = RawItem(
        workspace_id=ws_a_id,
        source="slack",
        source_id="emb-slk-1",
        author="Elena Rostova",
        channel_or_subject="#arch",
        raw_text="Approved Redis + Celery over RabbitMQ for background jobs.",
        content_hash="eh1",
        access_scope=["channel:arch"],
    )
    db_session.add(raw)
    db_session.flush()
    clean = CleanItem(
        workspace_id=ws_a_id,
        raw_item_id=raw.id,
        source="slack",
        source_id="emb-slk-1",
        author="Elena Rostova",
        channel_or_subject="#arch",
        cleaned_text="Approved Redis + Celery over RabbitMQ for background jobs.",
        source_content_hash="eh1",
        clean_hash="ech1",
        access_scope=["channel:arch"],
        source_timestamp=datetime(2026, 6, 15, 10, 0, tzinfo=UTC),
    )
    db_session.add(clean)
    db_session.flush()
    cls = ClassificationResult(
        workspace_id=ws_a_id,
        clean_item_id=clean.id,
        is_decision_relevant=True,
        relevance_score=0.9,
        classification_label="decision_with_rationale",
        reasoning="Decision",
        detected_signals={},
        clean_hash="ech1",
    )
    db_session.add(cls)
    db_session.flush()
    cand = DecisionCandidate(
        workspace_id=ws_a_id,
        clean_item_id=clean.id,
        classification_result_id=cls.id,
        raw_item_id=raw.id,
        source="slack",
        source_id="emb-slk-1",
        title="Adopt Redis + Celery",
        summary="Selected Redis + Celery.",
        confidence=0.9,
        clean_hash="ech1",
    )
    db_session.add(cand)
    db_session.flush()
    dec = Decision(
        workspace_id=ws_a_id,
        title="Adopt Redis + Celery",
        summary="Selected Redis + Celery.",
        rationale=[],
        options_considered=[],
        decided_by=["Elena"],
        decided_at="2026-06-15",
        status="active",
        confidence=0.9,
        tags=[],
        evidence=[],
        dependencies=[],
        history=[],
        candidate_ids=[cand.id],
    )
    db_session.add(dec)
    db_session.commit()

    det_prov = DeterministicTestEmbeddingProvider(dimensions=16)
    monkeypatch.setattr("app.services.embedder_service.build_default_embedding_provider", lambda: det_prov)

    run_resp = client.post("/embedding/run", headers=h_a)
    assert run_resp.status_code == 200, run_resp.text
    assert run_resp.json()["chunks_upserted"] == 1

    # Verify Decision ID linkage & metadata stored on Chroma chunk
    stored_meta = next(iter(fake_col.rows.values()))["metadata"]
    assert json.loads(stored_meta["decision_ids_json"]) == [dec.id]
    assert stored_meta["decision_ids"] == [dec.id]
    assert stored_meta["access_scope"] == ["channel:arch"]

    stats_a = client.get("/embedding/stats", headers=h_a)
    assert stats_a.status_code == 200 and stats_a.json()["total_chunks"] == 1

    # Editor & Viewer RBAC
    for name, email, role in [
        ("Priya Embed", "priya.emb@acmecorp.com", "Editor"),
        ("Devon Embed", "devon.emb@acmecorp.com", "Viewer"),
    ]:
        client.post(
            "/workspaces/members",
            headers=h_a,
            json={"name": name, "email": email, "password": "RolePassword!1", "role_name": role},
        )
        tok = _login(client, email, "RolePassword!1")
        h_role = {"Authorization": f"Bearer {tok}"}
        assert client.get("/embedding/stats", headers=h_role).status_code == 200
        assert client.post("/embedding/run", headers=h_role).status_code == 403
        assert client.post("/embedding/run/async", headers=h_role).status_code == 403
        assert client.delete("/embedding/sources/emb-slk-1", headers=h_role).status_code == 403

    # Workspace B isolation + Celery async + source deletion
    ws_b, _ = bootstrap_workspace_and_admin(
        db_session,
        workspace_name="Embedder WS B",
        admin_name="Admin B",
        admin_email="adminb.emb@wsb.com",
        admin_password="AdminBPassword!1",
    )
    tok_b = _login(client, "adminb.emb@wsb.com", "AdminBPassword!1")
    h_b = {"Authorization": f"Bearer {tok_b}"}
    assert client.get("/embedding/stats", headers=h_b).json()["total_chunks"] == 0

    raw_b = RawItem(
        workspace_id=ws_b.id,
        source="drive",
        source_id="emb-drv-b1",
        raw_text="WS B ADR: Adopt Kafka.",
        content_hash="ehb1",
    )
    db_session.add(raw_b)
    db_session.flush()
    db_session.add(
        CleanItem(
            workspace_id=ws_b.id,
            raw_item_id=raw_b.id,
            source="drive",
            source_id="emb-drv-b1",
            cleaned_text="WS B ADR: Adopt Kafka.",
            source_content_hash="ehb1",
            clean_hash="echb1",
        )
    )
    db_session.commit()

    monkeypatch.setattr(
        "app.routers.embedding.embed_clean_items_task.delay",
        lambda **kwargs: SimpleNamespace(id="emb-task-001"),
    )
    async_resp = client.post("/embedding/run/async", headers=h_b)
    assert async_resp.status_code == 202 and async_resp.json()["task_id"] == "emb-task-001"

    class _Ctx:
        def __enter__(self) -> Session:
            return db_session

        def __exit__(self, *args: object) -> None:
            return None

    monkeypatch.setattr("app.tasks.embedding.get_session_factory", lambda: (lambda: _Ctx()))
    task_out = embed_clean_items_task.run(workspace_id=ws_b.id)
    assert task_out["chunks_upserted"] == 1
    assert client.get("/embedding/stats", headers=h_b).json()["total_chunks"] == 1

    # Deleting source in WS A does NOT touch WS B
    del_resp = client.delete("/embedding/sources/emb-slk-1", headers=h_a)
    assert del_resp.status_code == 200 and del_resp.json()["deleted_chunks"] == 1
    assert client.get("/embedding/stats", headers=h_a).json()["total_chunks"] == 0
    assert client.get("/embedding/stats", headers=h_b).json()["total_chunks"] == 1
