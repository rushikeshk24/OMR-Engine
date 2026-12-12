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
from app.security.acl import AclUserContext, can_view_evidence, resolve_user_acl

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
from agents.impact_analysis.risk_scoring import compute_overall_risk  # noqa: E402


class ImpactWorkspaceNotFoundError(LookupError):
    """Raised when workspace does not exist during impact analysis."""


class ImpactAnalysisService:
    """Executes workspace-isolated, ACL-aware Neo4j Impact Analysis and logs audit metadata."""

    @staticmethod
    def _load_blocked_source_ids(
        db: Session,
        *,
        workspace_id: str,
        user_acl: AclUserContext | None,
    ) -> set[str]:
        if user_acl is None:
            return set()
        rows = db.execute(
            select(CleanItem.source_id, CleanItem.acl_scope, CleanItem.access_scope).where(
                CleanItem.workspace_id == workspace_id
            )
        ).all()
        blocked: set[str] = set()
        for src_id, acl_scope, legacy_scope in rows:
            effective = acl_scope if acl_scope else legacy_scope
            if not can_view_evidence(user_acl, effective, workspace_id=workspace_id):
                blocked.add(str(src_id))
        return blocked

    @staticmethod
    def _filter_acl_restricted_sources(
        db: Session,
        *,
        workspace_id: str,
        user: User | None,
        result: ImpactAnalysisResult,
        cfg: ImpactAnalysisConfig | None = None,
    ) -> ImpactAnalysisResult:
        """Remove unauthorized items/refs via central ACL module and recompute counts & risk."""
        workspace = db.get(Workspace, workspace_id)
        if workspace is None:
            raise ImpactWorkspaceNotFoundError(f"Workspace '{workspace_id}' not found")
        if user is None:
            return result

        user_acl = resolve_user_acl(db, user)
        blocked_source_ids = ImpactAnalysisService._load_blocked_source_ids(
            db, workspace_id=workspace_id, user_acl=user_acl
        )
        if not blocked_source_ids:
            return result

        def _item_allowed(item: Any) -> bool:
            return not any(r.source_id in blocked_source_ids for r in item.supporting_references)

        result.affected_documents = [d for d in result.affected_documents if _item_allowed(d)]
        result.affected_decisions = [d for d in result.affected_decisions if _item_allowed(d)]
        result.affected_teams = [t for t in result.affected_teams if _item_allowed(t)]
        result.affected_integrations = [i for i in result.affected_integrations if _item_allowed(i)]
        result.affected_projects = [p for p in result.affected_projects if _item_allowed(p)]
        result.affected_features = [f for f in result.affected_features if _item_allowed(f)]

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

        # Recompute counts & risk scores strictly from visible items (spec §6.3)
        visible_by_id: dict[str, Any] = {}
        for bucket in (
            result.affected_decisions,
            result.affected_teams,
            result.affected_documents,
            result.affected_integrations,
        ):
            for it in bucket:
                visible_by_id[it.id] = it
        visible_items = list(visible_by_id.values())
        visible_ids = set(visible_by_id.keys())
        result.relationship_paths = [
            p for p in result.relationship_paths if p and p[-1].to_id in visible_ids
        ]
        result.direct_impact_count = sum(1 for i in visible_items if i.impact_type == "direct")
        result.indirect_impact_count = sum(1 for i in visible_items if i.impact_type == "indirect")
        result.supported_impact_count = sum(1 for i in visible_items if not i.is_inferred)
        result.inferred_impact_count = sum(1 for i in visible_items if i.is_inferred)

        score, norm_score, level, factors = compute_overall_risk(
            root_label=result.entity_label,
            root_props={},
            items=visible_items,
            config=cfg or ImpactAnalysisConfig(),
        )
        result.risk_score = score
        result.normalized_risk_score = norm_score
        result.risk_level = level
        result.risk_factors = factors
        result.summary = (
            f"Impact analysis for {result.entity_label} '{result.entity_name}' (depth {result.depth}) "
            f"identified {len(visible_items)} affected entities ({result.direct_impact_count} direct, "
            f"{result.indirect_impact_count} indirect cascading): {len(result.affected_decisions)} decisions, "
            f"{len(result.affected_teams)} teams/owners, {len(result.affected_documents)} documents/messages, "
            f"{len(result.affected_integrations)} features/projects/vendors. "
            f"Overall risk: {level} ({score}/100)."
        )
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
        workspace = db.get(Workspace, workspace_id)
        if workspace is None:
            raise ImpactWorkspaceNotFoundError(f"Workspace '{workspace_id}' not found")

        user_acl = resolve_user_acl(db, user) if user is not None else None
        blocked_ids = cls._load_blocked_source_ids(
            db, workspace_id=workspace_id, user_acl=user_acl
        )

        driver = neo4j_driver or get_neo4j_driver()
        repo = Neo4jGraphRepository(driver=driver)
        raw_result = ImpactAnalyzerAgent(repository=repo, config=cfg).analyze(
            workspace_id=workspace_id,
            entity_id=entity_id,
            depth=depth,
            user_acl=user_acl,
            blocked_source_ids=blocked_ids,
        )

        filtered = cls._filter_acl_restricted_sources(
            db, workspace_id=workspace_id, user=user, result=raw_result, cfg=cfg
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
