import json
from typing import Any

import httpx
import pytest
from agents.citation_verifier import (
    CitationVerifierAgent,
    CitationVerifierConfig,
    CitationVerifierCredentialsError,
    CitationVerifierOutputError,
    CitationVerifierProviderError,
    ClaimVerificationInput,
    OllamaSemanticVerifierProvider,
    SourceRecordSnapshot,
)
from agents.extractor import (
    ExtractorAgent,
    ExtractorConfig,
    ExtractorCredentialsError,
    ExtractorOutputError,
    ExtractorProviderError,
    OllamaExtractorProvider,
)
from agents.ollama import check_ollama_health, resolve_ollama_model
from agents.query_router import (
    OllamaQueryRouterProvider,
    QueryRouterAgent,
    QueryRouterConfig,
    QueryRouterCredentialsError,
    QueryRouterOutputError,
    QueryRouterProviderError,
    ReasoningRequirements,
)
from agents.retrieval import (
    AnswerSynthesisCredentialsError,
    AnswerSynthesisError,
    AnswerSynthesisOutputError,
    AnswerSynthesizer,
    ClaimCitationLink,
    ContextBuilder,
    EvidenceItemSchema,
    GraphDecisionEvidence,
    GraphDecisionRecord,
    HybridRetrievalResult,
    OllamaAnswerProvider,
    OllamaStreamingAnswerProvider,
    RetrievalConfig,
    SynthesizedAnswer,
)
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.services.ask_service import (
    build_default_answer_provider,
    build_default_verifier_provider,
)
from app.services.extractor_service import (
    build_default_provider as build_default_extractor_provider,
)
from app.services.query_router_service import build_default_query_router_provider


def _login(client: TestClient, email: str, password: str) -> str:
    resp = client.post("/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


_ORIG_HTTPX_CLIENT = httpx.Client


def _patch_httpx_client(monkeypatch: pytest.MonkeyPatch, handler: Any) -> None:
    transport = httpx.MockTransport(handler)

    def _mock_client(*args: Any, **kwargs: Any) -> httpx.Client:
        kwargs["transport"] = transport
        return _ORIG_HTTPX_CLIENT(*args, **kwargs)

    monkeypatch.setattr("agents.ollama.httpx.Client", _mock_client)


def _dummy_plan():
    from agents.query_router import QueryRoutingPlan

    return QueryRoutingPlan(
        intent="why",
        spec_intent_code="WHY_DECISION",
        confidence=0.9,
        normalized_query="Why did we choose Stripe?",
        entities=["Stripe"],
        decision_ids=["dec-1"],
        time_references=[],
        required_retrieval_sources=["graph"],
        reasoning_requirements=ReasoningRequirements(
            needs_rationale=True,
            routing_strategy="graph_only",
            explanation="test",
        ),
        provider_name="ollama",
        model_name="qwen2.5:1.5b",
        router_version="1.0.0",
    )


def _dummy_retrieval() -> HybridRetrievalResult:
    return HybridRetrievalResult(
        plan_intent="why",
        decisions=[
            GraphDecisionRecord(
                decision_id="dec-1",
                title="Adopt Stripe",
                status="active",
                confidence=0.9,
                evidence=[
                    GraphDecisionEvidence(
                        source="slack",
                        source_id="msg-1",
                        snippet="Stripe supports SEPA Instant webhooks natively.",
                    )
                ],
            )
        ],
        evidence_items=[
            EvidenceItemSchema(
                claim="Adopt Stripe",
                quote="Stripe supports SEPA Instant webhooks natively.",
                source="slack",
                source_id="msg-1",
                decision_id="dec-1",
            )
        ],
        sources_queried=["graph"],
    )


def test_resolve_ollama_model_and_health_check(monkeypatch: pytest.MonkeyPatch) -> None:
    assert resolve_ollama_model("claude-sonnet-4-20250514", "qwen2.5:1.5b") == "qwen2.5:1.5b"
    assert resolve_ollama_model("", "qwen2.5:1.5b") == "qwen2.5:1.5b"
    assert resolve_ollama_model("qwen2.5:1.5b", "qwen2.5:1.5b") == "qwen2.5:1.5b"

    def _tags_ok(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "http://host.docker.internal:11434/api/tags"
        return httpx.Response(200, json={"models": [{"name": "qwen2.5:1.5b"}]})

    _patch_httpx_client(monkeypatch, _tags_ok)
    ok, err = check_ollama_health(
        base_url="http://host.docker.internal:11434", model_name="qwen2.5:1.5b"
    )
    assert ok is True
    assert err is None

    ok_missing, err_missing = check_ollama_health(
        base_url="http://host.docker.internal:11434", model_name="llama3.2:latest"
    )
    assert ok_missing is False
    assert "not found" in (err_missing or "")


def test_ollama_query_router_success_and_error_handling(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    def _ok_handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "model": "qwen2.5:1.5b",
                "message": {
                    "role": "assistant",
                    "content": json.dumps(
                        {
                            "intent": "why",
                            "confidence": 0.91,
                            "entities": ["Stripe"],
                            "decision_ids": None,
                            "time_references": ["Q3 2026"],
                            "explanation": "User asks rationale for selecting Stripe.",
                            "clarification_prompt": None,
                        }
                    ),
                },
                "done": True,
            },
        )

    _patch_httpx_client(monkeypatch, _ok_handler)
    provider = OllamaQueryRouterProvider(
        base_url="http://host.docker.internal:11434/",
        model_name="qwen2.5:1.5b",
        max_retries=2,
    )
    agent = QueryRouterAgent(
        provider=provider,
        config=QueryRouterConfig(provider_name="ollama", model_name="qwen2.5:1.5b"),
    )
    plan = agent.route("Why did we choose Stripe in Q3 2026?")
    assert captured["url"] == "http://host.docker.internal:11434/api/chat"
    assert captured["body"]["model"] == "qwen2.5:1.5b"
    assert captured["body"]["format"] == "json"
    assert captured["body"]["stream"] is False
    assert plan.intent == "why"
    assert plan.provider_name == "ollama"
    assert plan.model_name == "qwen2.5:1.5b"
    assert plan.entities == ["Stripe"]

    with pytest.raises(QueryRouterCredentialsError):
        OllamaQueryRouterProvider(base_url="").route_raw(query="Why?")

    _patch_httpx_client(
        monkeypatch,
        lambda req: httpx.Response(
            200, json={"message": {"role": "assistant", "content": "{not-valid-json"}}
        ),
    )
    with pytest.raises(QueryRouterOutputError):
        provider.route_raw(query="Why?")

    _patch_httpx_client(
        monkeypatch,
        lambda req: httpx.Response(500, json={"error": "model runner crashed"}),
    )
    with pytest.raises(QueryRouterProviderError):
        OllamaQueryRouterProvider(max_retries=1).route_raw(query="Why?")

    def _timeout(req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=req)

    _patch_httpx_client(monkeypatch, _timeout)
    with pytest.raises(QueryRouterProviderError, match="unreachable"):
        OllamaQueryRouterProvider(max_retries=1).route_raw(query="Why?")


def test_ollama_answer_synthesizer_streaming_and_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    def _ok_synth(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        assert body["model"] == "qwen2.5:1.5b"
        assert body["format"] == "json"
        return httpx.Response(
            200,
            json={
                "message": {
                    "role": "assistant",
                    "content": json.dumps(
                        {
                            "answer": "Stripe was chosen for SEPA Instant webhooks.",
                            "confidence": 0.9,
                            "key_findings": ["SEPA Instant webhooks"],
                            "supporting_decision_ids": ["dec-1"],
                            "cited_evidence": [
                                {
                                    "claim": "Stripe supports SEPA Instant.",
                                    "source_id": "msg-1",
                                    "quote": "Stripe supports SEPA Instant webhooks natively.",
                                    "decision_id": "dec-1",
                                }
                            ],
                            "limitations": None,
                            "insufficient_evidence": False,
                        }
                    ),
                }
            },
        )

    _patch_httpx_client(monkeypatch, _ok_synth)
    provider = OllamaAnswerProvider(model_name="qwen2.5:1.5b", max_retries=1)
    ret_cfg = RetrievalConfig(answer_provider="ollama", answer_model="qwen2.5:1.5b")
    retrieval = _dummy_retrieval()
    ctx = ContextBuilder(config=ret_cfg).build(workspace_id="ws-1", retrieval=retrieval)
    synthesized = AnswerSynthesizer(provider=provider, config=ret_cfg).synthesize(
        plan=_dummy_plan(), retrieval=retrieval, context=ctx
    )
    assert synthesized.provider_name == "ollama"
    assert synthesized.model_name == "qwen2.5:1.5b"
    assert "SEPA Instant" in synthesized.answer
    assert len(synthesized.claim_links) == 1

    ndjson = (
        json.dumps({"message": {"role": "assistant", "content": "Stripe "}, "done": False})
        + "\n"
        + json.dumps({"message": {"role": "assistant", "content": "wins."}, "done": True})
        + "\n"
    )
    _patch_httpx_client(monkeypatch, lambda req: httpx.Response(200, text=ndjson))
    stream_prov = OllamaStreamingAnswerProvider(model_name="qwen2.5:1.5b")
    chunks = list(
        stream_prov.stream_tokens(query="Why?", intent="why", formatted_context="Stripe context")
    )
    assert "".join(chunks) == "Stripe wins."

    _patch_httpx_client(
        monkeypatch,
        lambda req: httpx.Response(200, json={"message": {"content": "bad json"}}),
    )
    with pytest.raises(AnswerSynthesisOutputError):
        provider.synthesize_raw(query="Why?", intent="why", formatted_context="ctx")

    with pytest.raises(AnswerSynthesisCredentialsError):
        OllamaAnswerProvider(base_url="").synthesize_raw(
            query="Why?", intent="why", formatted_context="ctx"
        )

    _patch_httpx_client(
        monkeypatch, lambda req: httpx.Response(404, json={"error": "model not found"})
    )
    with pytest.raises(AnswerSynthesisError, match="404"):
        provider.synthesize_raw(query="Why?", intent="why", formatted_context="ctx")


def test_ollama_citation_verifier_and_extractor_providers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_httpx_client(
        monkeypatch,
        lambda req: httpx.Response(
            200,
            json={
                "message": {
                    "role": "assistant",
                    "content": json.dumps(
                        {
                            "entailment": "supports",
                            "confidence": 0.94,
                            "explanation": "Quote explicitly confirms Stripe SEPA support.",
                        }
                    ),
                }
            },
        ),
    )
    ver_prov = OllamaSemanticVerifierProvider(model_name="qwen2.5:1.5b", max_retries=1)
    ver_agent = CitationVerifierAgent(
        provider=ver_prov,
        config=CitationVerifierConfig(provider_name="ollama", model_name="qwen2.5:1.5b"),
    )
    quote = "Adopted Stripe for SEPA support."
    snap = SourceRecordSnapshot(
        workspace_id="ws-1",
        source="slack",
        source_id="slk-1",
        cleaned_text=quote,
        raw_text=quote,
        offset_map=[
            {
                "clean_start": 0,
                "clean_end": len(quote),
                "raw_start": 0,
                "raw_end": len(quote),
                "kind": "verbatim",
            }
        ],
    )
    ver_res = ver_agent.verify_answer(
        workspace_id="ws-1",
        synthesized=SynthesizedAnswer(
            answer="Adopted Stripe for SEPA.",
            intent="why",
            confidence=0.9,
            claim_links=[
                ClaimCitationLink(
                    claim="Adopted Stripe for SEPA.",
                    source_id="slk-1",
                    quote=quote,
                    raw_start=0,
                    raw_end=len(quote),
                )
            ],
            provider_name="ollama",
            model_name="qwen2.5:1.5b",
        ),
        evidence_catalog=[
            EvidenceItemSchema(
                claim="Adopted Stripe for SEPA.",
                quote=quote,
                source="slack",
                source_id="slk-1",
                clean_start=0,
                clean_end=len(quote),
                raw_start=0,
                raw_end=len(quote),
            )
        ],
        snapshots_by_source_id={"slk-1": snap},
        explicit_claims=[
            ClaimVerificationInput(
                claim="Adopted Stripe for SEPA.",
                quote=quote,
                source="slack",
                source_id="slk-1",
                clean_start=0,
                clean_end=len(quote),
                raw_start=0,
                raw_end=len(quote),
                workspace_id="ws-1",
            )
        ],
    )
    assert ver_res.citation_verification_status == "verified"
    assert ver_res.claim_results[0].status == "verified"
    assert ver_res.claim_results[0].semantic_label == "supports"

    with pytest.raises(CitationVerifierCredentialsError):
        OllamaSemanticVerifierProvider(base_url="").verify_entailment(claim="a", quote="b")

    _patch_httpx_client(
        monkeypatch, lambda req: httpx.Response(200, json={"message": {"content": "not json"}})
    )
    with pytest.raises(CitationVerifierOutputError):
        ver_prov.verify_entailment(claim="a", quote="b")

    def _conn_err(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=req)

    _patch_httpx_client(monkeypatch, _conn_err)
    with pytest.raises(CitationVerifierProviderError):
        ver_prov.verify_entailment(claim="a", quote="b")

    clean_text = "Agreed to adopt Stripe over Adyen because Stripe offers SEPA Instant."
    _patch_httpx_client(
        monkeypatch,
        lambda req: httpx.Response(
            200,
            json={
                "message": {
                    "role": "assistant",
                    "content": json.dumps(
                        {
                            "title": "Adopt Stripe over Adyen",
                            "summary": "Selected Stripe for SEPA Instant support.",
                            "rationale": ["Stripe offers SEPA Instant"],
                            "options_considered": [
                                {"name": "Stripe", "selected": True, "rejected_because": None},
                                {
                                    "name": "Adyen",
                                    "selected": False,
                                    "rejected_because": "Lacks SEPA Instant",
                                },
                            ],
                            "decided_by": ["Elena Rostova"],
                            "decided_at": "2026-06-15",
                            "status": "active",
                            "confidence": 0.9,
                            "evidence": [
                                {
                                    "claim": "Adopt Stripe for SEPA Instant",
                                    "quote": clean_text,
                                    "clean_start": 0,
                                    "clean_end": len(clean_text),
                                }
                            ],
                        }
                    ),
                }
            },
        ),
    )
    ext_prov = OllamaExtractorProvider(model_name="qwen2.5:1.5b", max_retries=1)
    ext_agent = ExtractorAgent(
        provider=ext_prov,
        config=ExtractorConfig(provider_name="ollama", model_name="qwen2.5:1.5b"),
    )
    ext_res = ext_agent.extract(
        cleaned_text=clean_text,
        offset_map=[
            {
                "clean_start": 0,
                "clean_end": len(clean_text),
                "raw_start": 0,
                "raw_end": len(clean_text),
                "kind": "verbatim",
            }
        ],
        source="slack",
        source_id="slk-ext-1",
    )
    assert ext_res.status == "extracted"
    assert ext_res.provider_name == "ollama"
    assert ext_res.model_name == "qwen2.5:1.5b"
    assert ext_res.candidate is not None
    assert ext_res.candidate.evidence[0].raw_end == len(clean_text)

    with pytest.raises(ExtractorCredentialsError):
        OllamaExtractorProvider(base_url="").extract_raw(cleaned_text=clean_text, source="slack")

    _patch_httpx_client(
        monkeypatch, lambda req: httpx.Response(200, json={"message": {"content": "[]"}})
    )
    with pytest.raises(ExtractorOutputError):
        ext_prov.extract_raw(cleaned_text=clean_text, source="slack")

    _patch_httpx_client(monkeypatch, _conn_err)
    with pytest.raises(ExtractorProviderError):
        ext_prov.extract_raw(cleaned_text=clean_text, source="slack")


def test_provider_factories_and_agents_status_ollama_selection(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "ollama_base_url", "http://host.docker.internal:11434")
    monkeypatch.setattr(settings, "ollama_model", "qwen2.5:1.5b")
    monkeypatch.setattr(settings, "query_router_provider", "ollama")
    monkeypatch.setattr(settings, "query_router_model", "claude-sonnet-4-20250514")
    monkeypatch.setattr(settings, "answer_provider", "ollama")
    monkeypatch.setattr(settings, "answer_model", "qwen2.5:1.5b")
    monkeypatch.setattr(settings, "citation_verifier_provider", "ollama")
    monkeypatch.setattr(settings, "citation_verifier_model", "claude-sonnet-4-20250514")
    monkeypatch.setattr(settings, "extractor_provider", "ollama")
    monkeypatch.setattr(settings, "extractor_model", "qwen2.5:1.5b")
    monkeypatch.setattr(settings, "anthropic_api_key", "")

    router_p = build_default_query_router_provider()
    ans_p = build_default_answer_provider()
    ver_p = build_default_verifier_provider()
    ext_p = build_default_extractor_provider()

    assert isinstance(router_p, OllamaQueryRouterProvider)
    assert router_p.model_name == "qwen2.5:1.5b"
    assert isinstance(ans_p, OllamaAnswerProvider)
    assert ans_p.model_name == "qwen2.5:1.5b"
    assert isinstance(ver_p, OllamaSemanticVerifierProvider)
    assert ver_p.model_name == "qwen2.5:1.5b"
    assert isinstance(ext_p, OllamaExtractorProvider)
    assert ext_p.model_name == "qwen2.5:1.5b"

    monkeypatch.setattr("app.services.orchestrator_service.check_neo4j_health", lambda: (True, None))
    monkeypatch.setattr("app.services.orchestrator_service.check_chroma_health", lambda: (True, None))
    monkeypatch.setattr(
        "app.services.orchestrator_service.celery_app.control.ping",
        lambda **_: [{"celery@worker": {"ok": "pong"}}],
    )
    _patch_httpx_client(
        monkeypatch,
        lambda req: httpx.Response(200, json={"models": [{"name": "qwen2.5:1.5b"}]}),
    )

    tok = _login(client, "elena@acmecorp.com", "StrongAdminPassword!1")
    headers = {"Authorization": f"Bearer {tok}"}
    st_resp = client.get("/agents/status", headers=headers)
    assert st_resp.status_code == 200
    by_id = {a["id"]: a for a in st_resp.json()["agents"]}
    assert by_id["extractor"]["config_status"] == "configured"
    assert by_id["extractor"]["availability"] == "available"

    def _down(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=req)

    _patch_httpx_client(monkeypatch, _down)
    down_resp = client.get("/agents/status", headers=headers)
    assert down_resp.status_code == 200
    down_by_id = {a["id"]: a for a in down_resp.json()["agents"]}
    assert down_by_id["extractor"]["availability"] == "unavailable"
