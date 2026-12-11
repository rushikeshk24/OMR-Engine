"""Transparent multi-factor risk scoring engine for Impact Analysis."""

from __future__ import annotations

from typing import Any

from agents.impact_analysis.config import ImpactAnalysisConfig
from agents.impact_analysis.schemas import (
    ImpactAffectedItem,
    ImpactRiskLevel,
    RelationshipPathHop,
    RiskFactor,
)

# Edge criticality multipliers used for per-item impact severity
_EDGE_CRITICALITY: dict[str, float] = {
    "CONFLICTS_WITH": 1.00,
    "DEPENDS_ON": 0.92,
    "SUPERSEDES": 0.85,
    "ABOUT": 0.72,
    "MADE": 0.65,
    "MEMBER_OF": 0.58,
    "SUPPORTED_BY": 0.50,
    "REJECTED": 0.35,
}


def categorize_risk(normalized_score: float, config: ImpactAnalysisConfig) -> ImpactRiskLevel:
    """Consistently map normalized [0.0, 1.0] score to High / Medium / Low."""
    if normalized_score >= config.high_risk_threshold:
        return "High"
    if normalized_score >= config.medium_risk_threshold:
        return "Medium"
    return "Low"


def score_affected_item(
    *,
    hop_distance: int,
    path: list[RelationshipPathHop],
    node_label: str,
    node_props: dict[str, Any],
    is_inferred: bool,
    config: ImpactAnalysisConfig,
) -> tuple[float, ImpactRiskLevel]:
    """Compute per-item [0.0, 100.0] risk score and level from edge types, hop distance, and status."""
    edge_scores = [_EDGE_CRITICALITY.get(hop.relationship_type, 0.50) for hop in path]
    base_edge = max(edge_scores) if edge_scores else 0.50

    status = str(node_props.get("status") or "").strip().lower()
    if status == "disputed":
        base_edge = min(1.0, base_edge + 0.15)
    elif status == "superseded":
        base_edge = max(0.35, base_edge - 0.10)

    if node_label in {"Decision", "Feature", "Project"}:
        base_edge = min(1.0, base_edge + 0.05)

    decay = config.hop_decay_factor ** max(0, hop_distance - 1)
    inferred_factor = 0.88 if is_inferred else 1.0
    normalized = round(max(0.05, min(1.0, base_edge * decay * inferred_factor)), 4)
    return round(normalized * 100.0, 1), categorize_risk(normalized, config)


def compute_overall_risk(
    *,
    root_label: str,
    root_props: dict[str, Any],
    items: list[ImpactAffectedItem],
    config: ImpactAnalysisConfig,
) -> tuple[float, float, ImpactRiskLevel, list[RiskFactor]]:
    """Compute transparent overall entity risk score (0-100 & 0-1), level, and factor breakdown."""
    if not items:
        root_status = str(root_props.get("status") or "").strip().lower()
        status_raw = 0.70 if root_status == "disputed" else (0.35 if root_status == "superseded" else 0.10)
        factor = RiskFactor(
            name="entity_status_severity",
            weight=config.weight_status_severity,
            raw_value=status_raw,
            contribution=round(config.weight_status_severity * status_raw, 4),
            description=f"No downstream connected nodes found; baseline reflects {root_label} status ({root_status or 'active'}).",
        )
        norm = round(factor.contribution, 4)
        return round(norm * 100.0, 1), norm, categorize_risk(norm, config), [factor]

    direct = [i for i in items if i.impact_type == "direct"]
    indirect = [i for i in items if i.impact_type == "indirect"]
    conflict_or_super = [
        i
        for i in items
        if any(
            h.relationship_type in {"CONFLICTS_WITH", "SUPERSEDES"}
            for h in i.relationship_path
        )
        or (i.node_label == "Decision" and "conflict" in i.relation.lower())
    ]
    teams_projects = [
        i
        for i in items
        if i.category == "team" or i.node_label in {"Project", "Feature", "Vendor"}
    ]
    docs_refs = [
        i for i in items if i.category == "document" or len(i.supporting_references) > 0
    ]

    raw_direct = min(1.0, len(direct) / 4.0)
    raw_cascade = min(1.0, (len(indirect) * 0.7 + sum(1 for i in items if "DEPENDS_ON" in i.relation)) / 5.0)
    raw_conflict = min(1.0, len(conflict_or_super) / 2.0)
    raw_blast = min(1.0, len(teams_projects) / 4.0)
    raw_evidence = min(1.0, len(docs_refs) / 4.0)

    root_status = str(root_props.get("status") or "").strip().lower()
    disputed_children = sum(1 for i in items if "disputed" in (i.summary or "").lower())
    if root_status == "disputed" or disputed_children > 0:
        raw_status = 1.0
    elif root_status == "superseded":
        raw_status = 0.55
    else:
        raw_status = 0.30

    factors = [
        RiskFactor(
            name="direct_dependency_pressure",
            weight=config.weight_direct_dependencies,
            raw_value=round(raw_direct, 4),
            contribution=round(config.weight_direct_dependencies * raw_direct, 4),
            description=f"{len(direct)} directly connected entities at hop distance 1.",
        ),
        RiskFactor(
            name="cascading_depth_reach",
            weight=config.weight_cascading_reach,
            raw_value=round(raw_cascade, 4),
            contribution=round(config.weight_cascading_reach * raw_cascade, 4),
            description=f"{len(indirect)} indirect cascading impacts across multi-hop dependency paths.",
        ),
        RiskFactor(
            name="conflict_and_supersession_exposure",
            weight=config.weight_conflicts_and_supersession,
            raw_value=round(raw_conflict, 4),
            contribution=round(config.weight_conflicts_and_supersession * raw_conflict, 4),
            description=f"{len(conflict_or_super)} impacted nodes involve CONFLICTS_WITH or SUPERSEDES edges.",
        ),
        RiskFactor(
            name="team_and_project_blast_radius",
            weight=config.weight_team_and_project_radius,
            raw_value=round(raw_blast, 4),
            contribution=round(config.weight_team_and_project_radius * raw_blast, 4),
            description=f"{len(teams_projects)} teams, projects, features, or vendors affected.",
        ),
        RiskFactor(
            name="evidence_and_document_footprint",
            weight=config.weight_evidence_footprint,
            raw_value=round(raw_evidence, 4),
            contribution=round(config.weight_evidence_footprint * raw_evidence, 4),
            description=f"{len(docs_refs)} supporting documents/messages or sourced artifacts linked.",
        ),
        RiskFactor(
            name="entity_status_severity",
            weight=config.weight_status_severity,
            raw_value=round(raw_status, 4),
            contribution=round(config.weight_status_severity * raw_status, 4),
            description=f"Root {root_label} status is '{root_status or 'active'}' with {disputed_children} disputed downstream nodes.",
        ),
    ]

    normalized = round(min(1.0, sum(f.contribution for f in factors)), 4)
    level = categorize_risk(normalized, config)
    return round(normalized * 100.0, 1), normalized, level, factors
