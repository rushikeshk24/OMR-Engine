import json
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict
from typing import Any

import pytest
from agents.citation_verifier import DeterministicTestSemanticVerifierProvider
from agents.cleaner import CleanerAgent
from agents.embedder import (
    ChromaVectorRepository,
    CleanItemEmbedInput,
    DeterministicTestEmbeddingProvider,
    EmbedderAgent,
    EmbedderConfig,
)
from agents.retrieval import DeterministicTestAnswerProvider
from agents.retrieval.synthesizer import AnthropicStreamingAnswerProvider
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import hash_password
from app.models.governance import QueryLog
from app.models.ingestion import CleanItem, RawItem
from app.models.workspace import Role, User
from app.services.ask_service import AskService, AskStreamCancelledError
from app.services.rbac import bootstrap_workspace_and_admin


def _login(client: TestClient, email: str, password: str) -> str:
    resp = client.post("/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


def _parse_sse_stream(raw_text: str) -> list[tuple[str, Any]]:
    events: list[tuple[str, Any]] = []
    for block in raw_text.split("\n\n"):
        if not block.strip():
            continue
        ev_name = "message"
        data_lines: list[str] = []
        for ln in block.splitlines():
            if ln.startswith("event:"):
                ev_name = ln[6:].strip()
            elif ln.startswith("data:"):
                data_lines.append(ln[5:].lstrip())
        raw_payload = "\n".join(data_lines)
        try:
            parsed: Any = json.loads(raw_payload)
        except json.JSONDecodeError:
            parsed = raw_payload
        events.append((ev_name, parsed))
    return events


def _seed_ask_workspace(db_session: Session, ws_id: str):
    raw_text = "From: alice@acmecorp.com. Adopted PostgreSQL vector storage after load testing."
    cleaned_doc = CleanerAgent().clean_text(raw_text)
    raw_pub = RawItem(
        id=f"raw-sse-{ws_id[:6]}",
        workspace_id=ws_id,
        source="slack",
        source_id="slk-sse-1",
        raw_text=raw_text,
        content_hash=f"h-raw-sse-{ws_id[:6]}",
        access_scope=[],
    )
    cln_pub = CleanItem(
        id=f"cln-sse-{ws_id[:6]}",
        workspace_id=ws_id,
        raw_item_id=raw_pub.id,
        source="slack",
        source_id="slk-sse-1",
        cleaned_text=cleaned_doc.cleaned_text,
        source_content_hash=raw_pub.content_hash,
        clean_hash=f"h-cln-sse-{ws_id[:6]}",
        access_scope=[],
        offset_map=[asdict(s) for s in cleaned_doc.offset_map],
    )
    db_session.add_all([raw_pub, cln_pub])
    db_session.commit()

    class _LocalChroma:
        def __init__(self) -> None:
            self.rows: dict[str, dict[str, Any]] = {}

        def upsert(self, ids, embeddings, documents, metadatas) -> None:
            for cid, emb, doc, meta in zip(ids, embeddings, documents, metadatas, strict=False):
                self.rows[cid] = {"embedding": emb, "document": doc, "metadata": meta}

        def get(self, where=None, include=None):
            return {"ids": list(self.rows.keys()), "metadatas": [r["metadata"] for r in self.rows.values()]}

        @classmethod
        def _matches(cls, meta: dict[str, Any], where: dict[str, Any] | None) -> bool:
            if not where:
                return True
            if "$and" in where:
                return all(cls._matches(meta, s) for s in where["$and"])
            if "$or" in where:
                return any(cls._matches(meta, s) for s in where["$or"])
            k, v = next(iter(where.items()))
            if isinstance(v, dict) and "$contains" in v:
                return isinstance(meta.get(k), list) and v["$contains"] in meta[k]
            return meta.get(k) == v

        def query(self, query_embeddings, n_results=8, where=None, include=None):
            del query_embeddings, include
            hits = [
                (cid, r)
                for cid, r in self.rows.items()
                if self._matches(r["metadata"], where)
            ]
            return {
                "ids": [[cid for cid, _ in hits[:n_results]]],
                "documents": [[r["document"] for _, r in hits[:n_results]]],
                "metadatas": [[r["metadata"] for _, r in hits[:n_results]]],
                "distances": [[0.1 for _ in hits[:n_results]]],
            }

    chroma_mock = _LocalChroma()
    emb_prov = DeterministicTestEmbeddingProvider(dimensions=16)
    EmbedderAgent(
        provider=emb_prov,
        repository=ChromaVectorRepository(collection=chroma_mock),
        config=EmbedderConfig(embedding_dimensions=16),
    ).embed_items(
        workspace_id=ws_id,
        items=[
            CleanItemEmbedInput(
                id=cln_pub.id,
                workspace_id=ws_id,
                raw_item_id=raw_pub.id,
                source="slack",
                source_id="slk-sse-1",
                cleaned_text=cln_pub.cleaned_text,
                clean_hash=cln_pub.clean_hash,
                access_scope=[],
                offset_map=cln_pub.offset_map,
            )
        ],
    )

    class _EmptyNeo:
        def session(self, *args, **kwargs):
            return self

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def run(self, *args, **kwargs):
            return []

    return _EmptyNeo(), chroma_mock, emb_prov


def test_sse_event_sequence_citation_verification_and_non_incremental_honesty(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    tok_a = _login(client, "elena@acmecorp.com", "StrongAdminPassword!1")
    h_a = {"Authorization": f"Bearer {tok_a}"}
    ws_a_id = client.get("/auth/me", headers=h_a).json()["workspace_id"]
    neo_mock, chroma_mock, emb_prov = _seed_ask_workspace(db_session, ws_a_id)

    monkeypatch.setattr(get_settings(), "query_router_provider", "rule_based")
    monkeypatch.setattr("app.services.ask_service.get_neo4j_driver", lambda: neo_mock)
    monkeypatch.setattr("app.services.ask_service.get_or_create_org_chunks_collection", lambda: chroma_mock)
    monkeypatch.setattr("app.services.ask_service.build_default_embedding_provider", lambda: emb_prov)
    monkeypatch.setattr(
        "app.services.ask_service.build_default_answer_provider",
        lambda: DeterministicTestAnswerProvider(),
    )
    monkeypatch.setattr(
        "app.services.ask_service.build_default_verifier_provider",
        lambda: DeterministicTestSemanticVerifierProvider(),
    )

    # 1. Dedicated POST /ask/stream endpoint
    with client.stream(
        "POST",
        "/ask/stream",
        headers=h_a,
        json={"query": "Find discussions about PostgreSQL vector storage"},
    ) as resp:
        assert resp.status_code == 200
        assert "text/event-stream" in resp.headers["content-type"]
        raw = "".join(resp.iter_text())

    events = _parse_sse_stream(raw)
    names = [name for name, _ in events]
    assert ("stage", {"stage": "routing", "status": "started"}) in events
    assert any(n == "stage" and d.get("stage") == "retrieval" and d.get("status") == "completed" for n, d in events)
    assert any(n == "stage" and d.get("stage") == "verifying" and d.get("status") == "completed" for n, d in events)
    assert "chain" in names
    assert "citation" in names
    assert "verification" in names
    assert "confidence" in names
    assert "answer" in names
    assert "done" in names

    # Honest non-incremental mode: emits completed answer cleanly without pretending token-by-token streaming
    token_events = [d for n, d in events if n == "token"]
    assert len(token_events) == 1
    ans_payload = next(d for n, d in events if n == "answer")
    assert ans_payload["streamed_incrementally"] is False
    assert ans_payload["verification_status"] == "verified"

    # 2. Content negotiation on POST /ask with Accept: text/event-stream and frontend `{question}` payload
    with client.stream(
        "POST",
        "/ask",
        headers={**h_a, "Accept": "text/event-stream"},
        json={"question": "Find discussions about PostgreSQL vector storage"},
    ) as neg_resp:
        assert neg_resp.status_code == 200
        assert "text/event-stream" in neg_resp.headers["content-type"]
        neg_events = _parse_sse_stream("".join(neg_resp.iter_text()))
    assert any(n == "done" for n, _ in neg_events)

    # 3. Default POST /ask still returns JSON AskResponse (backward compatible!)
    json_resp = client.post(
        "/ask",
        headers=h_a,
        json={"query": "Find discussions about PostgreSQL vector storage"},
    )
    assert json_resp.status_code == 200
    assert json_resp.headers["content-type"].startswith("application/json")
    assert json_resp.json()["verification_status"] == "verified"


def test_sse_incremental_token_streaming_and_anthropic_delta_parser(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A. Unit-test AnthropicStreamingAnswerProvider against mocked Anthropic SSE deltas
    sse_lines = [
        'event: content_block_delta',
        'data: {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "PostgreSQL "}}',
        '',
        'data: {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "was chosen."}}',
        '',
        'data: [DONE]',
    ]

    class _StreamResp:
        status_code = 200

        def iter_lines(self):
            return iter(sse_lines)

    class _MockClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        @contextmanager
        def stream(self, method, url, headers=None, json=None):
            yield _StreamResp()

    monkeypatch.setattr("agents.retrieval.synthesizer.httpx.Client", _MockClient)
    anthropic_streamer = AnthropicStreamingAnswerProvider(api_key="test-key")
    chunks = list(anthropic_streamer.stream_tokens(query="Why?", intent="general", formatted_context="Context"))
    assert chunks == ["PostgreSQL ", "was chosen."]

    # B. Wire a streaming-capable answer provider into /ask/stream and verify multi-token stream + verifier
    tok_a = _login(client, "elena@acmecorp.com", "StrongAdminPassword!1")
    h_a = {"Authorization": f"Bearer {tok_a}"}
    ws_a_id = client.get("/auth/me", headers=h_a).json()["workspace_id"]
    neo_mock, chroma_mock, emb_prov = _seed_ask_workspace(db_session, ws_a_id)

    class _TestStreamingProvider(DeterministicTestAnswerProvider):
        supports_token_streaming = True

        def stream_tokens(self, *, query: str, intent: str, formatted_context: str) -> Iterator[str]:
            yield "Adopted "
            yield "PostgreSQL "
            yield "vector storage."

    monkeypatch.setattr(get_settings(), "query_router_provider", "rule_based")
    monkeypatch.setattr("app.services.ask_service.get_neo4j_driver", lambda: neo_mock)
    monkeypatch.setattr("app.services.ask_service.get_or_create_org_chunks_collection", lambda: chroma_mock)
    monkeypatch.setattr("app.services.ask_service.build_default_embedding_provider", lambda: emb_prov)
    monkeypatch.setattr("app.services.ask_service.build_default_answer_provider", lambda: _TestStreamingProvider())
    monkeypatch.setattr(
        "app.services.ask_service.build_default_verifier_provider",
        lambda: DeterministicTestSemanticVerifierProvider(),
    )

    with client.stream(
        "POST",
        "/ask/stream",
        headers=h_a,
        json={"query": "Find discussions about PostgreSQL vector storage"},
    ) as resp:
        events = _parse_sse_stream("".join(resp.iter_text()))

    token_chunks = [d for n, d in events if n == "token"]
    assert token_chunks == ["Adopted ", "PostgreSQL ", "vector storage."]
    ver_evt = next(d for n, d in events if n == "verification")
    assert ver_evt["verification_status"] == "verified"
    assert next(d for n, d in events if n == "answer")["streamed_incrementally"] is True


def test_sse_errors_missing_credentials_disconnection_and_rbac_isolation(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    tok_a = _login(client, "elena@acmecorp.com", "StrongAdminPassword!1")
    h_a = {"Authorization": f"Bearer {tok_a}"}
    ws_a_id = client.get("/auth/me", headers=h_a).json()["workspace_id"]
    neo_mock, chroma_mock, emb_prov = _seed_ask_workspace(db_session, ws_a_id)

    # 1. Unauthenticated -> 401; role lacking ask_and_inspect -> 403
    assert client.post("/ask/stream", json={"query": "Why PostgreSQL?"}).status_code == 401
    no_ask = Role(name="StreamDenied", description="Denied", permissions=[])
    db_session.add(no_ask)
    db_session.flush()
    db_session.add(
        User(
            workspace_id=ws_a_id,
            role_id=no_ask.id,
            name="Blocked Streamer",
            email="blocked.sse@acmecorp.com",
            hashed_password=hash_password("RolePassword!1"),
            is_active=True,
        )
    )
    db_session.commit()
    tok_blk = _login(client, "blocked.sse@acmecorp.com", "RolePassword!1")
    assert (
        client.post(
            "/ask/stream",
            headers={"Authorization": f"Bearer {tok_blk}"},
            json={"query": "Why PostgreSQL?"},
        ).status_code
        == 403
    )

    # 2. Pre-stream missing ANTHROPIC_API_KEY when router uses anthropic -> HTTP 503
    monkeypatch.setattr(get_settings(), "query_router_provider", "anthropic")
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "")
    assert (
        client.post(
            "/ask/stream",
            headers=h_a,
            json={"query": "Find discussions about PostgreSQL"},
        ).status_code
        == 503
    )

    # 3. Mid-stream missing ANTHROPIC_API_KEY in Citation Verifier -> explicit SSE `error` event (503)
    monkeypatch.setattr(get_settings(), "query_router_provider", "rule_based")
    monkeypatch.setattr(get_settings(), "citation_verifier_provider", "anthropic")
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "")
    monkeypatch.setattr("app.services.ask_service.get_neo4j_driver", lambda: neo_mock)
    monkeypatch.setattr("app.services.ask_service.get_or_create_org_chunks_collection", lambda: chroma_mock)
    monkeypatch.setattr("app.services.ask_service.build_default_embedding_provider", lambda: emb_prov)
    monkeypatch.setattr(
        "app.services.ask_service.build_default_answer_provider",
        lambda: DeterministicTestAnswerProvider(),
    )
    # Restore real build_default_verifier_provider so missing key raises CitationVerifierCredentialsError
    with client.stream(
        "POST",
        "/ask/stream",
        headers=h_a,
        json={"query": "Find discussions about PostgreSQL vector storage"},
    ) as err_resp:
        assert err_resp.status_code == 200
        err_events = _parse_sse_stream("".join(err_resp.iter_text()))
    err_evt = next((d for n, d in err_events if n == "error"), None)
    assert err_evt is not None
    assert err_evt["status_code"] == 503
    assert err_evt["error_type"] == "CitationVerifierCredentialsError"
    assert not any(n == "done" for n, _ in err_events)

    # 4. Cancellation / disconnect mid-pipeline aborts cleanly without persisting partial QueryLog
    before_qlogs = len(list(db_session.scalars(select(QueryLog)).all()))
    cancel_evt = threading.Event()
    emitted: list[str] = []

    def _emit_and_cancel(ev_name: str, payload: Any) -> None:
        emitted.append(ev_name)
        if ev_name == "chain":
            cancel_evt.set()

    with pytest.raises(AskStreamCancelledError):
        AskService._execute_pipeline(
            db_session,
            workspace_id=ws_a_id,
            user=None,
            query="Find discussions about PostgreSQL vector storage",
            router_provider=None,
            embedding_provider=emb_prov,
            answer_provider=DeterministicTestAnswerProvider(),
            verifier_provider=DeterministicTestSemanticVerifierProvider(),
            neo4j_driver=neo_mock,
            chroma_collection=chroma_mock,
            emit=_emit_and_cancel,
            cancel_event=cancel_evt,
        )
    after_qlogs = len(list(db_session.scalars(select(QueryLog)).all()))
    assert after_qlogs == before_qlogs

    # 5. Workspace B isolation over SSE -> insufficient_evidence
    monkeypatch.setattr(
        "app.services.ask_service.build_default_verifier_provider",
        lambda: DeterministicTestSemanticVerifierProvider(),
    )
    bootstrap_workspace_and_admin(
        db_session,
        workspace_name="SSE WS B",
        admin_name="SSE Admin B",
        admin_email="sse.b@wsb.com",
        admin_password="AdminBPassword!1",
    )
    tok_b = _login(client, "sse.b@wsb.com", "AdminBPassword!1")
    with client.stream(
        "POST",
        "/ask/stream",
        headers={"Authorization": f"Bearer {tok_b}"},
        json={"query": "Find discussions about PostgreSQL vector storage"},
    ) as resp_b:
        b_events = _parse_sse_stream("".join(resp_b.iter_text()))
    ans_b = next(d for n, d in b_events if n == "answer")
    assert ans_b["insufficient_evidence"] is True
    assert ans_b["verification_status"] == "insufficient_evidence"
    time.sleep(0.01)
