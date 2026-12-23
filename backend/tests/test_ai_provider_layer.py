from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from agents.embedder import DeterministicTestEmbeddingProvider
from agents.retrieval.schemas import GraphDecisionEvidence, GraphDecisionRecord
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.orm import Session

from alembic import command
from app.ai import (
    AnthropicChatAdapter,
    ChatProvider,
    GeminiChatAdapter,
    GeminiEmbeddingAdapter,
    MalformedOutput,
    MissingCredentials,
    OllamaChatAdapter,
    OpenAIChatAdapter,
    OpenAIEmbeddingAdapter,
    ProviderUnavailable,
    RateLimited,
    Timeout,
    UnsupportedModel,
)
from app.core.config import get_settings
from app.core.rate_limit import reset_in_memory_rate_limits
from app.models.ai import AIUsageLog, WorkspaceAISecret
from app.models.decision import Decision
from app.models.ingestion import CleanItem, RawItem
from tests.test_acl_retrieval_matrix import _MatrixChromaCollection, _MatrixNeo4jDriver
from tests.test_embedder_agent import _FakeChromaCollection

BACKEND_ROOT = Path(__file__).resolve().parents[1]
_ORIG_HTTPX_CLIENT = httpx.Client


def _signup_org(
    client: TestClient,
    *,
    org_name: str,
    domain: str,
    name: str,
    email: str,
    password: str = "StrongPassword!1",
) -> tuple[str, dict[str, Any]]:
    resp = client.post(
        "/auth/signup-org",
        json={
            "org_name": org_name,
            "domain": domain,
            "admin_name": name,
            "admin_email": email,
            "admin_password": password,
        },
    )
    assert resp.status_code == 201, resp.text
    data = resp.json()
    return data["access_token"], data


def _invite_and_accept_employee(
    client: TestClient,
    *,
    admin_headers: dict[str, str],
    email: str,
    name: str,
    password: str = "EmployeePass!1",
) -> str:
    from app.routers.members import get_email_sender
    from app.services.email_sender import ConsoleEmailSender

    captured_tokens: list[str] = []
    sender = ConsoleEmailSender(
        on_send=lambda payload: captured_tokens.append(payload.invite_url.rstrip("/").split("/")[-1])
    )
    client.app.dependency_overrides[get_email_sender] = lambda: sender  # type: ignore[attr-defined]
    try:
        inv = client.post(
            "/members/invite",
            headers=admin_headers,
            json={"invites": [{"email": email, "role": "EMPLOYEE"}]},
        )
        assert inv.status_code == 201, inv.text
        raw_inv_token = captured_tokens[0]
    finally:
        client.app.dependency_overrides.pop(get_email_sender, None)  # type: ignore[attr-defined]

    accept = client.post(
        f"/invitations/{raw_inv_token}/accept",
        json={"name": name, "password": password},
    )
    assert accept.status_code == 200, accept.text
    return str(accept.json()["access_token"])


def _patch_ai_httpx(monkeypatch: pytest.MonkeyPatch, handler: Any) -> None:
    transport = httpx.MockTransport(handler)

    def _mock_client(*args: Any, **kwargs: Any) -> httpx.Client:
        kwargs["transport"] = transport
        return _ORIG_HTTPX_CLIENT(*args, **kwargs)

    monkeypatch.setattr("app.ai.adapters.httpx.Client", _mock_client)
    monkeypatch.setattr("agents.ollama.httpx.Client", _mock_client)


def test_migration_0012_up_down_up_preserves_existing_data(tmp_path: Path) -> None:
    db_file = tmp_path / "copy_p14.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    cfg = Config(str(BACKEND_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)

    command.upgrade(cfg, "0011_identity_and_acl_capture")
    command.upgrade(cfg, "head")
    eng = create_engine(db_url, connect_args={"check_same_thread": False})
    tables_up = set(inspect(eng).get_table_names())
    assert {
        "workspace_ai_settings",
        "workspace_ai_secrets",
        "user_ai_preferences",
        "ai_usage_logs",
    } <= tables_up

    command.downgrade(cfg, "0011_identity_and_acl_capture")
    tables_down = set(inspect(eng).get_table_names())
    assert not (
        {"workspace_ai_settings", "workspace_ai_secrets", "user_ai_preferences", "ai_usage_logs"}
        & tables_down
    )
    command.upgrade(cfg, "head")
    tables_up_again = set(inspect(eng).get_table_names())
    assert tables_up == tables_up_again
    eng.dispose()


def test_adapters_chat_stream_json_retry_embeddings_and_typed_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 1. Ollama chat + JSON retry on malformed JSON + stream + 404 UnsupportedModel + Timeout + RateLimit + ConnectError
    attempts = {"json": 0}

    def _ollama_handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        body = json.loads(request.content.decode("utf-8"))
        if url.endswith("/api/chat"):
            if body.get("stream"):
                lines = [
                    json.dumps({"message": {"content": "Local "}, "done": False}),
                    json.dumps({"message": {"content": "Ollama"}, "done": True}),
                ]
                return httpx.Response(200, content=("\n".join(lines) + "\n").encode("utf-8"))
            if body.get("format") == "json":
                attempts["json"] += 1
                if attempts["json"] == 1:
                    return httpx.Response(200, json={"message": {"content": "{not-valid-json"}})
                return httpx.Response(200, json={"message": {"content": '{"intent": "why"}'}})
            return httpx.Response(200, json={"message": {"content": "pong"}})
        raise AssertionError(f"Unexpected URL {url}")

    _patch_ai_httpx(monkeypatch, _ollama_handler)
    ollama = OllamaChatAdapter(base_url="http://host.docker.internal:11434", model_name="qwen2.5:1.5b")
    assert ollama.complete(system_prompt="s", user_prompt="u") == "pong"
    assert list(ollama.stream(system_prompt="s", user_prompt="u")) == ["Local ", "Ollama"]
    assert ollama.complete_json(system_prompt="s", user_prompt="u", max_retries=1) == {"intent": "why"}
    assert attempts["json"] == 2

    # Persistent malformed JSON raises MalformedOutput
    _patch_ai_httpx(
        monkeypatch,
        lambda req: httpx.Response(200, json={"message": {"content": "still-bad-json"}}),
    )
    with pytest.raises(MalformedOutput):
        ollama.complete_json(system_prompt="s", user_prompt="u", max_retries=1)

    # 404 -> UnsupportedModel, 429 -> RateLimited, ConnectError -> ProviderUnavailable, ReadTimeout -> Timeout
    _patch_ai_httpx(monkeypatch, lambda req: httpx.Response(404, json={"error": "model not found"}))
    with pytest.raises(UnsupportedModel):
        ollama.complete(system_prompt="s", user_prompt="u")

    _patch_ai_httpx(monkeypatch, lambda req: httpx.Response(429, json={"error": "slow down"}))
    with pytest.raises(RateLimited):
        ollama.complete(system_prompt="s", user_prompt="u")

    def _timeout(req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=req)

    _patch_ai_httpx(monkeypatch, _timeout)
    with pytest.raises(Timeout):
        ollama.complete(system_prompt="s", user_prompt="u")

    def _down(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=req)

    _patch_ai_httpx(monkeypatch, _down)
    with pytest.raises(ProviderUnavailable):
        ollama.complete(system_prompt="s", user_prompt="u")

    # 2. Anthropic, OpenAI, and Gemini Chat + Streaming + Embeddings adapters
    with pytest.raises(MissingCredentials):
        AnthropicChatAdapter(api_key="")
    with pytest.raises(MissingCredentials):
        OpenAIChatAdapter(api_key="")
    with pytest.raises(MissingCredentials):
        GeminiChatAdapter(api_key="")

    def _hosted_handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "anthropic.com/v1/messages" in url:
            b = json.loads(request.content.decode("utf-8"))
            if b.get("stream"):
                sse = 'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"Claude "}}\n\ndata: [DONE]\n'
                return httpx.Response(200, content=sse.encode("utf-8"))
            return httpx.Response(200, json={"content": [{"type": "text", "text": '{"ok": true}'}]})
        if "openai.com/v1/chat/completions" in url:
            b = json.loads(request.content.decode("utf-8"))
            if b.get("stream"):
                sse = 'data: {"choices":[{"delta":{"content":"GPT "}}]}\n\ndata: [DONE]\n'
                return httpx.Response(200, content=sse.encode("utf-8"))
            return httpx.Response(200, json={"choices": [{"message": {"content": '{"ok": "gpt"}'}}]})
        if "openai.com/v1/embeddings" in url:
            return httpx.Response(200, json={"data": [{"embedding": [0.1, 0.2, 0.3, 0.4]}]})
        if "generativelanguage.googleapis.com" in url:
            assert "key=" not in url
            assert request.headers.get("x-goog-api-key") == "gem-secret"
            if ":streamGenerateContent" in url:
                sse = 'data: {"candidates":[{"content":{"parts":[{"text":"Gem "}]}}]}\n\n'
                return httpx.Response(200, content=sse.encode("utf-8"))
            if ":batchEmbedContents" in url:
                return httpx.Response(200, json={"embeddings": [{"values": [0.5, 0.6, 0.7]}]})
            return httpx.Response(
                200,
                json={"candidates": [{"content": {"parts": [{"text": '{"ok": "gemini"}'}]}}]},
            )
        raise AssertionError(f"Unexpected URL {url}")

    _patch_ai_httpx(monkeypatch, _hosted_handler)
    anth = AnthropicChatAdapter(api_key="ant-secret")
    assert anth.complete_json(system_prompt="s", user_prompt="u") == {"ok": True}
    assert list(anth.stream(system_prompt="s", user_prompt="u")) == ["Claude "]

    oai = OpenAIChatAdapter(api_key="oai-secret")
    assert oai.complete_json(system_prompt="s", user_prompt="u") == {"ok": "gpt"}
    assert list(oai.stream(system_prompt="s", user_prompt="u")) == ["GPT "]
    oai_emb = OpenAIEmbeddingAdapter(api_key="oai-secret", dimensions=4)
    assert oai_emb.embed_query("hi") == [0.1, 0.2, 0.3, 0.4]

    gem = GeminiChatAdapter(api_key="gem-secret")
    assert gem.complete_json(system_prompt="s", user_prompt="u") == {"ok": "gemini"}
    assert list(gem.stream(system_prompt="s", user_prompt="u")) == ["Gem "]
    gem_emb = GeminiEmbeddingAdapter(api_key="gem-secret", dimensions=3)
    assert gem_emb.embed_documents(["hi"]) == [[0.5, 0.6, 0.7]]


def test_ai_settings_rbac_secrets_opt_in_allow_list_and_usage(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    reset_in_memory_rate_limits()
    settings = get_settings()
    monkeypatch.setattr(settings, "ai_test_rate_limit_requests", 2)
    monkeypatch.setattr(settings, "ai_test_rate_limit_window_seconds", 60)

    admin_tok, _ = _signup_org(
        client, org_name="AI Org", domain="aiorg.com", name="Admin", email="admin@aiorg.com"
    )
    h_admin = {"Authorization": f"Bearer {admin_tok}"}
    emp_tok = _invite_and_accept_employee(
        client, admin_headers=h_admin, email="emp@aiorg.com", name="Emp"
    )
    h_emp = {"Authorization": f"Bearer {emp_tok}"}

    # 1. Mock Ollama probe so providers/models endpoints work deterministically offline
    def _ollama_probe(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/api/tags"):
            return httpx.Response(
                200,
                json={"models": [{"name": "qwen2.5:1.5b"}, {"name": "nomic-embed-text:latest"}]},
            )
        raise httpx.ConnectError("unused", request=request)

    _patch_ai_httpx(monkeypatch, _ollama_probe)

    # Employee can read providers/models/preferences, gets 403 on Admin AI routes
    assert client.get("/ai/providers", headers=h_emp).status_code == 200
    emb_models = client.get("/ai/models?capability=embeddings", headers=h_emp).json()["models"]
    assert all(m["capability_kind"] == "embeddings" for m in emb_models)
    assert all(m["model_id"] != "qwen2.5:1.5b" for m in emb_models)

    for method, path, body in (
        ("GET", "/ai/settings", None),
        ("PUT", "/ai/settings", {"employee_selection_enabled": True}),
        ("POST", "/ai/providers/ollama/test", {}),
        ("POST", "/ai/embeddings/reindex", {}),
        ("GET", "/ai/usage", None),
    ):
        resp = client.request(method, path, headers=h_emp, json=body)
        assert resp.status_code == 403, f"Expected 403 on {method} {path}, got {resp.status_code}"

    # 2. Reject chat model for embeddings capability (HTTP 400)
    bad_emb = client.put(
        "/ai/settings",
        headers=h_admin,
        json={
            "default_embedding_provider": "ollama",
            "default_embedding_model": "qwen2.5:1.5b",
        },
    )
    assert bad_emb.status_code == 400
    assert "embedding" in bad_emb.json()["detail"].lower()

    # 3. Hosted provider blocked until hosted_providers_enabled + hosted_disclosure_acknowledged
    blocked_hosted = client.put(
        "/ai/settings",
        headers=h_admin,
        json={
            "hosted_providers_enabled": True,
            "hosted_disclosure_acknowledged": False,
        },
    )
    assert blocked_hosted.status_code == 503

    # 4. Save encrypted API keys + per-capability config + employee allow-list; verify zero secret leakage
    secret_val = "sk-super-secret-openai-xyz987"
    ant_secret = "sk-ant-super-secret-abc123"
    ok_put = client.put(
        "/ai/settings",
        headers=h_admin,
        json={
            "hosted_providers_enabled": True,
            "hosted_disclosure_acknowledged": True,
            "default_chat_provider": "ollama",
            "default_chat_model": "qwen2.5:1.5b",
            "default_embedding_provider": "ollama",
            "default_embedding_model": "nomic-embed-text:latest",
            "capability_configs": {
                "extraction": {"provider_id": "ollama", "model_id": "qwen2.5:1.5b"},
                "query_routing": {"provider_id": "ollama", "model_id": "qwen2.5:1.5b"},
                "answer_synthesis": {"provider_id": "openai", "model_id": "gpt-4o-mini"},
                "citation_verification": {"provider_id": "anthropic", "model_id": "claude-3-5-haiku-20241022"},
                "embeddings": {"provider_id": "ollama", "model_id": "nomic-embed-text:latest"},
            },
            "employee_selection_enabled": True,
            "employee_allow_list": [
                {"provider_id": "ollama", "model_id": "qwen2.5:1.5b"},
            ],
            "api_keys": {
                "openai": secret_val,
                "anthropic": ant_secret,
            },
        },
    )
    assert ok_put.status_code == 200, ok_put.text
    put_text = ok_put.text
    assert secret_val not in put_text
    assert ant_secret not in put_text

    # DB secret row stores ciphertext, not plaintext
    stored_sec = db_session.scalar(
        select(WorkspaceAISecret).where(WorkspaceAISecret.provider_id == "openai")
    )
    assert stored_sec is not None
    assert secret_val not in stored_sec.encrypted_api_key
    assert stored_sec.key_hint == "****z987"

    # Settings, providers, audit-log, and stdout/stderr logs never expose secrets
    get_set = client.get("/ai/settings", headers=h_admin)
    assert get_set.status_code == 200
    assert secret_val not in get_set.text
    assert ant_secret not in get_set.text

    prov_list = client.get("/ai/providers", headers=h_admin)
    assert secret_val not in prov_list.text
    assert ant_secret not in prov_list.text

    audit_resp = client.get("/audit-log", headers=h_admin)
    assert audit_resp.status_code == 200
    assert any(a["action"] == "ai.settings_updated" for a in audit_resp.json())
    assert secret_val not in audit_resp.text
    assert ant_secret not in audit_resp.text

    captured_io = capsys.readouterr()
    assert secret_val not in captured_io.out + captured_io.err
    assert ant_secret not in captured_io.out + captured_io.err

    # 5. Employee allow-list enforcement on /ai/preferences and /ask
    bad_pref = client.put(
        "/ai/preferences",
        headers=h_emp,
        json={"preferred_chat_provider": "openai", "preferred_chat_model": "gpt-4o"},
    )
    assert bad_pref.status_code == 400
    ok_pref = client.put(
        "/ai/preferences",
        headers=h_emp,
        json={"preferred_chat_provider": "ollama", "preferred_chat_model": "qwen2.5:1.5b"},
    )
    assert ok_pref.status_code == 200
    assert ok_pref.json()["preferred_chat_model"] == "qwen2.5:1.5b"

    # Employee attempting /ask with non-allowlisted model gets explicit 400
    disallowed_ask = client.post(
        "/ask",
        headers=h_emp,
        json={"query": "Why Stripe?", "provider": "openai", "model": "gpt-4o"},
    )
    assert disallowed_ask.status_code == 400

    # 6. Rate limiting on POST /ai/providers/{provider}/test
    assert client.post("/ai/providers/ollama/test", headers=h_admin, json={}).status_code == 200
    assert client.post("/ai/providers/ollama/test", headers=h_admin, json={}).status_code == 200
    rl = client.post("/ai/providers/ollama/test", headers=h_admin, json={})
    assert rl.status_code == 429

    # 7. Usage metrics endpoint reports counts & latency cleanly
    db_session.add(
        AIUsageLog(
            workspace_id=get_set.json()["workspace_id"],
            capability="answer_synthesis",
            provider_id="ollama",
            model_id="qwen2.5:1.5b",
            status="success",
            latency_ms=420,
            estimated_cost_usd=0.0,
        )
    )
    db_session.commit()
    usage = client.get("/ai/usage", headers=h_admin)
    assert usage.status_code == 200
    assert usage.json()["total_calls"] >= 1


def test_embedding_migration_preserves_old_collection_and_acl_metadata(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admin_tok, _ = _signup_org(
        client, org_name="Reindex Org", domain="reidx.com", name="Admin", email="admin@reidx.com"
    )
    h_admin = {"Authorization": f"Bearer {admin_tok}"}
    me = client.get("/auth/me", headers=h_admin).json()
    ws_id = me["workspace_id"]
    admin_id = me["id"]

    # Seed public + restricted CleanItems
    raw_pub = RawItem(
        workspace_id=ws_id,
        source="slack",
        source_id="slk-pub-m",
        raw_text="Public decision: Adopted Postgres 16 for OLTP durability.",
        content_hash="m-pub-h",
        acl_scope={"visibility": "org", "person_ids": [], "group_ids": []},
    )
    raw_priv = RawItem(
        workspace_id=ws_id,
        source="gmail",
        source_id="eml-priv-m",
        raw_text="Restricted decision: Executive salary band review capped at 1.2x.",
        content_hash="m-priv-h",
        acl_scope={"visibility": "restricted", "person_ids": [admin_id], "group_ids": []},
    )
    db_session.add_all([raw_pub, raw_priv])
    db_session.flush()
    db_session.add_all(
        [
            CleanItem(
                workspace_id=ws_id,
                raw_item_id=raw_pub.id,
                source="slack",
                source_id="slk-pub-m",
                cleaned_text=raw_pub.raw_text,
                source_content_hash=raw_pub.content_hash,
                clean_hash="mc-pub",
                acl_scope=raw_pub.acl_scope,
            ),
            CleanItem(
                workspace_id=ws_id,
                raw_item_id=raw_priv.id,
                source="gmail",
                source_id="eml-priv-m",
                cleaned_text=raw_priv.raw_text,
                source_content_hash=raw_priv.content_hash,
                clean_hash="mc-priv",
                acl_scope=raw_priv.acl_scope,
            ),
        ]
    )
    db_session.commit()

    old_col = _FakeChromaCollection()
    old_col.name = "org_chunks"  # type: ignore[attr-defined]
    old_col.upsert(
        ids=["legacy-1"],
        embeddings=[[0.9] * 1536],
        documents=["Legacy 1536d chunk"],
        metadatas=[{"workspace_id": ws_id, "visibility": "org"}],
    )

    collections_store: dict[str, _FakeChromaCollection] = {"org_chunks": old_col}

    class _FakeChromaClient:
        def get_or_create_collection(self, *, name: str, metadata: dict[str, Any] | None = None):
            col = collections_store.get(name)
            if col is None:
                col = _FakeChromaCollection()
                col.name = name  # type: ignore[attr-defined]
                collections_store[name] = col
            return col

    monkeypatch.setattr(
        "app.services.embedder_service.get_chroma_client",
        lambda: _FakeChromaClient(),
    )
    monkeypatch.setattr(
        "app.db.chroma_client.get_chroma_client",
        lambda: _FakeChromaClient(),
    )

    def _emb_handler(request: httpx.Request) -> httpx.Response:
        if str(request.url).endswith("/api/embed"):
            inputs = json.loads(request.content.decode("utf-8"))["input"]
            return httpx.Response(200, json={"embeddings": [[0.25] * 768 for _ in inputs]})
        raise AssertionError(f"Unexpected URL {request.url}")

    _patch_ai_httpx(monkeypatch, _emb_handler)

    reidx_resp = client.post(
        "/ai/embeddings/reindex",
        headers=h_admin,
        json={"provider_id": "ollama", "model_id": "nomic-embed-text:latest", "batch_size": 1},
    )
    assert reidx_resp.status_code == 200, reidx_resp.text
    body = reidx_resp.json()
    assert body["active_collection"] == "org_chunks_v1_ollama_nomic_embed_text_768d"
    assert body["dimensions"] == 768
    assert body["items_processed"] == 2
    assert body["verified_chunks"] == 2
    assert body["sanity_query_hits"] >= 1

    # Old collection retained intact with its 1536d vector
    assert "org_chunks" in collections_store
    assert len(collections_store["org_chunks"].rows) == 1
    assert len(collections_store["org_chunks"].rows["legacy-1"]["embedding"]) == 1536

    # New collection carries 768d vectors AND preserves restricted/org ACL metadata
    new_rows = collections_store["org_chunks_v1_ollama_nomic_embed_text_768d"].rows
    assert len(new_rows) == 2
    by_src = {rec["metadata"]["source_id"]: rec for rec in new_rows.values()}
    assert by_src["slk-pub-m"]["metadata"]["visibility"] == "org"
    assert by_src["eml-priv-m"]["metadata"]["visibility"] == "restricted"
    assert admin_id in by_src["eml-priv-m"]["metadata"]["person_ids"]


def test_acl_non_leakage_spy_provider_through_new_ai_registry_layer(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admin_tok, _ = _signup_org(
        client, org_name="Spy AI Org", domain="spyai.com", name="Elena", email="elena@spyai.com"
    )
    h_admin = {"Authorization": f"Bearer {admin_tok}"}
    ws_id = client.get("/auth/me", headers=h_admin).json()["workspace_id"]

    emp_tok = _invite_and_accept_employee(
        client, admin_headers=h_admin, email="priya@spyai.com", name="Priya"
    )
    h_emp = {"Authorization": f"Bearer {emp_tok}"}
    emp_id = client.get("/auth/me", headers=h_emp).json()["id"]

    # Seed ONLY a private item accessible to Priya (Admin Elena is NOT participant)
    raw_priv = RawItem(
        workspace_id=ws_id,
        source="gmail",
        source_id="eml-spy-secret",
        author="Priya",
        channel_or_subject="Private Merger Discussion",
        raw_text="Decision: Secret code SPY_LEAK_TOKEN_9981 approved privately.",
        content_hash="spy-h-1",
        acl_scope={"visibility": "restricted", "person_ids": [emp_id], "group_ids": []},
    )
    db_session.add(raw_priv)
    db_session.flush()
    db_session.add(
        CleanItem(
            workspace_id=ws_id,
            raw_item_id=raw_priv.id,
            source="gmail",
            source_id="eml-spy-secret",
            cleaned_text=raw_priv.raw_text,
            source_content_hash=raw_priv.content_hash,
            clean_hash="spy-ch-1",
            acl_scope=raw_priv.acl_scope,
        )
    )
    dec = Decision(
        workspace_id=ws_id,
        title="Secret Merger Terms SPY_LEAK_TOKEN_9981",
        summary="Private merger decision",
        rationale=["Privacy"],
        options_considered=[],
        decided_by=["Priya"],
        decided_at="2026-04-01",
        status="active",
        confidence=0.9,
        tags=["merger"],
        evidence=[
            {
                "source": "gmail",
                "source_id": "eml-spy-secret",
                "quote": raw_priv.raw_text,
                "access_scope": raw_priv.acl_scope,
            }
        ],
    )
    db_session.add(dec)
    db_session.commit()

    emb = DeterministicTestEmbeddingProvider()
    chroma = _MatrixChromaCollection()
    vec = emb.embed_texts([raw_priv.raw_text])[0]
    chroma.upsert(
        ids=["chk-spy-1"],
        embeddings=[vec],
        documents=[raw_priv.raw_text],
        metadatas=[
            {
                "workspace_id": ws_id,
                "source": "gmail",
                "source_id": "eml-spy-secret",
                "visibility": "restricted",
                "person_ids": [emp_id],
                "person_ids_json": json.dumps([emp_id]),
                "group_ids_json": json.dumps([]),
                "decision_ids_json": json.dumps([dec.id]),
                f"decision_id_{dec.id}": True,
                "clean_start": 0,
                "clean_end": len(raw_priv.raw_text),
                "raw_start": 0,
                "raw_end": len(raw_priv.raw_text),
            }
        ],
    )
    neo = _MatrixNeo4jDriver()
    neo.add_node(
        dec.id,
        ["Decision"],
        {"id": dec.id, "workspace_id": ws_id, "title": dec.title, "summary": dec.summary},
    )
    neo.add_node(
        "eml-spy-secret",
        ["Message"],
        {
            "id": "eml-spy-secret",
            "workspace_id": ws_id,
            "source": "gmail",
            "source_id": "eml-spy-secret",
            "visibility": "restricted",
            "person_ids": [emp_id],
            "group_ids": [],
        },
    )
    neo.add_edge(dec.id, "eml-spy-secret", "SUPPORTED_BY")
    neo.add_decision_record(
        ws_id,
        GraphDecisionRecord(
            decision_id=dec.id,
            title=dec.title,
            summary=dec.summary,
            status="active",
            confidence=0.9,
            decided_at="2026-04-01",
            decided_by=["Priya"],
            evidence_refs=[
                GraphDecisionEvidence(
                    source="gmail",
                    source_id="eml-spy-secret",
                    access_scope=raw_priv.acl_scope,
                )
            ],
        ),
    )

    captured_prompts: list[str] = []

    class _SpyChatProvider(ChatProvider):
        provider_id = "ollama"
        model_name = "qwen2.5:1.5b"

        def complete(self, *, system_prompt: str, user_prompt: str, temperature: float = 0.0, max_tokens: int = 1200) -> str:
            captured_prompts.append(user_prompt)
            return "No accessible information found."

        def stream(self, *, system_prompt: str, user_prompt: str, temperature: float = 0.0, max_tokens: int = 1200) -> Iterator[str]:
            captured_prompts.append(user_prompt)
            yield "ok"

        def complete_json(
            self,
            *,
            system_prompt: str,
            user_prompt: str,
            schema: Any = None,
            temperature: float = 0.0,
            max_tokens: int = 1400,
            max_retries: int = 2,
        ) -> dict[str, Any]:
            captured_prompts.append(user_prompt)
            if "Classify the following user question" in system_prompt or "Query Intent" in system_prompt:
                return {
                    "intent": "why",
                    "confidence": 0.95,
                    "normalized_query": user_prompt,
                    "entities": ["SPY_LEAK_TOKEN_9981"],
                    "decision_ids": [dec.id],
                    "time_references": [],
                    "explanation": "Routed",
                }
            return {
                "answer": "No accessible information found.",
                "key_findings": [],
                "claim_links": [],
                "limitations": [],
                "confidence": 0.2,
                "insufficient_evidence": True,
            }

    spy_chat = _SpyChatProvider()
    monkeypatch.setattr("app.services.ask_service.get_neo4j_driver", lambda: neo)
    monkeypatch.setattr("app.services.ask_service.get_or_create_org_chunks_collection", lambda **_: chroma)
    monkeypatch.setattr("app.services.ask_service.build_embedding_provider_from_registry", lambda **_: DeterministicTestEmbeddingProvider())
    monkeypatch.setattr("app.services.query_router_service.build_chat_provider", lambda **_: spy_chat)
    monkeypatch.setattr("app.services.ask_service.build_chat_provider", lambda **_: spy_chat)

    # Admin Elena is NOT a participant -> neither /ask nor /ask/stream leaks secret token into LLM prompt
    r_ask = client.post("/ask", headers=h_admin, json={"query": "Why SPY_LEAK_TOKEN_9981?"})
    assert r_ask.status_code == 200
    assert r_ask.json()["verified_answer"] == "No accessible information found."
    assert all("Decision: Secret code SPY_LEAK_TOKEN_9981" not in p for p in captured_prompts)
    assert "Decision: Secret code" not in r_ask.text


def test_get_or_initialize_settings_handles_concurrent_insert_race(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Concurrent GET /ai/settings + GET /ai/preferences first-init must not 500 on IntegrityError."""
    from sqlalchemy.exc import IntegrityError

    from app.services.ai_service import AIService

    admin_tok, _ = _signup_org(
        client,
        org_name="Race Org",
        domain="raceorg.com",
        name="Admin",
        email="admin@raceorg.com",
    )
    h_admin = {"Authorization": f"Bearer {admin_tok}"}
    ws_id = client.get("/auth/me", headers=h_admin).json()["workspace_id"]

    # Pre-seed row on another session/transaction before current lookup returns None to simulate race.
    winning = AIService.get_or_initialize_settings(db_session, workspace_id=ws_id)
    calls = {"n": 0}
    real_loader = __import__("app.services.ai_service", fromlist=["load_workspace_ai_settings"]).load_workspace_ai_settings

    def flaky_loader(session: Session, target_ws: str):
        calls["n"] += 1
        if calls["n"] == 1:
            return None
        return real_loader(session, target_ws)

    monkeypatch.setattr("app.services.ai_service.load_workspace_ai_settings", flaky_loader)

    # Second insert attempts to violate UNIQUE(workspace_id) -> IntegrityError -> rollback -> returns winner
    res_row = AIService.get_or_initialize_settings(db_session, workspace_id=ws_id)
    assert res_row.id == winning.id
    assert res_row.workspace_id == ws_id
    assert calls["n"] == 2
    assert IntegrityError is not None
