"""Schemas and data structures for the Neo4j Graph Builder Agent."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, Field

ALLOWED_NODE_LABELS = (
    "Person",
    "Team",
    "Decision",
    "Feature",
    "Project",
    "Vendor",
    "Document",
    "Message",
    "Topic",
    "Option",
)

ALLOWED_RELATIONSHIP_TYPES = (
    "MADE",
    "MEMBER_OF",
    "ABOUT",
    "SUPPORTED_BY",
    "REJECTED",
    "DEPENDS_ON",
    "SUPERSEDES",
    "CONFLICTS_WITH",
)


class GraphBuilderConfig(BaseModel):
    graph_builder_version: str = Field(default="1.0.0", min_length=1, max_length=32)
    max_retries: int = Field(default=3, ge=1, le=10)
    retry_base_delay_seconds: float = Field(default=0.25, ge=0.0, le=10.0)


@dataclass(frozen=True)
class DecisionGraphInput:
    """Safe, workspace-scoped Decision projection without raw sensitive text."""

    id: str
    workspace_id: str
    title: str
    summary: str
    rationale: list[str]
    options_considered: list[dict[str, Any]]
    decided_by: list[str]
    decided_at: str
    status: str
    confidence: float
    tags: list[str]
    evidence: list[dict[str, Any]]
    dependencies: list[dict[str, Any]]
    cluster_key: str | None = None
    linker_version: str | None = None


@dataclass(frozen=True)
class DecisionLinkGraphInput:
    """Normalized DecisionLink projection from PostgreSQL."""

    id: str
    workspace_id: str
    source_candidate_id: str
    target_candidate_id: str
    source_decision_id: str | None
    target_decision_id: str | None
    relationship_type: str
    confidence: float
    detection_reason: str
    evidence: list[dict[str, Any]]
    graph_payload: dict[str, Any]


@dataclass(frozen=True)
class GraphNodeSpec:
    id: str
    label: str
    workspace_id: str
    properties: dict[str, Any]


@dataclass(frozen=True)
class GraphEdgeSpec:
    from_id: str
    from_label: str
    to_id: str
    to_label: str
    relationship_type: str
    workspace_id: str
    properties: dict[str, Any] = field(default_factory=dict)


@dataclass
class GraphPlan:
    workspace_id: str
    nodes: list[GraphNodeSpec]
    edges: list[GraphEdgeSpec]


@dataclass
class GraphBuildResult:
    workspace_id: str
    graph_builder_version: str
    decisions_processed: int
    links_processed: int
    nodes_upserted: int
    nodes_created: int
    relationships_upserted: int
    relationships_created: int
    node_counts_by_label: dict[str, int]
    relationship_counts_by_type: dict[str, int]
