import sys
from pathlib import Path
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.neo4j_client import get_neo4j_driver
from app.models.governance import AuditLog
from app.models.ingestion import CleanItem
from app.models.workspace import User, Workspace
from app.schemas.impact import ImpactReportResponse
from app.services.ask_service import AskService

logger = structlog.get_logger(__name__)


def _ensure_agents_importable() -> None:
    for mod in ("agents.impact_analysis", "agents.graph_builder"):
        try:
            __import__(mod)
        except ModuleNotFoundError:
            repo_root = Path(__file__).resolve().parents[3]
            if str(repo_root) not in sys.path:
                sys.path.insert(0, str(repo_root))
            break


_ensure_agents_importable()

from agents.graph_builder import (  # noqa: E402
    GraphBuilderPersistenceError as GraphBuilderPersistenceError,
)
from agents.graph_builder import Neo4jGraphRepository  # noqa: E402
from agents.impact_analysis import (  # noqa: E402
    ImpactAnalysisConfig,
    ImpactAnalysisResult,
    ImpactAnalyzerAgent,
)
from agents.impact_analysis import (  # noqa: E402
    ImpactTargetNotFoundError as ImpactTargetNotFoundError,
)


class ImpactWorkspaceNotFoundError(LookupError):
    """Raised when workspace does not exist during impact analysis."""


class ImpactAnalysisService:
    """Executes workspace-isolated, ACL-aware Neo4j Impact Analysis and logs audit metadata."""

    @staticmethod
    def _filter_acl_restricted_sources(
        db: Session,
        *,
        workspace_id: str,
        user: User | None,
        result: ImpactAnalysisResult,
    ) -> ImpactAnalysisResult:
        """Remove Document/Message items or references whose CleanItem access_scope is unauthorized."""
        workspace = db.get(Workspace, workspace_id)
        if workspace is None:
            raise ImpactWorkspaceNotFoundError(f"Workspace '{workspace_id}' not found")

        effective_scope = AskService.resolve_effective_acl_scope(
            workspace=workspace,
            user=user,
            requested_scope=None,
        )
        if effective_scope is None:
            return result

        doc_src_ids: set[str] = set()
        for doc in result.affected_documents:
            for ref in doc.supporting_references:
                doc_src_ids.add(ref.source_id)
        for ref in result.supporting_references:
            doc_src_ids.add(ref.source_id)

        if not doc_src_ids:
            return result

        rows = db.execute(
            select(CleanItem.source_id, CleanItem.access_scope).where(
                CleanItem.workspace_id == workspace_id,
                CleanItem.source_id.in_(sorted(doc_src_ids)),
            )
        ).all()

        blocked_source_ids: set[str] = set()
        for src_id, scope_list in rows:
            item_scope = {str(s) for s in (scope_list or []) if s}
            if item_scope and not (item_scope & effective_scope):
                blocked_source_ids.add(src_id)

        if not blocked_source_ids:
            return result

        def _item_allowed(item: Any) -> bool:
            return not any(r.source_id in blocked_source_ids for r in item.supporting_references)

        result.affected_documents = [d for d in result.affected_documents if _item_allowed(d)]
        for bucket in (
            result.affected_decisions,
            result.affected_teams,
            result.affected_integrations,
            result.affected_projects,
            result.affected_features,
        ):
            for it in bucket:
                it.supporting_references = [
                    r for r in it.supporting_references if r.source_id not in blocked_source_ids
                ]
        result.supporting_references = [
            r for r in result.supporting_references if r.source_id not in blocked_source_ids
        ]
        return result

    @classmethod
    def analyze_impact(
        cls,
        db: Session,
        *,
        workspace_id: str,
        user: User | None,
        entity_id: str,
        depth: int | None = None,
        neo4j_driver: Any = None,
    ) -> ImpactReportResponse:
        settings = get_settings()
        cfg = ImpactAnalysisConfig(
            default_depth=settings.impact_default_depth,
            max_depth=settings.impact_max_depth,
            high_risk_threshold=settings.impact_high_risk_threshold,
            medium_risk_threshold=settings.impact_medium_risk_threshold,
            hop_decay_factor=settings.impact_hop_decay_factor,
        )

        driver = neo4j_driver or get_neo4j_driver()
        repo = Neo4jGraphRepository(driver=driver)
        raw_result = ImpactAnalyzerAgent(repository=repo, config=cfg).analyze(
            workspace_id=workspace_id,
            entity_id=entity_id,
            depth=depth,
        )

        filtered = cls._filter_acl_restricted_sources(
            db, workspace_id=workspace_id, user=user, result=raw_result
        )

        db.add(
            AuditLog(
                workspace_id=workspace_id,
                actor_user_id=user.id if user else None,
                action="impact.analyzed",
                resource_type="impact_report",
                resource_id=filtered.entity_id,
                details={
                    "entity_label": filtered.entity_label,
                    "depth": filtered.depth,
                    "risk_level": filtered.risk_level,
                    "risk_score": filtered.risk_score,
                    "direct_impact_count": filtered.direct_impact_count,
                    "indirect_impact_count": filtered.indirect_impact_count,
                },
            )
        )
        db.commit()

        logger.info(
            "impact_analyzed",
            workspace_id=workspace_id,
            entity_id=filtered.entity_id,
            depth=filtered.depth,
            risk_level=filtered.risk_level,
            risk_score=filtered.risk_score,
            direct_impacts=filtered.direct_impact_count,
            indirect_impacts=filtered.indirect_impact_count,
        )

        return ImpactReportResponse(**filtered.model_dump())
