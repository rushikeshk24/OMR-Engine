from typing import Any

from pydantic import BaseModel


class GraphBuildRequest(BaseModel):
    decision_ids: list[str] | None = None
    ensure_constraints: bool = True


class GraphBuildSummaryResponse(BaseModel):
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


class AsyncGraphBuildResponse(BaseModel):
    status: str = "queued"
    task_id: str
    workspace_id: str


class GraphNodeResponse(BaseModel):
    id: str
    labels: list[str]
    properties: dict[str, Any]


class GraphRelationshipResponse(BaseModel):
    source_id: str
    source_labels: list[str]
    relationship_type: str
    target_id: str
    target_labels: list[str]
    properties: dict[str, Any]


class DecisionSubgraphResponse(BaseModel):
    decision: GraphNodeResponse
    neighbors: list[GraphNodeResponse]
    relationships: list[GraphRelationshipResponse]


class GraphStatsResponse(BaseModel):
    workspace_id: str
    total_nodes: int
    total_relationships: int
    node_counts_by_label: dict[str, int]
    relationship_counts_by_type: dict[str, int]
