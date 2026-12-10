import json
from typing import Any

import httpx
import pytest
from agents.query_router import (
    AnthropicQueryRouterProvider,
    DeterministicTestQueryRouterProvider,
    QueryRouterAgent,
    QueryRouterConfig,
    QueryRouterCredentialsError,
    QueryRouterOutputError,
    RuleBasedQueryRouterProvider,
)
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.decision import Decision
from app.models.workspace import Role, User
from app.services.rbac import bootstrap_workspace_and_admin


def _login(client: TestClient, email: str, password: str) -> str:
    resp = client.post("/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


def test_query_router_all_five_intents_general_and_retrieval_sources() -> None:
    agent = QueryRouterAgent(provider=RuleBasedQueryRouterProvider())

    why_plan = agent.route("Why did we select Stripe for Q3 2026 billing?")
    assert why_plan.intent == "why"
    assert why_plan.spec_intent_code == "WHY_DECISION"
    assert why_plan.required_retrieval_sources == ["graph", "vector"]
    assert why_plan.reasoning_requirements.needs_rationale is True
    assert why_plan.reasoning_requirements.needs_rejected_options is True
    assert "Stripe" in why_plan.entities
    assert any("Q3" in t for t in why_plan.time_references)

    impact_plan = agent.route("What breaks if we change Checkout Service?")
    assert impact_plan.intent == "impact"
    assert impact_plan.spec_intent_code == "IMPACT"
    assert impact_plan.required_retrieval_sources == ["graph"]
    assert impact_plan.reasoning_requirements.needs_dependency_traversal is True
    assert impact_plan.reasoning_requirements.traversal_depth == 2

    who_plan = agent.route("Who approved the Stripe decision?")
    assert who_plan.intent == "who"
    assert who_plan.spec_intent_code == "WHO_WHEN"
    assert who_plan.required_retrieval_sources == ["graph"]
    assert who_plan.reasoning_requirements.needs_ownership_lookup is True
    assert "Stripe" in who_plan.entities

    when_plan = agent.route("When was PostgreSQL 16 approved?")
    assert when_plan.intent == "when"
    assert when_plan.spec_intent_code == "WHO_WHEN"
    assert when_plan.required_retrieval_sources == ["graph"]
    assert "PostgreSQL 16" in when_plan.entities

    hist_plan = agent.route("How did ADR-021 change over time?")
    assert hist_plan.intent == "history"
    assert hist_plan.spec_intent_code == "HISTORY"
    assert hist_plan.required_retrieval_sources == ["graph", "vector"]
    assert hist_plan.reasoning_requirements.needs_timeline_chain is True
    assert "ADR-021" in hist_plan.entities

    gen_plan = agent.route("Find discussions about payment gateway migration.")
    assert gen_plan.intent == "general"
    assert gen_plan.spec_intent_code == "GENERAL"
    assert gen_plan.required_retrieval_sources == ["vector"]
    assert gen_plan.reasoning_requirements.needs_semantic_chunks is True
    assert "payment gateway" in gen_plan.entities


def test_query_router_ambiguous_unsupported_thresholds_and_anti_hallucination() -> None:
    agent = QueryRouterAgent(provider=RuleBasedQueryRouterProvider())

    unsup = agent.route("Write Python code to sort a binary tree")
    assert unsup.intent == "unsupported"
    assert unsup.spec_intent_code == "UNSUPPORTED"
    assert unsup.required_retrieval_sources == []

    vague = agent.route("Stripe?")
    assert vague.intent == "ambiguous"
    assert vague.spec_intent_code == "AMBIGUOUS"
    assert vague.reasoning_requirements.needs_clarification is True

    # Low-confidence LLM classification below confidence_threshold -> coerced to ambiguous
    low_conf_provider = DeterministicTestQueryRouterProvider(
        responder=lambda q: {
            "intent": "why",
            "confidence": 0.42,
            "entities": ["Stripe", "InventedVendorNotInQuery"],
            "decision_ids": ["dec-fabricated-999"],
            "time_references": [],
            "explanation": "Uncertain match.",
        }
    )
    threshold_agent = QueryRouterAgent(
        provider=low_conf_provider,
        config=QueryRouterConfig(confidence_threshold=0.55),
    )
    downgraded = threshold_agent.route("Tell me about Stripe")
    assert downgraded.intent == "ambiguous"
    assert downgraded.reasoning_requirements.needs_clarification is True
    # Hallucinated entity & decision_id not present in query are stripped cleanly
    assert downgraded.entities == ["Stripe"]
    assert downgraded.decision_ids == []

    with pytest.raises(ValueError):
        threshold_agent.route(" ")


def test_query_router_anthropic_credentials_retries_invalid_output_and_explicit_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    missing_provider = AnthropicQueryRouterProvider(api_key="")
    strict_agent = QueryRouterAgent(
        provider=missing_provider,
        config=QueryRouterConfig(allow_rule_fallback=False),
    )
    with pytest.raises(QueryRouterCredentialsError, match="ANTHROPIC_API_KEY"):
        strict_agent.route("Why did we select Stripe?")

    # Explicit opt-in rule fallback succeeds when credentials are missing and flags used_rule_fallback
    fallback_agent = QueryRouterAgent(
        provider=missing_provider,
        config=QueryRouterConfig(allow_rule_fallback=True),
    )
    fb = fallback_agent.route("Why did we select Stripe?")
    assert fb.intent == "why"
    assert fb.used_rule_fallback is True
    assert fb.provider_name == "rule_based"

    # Mocked HTTP 503 retry -> valid JSON success
    attempts = {"count": 0}
    valid_json = json.dumps(
        {
            "intent": "impact",
            "confidence": 0.93,
            "entities": ["Stripe"],
            "decision_ids": [],
            "time_references": [],
            "explanation": "Impact analysis on Stripe changes.",
            "clarification_prompt": None,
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
                return httpx.Response(503, request=req, json={"error": "busy"})
            return httpx.Response(
                200,
                request=req,
                json={"content": [{"type": "text", "text": valid_json}]},
            )

    monkeypatch.setattr("agents.query_router.provider.httpx.Client", _FakeClient)
    monkeypatch.setattr("agents.query_router.provider.time.sleep", lambda *_: None)

    retrying_agent = QueryRouterAgent(
        provider=AnthropicQueryRouterProvider(api_key="test-key", max_retries=2)
    )
    routed = retrying_agent.route("What breaks if we change Stripe?")
    assert attempts["count"] == 2
    assert routed.intent == "impact"

    # Malformed LLM JSON raises QueryRouterOutputError
    class _BadClient(_FakeClient):
        def post(self, url: str, headers: dict[str, str], json: dict[str, Any]) -> httpx.Response:
            return httpx.Response(
                200,
                request=httpx.Request("POST", url),
                json={"content": [{"type": "text", "text": "{not valid json"}]},
            )

    monkeypatch.setattr("agents.query_router.provider.httpx.Client", _BadClient)
    with pytest.raises(QueryRouterOutputError):
        retrying_agent.route("What breaks if we change Stripe?")


def test_query_route_api_rbac_validation_missing_creds_and_workspace_isolation(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    tok_a = _login(client, "elena@acmecorp.com", "StrongAdminPassword!1")
    h_a = {"Authorization": f"Bearer {tok_a}"}
    ws_a_id = client.get("/auth/me", headers=h_a).json()["workspace_id"]

    # Seed Decision in Workspace A so grounded decision_ids resolution can be tested
    dec_a = Decision(
        workspace_id=ws_a_id,
        title="Adopt Stripe Billing for Q3 usage metering",
        summary="Selected Stripe Billing over Chargebee.",
        rationale=["Webhook reliability"],
        options_considered=[],
        decided_by=["Elena Rostova"],
        decided_at="2026-06-15",
        status="active",
        confidence=0.92,
        tags=["Stripe", "Billing"],
        evidence=[],
        dependencies=[],
        history=[],
    )
    db_session.add(dec_a)
    db_session.commit()

    # Unauthenticated access rejected
    assert client.post("/query/route", json={"query": "Why Stripe?"}).status_code == 401

    # Query length / blank validation rejected cleanly
    assert client.post("/query/route", headers=h_a, json={"query": " "}).status_code == 422
    assert client.post("/query/route", headers=h_a, json={"query": "a"}).status_code == 422

    # Default Anthropic provider with missing key returns 503 cleanly
    monkeypatch.setattr(get_settings(), "query_router_provider", "anthropic")
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "")
    monkeypatch.setattr(get_settings(), "query_router_allow_rule_fallback", False)
    miss = client.post("/query/route", headers=h_a, json={"query": "Why did we choose Stripe?"})
    assert miss.status_code == 503
    assert "ANTHROPIC_API_KEY" in miss.json()["detail"]

    # Explicit rule_based mode resolves grounded Workspace A decision_ids cleanly
    monkeypatch.setattr(get_settings(), "query_router_provider", "rule_based")
    ok_resp = client.post(
        "/query/route", headers=h_a, json={"query": "Why did we choose Stripe?"}
    )
    assert ok_resp.status_code == 200, ok_resp.text
    body = ok_resp.json()
    assert body["intent"] == "why"
    assert body["spec_intent_code"] == "WHY_DECISION"
    assert body["required_retrieval_sources"] == ["graph", "vector"]
    assert body["decision_ids"] == [dec_a.id]
    assert body["workspace_id"] == ws_a_id

    # Editor & Viewer both have ask_and_inspect capability -> 200; restricted role without ask_and_inspect -> 403
    for name, email, role in [
        ("Priya Router", "priya.qrt@acmecorp.com", "Editor"),
        ("Devon Router", "devon.qrt@acmecorp.com", "Viewer"),
    ]:
        client.post(
            "/workspaces/members",
            headers=h_a,
            json={"name": name, "email": email, "password": "RolePassword!1", "role_name": role},
        )
        tok = _login(client, email, "RolePassword!1")
        assert (
            client.post(
                "/query/route",
                headers={"Authorization": f"Bearer {tok}"},
                json={"query": "Who approved Stripe?"},
            ).status_code
            == 200
        )

    restricted_role = Role(name="RestrictedNoAsk", description="No query access", permissions=[])
    db_session.add(restricted_role)
    db_session.flush()
    from app.core.security import hash_password

    db_session.add(
        User(
            workspace_id=ws_a_id,
            role_id=restricted_role.id,
            name="Restricted User",
            email="restricted.qrt@acmecorp.com",
            hashed_password=hash_password("RolePassword!1"),
            is_active=True,
        )
    )
    db_session.commit()
    tok_rest = _login(client, "restricted.qrt@acmecorp.com", "RolePassword!1")
    assert (
        client.post(
            "/query/route",
            headers={"Authorization": f"Bearer {tok_rest}"},
            json={"query": "Who approved Stripe?"},
        ).status_code
        == 403
    )

    # Workspace B isolation: Workspace B cannot see Workspace A's Decision ID even when querying "Stripe" or passing dec_a.id
    ws_b, _ = bootstrap_workspace_and_admin(
        db_session,
        workspace_name="Router WS B",
        admin_name="Admin B",
        admin_email="adminb.qrt@wsb.com",
        admin_password="AdminBPassword!1",
    )
    tok_b = _login(client, "adminb.qrt@wsb.com", "AdminBPassword!1")
    h_b = {"Authorization": f"Bearer {tok_b}"}
    ws_b_resp = client.post(
        "/query/route",
        headers=h_b,
        json={"query": "Why did we choose Stripe?", "decision_ids": [dec_a.id]},
    )
    assert ws_b_resp.status_code == 200
    assert ws_b_resp.json()["workspace_id"] == ws_b.id
    assert ws_b_resp.json()["decision_ids"] == []
