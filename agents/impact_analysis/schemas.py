"""Strict Pydantic schemas for Impact Analysis graphs, risk scoring, and explanations."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

ImpactRiskLevel = Literal["High", "Medium", "Low"]
ImpactCategory = Literal["decision", "team", "document", "integration"]
ImpactType = Literal["direct", "indirect"]


class RelationshipPathHop(BaseModel):
    """Single directed relationship hop along an impact traversal path."""

    from_id: str
    from_label: str
    from_name: str
    relationship_type: str
    to_id: str
    to_label: str
    to_name: str
    direction_from_source: Literal["outgoing", "incoming"] = "outgoing"
    properties: dict[str, Any] = Field(default_factory=dict)


class SupportingReference(BaseModel):
    """Evidence/provenance pointer backing an impacted node or relationship."""

    source: str
    source_id: str
    url: str | None = None
    author: str | None = None
    timestamp: str | None = None
    claim: str | None = None
    raw_start: int | None = None
    raw_end: int | None = None


class RiskFactor(BaseModel):
    """Transparent documented risk factor contributing to overall entity risk score."""

    name: str
    weight: float = Field(ge=0.0, le=1.0)
    raw_value: float = Field(ge=0.0, le=1.0)
    contribution: float = Field(ge=0.0, le=1.0)
    description: str


class ImpactAffectedItem(BaseModel):
    """Single impacted decision, team, document, or project/feature/vendor integration."""

    id: str
    name: str
    node_label: str
    category: ImpactCategory
    impact_type: ImpactType
    is_inferred: bool
    hop_distance: int = Field(ge=1)
    risk: ImpactRiskLevel
    risk_score: float = Field(ge=0.0, le=100.0)
    relation: str
    owner: str | None = None
    summary: str | None = None
    explanation: str
    url: str | None = None
    relationship_path: list[RelationshipPathHop] = Field(default_factory=list)
    supporting_references: list[SupportingReference] = Field(default_factory=list)


class ImpactAnalysisResult(BaseModel):
    """Complete workspace-isolated Neo4j Impact Analysis report."""

    workspace_id: str
    entity_id: str
    entity_name: str
    entity_label: str
    depth: int
    risk_level: ImpactRiskLevel
    risk_score: float = Field(ge=0.0, le=100.0)
    normalized_risk_score: float = Field(ge=0.0, le=1.0)
    summary: str
    affected_decisions: list[ImpactAffectedItem] = Field(default_factory=list)
    affected_teams: list[ImpactAffectedItem] = Field(default_factory=list)
    affected_documents: list[ImpactAffectedItem] = Field(default_factory=list)
    affected_integrations: list[ImpactAffectedItem] = Field(default_factory=list)
    affected_projects: list[ImpactAffectedItem] = Field(default_factory=list)
    affected_features: list[ImpactAffectedItem] = Field(default_factory=list)
    risk_factors: list[RiskFactor] = Field(default_factory=list)
    relationship_paths: list[list[RelationshipPathHop]] = Field(default_factory=list)
    supporting_references: list[SupportingReference] = Field(default_factory=list)
    direct_impact_count: int = 0
    indirect_impact_count: int = 0
    supported_impact_count: int = 0
    inferred_impact_count: int = 0
    analyzer_version: str = "1.0.0"
