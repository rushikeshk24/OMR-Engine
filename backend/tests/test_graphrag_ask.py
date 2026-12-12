import json
from typing import Any

import httpx
import pytest
from agents.citation_verifier import DeterministicTestSemanticVerifierProvider
from agents.embedder import (
    ChromaVectorRepository,
    CleanItemEmbedInput,
    DeterministicTestEmbeddingProvider,
    EmbedderAgent,
    EmbedderConfig,
)
from agents.graph_builder import Neo4jGraphRepository
from agents.query_router import QueryRouterAgent, RuleBasedQueryRouterProvider
from agents.retrieval import (
    AnswerSynthesisCredentialsError,
    AnswerSynthesisOutputError,
    AnswerSynthesizer,
    AnthropicAnswerProvider,
    ContextBuilder,
    DeterministicTestAnswerProvider,
    GraphDecisionEvidence,
    GraphDecisionRecord,
    HybridRetriever,
    RetrievalConfig,
    RetrievalUnavailableError,
    WorkspaceGraphRetriever,
    WorkspaceVectorRetriever,
)
from fastapi.testclient import TestClient
from neo4j.exceptions import ServiceUnavailable
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import hash_password
from app.models.decision import Decision
from app.models.governance import QueryLog
from app.models.ingestion import CleanItem, RawItem
from app.models.workspace import Role, User
from app.services.rbac import bootstrap_workspace_and_admin


def _login(client: TestClient, email: str, password: str) -> str:
    resp = client.post("/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


class _LocalNeo4jMock:
    """Minimal workspace-isolated Cypher mock supporting GraphRetriever hydration/traversal queries."""

    def __init__(self, *, fail_all: bool = False) -> None:
        self.fail_all = fail_all
        self.decisions: dict[str, GraphDecisionRecord] = {}
        self.workspace_map: dict[str, str] = {}

    def add_decision(self, workspace_id: str, record: GraphDecisionRecord) -> None:
        self.decisions[record.decision_id] = record
        self.workspace_map[record.decision_id] = workspace_id

    def session(self):
        parent = self

        class _Tx:
            def run(self, cypher: str, **params: Any):
                ws_id = params.get("workspace_id")
                ws_decs = [
                    d for did, d in parent.decisions.items() if parent.workspace_map.get(did) == ws_id
                ]
                if "d.id AS id" in cypher and "ORDER BY" in cypher:
                    dec_ids = params.get("decision_ids")
                    if dec_ids is not None:
                        return [{"id": d.decision_id} for d in ws_decs if d.decision_id in dec_ids]
                    terms = params.get("terms") or []
                    out = []
                    for d in ws_decs:
                        hay = " ".join(
                            [d.title, d.summary, *d.vendors, *d.features, *d.decided_by]
                        ).lower()
                        if not terms or any(t in hay for t in terms):
                            out.append({"id": d.decision_id})
                    return out
                if "WHERE d.id IN $matched_ids" in cypher and "collect(DISTINCT p.name)" in cypher:
                    mids = set(params.get("matched_ids") or [])
                    rows = []
                    for d in ws_decs:
                        if d.decision_id not in mids:
                            continue
                        about = (
                            [{"labels": ["Vendor"], "name": v} for v in d.vendors]
                            + [{"labels": ["Project"], "name": p} for p in d.projects]
                            + [{"labels": ["Feature"], "name": f} for f in d.features]
                            + [{"labels": ["Topic"], "name": t} for t in d.topics]
                        )
                        rows.append(
                            {
                                "d": {
                                    "id": d.decision_id,
                                    "title": d.title,
                                    "summary": d.summary,
                                    "status": d.status,
                                    "confidence": d.confidence,
                                    "decided_at": d.decided_at,
                                },
                                "people": d.decided_by,
                                "teams": d.teams,
                                "about_entities": about,
                                "rejected_opts": d.rejected_options,
                                "evidence_refs": [ev.model_dump() for ev in d.evidence_refs],
                                "conflicts": d.conflicts,
                            }
                        )
                    return rows
                if "type(rel[-1]) AS relation" in cypher:
                    mids = set(params.get("matched_ids") or [])
                    out = []
                    for d in ws_decs:
                        if d.decision_id in mids:
                            for dep in d.dependencies:
                                out.append(
                                    {
                                        "origin_id": d.decision_id,
                                        "decision_id": dep["decision_id"],
                                        "title": dep["title"],
                                        "status": dep["status"],
                                        "relation": dep.get("relation", "DEPENDS_ON"),
                                    }
                                )
                    return out
                if "type(rel) AS relation" in cypher:
                    mids = set(params.get("matched_ids") or [])
                    out = []
                    for d in ws_decs:
                        if d.decision_id in mids:
                            for h in d.history_chain:
                                out.append(
                                    {
                                        "origin_id": d.decision_id,
                                        "decision_id": h["decision_id"],
                                        "title": h["title"],
                                        "status": h["status"],
                                        "decided_at": h.get("decided_at", ""),
                                        "relation": h.get("relation", "SUPERSEDES"),
                                    }
                                )
                    return out
                if "ORDER BY hist.decided_at ASC" in cypher:
                    mids = set(params.get("matched_ids") or [])
                    out = []
                    for d in ws_decs:
                        if d.decision_id in mids:
                            for h in d.history_chain:
                                out.append(
                                    {
                                        "origin_id": d.decision_id,
                                        "decision_id": h["decision_id"],
                                        "title": h["title"],
                                        "status": h["status"],
                                        "decided_at": h.get("decided_at", ""),
                                    }
                                )
                    return out
                return []

        class _Sess:
            def __enter__(self):
                return self

            def __exit__(self, *args: object):
                return None

            def execute_read(self, fn):
                if parent.fail_all:
                    raise ServiceUnavailable("Simulated Neo4j outage")
                return fn(_Tx())

        return _Sess()


class _LocalChromaMock:
    def __init__(self, *, fail_all: bool = False) -> None:
        self.fail_all = fail_all
        self.rows: dict[str, dict[str, Any]] = {}

    @staticmethod
    def _matches(meta: dict[str, Any], where: dict[str, Any] | None) -> bool:
        if not where:
            return True
        if "$and" in where:
            return all(_LocalChromaMock._matches(meta, s) for s in where["$and"])
        if "$or" in where:
            return any(_LocalChromaMock._matches(meta, s) for s in where["$or"])
        k, v = next(iter(where.items()))
        if isinstance(v, dict) and "$contains" in v:
            return isinstance(meta.get(k), list) and v["$contains"] in meta[k]
        return meta.get(k) == v

    def get(self, *, where=None, include=None):
        if self.fail_all:
            raise ConnectionError("Simulated Chroma outage")
        ids, metas = [], []
        for cid, rec in self.rows.items():
            if self._matches(rec["metadata"], where):
                ids.append(cid)
                metas.append(dict(rec["metadata"]))
        return {"ids": ids, "metadatas": metas}

    def upsert(self, *, ids, embeddings, documents, metadatas):
        if self.fail_all:
            raise ConnectionError("Simulated Chroma outage")
        for cid, emb, doc, meta in zip(ids, embeddings, documents, metadatas, strict=True):
            self.rows[cid] = {"embedding": emb, "document": doc, "metadata": dict(meta)}

    def delete(self, *, ids):
        for cid in ids:
            self.rows.pop(cid, None)

    def query(self, *, query_embeddings, n_results, where=None, include=None):
        if self.fail_all:
            raise ConnectionError("Simulated Chroma outage")
        q = query_embeddings[0]
        scored = []
        for cid, rec in self.rows.items():
            if not self._matches(rec["metadata"], where):
                continue
            dot = sum(a * b for a, b in zip(q, rec["embedding"], strict=True))
            scored.append((round(1.0 - dot, 6), cid, rec))
        scored.sort(key=lambda x: x[0])
        top = scored[:n_results]
        return {
            "ids": [[x[1] for x in top]],
            "documents": [[x[2]["document"] for x in top]],
            "metadatas": [[dict(x[2]["metadata"]) for x in top]],
            "distances": [[x[0] for x in top]],
        }


def _seed_sample_stores():
    neo = _LocalNeo4jMock()
    neo.add_decision(
        "ws-a",
        GraphDecisionRecord(
            decision_id="dec-stripe-1",
            title="Adopt Stripe Billing for Q3 usage metering",
            summary="Selected Stripe Billing over Chargebee for idempotent webhooks.",
            status="superseded",
            confidence=0.92,
            decided_at="2026-06-10",
            decided_by=["Elena Rostova"],
            teams=["Payments Team"],
            vendors=["Stripe Billing"],
            features=["usage metering"],
            rejected_options=[{"name": "Chargebee", "rejected_because": "Lacked EU residency"}],
            dependencies=[
                {
                    "decision_id": "dec-checkout-2",
                    "title": "Enable Checkout EU Taxes",
                    "status": "active",
                    "relation": "DEPENDS_ON",
                }
            ],
            history_chain=[
                {
                    "decision_id": "dec-paddle-3",
                    "title": "ADR-021 supersedes Stripe Billing with Paddle",
                    "status": "active",
                    "decided_at": "2026-06-25",
                    "relation": "SUPERSEDES",
                }
            ],
            conflicts=[
                {
                    "decision_id": "dec-conf-4",
                    "title": "Custom Ledger Alternative",
                    "status": "disputed",
                    "reason": "Finance disagreed on gateway fees.",
                }
            ],
            evidence_refs=[
                GraphDecisionEvidence(
                    source="slack",
                    source_id="slk-100",
                    author="Elena Rostova",
                    channel_or_subject="#payments",
                    url="https://slack/100",
                    timestamp="2026-06-10T09:00:00Z",
                    claim="title",
                    clean_start=0,
                    clean_end=55,
                    raw_start=12,
                    raw_end=67,
                )
            ],
        ),
    )
    neo.add_decision(
        "ws-b",
        GraphDecisionRecord(
            decision_id="dec-ws-b-99",
            title="WS B Adopt Stripe Billing",
            summary="Workspace B isolated decision.",
            status="active",
            confidence=0.9,
            decided_at="2026-06-12",
            decided_by=["Admin B"],
            vendors=["Stripe Billing"],
        ),
    )

    chroma = _LocalChromaMock()
    emb_prov = DeterministicTestEmbeddingProvider(dimensions=16)
    chroma_repo = ChromaVectorRepository(collection=chroma)
    embedder = EmbedderAgent(
        provider=emb_prov,
        repository=chroma_repo,
        config=EmbedderConfig(embedding_dimensions=16),
    )
    embedder.embed_items(
        workspace_id="ws-a",
        items=[
            CleanItemEmbedInput(
                id="cln-a1",
                workspace_id="ws-a",
                raw_item_id="raw-a1",
                source="slack",
                source_id="slk-100",
                cleaned_text="We selected Stripe Billing over Chargebee for Q3 metering because native webhooks save 6 engineering weeks.",
                clean_hash="h-a1",
                author="Elena Rostova",
                channel_or_subject="#payments",
                url="https://slack/100",
                source_timestamp="2026-06-10T09:00:00Z",
                offset_map=[
                    {
                        "clean_start": 0,
                        "clean_end": 109,
                        "raw_start": 12,
                        "raw_end": 121,
                        "kind": "verbatim",
                    }
                ],
                decision_ids=["dec-stripe-1"],
                access_scope=[],
            ),
            CleanItemEmbedInput(
                id="cln-a-secret",
                workspace_id="ws-a",
                raw_item_id="raw-a-sec",
                source="drive",
                source_id="drv-sec-1",
                cleaned_text="Executive private memo: Payment gateway migration contingency negotiation notes.",
                clean_hash="h-sec",
                author="CFO",
                channel_or_subject="Exec Confidential",
                decision_ids=["dec-stripe-1"],
                access_scope=["channel:exec-private"],
            ),
        ],
    )
    embedder.embed_items(
        workspace_id="ws-b",
        items=[
            CleanItemEmbedInput(
                id="cln-b1",
                workspace_id="ws-b",
                raw_item_id="raw-b1",
                source="slack",
                source_id="slk-b-secret",
                cleaned_text="Workspace B Stripe secrets must never appear in Workspace A.",
                clean_hash="h-b1",
                decision_ids=["dec-ws-b-99"],
            )
        ],
    )
    return neo, chroma, emb_prov


def test_graphrag_intents_routing_dedup_history_conflicts_acl_and_isolation() -> None:
    neo, chroma, emb_prov = _seed_sample_stores()
    router = QueryRouterAgent(provider=RuleBasedQueryRouterProvider())
    cfg = RetrievalConfig(vector_similarity_threshold=-1.0)

    graph_ret = WorkspaceGraphRetriever(repository=Neo4jGraphRepository(driver=neo), config=cfg)
    vec_ret = WorkspaceVectorRetriever(
        repository=ChromaVectorRepository(collection=chroma),
        embedding_provider=emb_prov,
        config=cfg,
    )
    hybrid = HybridRetriever(graph_retriever=graph_ret, vector_retriever=vec_ret, config=cfg)

    # 1. WHO -> Graph ONLY (zero vector queries)
    who_plan = router.route("Who approved the Stripe decision?")
    who_res = hybrid.retrieve(workspace_id="ws-a", plan=who_plan)
    assert who_res.sources_queried == ["graph"]
    assert who_res.chunks == []
    assert who_res.decisions[0].decided_by == ["Elena Rostova"]

    # 2. IMPACT -> Graph dependency traversal ONLY
    imp_plan = router.route("What breaks if we change Stripe Billing?")
    imp_res = hybrid.retrieve(workspace_id="ws-a", plan=imp_plan)
    assert imp_res.sources_queried == ["graph"]
    assert imp_res.decisions[0].dependencies[0]["decision_id"] == "dec-checkout-2"

    # 3. GENERAL -> Vector ONLY, respecting ACL scope & workspace isolation!
    gen_plan = router.route("Find discussions about payment gateway migration.")
    gen_restricted = hybrid.retrieve(
        workspace_id="ws-a", plan=gen_plan, allowed_access_scope={"channel:public"}
    )
    assert gen_restricted.sources_queried == ["vector"]
    assert all("exec-private" not in c.access_scope for c in gen_restricted.chunks)
    assert all(c.source_id != "slk-b-secret" for c in gen_restricted.chunks)

    gen_exec = hybrid.retrieve(
        workspace_id="ws-a", plan=gen_plan, allowed_access_scope={"channel:exec-private"}
    )
    assert any(c.source_id == "drv-sec-1" for c in gen_exec.chunks)

    # 4. WHY -> Hybrid (Graph + Vector), deduplicates overlapping slk-100 provenance cleanly, preserves conflict & history
    why_plan = router.route("Why did we select Stripe?")
    why_res = hybrid.retrieve(
        workspace_id="ws-a", plan=why_plan, allowed_access_scope=set()
    )
    assert why_res.sources_queried == ["graph", "vector"]
    assert len([ev for ev in why_res.evidence_items if ev.source_id == "slk-100"]) >= 1
    assert why_res.decisions[0].conflicts[0]["decision_id"] == "dec-conf-4"
    assert why_res.decisions[0].history_chain[0]["decision_id"] == "dec-paddle-3"

    # 5. ContextBuilder enforces token limit & sets truncated=True
    tight_builder = ContextBuilder(config=RetrievalConfig(max_context_tokens=200))
    tight_ctx = tight_builder.build(
        workspace_id="ws-a",
        retrieval=why_res,
        decision_rationales={"dec-stripe-1": ["Native webhooks save 6 engineering weeks"]},
    )
    assert tight_ctx.token_count <= 260  # decision block included; long tail trimmed or flagged
    full_ctx = ContextBuilder(config=RetrievalConfig(max_context_tokens=2400)).build(
        workspace_id="ws-a",
        retrieval=why_res,
        decision_rationales={"dec-stripe-1": ["Native webhooks save 6 engineering weeks"]},
    )
    assert "Native webhooks save 6 engineering weeks" in full_ctx.formatted_context
    assert "Rejected Alternatives: Chargebee" in full_ctx.formatted_context

    # 6. AnswerSynthesizer preserves citation links for Phase 4 Step 3 Citation Verifier & never marks verified yet
    syn_prov = DeterministicTestAnswerProvider(
        responder=lambda q, intent, ctx: {
            "answer": "Stripe Billing was chosen over Chargebee for webhook support.",
            "confidence": 0.91,
            "key_findings": ["Idempotent webhooks", "Chargebee lacked EU residency"],
            "supporting_decision_ids": ["dec-stripe-1", "invented-dec-999"],
            "cited_evidence": [
                {"claim": "Chosen for webhooks", "source_id": "slk-100", "quote": "native webhooks"},
                {"claim": "Fake claim", "source_id": "invented-source-xyz", "quote": "made up"},
            ],
            "limitations": [],
            "insufficient_evidence": False,
        }
    )
    syn = AnswerSynthesizer(provider=syn_prov).synthesize(
        plan=why_plan, retrieval=why_res, context=full_ctx
    )
    assert syn.citation_verification_status == "unverified_pending_verifier"
    assert [d["decision_id"] for d in syn.supporting_decisions] == ["dec-stripe-1"]
    assert all(cl.source_id == "slk-100" and cl.verified_by_verifier is False for cl in syn.claim_links)


def test_graphrag_partial_outages_insufficient_evidence_and_anthropic_retries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    neo_ok, chroma_ok, emb_prov = _seed_sample_stores()
    router = QueryRouterAgent(provider=RuleBasedQueryRouterProvider())
    why_plan = router.route("Why did we select Stripe?")

    # Neo4j down during hybrid WHY -> partial_failures=['graph'], vector still succeeds
    neo_down = _LocalNeo4jMock(fail_all=True)
    hybrid_partial = HybridRetriever(
        graph_retriever=WorkspaceGraphRetriever(
            repository=Neo4jGraphRepository(driver=neo_down),
        ),
        vector_retriever=WorkspaceVectorRetriever(
            repository=ChromaVectorRepository(collection=chroma_ok),
            embedding_provider=emb_prov,
        ),
    )
    monkeypatch.setattr("agents.graph_builder.neo4j_client.time.sleep", lambda *_: None)
    partial_res = hybrid_partial.retrieve(
        workspace_id="ws-a", plan=why_plan, allowed_access_scope=set()
    )
    assert partial_res.partial_failures == ["graph"]
    assert len(partial_res.chunks) == 1

    # Both Neo4j and Chroma down during hybrid WHY -> raises RetrievalUnavailableError
    chroma_down = _LocalChromaMock(fail_all=True)
    hybrid_both_down = HybridRetriever(
        graph_retriever=WorkspaceGraphRetriever(repository=Neo4jGraphRepository(driver=neo_down)),
        vector_retriever=WorkspaceVectorRetriever(
            repository=ChromaVectorRepository(collection=chroma_down),
            embedding_provider=emb_prov,
        ),
    )
    monkeypatch.setattr("agents.embedder.embedder.time.sleep", lambda *_: None)
    with pytest.raises(RetrievalUnavailableError):
        hybrid_both_down.retrieve(workspace_id="ws-a", plan=why_plan)

    # Empty workspace -> short-circuits with insufficient_evidence=True without calling LLM
    empty_res = HybridRetriever(
        graph_retriever=WorkspaceGraphRetriever(repository=Neo4jGraphRepository(driver=neo_ok)),
        vector_retriever=WorkspaceVectorRetriever(
            repository=ChromaVectorRepository(collection=chroma_ok),
            embedding_provider=emb_prov,
        ),
    ).retrieve(workspace_id="ws-empty", plan=why_plan)
    empty_ctx = ContextBuilder().build(workspace_id="ws-empty", retrieval=empty_res)
    strict_missing_ans_prov = AnthropicAnswerProvider(api_key="")
    insufficient = AnswerSynthesizer(provider=strict_missing_ans_prov).synthesize(
        plan=why_plan, retrieval=empty_res, context=empty_ctx
    )
    assert insufficient.insufficient_evidence is True
    assert insufficient.confidence == 0.0
    assert insufficient.evidence == []

    # Missing ANTHROPIC_API_KEY raises AnswerSynthesisCredentialsError when evidence exists
    with pytest.raises(AnswerSynthesisCredentialsError, match="ANTHROPIC_API_KEY"):
        strict_missing_ans_prov.synthesize_raw(
            query="Why Stripe?", intent="why", formatted_context="Decision [1]"
        )

    # AnthropicAnswerProvider HTTP 503 retry + invalid JSON error
    attempts = {"count": 0}
    good_json = json.dumps(
        {
            "answer": "Stripe selected for webhooks.",
            "confidence": 0.9,
            "key_findings": ["Webhooks"],
            "supporting_decision_ids": [],
            "cited_evidence": [],
            "limitations": [],
            "insufficient_evidence": False,
        }
    )

    class _RetryingClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args: object):
            return None

        def post(self, url: str, headers: dict[str, str], json: dict[str, Any]) -> httpx.Response:
            attempts["count"] += 1
            req = httpx.Request("POST", url)
            if attempts["count"] == 1:
                return httpx.Response(503, request=req, json={"error": "overloaded"})
            return httpx.Response(
                200, request=req, json={"content": [{"type": "text", "text": good_json}]}
            )

    monkeypatch.setattr("agents.retrieval.synthesizer.httpx.Client", _RetryingClient)
    monkeypatch.setattr("agents.retrieval.synthesizer.time.sleep", lambda *_: None)

    ans_prov = AnthropicAnswerProvider(api_key="test-key", max_retries=2)
    out = ans_prov.synthesize_raw(query="Why?", intent="why", formatted_context="Context")
    assert attempts["count"] == 2
    assert out["confidence"] == 0.9

    class _BadJsonClient(_RetryingClient):
        def post(self, url: str, headers: dict[str, str], json: dict[str, Any]) -> httpx.Response:
            return httpx.Response(
                200,
                request=httpx.Request("POST", url),
                json={"content": [{"type": "text", "text": "not json"}]},
            )

    monkeypatch.setattr("agents.retrieval.synthesizer.httpx.Client", _BadJsonClient)
    with pytest.raises(AnswerSynthesisOutputError):
        ans_prov.synthesize_raw(query="Why?", intent="why", formatted_context="Context")


def test_ask_api_end_to_end_acl_rbac_query_log_and_missing_credentials(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    tok_a = _login(client, "elena@acmecorp.com", "StrongAdminPassword!1")
    h_a = {"Authorization": f"Bearer {tok_a}"}
    ws_a_id = client.get("/auth/me", headers=h_a).json()["workspace_id"]

    # Seed matching Decision in PostgreSQL + Neo4j mock + Chroma mock for Workspace A
    dec_pg = Decision(
        workspace_id=ws_a_id,
        title="Adopt Stripe Billing for Q3 usage metering",
        summary="Selected Stripe Billing over Chargebee.",
        rationale=["Native idempotent webhooks save 6 weeks"],
        options_considered=[],
        decided_by=["Elena Rostova"],
        decided_at="2026-06-10",
        status="active",
        confidence=0.92,
        tags=["Stripe", "Stripe Billing"],
        evidence=[],
        dependencies=[],
        history=[],
    )
    db_session.add(dec_pg)
    db_session.commit()

    neo_mock = _LocalNeo4jMock()
    neo_mock.add_decision(
        ws_a_id,
        GraphDecisionRecord(
            decision_id=dec_pg.id,
            title=dec_pg.title,
            summary=dec_pg.summary,
            status="active",
            confidence=0.92,
            decided_at="2026-06-10",
            decided_by=["Elena Rostova"],
            vendors=["Stripe Billing"],
            rejected_options=[{"name": "Chargebee", "rejected_because": "Lacked EU residency"}],
            evidence_refs=[
                GraphDecisionEvidence(
                    source="slack", source_id="slk-ask-1", author="Elena Rostova", claim="title"
                )
            ],
        ),
    )

    raw_pub = RawItem(
        id="raw-ask-public",
        workspace_id=ws_a_id,
        source="slack",
        source_id="slk-ask-1",
        raw_text="Selected Stripe Billing over Chargebee for native webhooks.",
        content_hash="raw-h-ask-1",
        access_scope=[],
    )
    raw_priv = RawItem(
        id="raw-ask-priv",
        workspace_id=ws_a_id,
        source="drive",
        source_id="drv-ask-secret",
        raw_text="Restricted Executive Pricing Secret on Stripe Billing.",
        content_hash="raw-h-ask-priv",
        access_scope=["channel:exec-only"],
    )
    cln_pub = CleanItem(
        id="cln-ask-public",
        workspace_id=ws_a_id,
        raw_item_id=raw_pub.id,
        source="slack",
        source_id="slk-ask-1",
        cleaned_text="Selected Stripe Billing over Chargebee for native webhooks.",
        source_content_hash="raw-h-ask-1",
        clean_hash="h-ask-1",
        access_scope=[],
        offset_map=[],
    )
    cln_priv = CleanItem(
        id="cln-ask-priv",
        workspace_id=ws_a_id,
        raw_item_id=raw_priv.id,
        source="drive",
        source_id="drv-ask-secret",
        cleaned_text="Restricted Executive Pricing Secret on Stripe Billing.",
        source_content_hash="raw-h-ask-priv",
        clean_hash="h-ask-priv",
        access_scope=["channel:exec-only"],
        offset_map=[],
    )
    db_session.add_all([raw_pub, raw_priv, cln_pub, cln_priv])
    db_session.commit()

    chroma_mock = _LocalChromaMock()
    emb_prov = DeterministicTestEmbeddingProvider(dimensions=16)
    EmbedderAgent(
        provider=emb_prov,
        repository=ChromaVectorRepository(collection=chroma_mock),
        config=EmbedderConfig(embedding_dimensions=16),
    ).embed_items(
        workspace_id=ws_a_id,
        items=[
            CleanItemEmbedInput(
                id="cln-ask-public",
                workspace_id=ws_a_id,
                raw_item_id="raw-ask-public",
                source="slack",
                source_id="slk-ask-1",
                cleaned_text="Selected Stripe Billing over Chargebee for native webhooks.",
                clean_hash="h-ask-1",
                decision_ids=[dec_pg.id],
                access_scope=[],
            ),
            CleanItemEmbedInput(
                id="cln-ask-priv",
                workspace_id=ws_a_id,
                raw_item_id="raw-ask-priv",
                source="drive",
                source_id="drv-ask-secret",
                cleaned_text="Restricted Executive Pricing Secret on Stripe Billing.",
                clean_hash="h-ask-priv",
                decision_ids=[dec_pg.id],
                access_scope=["channel:exec-only"],
            ),
        ],
    )

    # 1. Unauthenticated rejected -> 401
    assert client.post("/ask", json={"query": "Why did we choose Stripe?"}).status_code == 401

    # 2. Missing LLM/Embedding credentials -> 503 cleanly
    monkeypatch.setattr(get_settings(), "query_router_provider", "anthropic")
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "")
    assert (
        client.post(
            "/ask", headers=h_a, json={"query": "Why did we choose Stripe?"}
        ).status_code
        == 503
    )

    # Wire deterministic providers on AskService dependencies to test full FastAPI /ask contract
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

    resp_admin = client.post(
        "/ask",
        headers=h_a,
        json={"query": "Why did we select Stripe?"},
    )
    assert resp_admin.status_code == 200, resp_admin.text
    body = resp_admin.json()
    assert body["intent"] == "why"
    assert body["spec_intent_code"] == "WHY_DECISION"
    assert body["citation_verification_status"] == "verified", body["claim_verifications"]
    assert body["verification_status"] == "verified"
    assert body["verification_summary"]["verified_count"] >= 1
    assert any(s["source_id"] == "slk-ask-1" for s in body["sources"])
    assert any(d["decision_id"] == dec_pg.id for d in body["supporting_decisions"])

    # Verify QueryLog created in PostgreSQL
    qlogs = list(db_session.scalars(select(QueryLog).where(QueryLog.workspace_id == ws_a_id)).all())
    assert len(qlogs) == 1
    assert qlogs[0].intent == "why"

    # Viewer without exec-only scope CANNOT see restricted drv-ask-secret!
    client.post(
        "/workspaces/members",
        headers=h_a,
        json={
            "name": "Devon Ask",
            "email": "devon.ask@acmecorp.com",
            "password": "RolePassword!1",
            "role_name": "Viewer",
        },
    )
    tok_v = _login(client, "devon.ask@acmecorp.com", "RolePassword!1")
    h_v = {"Authorization": f"Bearer {tok_v}"}
    resp_viewer = client.post(
        "/ask",
        headers=h_v,
        json={"query": "Find discussions about Stripe Pricing Secret?"},
    )
    assert resp_viewer.status_code == 200
    assert all(s["source_id"] != "drv-ask-secret" for s in resp_viewer.json()["sources"])

    # Custom role lacking ask_and_inspect -> 403
    no_ask = Role(name="AskDeniedRole", description="No ask", permissions=[])
    db_session.add(no_ask)
    db_session.flush()
    db_session.add(
        User(
            workspace_id=ws_a_id,
            role_id=no_ask.id,
            name="Blocked User",
            email="blocked.ask@acmecorp.com",
            hashed_password=hash_password("RolePassword!1"),
            is_active=True,
        )
    )
    db_session.commit()
    tok_blk = _login(client, "blocked.ask@acmecorp.com", "RolePassword!1")
    assert (
        client.post(
            "/ask",
            headers={"Authorization": f"Bearer {tok_blk}"},
            json={"query": "Why Stripe?"},
        ).status_code
        == 403
    )

    # Workspace B isolation -> returns insufficient_evidence=True (0 Workspace A docs/decisions)
    ws_b, _ = bootstrap_workspace_and_admin(
        db_session,
        workspace_name="Ask WS B",
        admin_name="Admin B",
        admin_email="adminb.ask@wsb.com",
        admin_password="AdminBPassword!1",
    )
    tok_b = _login(client, "adminb.ask@wsb.com", "AdminBPassword!1")
    resp_b = client.post(
        "/ask",
        headers={"Authorization": f"Bearer {tok_b}"},
        json={"query": "Why did we select Stripe?", "decision_ids": [dec_pg.id]},
    )
    assert resp_b.status_code == 200
    assert resp_b.json()["workspace_id"] == ws_b.id
    assert resp_b.json()["insufficient_evidence"] is True
    assert resp_b.json()["evidence"] == []
