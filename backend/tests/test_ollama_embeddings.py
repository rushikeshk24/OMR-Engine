import json
from typing import Any
from unittest.mock import MagicMock

import httpx
import pytest
from agents.embedder import (
    ChromaVectorRepository,
    EmbedderConfig,
    EmbeddingCredentialsError,
    EmbeddingDimensionError,
    EmbeddingProviderError,
    OllamaEmbeddingProvider,
)
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.chroma_client import (
    get_or_create_org_chunks_collection,
    resolve_chroma_collection_name,
    resolve_embedding_target,
)
from app.models.ingestion import CleanItem, RawItem
from app.services.embedder_service import (
    EmbedderService,
    build_default_embedding_provider,
)

_ORIG_HTTPX_CLIENT = httpx.Client


def _login(client: TestClient, email: str, password: str) -> str:
    resp = client.post("/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


def _patch_embedder_httpx(monkeypatch: pytest.MonkeyPatch, handler: Any) -> None:
    transport = httpx.MockTransport(handler)

    def _mock_client(*args: Any, **kwargs: Any) -> httpx.Client:
        kwargs["transport"] = transport
        return _ORIG_HTTPX_CLIENT(*args, **kwargs)

    monkeypatch.setattr("agents.embedder.embedding_provider.httpx.Client", _mock_client)
    monkeypatch.setattr("agents.embedder.embedding_provider.time.sleep", lambda *_: None)


def test_ollama_embedding_provider_batch_success_and_retries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attempts = {"count": 0}
    captured: dict[str, Any] = {}

    def _handler(request: httpx.Request) -> httpx.Response:
        attempts["count"] += 1
        captured["url"] = str(request.url)
        captured["body"] = json.loads(request.content.decode("utf-8"))
        if attempts["count"] == 1:
            return httpx.Response(503, json={"error": "model loading"})
        return httpx.Response(
            200,
            json={
                "model": "nomic-embed-text:latest",
                "embeddings": [
                    [0.01 * (i % 5) for i in range(768)],
                    [0.02 * ((i + 1) % 5) for i in range(768)],
                ],
            },
        )

    _patch_embedder_httpx(monkeypatch, _handler)
    provider = OllamaEmbeddingProvider(
        base_url="http://host.docker.internal:11434/",
        model_name="nomic-embed-text:latest",
        dimensions=768,
        max_retries=2,
        retry_base_delay_seconds=0.0,
    )

    assert provider.embed_texts([]) == []

    vectors = provider.embed_texts(["Stripe decision", "PostgreSQL decision"])
    assert attempts["count"] == 2
    assert captured["url"] == "http://host.docker.internal:11434/api/embed"
    assert captured["body"] == {
        "model": "nomic-embed-text:latest",
        "input": ["Stripe decision", "PostgreSQL decision"],
    }
    assert len(vectors) == 2
    assert len(vectors[0]) == 768
    assert len(vectors[1]) == 768


def test_ollama_embedding_provider_errors_malformed_and_dimension_mismatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(EmbeddingCredentialsError, match="OLLAMA_BASE_URL"):
        OllamaEmbeddingProvider(base_url="").embed_texts(["hello"])

    # 1. Dimension mismatch (1536 instead of expected 768)
    _patch_embedder_httpx(
        monkeypatch,
        lambda req: httpx.Response(200, json={"embeddings": [[0.1] * 1536]}),
    )
    provider = OllamaEmbeddingProvider(dimensions=768, max_retries=1)
    with pytest.raises(EmbeddingDimensionError, match="dimension 1536, expected 768"):
        provider.embed_texts(["hello"])

    # 2. Vector count mismatch (asked for 2, received 1)
    _patch_embedder_httpx(
        monkeypatch,
        lambda req: httpx.Response(200, json={"embeddings": [[0.1] * 768]}),
    )
    with pytest.raises(EmbeddingProviderError, match="Expected 2 embedding vectors, received 1"):
        provider.embed_texts(["first", "second"])

    # 3. Non-numeric / boolean vector values
    bad_vec = [True] + [0.1] * 767
    _patch_embedder_httpx(
        monkeypatch,
        lambda req: httpx.Response(200, json={"embeddings": [bad_vec]}),
    )
    with pytest.raises(EmbeddingProviderError, match="must be numeric"):
        provider.embed_texts(["hello"])

    _patch_embedder_httpx(
        monkeypatch,
        lambda req: httpx.Response(200, json={"embeddings": [["not-a-float"] + [0.1] * 767]}),
    )
    with pytest.raises(EmbeddingProviderError, match="must be numeric"):
        provider.embed_texts(["hello"])

    # 4. Malformed HTTP JSON & missing 'embeddings' key
    _patch_embedder_httpx(monkeypatch, lambda req: httpx.Response(200, text="<html>oops</html>"))
    with pytest.raises(EmbeddingProviderError, match="malformed JSON"):
        provider.embed_texts(["hello"])

    _patch_embedder_httpx(monkeypatch, lambda req: httpx.Response(200, json={"model": "x"}))
    with pytest.raises(EmbeddingProviderError, match="missing required 'embeddings'"):
        provider.embed_texts(["hello"])

    # 5. HTTP 404 missing model & network timeout
    _patch_embedder_httpx(
        monkeypatch, lambda req: httpx.Response(404, json={"error": "model not found"})
    )
    with pytest.raises(EmbeddingProviderError, match="404"):
        provider.embed_texts(["hello"])

    def _timeout(req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=req)

    _patch_embedder_httpx(monkeypatch, _timeout)
    with pytest.raises(EmbeddingProviderError, match="failed at"):
        provider.embed_texts(["hello"])


def test_versioned_collection_isolation_factory_and_safe_reindexing(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "ollama_base_url", "http://host.docker.internal:11434")
    monkeypatch.setattr(settings, "ollama_embedding_model", "nomic-embed-text:latest")
    monkeypatch.setattr(settings, "ollama_embedding_dimensions", 768)
    monkeypatch.setattr(settings, "chroma_collection", "org_chunks")
    monkeypatch.setattr(settings, "chroma_collection_version", "v1")

    # OpenAI 1536d preserves original `org_chunks`
    monkeypatch.setattr(settings, "embedding_provider", "openai")
    monkeypatch.setattr(settings, "embedding_model", "text-embedding-3-small")
    monkeypatch.setattr(settings, "embedding_dimensions", 1536)
    assert resolve_chroma_collection_name(settings) == "org_chunks"

    # Switching to Ollama resolves 768d + nomic-embed-text even if EMBEDDING_MODEL still had OpenAI default
    monkeypatch.setattr(settings, "embedding_provider", "ollama")
    prov_name, model_name, dims = resolve_embedding_target(settings)
    assert (prov_name, model_name, dims) == ("ollama", "nomic-embed-text:latest", 768)

    col_name = resolve_chroma_collection_name(settings)
    assert col_name == "org_chunks_v1_ollama_nomic_embed_text_768d"
    assert col_name != "org_chunks"

    built_provider = build_default_embedding_provider()
    assert isinstance(built_provider, OllamaEmbeddingProvider)
    assert built_provider.model_name == "nomic-embed-text:latest"
    assert built_provider.dimensions == 768

    mock_chroma = MagicMock()
    get_or_create_org_chunks_collection(client=mock_chroma)
    mock_chroma.get_or_create_collection.assert_called_once()
    call_kwargs = mock_chroma.get_or_create_collection.call_args.kwargs
    assert call_kwargs["name"] == "org_chunks_v1_ollama_nomic_embed_text_768d"
    assert call_kwargs["metadata"]["embedding_dimensions"] == 768
    assert call_kwargs["metadata"]["embedding_model"] == "nomic-embed-text:latest"

    # Safe paginated re-indexing from existing PostgreSQL CleanItems into separate 768d collection
    tok = _login(client, "elena@acmecorp.com", "StrongAdminPassword!1")
    ws_id = client.get("/auth/me", headers={"Authorization": f"Bearer {tok}"}).json()["workspace_id"]
    for idx in range(3):
        raw = RawItem(
            workspace_id=ws_id,
            source="gmail",
            source_id=f"gmail-reidx-{idx}",
            raw_text=f"Email {idx}: Approved PostgreSQL migration plan phase {idx}.",
            content_hash=f"reidx-raw-h-{idx}",
        )
        db_session.add(raw)
        db_session.flush()
        db_session.add(
            CleanItem(
                workspace_id=ws_id,
                raw_item_id=raw.id,
                source="gmail",
                source_id=f"gmail-reidx-{idx}",
                cleaned_text=f"Email {idx}: Approved PostgreSQL migration plan phase {idx}.",
                source_content_hash=raw.content_hash,
                clean_hash=f"reidx-clean-h-{idx}",
            )
        )
    db_session.commit()

    from tests.test_embedder_agent import _FakeChromaCollection

    fake_new_col = _FakeChromaCollection()
    fake_new_col.name = col_name  # type: ignore[attr-defined]
    monkeypatch.setattr(
        "app.services.embedder_service.get_or_create_org_chunks_collection",
        lambda: fake_new_col,
    )
    _patch_embedder_httpx(
        monkeypatch,
        lambda req: httpx.Response(
            200,
            json={
                "embeddings": [
                    [0.05] * 768 for _ in json.loads(req.content.decode("utf-8"))["input"]
                ]
            },
        ),
    )

    reidx_res = EmbedderService.reindex_workspace(
        db_session, workspace_id=ws_id, batch_size=2
    )
    assert reidx_res.items_processed == 3
    assert reidx_res.chunks_upserted == 3
    assert reidx_res.embedding_model == "nomic-embed-text:latest"

    reidx_again = EmbedderService.reindex_workspace(
        db_session, workspace_id=ws_id, batch_size=2, force=True
    )
    assert reidx_again.items_updated == 3
    assert reidx_again.chunks_upserted == 3

    stats = EmbedderService.get_stats(workspace_id=ws_id, collection=fake_new_col)
    assert stats.collection_name == col_name
    assert stats.total_chunks == 3

    # Verify ChromaVectorRepository query works with 768d Ollama vector against new collection
    repo = ChromaVectorRepository(
        collection=fake_new_col,
        config=EmbedderConfig(
            embedding_provider="ollama",
            embedding_model="nomic-embed-text:latest",
            embedding_dimensions=768,
        ),
    )
    hits = repo.query_chunks(workspace_id=ws_id, query_embedding=[0.05] * 768, n_results=5)
    assert len(hits) == 3

    # /agents/status reports embedder configured + available without OPENAI_API_KEY
    monkeypatch.setattr(settings, "openai_api_key", "")
    monkeypatch.setattr("app.services.orchestrator_service.check_neo4j_health", lambda: (True, None))
    monkeypatch.setattr("app.services.orchestrator_service.check_chroma_health", lambda: (True, None))
    monkeypatch.setattr(
        "app.services.orchestrator_service.celery_app.control.ping",
        lambda **_: [{"celery@worker": {"ok": "pong"}}],
    )
    monkeypatch.setattr(
        "app.services.orchestrator_service.check_ollama_health",
        lambda **_: (True, None),
    )
    st_resp = client.get("/agents/status", headers={"Authorization": f"Bearer {tok}"})
    assert st_resp.status_code == 200
    by_id = {a["id"]: a for a in st_resp.json()["agents"]}
    assert by_id["embedder"]["config_status"] == "configured"
    assert by_id["embedder"]["availability"] == "available"
