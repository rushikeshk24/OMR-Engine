from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.chroma_client import get_or_create_org_chunks_collection
from app.db.neo4j_client import ensure_neo4j_constraints
from app.db.postgres import get_session_factory
from app.routers import (
    ai,
    ask,
    auth,
    classification,
    cleaning,
    decisions,
    embedding,
    extraction,
    graph,
    health,
    identities,
    impact,
    ingestion,
    linking,
    members,
    pipeline,
    query_router,
    sources,
    workspaces,
)
from app.services.rbac import seed_roles

logger = structlog.get_logger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Ensure foundational Neo4j constraints, ChromaDB collection, and RBAC roles on startup."""
    try:
        ensure_neo4j_constraints()
    except Exception as exc:
        logger.warning("neo4j_startup_init_skipped", error=str(exc))

    try:
        get_or_create_org_chunks_collection()
    except Exception as exc:
        logger.warning("chroma_startup_init_skipped", error=str(exc))

    try:
        with get_session_factory()() as db:
            seed_roles(db)
    except Exception as exc:
        logger.warning("postgres_role_seed_skipped", error=str(exc))

    yield


def create_app() -> FastAPI:
    """Create and configure the OrgMind FastAPI application."""
    settings = get_settings()
    configure_logging(debug=settings.debug)

    app = FastAPI(
        title="OrgMind API",
        version="0.1.0",
        description="OrgMind — Organizational Memory & Reasoning Engine Backend",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(members.router)
    app.include_router(identities.router)
    app.include_router(workspaces.router)
    app.include_router(ingestion.router)
    app.include_router(sources.router)
    app.include_router(cleaning.router)
    app.include_router(classification.router)
    app.include_router(extraction.router)
    app.include_router(linking.router)
    app.include_router(decisions.router)
    app.include_router(graph.router)
    app.include_router(embedding.router)
    app.include_router(pipeline.router)
    app.include_router(query_router.router)
    app.include_router(ask.router)
    app.include_router(impact.router)
    app.include_router(ai.router)

    return app


app = create_app()
