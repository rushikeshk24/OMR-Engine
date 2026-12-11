from pathlib import Path
from unittest.mock import MagicMock

import yaml
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.db.chroma_client import get_or_create_org_chunks_collection
from app.db.neo4j_client import NEO4J_NODE_LABELS, ensure_neo4j_constraints
from app.worker import ping

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_health_endpoint_reports_all_four_stores(client: TestClient, monkeypatch) -> None:
    monkeypatch.setattr("app.routers.health.check_postgres_health", lambda: (True, None))
    monkeypatch.setattr("app.routers.health.check_redis_health", lambda: (True, None))
    monkeypatch.setattr("app.routers.health.check_neo4j_health", lambda: (True, None))
    monkeypatch.setattr("app.routers.health.check_chroma_health", lambda: (True, None))

    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert set(body["services"].keys()) == {"postgres", "redis", "neo4j", "chromadb"}


def test_neo4j_constraints_cover_all_spec_labels() -> None:
    mock_session = MagicMock()
    mock_driver = MagicMock()
    mock_driver.session.return_value.__enter__.return_value = mock_session

    statements = ensure_neo4j_constraints(driver=mock_driver)
    assert len(statements) == len(NEO4J_NODE_LABELS)
    assert mock_session.run.call_count == len(NEO4J_NODE_LABELS)


def test_chroma_org_chunks_collection_helper(monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "chroma_collection", "org_chunks")
    monkeypatch.setattr(get_settings(), "embedding_provider", "openai")
    monkeypatch.setattr(get_settings(), "embedding_dimensions", 1536)
    mock_client = MagicMock()
    mock_collection = MagicMock()
    mock_client.get_or_create_collection.return_value = mock_collection

    result = get_or_create_org_chunks_collection(client=mock_client)
    assert result is mock_collection
    mock_client.get_or_create_collection.assert_called_once()
    assert mock_client.get_or_create_collection.call_args.kwargs["name"] == "org_chunks"


def test_celery_ping_task() -> None:
    assert ping.run() == "pong"


def test_docker_compose_defines_required_services() -> None:
    compose_path = REPO_ROOT / "infra" / "docker-compose.yml"
    data = yaml.safe_load(compose_path.read_text(encoding="utf-8"))
    assert {"postgres", "redis", "neo4j", "chromadb", "api", "worker"}.issubset(
        set(data["services"].keys())
    )
