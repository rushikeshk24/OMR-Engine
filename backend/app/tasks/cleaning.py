from typing import Any

from app.db.postgres import get_session_factory
from app.services.cleaner_service import CleanerService
from app.worker import celery_app


@celery_app.task(
    name="orgmind.cleaning.clean_raw_items",
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    max_retries=3,
)
def clean_raw_items_task(
    self,
    *,
    workspace_id: str,
    raw_item_ids: list[str] | None = None,
    limit: int = 100,
    force: bool = False,
    actor_user_id: str | None = None,
) -> dict[str, Any]:
    """Run Cleaner & PII Redaction Agent over workspace RawItems."""
    with get_session_factory()() as db:
        result = CleanerService.clean_workspace_batch(
            db,
            workspace_id=workspace_id,
            raw_item_ids=raw_item_ids,
            limit=limit,
            force=force,
            actor_user_id=actor_user_id,
        )
    return result.model_dump()
