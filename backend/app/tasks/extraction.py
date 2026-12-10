from typing import Any

from app.db.postgres import get_session_factory
from app.services.extractor_service import ExtractorService
from app.worker import celery_app


@celery_app.task(
    name="orgmind.extraction.extract_decision_candidates",
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    max_retries=3,
)
def extract_decision_candidates_task(
    self,
    *,
    workspace_id: str,
    clean_item_ids: list[str] | None = None,
    limit: int = 50,
    force: bool = False,
    extractor_version: str | None = None,
    model_name: str | None = None,
    actor_user_id: str | None = None,
) -> dict[str, Any]:
    """Run Extractor Agent over decision-relevant workspace CleanItems."""
    with get_session_factory()() as db:
        summary = ExtractorService.extract_workspace_batch(
            db,
            workspace_id=workspace_id,
            clean_item_ids=clean_item_ids,
            limit=limit,
            force=force,
            extractor_version=extractor_version,
            model_name=model_name,
            actor_user_id=actor_user_id,
        )
    return summary.model_dump()
