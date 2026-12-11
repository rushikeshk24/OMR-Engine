from typing import Any

from pydantic import BaseModel, Field, field_validator


class ImpactRequest(BaseModel):
    entity_id: str = Field(min_length=1, max_length=255)
    depth: int = Field(default=2, ge=1, le=5)

    @field_validator("entity_id")
    @classmethod
    def _clean_entity_id(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("entity_id must be non-empty.")
        return cleaned


class ImpactHopResponse(BaseModel):
    from_id: str
    from_label: str
    from_name: str
    relationship_type: str
    to_id: str
    to_label: str
    to_name: str
    direction_from_source: str
    properties: dict[str, Any] = Field(default_factory=dict)


class ImpactReferenceResponse(BaseModel):
    source: str
    source_id: str
    url: str | None = None
    author: str | None = None
    timestamp: str | None = None
    claim: str | None = None
    raw_start: int | None = None
    raw_end: int | None = None


class ImpactRiskFactorResponse(BaseModel):
    name: str
    weight: float
    raw_value: float
    contribution: float
    description: str


class ImpactAffectedItemResponse(BaseModel):
    id: str
    name: str
    node_label: str
    category: str
    impact_type: str
    is_inferred: bool
    hop_distance: int
    risk: str
    risk_score: float
    relation: str
    owner: str | None = None
    summary: str | None = None
    explanation: str
    url: str | None = None
    relationship_path: list[ImpactHopResponse] = Field(default_factory=list)
    supporting_references: list[ImpactReferenceResponse] = Field(default_factory=list)


class ImpactReportResponse(BaseModel):
    workspace_id: str
    entity_id: str
    entity_name: str
    entity_label: str
    depth: int
    risk_level: str
    risk_score: float
    normalized_risk_score: float
    summary: str
    affected_decisions: list[ImpactAffectedItemResponse] = Field(default_factory=list)
    affected_teams: list[ImpactAffectedItemResponse] = Field(default_factory=list)
    affected_documents: list[ImpactAffectedItemResponse] = Field(default_factory=list)
    affected_integrations: list[ImpactAffectedItemResponse] = Field(default_factory=list)
    affected_projects: list[ImpactAffectedItemResponse] = Field(default_factory=list)
    affected_features: list[ImpactAffectedItemResponse] = Field(default_factory=list)
    risk_factors: list[ImpactRiskFactorResponse] = Field(default_factory=list)
    relationship_paths: list[list[ImpactHopResponse]] = Field(default_factory=list)
    supporting_references: list[ImpactReferenceResponse] = Field(default_factory=list)
    direct_impact_count: int
    indirect_impact_count: int
    supported_impact_count: int
    inferred_impact_count: int
    analyzer_version: str
