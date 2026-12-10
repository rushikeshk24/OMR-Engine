from typing import Any

from app.db.postgres import get_session_factory
from app.services.graph_builder_service import GraphBuilderService
from app.worker import celery_app


@celery_app.task(
    name="orgmind.graph.build_workspace_graph",
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    max_retries=3,
)
def build_workspace_graph_task(
    self,
    *,
    workspace_id: str,
    decision_ids: list[str] | None = None,
    ensure_constraints: bool = True,
    actor_user_id: str | None = None,
) -> dict[str, Any]:
    """Run Graph Builder Agent to merge workspace Decisions and DecisionLinks into Neo4j."""
    with get_session_factory()() as db:
        summary = GraphBuilderService.build_workspace_graph(
            db,
            workspace_id=workspace_id,
            decision_ids=decision_ids,
            ensure_constraints=ensure_constraints,
            actor_user_id=actor_user_id,
        )
    return summary.model_dump()
