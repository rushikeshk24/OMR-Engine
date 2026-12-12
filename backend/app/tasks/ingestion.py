import sys
from pathlib import Path
from typing import Any

import httpx

from app.db.postgres import get_session_factory
from app.schemas.ingestion import RawItemIngest
from app.services.collector import CollectorService
from app.services.sources import SourceService
from app.worker import celery_app


def _import_synthetic_generator():
    try:
        from data.synthetic_generator import generate_synthetic_items

        return generate_synthetic_items
    except ModuleNotFoundError:
        repo_root = Path(__file__).resolve().parents[3]
        if str(repo_root) not in sys.path:
            sys.path.insert(0, str(repo_root))
        from data.synthetic_generator import generate_synthetic_items

        return generate_synthetic_items


@celery_app.task(
    name="orgmind.ingestion.collect_batch",
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    max_retries=3,
)
def collect_batch_task(
    self,
    *,
    workspace_id: str,
    items: list[dict[str, Any]],
    connection_id: str | None = None,
    actor_user_id: str | None = None,
) -> dict[str, Any]:
    """Validate and persist a batch of normalized items to `raw_items` via CollectorService."""
    validated = [RawItemIngest.model_validate(item) for item in items]
    with get_session_factory()() as db:
        result = CollectorService.ingest_batch(
            db,
            workspace_id=workspace_id,
            items=validated,
            connection_id=connection_id,
            actor_user_id=actor_user_id,
        )
    return result.model_dump()


@celery_app.task(
    name="orgmind.ingestion.ingest_synthetic_dataset",
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    max_retries=3,
)
def ingest_synthetic_dataset_task(
    self,
    *,
    workspace_id: str,
    count: int = 12,
    seed: int = 42,
    include_restricted: bool = False,
    connection_id: str | None = None,
    actor_user_id: str | None = None,
) -> dict[str, Any]:
    """Generate synthetic source records and ingest them through CollectorService."""
    generate_synthetic_items = _import_synthetic_generator()
    raw_records = generate_synthetic_items(
        count=count, seed=seed, include_restricted=include_restricted
    )
    validated = [RawItemIngest.model_validate(item) for item in raw_records]
    with get_session_factory()() as db:
        result = CollectorService.ingest_batch(
            db,
            workspace_id=workspace_id,
            items=validated,
            connection_id=connection_id,
            actor_user_id=actor_user_id,
        )
    return result.model_dump()


@celery_app.task(
    name="orgmind.ingestion.sync_source",
    bind=True,
    autoretry_for=(httpx.HTTPError, ConnectionError, TimeoutError),
    retry_backoff=True,
    max_retries=3,
)
def sync_source_task(
    self,
    *,
    workspace_id: str,
    connection_id: str,
    incremental: bool = True,
    actor_user_id: str | None = None,
) -> dict[str, Any]:
    """Execute initial or incremental source sync and ingest records via CollectorService."""
    with get_session_factory()() as db:
        conn, sync_state, ingested_count = SourceService.execute_sync(
            db,
            workspace_id=workspace_id,
            connection_id=connection_id,
            incremental=incremental,
            actor_user_id=actor_user_id,
        )
    return {
        "connection_id": conn.id,
        "workspace_id": workspace_id,
        "status": sync_state.status,
        "sync_mode": sync_state.sync_mode,
        "items_ingested": ingested_count,
        "cursor": sync_state.cursor,
    }
