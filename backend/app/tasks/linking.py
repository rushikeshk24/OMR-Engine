from typing import Any

from app.db.postgres import get_session_factory
from app.services.linker_service import LinkerService
from app.worker import celery_app


@celery_app.task(
    name="orgmind.linking.link_decision_candidates",
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    max_retries=3,
)
def link_decision_candidates_task(
    self,
    *,
    workspace_id: str,
    candidate_ids: list[str] | None = None,
    force: bool = False,
    linker_version: str | None = None,
    duplicate_merge_threshold: float | None = None,
    uncertain_lower_threshold: float | None = None,
    related_threshold: float | None = None,
    time_window_days: int | None = None,
    actor_user_id: str | None = None,
) -> dict[str, Any]:
    """Run Reasoning Linker Agent over extracted workspace DecisionCandidates."""
    with get_session_factory()() as db:
        summary = LinkerService.link_workspace(
            db,
            workspace_id=workspace_id,
            candidate_ids=candidate_ids,
            force=force,
            linker_version=linker_version,
            duplicate_merge_threshold=duplicate_merge_threshold,
            uncertain_lower_threshold=uncertain_lower_threshold,
            related_threshold=related_threshold,
            time_window_days=time_window_days,
            actor_user_id=actor_user_id,
        )
    return summary.model_dump()
