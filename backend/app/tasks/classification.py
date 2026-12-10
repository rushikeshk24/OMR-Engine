from typing import Any

from app.db.postgres import get_session_factory
from app.services.classifier_service import ClassifierService
from app.worker import celery_app


@celery_app.task(
    name="orgmind.classification.classify_clean_items",
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    max_retries=3,
)
def classify_clean_items_task(
    self,
    *,
    workspace_id: str,
    clean_item_ids: list[str] | None = None,
    limit: int = 100,
    force: bool = False,
    relevance_threshold: float | None = None,
    classifier_version: str | None = None,
    actor_user_id: str | None = None,
) -> dict[str, Any]:
    """Run Classifier Agent over workspace CleanItems."""
    with get_session_factory()() as db:
        summary = ClassifierService.classify_workspace_batch(
            db,
            workspace_id=workspace_id,
            clean_item_ids=clean_item_ids,
            limit=limit,
            force=force,
            relevance_threshold=relevance_threshold,
            classifier_version=classifier_version,
            actor_user_id=actor_user_id,
        )
    return summary.model_dump()
