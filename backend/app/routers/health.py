from fastapi import APIRouter

from app.core.config import get_settings
from app.db.chroma_client import check_chroma_health
from app.db.neo4j_client import check_neo4j_health
from app.db.postgres import check_postgres_health
from app.db.redis_client import check_redis_health
from app.schemas.auth import DependencyStatus, HealthResponse

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
def health_check() -> HealthResponse:
    """Report readiness across PostgreSQL, Redis, Neo4j, and ChromaDB."""
    settings = get_settings()
    pg_ok, pg_err = check_postgres_health()
    redis_ok, redis_err = check_redis_health()
    neo4j_ok, neo4j_err = check_neo4j_health()
    chroma_ok, chroma_err = check_chroma_health()

    services = {
        "postgres": DependencyStatus(ok=pg_ok, error=pg_err),
        "redis": DependencyStatus(ok=redis_ok, error=redis_err),
        "neo4j": DependencyStatus(ok=neo4j_ok, error=neo4j_err),
        "chromadb": DependencyStatus(ok=chroma_ok, error=chroma_err),
    }
    overall = "ok" if all(s.ok for s in services.values()) else "degraded"
    return HealthResponse(
        status=overall,
        app=settings.app_name,
        environment=settings.app_env,
        services=services,
    )
