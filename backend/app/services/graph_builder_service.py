import sys
from pathlib import Path
from typing import Any

import structlog
from neo4j import Driver
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.neo4j_client import get_neo4j_driver
from app.models.decision import Decision, DecisionLink
from app.models.governance import AuditLog
from app.models.workspace import Workspace
from app.schemas.graph import GraphBuildSummaryResponse
from app.security.acl import AclUserContext

logger = structlog.get_logger(__name__)


def _ensure_agents_importable() -> None:
    try:
        import agents.graph_builder  # noqa: F401
    except ModuleNotFoundError:
        repo_root = Path(__file__).resolve().parents[3]
        if str(repo_root) not in sys.path:
            sys.path.insert(0, str(repo_root))


_ensure_agents_importable()

from agents.graph_builder import (  # noqa: E402
    DecisionGraphInput,
    DecisionLinkGraphInput,
    GraphBuilderAgent,
    GraphBuilderConfig,
    GraphBuilderPersistenceError,
    Neo4jGraphRepository,
)


class GraphNotFoundError(LookupError):
    """Raised when a workspace or Decision graph node cannot be found."""


class GraphBuilderService:
    """Consumes canonical Decision + DecisionLink rows and builds Neo4j knowledge graphs."""

    @staticmethod
    def _build_repository(driver: Driver | None = None) -> Neo4jGraphRepository:
        settings = get_settings()
        cfg = GraphBuilderConfig(
            graph_builder_version=settings.graph_builder_version,
            max_retries=settings.graph_builder_max_retries,
        )
        return Neo4jGraphRepository(driver=driver or get_neo4j_driver(), config=cfg)

    @staticmethod
    def _to_decision_input(row: Decision) -> DecisionGraphInput:
        return DecisionGraphInput(
            id=row.id,
            workspace_id=row.workspace_id,
            title=row.title,
            summary=row.summary,
            rationale=list(row.rationale or []),
            options_considered=list(row.options_considered or []),
            decided_by=list(row.decided_by or []),
            decided_at=row.decided_at,
            status=row.status,
            confidence=row.confidence,
            tags=list(row.tags or []),
            evidence=list(row.evidence or []),
            dependencies=list(row.dependencies or []),
            cluster_key=row.cluster_key,
            linker_version=row.linker_version,
        )

    @staticmethod
    def _to_link_input(row: DecisionLink) -> DecisionLinkGraphInput:
        return DecisionLinkGraphInput(
            id=row.id,
            workspace_id=row.workspace_id,
            source_candidate_id=row.source_candidate_id,
            target_candidate_id=row.target_candidate_id,
            source_decision_id=row.source_decision_id,
            target_decision_id=row.target_decision_id,
            relationship_type=row.relationship_type,
            confidence=row.confidence,
            detection_reason=row.detection_reason,
            evidence=list(row.evidence or []),
            graph_payload=dict(row.graph_payload or {}),
        )

    @classmethod
    def build_workspace_graph(
        cls,
        db: Session,
        *,
        workspace_id: str,
        decision_ids: list[str] | None = None,
        ensure_constraints: bool = True,
        actor_user_id: str | None = None,
        driver: Driver | None = None,
    ) -> GraphBuildSummaryResponse:
        """Build or refresh Neo4j graph nodes and edges idempotently for `workspace_id`."""
        workspace = db.get(Workspace, workspace_id)
        if workspace is None:
            raise GraphNotFoundError(f"Workspace '{workspace_id}' not found")

        dec_stmt = select(Decision).where(Decision.workspace_id == workspace_id)
        if decision_ids:
            dec_stmt = dec_stmt.where(Decision.id.in_(decision_ids))
        decisions = list(db.scalars(dec_stmt.order_by(Decision.created_at.asc())).all())

        link_stmt = select(DecisionLink).where(DecisionLink.workspace_id == workspace_id)
        if decision_ids:
            link_stmt = link_stmt.where(
                DecisionLink.source_decision_id.in_(decision_ids)
                & DecisionLink.target_decision_id.in_(decision_ids)
            )
        links = list(db.scalars(link_stmt.order_by(DecisionLink.created_at.asc())).all())

        repo = cls._build_repository(driver=driver)
        settings = get_settings()
        agent = GraphBuilderAgent(
            repository=repo,
            config=GraphBuilderConfig(
                graph_builder_version=settings.graph_builder_version,
                max_retries=settings.graph_builder_max_retries,
            ),
        )
        result = agent.build_workspace_graph(
            workspace_id=workspace_id,
            decisions=[cls._to_decision_input(d) for d in decisions],
            links=[cls._to_link_input(lk) for lk in links],
            ensure_constraints=ensure_constraints,
        )

        db.add(
            AuditLog(
                workspace_id=workspace_id,
                actor_user_id=actor_user_id,
                action="graph.build_completed",
                resource_type="knowledge_graph",
                resource_id=None,
                details={
                    "graph_builder_version": result.graph_builder_version,
                    "decisions_processed": result.decisions_processed,
                    "links_processed": result.links_processed,
                    "nodes_upserted": result.nodes_upserted,
                    "nodes_created": result.nodes_created,
                    "relationships_upserted": result.relationships_upserted,
                    "relationships_created": result.relationships_created,
                },
            )
        )
        db.commit()

        logger.info(
            "graph_build_completed",
            workspace_id=workspace_id,
            decisions_processed=result.decisions_processed,
            nodes_upserted=result.nodes_upserted,
            nodes_created=result.nodes_created,
            relationships_upserted=result.relationships_upserted,
            relationships_created=result.relationships_created,
        )

        return GraphBuildSummaryResponse(
            workspace_id=result.workspace_id,
            graph_builder_version=result.graph_builder_version,
            decisions_processed=result.decisions_processed,
            links_processed=result.links_processed,
            nodes_upserted=result.nodes_upserted,
            nodes_created=result.nodes_created,
            relationships_upserted=result.relationships_upserted,
            relationships_created=result.relationships_created,
            node_counts_by_label=result.node_counts_by_label,
            relationship_counts_by_type=result.relationship_counts_by_type,
        )

    @classmethod
    def list_nodes(
        cls,
        *,
        workspace_id: str,
        label: str | None = None,
        q: str | None = None,
        limit: int = 100,
        offset: int = 0,
        user_acl: AclUserContext | None = None,
        driver: Driver | None = None,
    ) -> list[dict[str, Any]]:
        repo = cls._build_repository(driver=driver)
        return repo.list_nodes(
            workspace_id=workspace_id,
            label=label,
            search_query=q,
            limit=limit,
            offset=offset,
            user_acl=user_acl,
        )

    @classmethod
    def list_relationships(
        cls,
        *,
        workspace_id: str,
        rel_type: str | None = None,
        decision_id: str | None = None,
        limit: int = 200,
        offset: int = 0,
        user_acl: AclUserContext | None = None,
        driver: Driver | None = None,
    ) -> list[dict[str, Any]]:
        repo = cls._build_repository(driver=driver)
        return repo.list_relationships(
            workspace_id=workspace_id,
            rel_type=rel_type,
            decision_id=decision_id,
            limit=limit,
            offset=offset,
            user_acl=user_acl,
        )

    @classmethod
    def get_decision_subgraph(
        cls,
        *,
        workspace_id: str,
        decision_id: str,
        user_acl: AclUserContext | None = None,
        driver: Driver | None = None,
    ) -> dict[str, Any]:
        repo = cls._build_repository(driver=driver)
        subgraph = repo.get_decision_subgraph(
            workspace_id=workspace_id,
            decision_id=decision_id,
            user_acl=user_acl,
        )
        if subgraph is None:
            raise GraphNotFoundError(
                f"Decision node '{decision_id}' not found in workspace '{workspace_id}'"
            )
        return subgraph

    @classmethod
    def get_stats(
        cls,
        *,
        workspace_id: str,
        user_acl: AclUserContext | None = None,
        driver: Driver | None = None,
    ) -> dict[str, Any]:
        repo = cls._build_repository(driver=driver)
        return repo.get_stats(workspace_id=workspace_id, user_acl=user_acl)


__all__ = [
    "GraphBuilderPersistenceError",
    "GraphBuilderService",
    "GraphNotFoundError",
]
