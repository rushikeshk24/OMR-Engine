import json
from dataclasses import asdict
from typing import Any

import httpx
import pytest
from agents.citation_verifier import (
    AnthropicSemanticVerifierProvider,
    CitationVerifierAgent,
    CitationVerifierConfig,
    CitationVerifierCredentialsError,
    CitationVerifierOutputError,
    ClaimVerificationInput,
    DeterministicTestSemanticVerifierProvider,
    SourceRecordSnapshot,
)
from agents.cleaner import CleanerAgent
from agents.embedder import (
    ChromaVectorRepository,
    CleanItemEmbedInput,
    DeterministicTestEmbeddingProvider,
    EmbedderAgent,
    EmbedderConfig,
)
from agents.retrieval import (
    ClaimCitationLink,
    DeterministicTestAnswerProvider,
    EvidenceItemSchema,
    SynthesizedAnswer,
)
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.governance import AuditLog
from app.models.ingestion import CleanItem, RawItem
from app.services.rbac import bootstrap_workspace_and_admin


def _login(client: TestClient, email: str, password: str) -> str:
    resp = client.post("/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


def _make_evidence(
    *,
    source_id: str,
    quote: str,
    source: str = "slack",
    clean_start: int | None = None,
    clean_end: int | None = None,
    raw_start: int | None = None,
    raw_end: int | None = None,
) -> EvidenceItemSchema:
    return EvidenceItemSchema(
        claim="claim",
        quote=quote,
        source=source,
        source_id=source_id,
        clean_start=clean_start,
        clean_end=clean_end,
        raw_start=raw_start,
        raw_end=raw_end,
    )


def _make_synthesized(
    *,
    answer: str,
    claim_links: list[ClaimCitationLink],
    evidence: list[EvidenceItemSchema],
    insufficient_evidence: bool = False,
) -> SynthesizedAnswer:
    return SynthesizedAnswer(
        answer=answer,
        intent="why",
        confidence=0.88 if not insufficient_evidence else 0.0,
        key_findings=[],
        supporting_decisions=[],
        evidence=evidence,
        claim_links=claim_links,
        sources=[],
        limitations=[],
        insufficient_evidence=insufficient_evidence,
        citation_verification_status="unverified_pending_verifier",
        provider_name="test",
        model_name="test",
    )


def test_exact_quote_and_raw_offset_mapping_verification() -> None:
    raw_text = "Contact elena@acmecorp.com. We approved Stripe Billing because native webhooks save six weeks."
    cleaned_doc = CleanerAgent().clean_text(raw_text)
    quote = "We approved Stripe Billing because native webhooks save six weeks."
    clean_start = cleaned_doc.cleaned_text.index(quote)
    clean_end = clean_start + len(quote)
    expected_raw_start = raw_text.index(quote)
    expected_raw_end = expected_raw_start + len(quote)
    assert clean_start != expected_raw_start  # PII email redaction shifted offsets

    offset_dicts = [asdict(seg) for seg in cleaned_doc.offset_map]
    snapshot = SourceRecordSnapshot(
        workspace_id="ws-1",
        source="slack",
        source_id="slk-1",
        cleaned_text=cleaned_doc.cleaned_text,
        raw_text=raw_text,
        offset_map=offset_dicts,
        available=True,
    )
    ev = _make_evidence(
        source_id="slk-1",
        quote=quote,
        clean_start=clean_start,
        clean_end=clean_end,
        raw_start=expected_raw_start,
        raw_end=expected_raw_end,
    )
    synth = _make_synthesized(
        answer="Stripe Billing was approved because native webhooks save six weeks.",
        claim_links=[
            ClaimCitationLink(
                claim="We approved Stripe Billing because native webhooks save six weeks.",
                source_id="slk-1",
                quote=quote,
                raw_start=expected_raw_start,
                raw_end=expected_raw_end,
            )
        ],
        evidence=[ev],
    )

    agent = CitationVerifierAgent(provider=DeterministicTestSemanticVerifierProvider())
    result = agent.verify_answer(
        workspace_id="ws-1",
        synthesized=synth,
        evidence_catalog=[ev],
        snapshots_by_source_id={"slk-1": snapshot},
    )

    assert result.citation_verification_status == "verified"
    assert result.verified_answer == synth.answer
    assert result.summary.verified_count == 1
    cr = result.claim_results[0]
    assert cr.status == "verified"
    assert cr.quote_matched is True
    assert cr.offsets_valid is True
    assert cr.workspace_verified is True
    assert cr.clean_start == clean_start
    assert cr.clean_end == clean_end
    assert cr.raw_start == expected_raw_start
    assert cr.raw_end == expected_raw_end
    assert len(result.verified_evidence) == 1


def test_invalid_references_workspace_mismatch_and_bad_offsets() -> None:
    raw_text = "Prefix text. Adopted Stripe Billing for Q3."
    cleaned = CleanerAgent().clean_text(raw_text)
    quote = "Adopted Stripe Billing for Q3."
    offset_dicts = [asdict(seg) for seg in cleaned.offset_map]

    ev_valid = _make_evidence(source_id="slk-ok", quote=quote)
    ev_other_ws = _make_evidence(source_id="slk-foreign", quote=quote)

    snapshots = {
        "slk-ok": SourceRecordSnapshot(
            workspace_id="ws-1",
            source="slack",
            source_id="slk-ok",
            cleaned_text=cleaned.cleaned_text,
            raw_text=raw_text,
            offset_map=offset_dicts,
            available=True,
        ),
        "slk-foreign": SourceRecordSnapshot(
            workspace_id="ws-2",
            source="slack",
            source_id="slk-foreign",
            cleaned_text=cleaned.cleaned_text,
            raw_text=raw_text,
            offset_map=offset_dicts,
            available=True,
        ),
    }

    agent = CitationVerifierAgent(provider=DeterministicTestSemanticVerifierProvider())
    bad_claims = [
        # Missing source_id in evidence catalog
        ClaimVerificationInput(
            claim="Adopted Stripe Billing.",
            quote=quote,
            source_id="nonexistent-src",
            workspace_id="ws-1",
        ),
        # Snapshot belongs to workspace ws-2
        ClaimVerificationInput(
            claim="Adopted Stripe Billing.",
            quote=quote,
            source_id="slk-foreign",
            workspace_id="ws-1",
        ),
        # Claim input workspace mismatch
        ClaimVerificationInput(
            claim="Adopted Stripe Billing.",
            quote=quote,
            source_id="slk-ok",
            workspace_id="ws-2",
        ),
        # Bad clean_start/clean_end offsets
        ClaimVerificationInput(
            claim="Adopted Stripe Billing.",
            quote=quote,
            source_id="slk-ok",
            clean_start=0,
            clean_end=10,
            workspace_id="ws-1",
        ),
        # Bad raw_start/raw_end offsets
        ClaimVerificationInput(
            claim="Adopted Stripe Billing.",
            quote=quote,
            source_id="slk-ok",
            raw_start=0,
            raw_end=10,
            workspace_id="ws-1",
        ),
    ]

    result = agent.verify_answer(
        workspace_id="ws-1",
        synthesized=_make_synthesized(answer="Adopted Stripe Billing.", claim_links=[], evidence=[ev_valid, ev_other_ws]),
        evidence_catalog=[ev_valid, ev_other_ws],
        snapshots_by_source_id=snapshots,
        explicit_claims=bad_claims,
    )

    assert result.citation_verification_status == "unverified"
    assert result.summary.invalid_reference_count == 5
    assert all(r.status == "invalid_reference" for r in result.claim_results)
    assert result.verified_evidence == []


def test_semantic_contradiction_partial_support_unsupported_and_unverifiable() -> None:
    text = (
        "Stripe Billing was selected over Chargebee for Q3 metering. "
        "We also discussed temporary sandboxes for staging."
    )
    snapshot = SourceRecordSnapshot(
        workspace_id="ws-1",
        source="drive",
        source_id="drv-1",
        cleaned_text=text,
        raw_text=text,
        available=True,
    )
    missing_snapshot = SourceRecordSnapshot(
        workspace_id="ws-1",
        source="drive",
        source_id="drv-deleted",
        cleaned_text=None,
        raw_text=None,
        available=False,
    )

    catalog = [
        _make_evidence(source_id="drv-1", quote="Stripe Billing was selected over Chargebee for Q3 metering.", source="drive"),
        _make_evidence(source_id="drv-deleted", quote="Deleted source text.", source="drive"),
    ]

    def _custom_semantic(claim: str, quote: str) -> dict[str, Any]:
        if "rejected" in claim.lower():
            return {"entailment": "contradicts", "confidence": 0.94, "explanation": "Quote says selected, claim says rejected."}
        if "and eu" in claim.lower():
            return {"entailment": "partially_supports", "confidence": 0.65, "explanation": "Quote mentions Q3 metering but omits EU residency."}
        if "selected over chargebee" in claim.lower():
            return {"entailment": "supports", "confidence": 0.93, "explanation": "Direct match."}
        return {"entailment": "unrelated", "confidence": 0.15, "explanation": "Unrelated."}

    agent = CitationVerifierAgent(
        provider=DeterministicTestSemanticVerifierProvider(responder=_custom_semantic),
        config=CitationVerifierConfig(support_confidence_threshold=0.70, partial_confidence_threshold=0.45),
    )

    claims = [
        # 1. Fully verified
        ClaimVerificationInput(
            claim="Stripe Billing was selected over Chargebee for Q3 metering.",
            quote="Stripe Billing was selected over Chargebee for Q3 metering.",
            source_id="drv-1",
            workspace_id="ws-1",
        ),
        # 2. Partially supported
        ClaimVerificationInput(
            claim="Stripe Billing was selected for Q3 metering and EU data residency.",
            quote="Stripe Billing was selected over Chargebee for Q3 metering.",
            source_id="drv-1",
            workspace_id="ws-1",
        ),
        # 3. Contradicted even though quote is verbatim in source!
        ClaimVerificationInput(
            claim="Stripe Billing was rejected in favor of Chargebee.",
            quote="Stripe Billing was selected over Chargebee for Q3 metering.",
            source_id="drv-1",
            workspace_id="ws-1",
        ),
        # 4. Fabricated quote not present in source -> unsupported
        ClaimVerificationInput(
            claim="Approved annual contract discount of 40 percent.",
            quote="Nonexistent verbatim quote not in source.",
            source_id="drv-1",
            workspace_id="ws-1",
        ),
        # 5. Missing/deleted source text -> unverifiable
        ClaimVerificationInput(
            claim="Deleted source fact.",
            quote="Deleted source text.",
            source_id="drv-deleted",
            workspace_id="ws-1",
        ),
    ]

    res = agent.verify_answer(
        workspace_id="ws-1",
        synthesized=_make_synthesized(answer="Raw synthesized answer.", claim_links=[], evidence=catalog),
        evidence_catalog=catalog,
        snapshots_by_source_id={"drv-1": snapshot, "drv-deleted": missing_snapshot},
        explicit_claims=claims,
    )

    assert res.citation_verification_status == "partially_verified"
    assert res.summary.verified_count == 1
    assert res.summary.partially_supported_count == 1
    assert res.summary.unsupported_count == 2
    assert res.summary.unverifiable_count == 1
    assert "Verified findings:" in res.verified_answer
    assert "Partially supported findings (qualified):" in res.verified_answer
    assert "3 unverified/unsupported claim(s) were omitted" in res.verified_answer
    assert res.original_answer == "Raw synthesized answer."
    assert len(res.partially_supported_claims) == 1
    assert len(res.unsupported_claims) == 2
    assert len(res.unverifiable_claims) == 1


def test_subquote_in_larger_evidence_chunk_and_repeated_quote_offsets() -> None:
    raw_text = "Header email a@b.com. Note: Adopt Kubernetes. Footer: Adopt Kubernetes."
    cleaned = CleanerAgent().clean_text(raw_text)
    quote = "Adopt Kubernetes."
    second_raw_start = raw_text.rindex(quote)
    second_raw_end = second_raw_start + len(quote)
    ev = _make_evidence(
        source_id="doc-dup",
        quote=cleaned.cleaned_text,
        clean_start=0,
        clean_end=len(cleaned.cleaned_text),
    )
    synth = _make_synthesized(
        answer="Adopt Kubernetes.",
        claim_links=[
            ClaimCitationLink(
                claim="Adopt Kubernetes.",
                source_id="doc-dup",
                quote=quote,
                raw_start=second_raw_start,
                raw_end=second_raw_end,
            )
        ],
        evidence=[ev],
    )
    snap = SourceRecordSnapshot(
        workspace_id="ws-1",
        source="drive",
        source_id="doc-dup",
        cleaned_text=cleaned.cleaned_text,
        raw_text=raw_text,
        offset_map=[asdict(s) for s in cleaned.offset_map],
        available=True,
    )
    res = CitationVerifierAgent(
        provider=DeterministicTestSemanticVerifierProvider()
    ).verify_answer(
        workspace_id="ws-1",
        synthesized=synth,
        evidence_catalog=[ev],
        snapshots_by_source_id={"doc-dup": snap},
    )
    assert res.citation_verification_status == "verified"
    assert res.claim_results[0].raw_start == second_raw_start


def test_anthropic_verifier_provider_retries_missing_creds_and_invalid_json(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    missing = AnthropicSemanticVerifierProvider(api_key="")
    with pytest.raises(CitationVerifierCredentialsError, match="ANTHROPIC_API_KEY"):
        missing.verify_entailment(claim="Stripe chosen", quote="Stripe chosen for Q3.")

    attempts = {"count": 0}
    good_payload = json.dumps(
        {
            "entailment": "supports",
            "confidence": 0.91,
            "explanation": "Quote directly confirms Stripe selection.",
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
                return httpx.Response(503, request=req, json={"error": "busy"})
            return httpx.Response(
                200, request=req, json={"content": [{"type": "text", "text": good_payload}]}
            )

    monkeypatch.setattr("agents.citation_verifier.provider.httpx.Client", _RetryingClient)
    monkeypatch.setattr("agents.citation_verifier.provider.time.sleep", lambda *_: None)

    prov = AnthropicSemanticVerifierProvider(api_key="test-key", max_retries=2)
    out = prov.verify_entailment(claim="Stripe chosen", quote="Stripe chosen for Q3.")
    assert attempts["count"] == 2
    assert out["entailment"] == "supports"

    class _BadJsonClient(_RetryingClient):
        def post(self, url: str, headers: dict[str, str], json: dict[str, Any]) -> httpx.Response:
            return httpx.Response(
                200,
                request=httpx.Request("POST", url),
                json={"content": [{"type": "text", "text": "not valid json"}]},
            )

    monkeypatch.setattr("agents.citation_verifier.provider.httpx.Client", _BadJsonClient)
    with pytest.raises(CitationVerifierOutputError):
        prov.verify_entailment(claim="Stripe chosen", quote="Stripe chosen for Q3.")


def test_ask_service_and_api_citation_verification_acl_audit_and_immutability(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    tok_a = _login(client, "elena@acmecorp.com", "StrongAdminPassword!1")
    h_a = {"Authorization": f"Bearer {tok_a}"}
    ws_a_id = client.get("/auth/me", headers=h_a).json()["workspace_id"]

    # Seed public CleanItem + RawItem and verify raw/clean records stay untouched
    raw_text = "From: alice@acmecorp.com. Adopted PostgreSQL vector extensions after load testing."
    cleaned_doc = CleanerAgent().clean_text(raw_text)
    raw_item = RawItem(
        id="raw-ver-1",
        workspace_id=ws_a_id,
        source="slack",
        source_id="slk-ver-1",
        raw_text=raw_text,
        content_hash="raw-ver-h1",
        access_scope=[],
    )
    clean_item = CleanItem(
        id="cln-ver-1",
        workspace_id=ws_a_id,
        raw_item_id=raw_item.id,
        source="slack",
        source_id="slk-ver-1",
        cleaned_text=cleaned_doc.cleaned_text,
        source_content_hash="raw-ver-h1",
        clean_hash="cln-ver-h1",
        access_scope=[],
        offset_map=[asdict(s) for s in cleaned_doc.offset_map],
    )
    db_session.add_all([raw_item, clean_item])
    db_session.commit()

    # Setup minimal Chroma in-memory mock containing this CleanItem
    class _MemChroma:
        def __init__(self) -> None:
            self.rows: dict[str, dict[str, Any]] = {}

        def upsert(self, ids, embeddings, documents, metadatas) -> None:
            for cid, emb, doc, meta in zip(ids, embeddings, documents, metadatas, strict=False):
                self.rows[cid] = {"embedding": emb, "document": doc, "metadata": meta}

        def get(self, where=None, include=None):
            matched_ids = []
            matched_metas = []
            for cid, r in self.rows.items():
                meta = r["metadata"]
                if where and any(meta.get(k) != v for k, v in where.items() if not k.startswith("$")):
                    continue
                matched_ids.append(cid)
                matched_metas.append(meta)
            return {"ids": matched_ids, "metadatas": matched_metas}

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

    chroma_mock = _MemChroma()
    emb_prov = DeterministicTestEmbeddingProvider(dimensions=16)
    EmbedderAgent(
        provider=emb_prov,
        repository=ChromaVectorRepository(collection=chroma_mock),
        config=EmbedderConfig(embedding_dimensions=16),
    ).embed_items(
        workspace_id=ws_a_id,
        items=[
            CleanItemEmbedInput(
                id=clean_item.id,
                workspace_id=ws_a_id,
                raw_item_id=raw_item.id,
                source="slack",
                source_id="slk-ver-1",
                cleaned_text=clean_item.cleaned_text,
                clean_hash=clean_item.clean_hash,
                access_scope=[],
                offset_map=clean_item.offset_map,
            )
        ],
    )

    # Empty Neo4j stub (for queries that route to vector only)
    class _EmptyNeo4j:
        def session(self, *args, **kwargs):
            return self

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def run(self, *args, **kwargs):
            return []

    monkeypatch.setattr(get_settings(), "query_router_provider", "rule_based")
    monkeypatch.setattr("app.services.ask_service.get_neo4j_driver", lambda: _EmptyNeo4j())
    monkeypatch.setattr("app.services.ask_service.get_or_create_org_chunks_collection", lambda: chroma_mock)
    monkeypatch.setattr("app.services.ask_service.build_default_embedding_provider", lambda: emb_prov)
    monkeypatch.setattr(
        "app.services.ask_service.build_default_answer_provider",
        lambda: DeterministicTestAnswerProvider(),
    )

    # 1. Missing ANTHROPIC_API_KEY in verifier raises HTTP 503 when strict Anthropic verifier is active
    monkeypatch.setattr(get_settings(), "citation_verifier_provider", "anthropic")
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "")
    r_503 = client.post(
        "/ask",
        headers=h_a,
        json={"query": "Find discussions about PostgreSQL vector extensions"},
    )
    assert r_503.status_code == 503, r_503.json()

    # 2. With DeterministicTestSemanticVerifierProvider wired -> 200 verified + AuditLog updated
    monkeypatch.setattr(
        "app.services.ask_service.build_default_verifier_provider",
        lambda: DeterministicTestSemanticVerifierProvider(),
    )
    r_ok = client.post(
        "/ask",
        headers=h_a,
        json={"query": "Find discussions about PostgreSQL vector extensions"},
    )
    assert r_ok.status_code == 200, r_ok.text
    body = r_ok.json()
    assert body["verification_status"] == "verified"
    assert body["citation_verification_status"] == "verified"
    assert body["verification_summary"]["verified_count"] >= 1
    assert len(body["verified_evidence"]) >= 1
    assert any(cl["verified_by_verifier"] is True for cl in body["claim_links"])

    # AuditLog records verification metrics
    audits = list(
        db_session.scalars(
            select(AuditLog).where(
                AuditLog.workspace_id == ws_a_id,
                AuditLog.action == "query.answered",
            )
        ).all()
    )
    assert any(a.details.get("verification_status") == "verified" for a in audits)

    # RawItem and CleanItem remained strictly unmodified
    db_session.refresh(raw_item)
    db_session.refresh(clean_item)
    assert raw_item.raw_text == raw_text
    assert clean_item.cleaned_text == cleaned_doc.cleaned_text

    # 3. ACL enforcement on CleanItem snapshots blocks restricted records from unauthorized scopes
    priv_raw = RawItem(
        id="raw-ver-priv",
        workspace_id=ws_a_id,
        source="drive",
        source_id="drv-ver-priv",
        raw_text="Confidential executive compensation notes.",
        content_hash="raw-ver-hpriv",
        access_scope=["channel:exec-only"],
    )
    priv_clean = CleanItem(
        id="cln-ver-priv",
        workspace_id=ws_a_id,
        raw_item_id=priv_raw.id,
        source="drive",
        source_id="drv-ver-priv",
        cleaned_text="Confidential executive compensation notes.",
        source_content_hash="raw-ver-hpriv",
        clean_hash="cln-ver-hpriv",
        access_scope=["channel:exec-only"],
        offset_map=[],
    )
    db_session.add_all([priv_raw, priv_clean])
    db_session.commit()

    from app.services.ask_service import AskService

    restricted_snaps = AskService._load_source_snapshots(
        db_session,
        workspace_id=ws_a_id,
        source_ids={"slk-ver-1", "drv-ver-priv"},
        effective_scope=set(),  # non-admin viewer without exec-only grant
    )
    assert "slk-ver-1" in restricted_snaps
    assert "drv-ver-priv" not in restricted_snaps

    # 4. Cross-workspace request receives insufficient_evidence and zero Workspace A snapshots
    bootstrap_workspace_and_admin(
        db_session,
        workspace_name="Verifier WS B",
        admin_name="Admin B",
        admin_email="adminb.ver@wsb.com",
        admin_password="AdminBPassword!1",
    )
    tok_b = _login(client, "adminb.ver@wsb.com", "AdminBPassword!1")
    r_b = client.post(
        "/ask",
        headers={"Authorization": f"Bearer {tok_b}"},
        json={"query": "Find discussions about PostgreSQL vector extensions"},
    )
    assert r_b.status_code == 200
    assert r_b.json()["verification_status"] == "insufficient_evidence"
    assert r_b.json()["verified_evidence"] == []
