"""Configuration and weights for Impact Analysis Agent and Risk Scoring."""

from __future__ import annotations

from pydantic import BaseModel, Field


class ImpactAnalysisConfig(BaseModel):
    analyzer_version: str = Field(default="1.0.0", min_length=1, max_length=32)
    default_depth: int = Field(default=2, ge=1, le=5)
    max_depth: int = Field(default=5, ge=1, le=6)
    max_paths_returned: int = Field(default=250, ge=10, le=2000)

    # Risk categorization thresholds on normalized [0.0, 1.0] score
    high_risk_threshold: float = Field(default=0.70, ge=0.0, le=1.0)
    medium_risk_threshold: float = Field(default=0.35, ge=0.0, le=1.0)

    # Multi-factor weights (sum = 1.0)
    weight_direct_dependencies: float = Field(default=0.25, ge=0.0, le=1.0)
    weight_cascading_reach: float = Field(default=0.20, ge=0.0, le=1.0)
    weight_conflicts_and_supersession: float = Field(default=0.20, ge=0.0, le=1.0)
    weight_team_and_project_radius: float = Field(default=0.15, ge=0.0, le=1.0)
    weight_evidence_footprint: float = Field(default=0.10, ge=0.0, le=1.0)
    weight_status_severity: float = Field(default=0.10, ge=0.0, le=1.0)

    # Distance decay per hop beyond hop 1
    hop_decay_factor: float = Field(default=0.65, gt=0.0, le=1.0)
