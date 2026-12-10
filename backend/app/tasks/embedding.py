from typing import Any

from app.db.postgres import get_session_factory
from app.services.embedder_service import (
    EmbedderService,
    EmbeddingCredentialsError,
    EmbeddingDimensionError,
)
from app.worker import celery_app


@celery_app.task(
    name="orgmind.embedding.embed_clean_items",
    bind=True,
    autoretry_for=(Exception,),
    dont_autoretry_for=(EmbeddingCredentialsError, EmbeddingDimensionError),
    retry_backoff=True,
    max_retries=3,
)
def embed_clean_items_task(
    self,
    *,
    workspace_id: str,
    clean_item_ids: list[str] | None = None,
    limit: int = 100,
    force: bool = False,
    chunk_target_tokens: int | None = None,
    chunk_overlap_tokens: int | None = None,
    actor_user_id: str | None = None,
) -> dict[str, Any]:
    """Chunk, embed, and upsert CleanItems into ChromaDB `org_chunks`."""
    with get_session_factory()() as db:
        summary = EmbedderService.embed_workspace(
            db,
            workspace_id=workspace_id,
            clean_item_ids=clean_item_ids,
            limit=limit,
            force=force,
            chunk_target_tokens=chunk_target_tokens,
            chunk_overlap_tokens=chunk_overlap_tokens,
            actor_user_id=actor_user_id,
        )
    return summary.model_dump()
