"""Schemas and configuration for the Reasoning Linker Agent."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, Field

DecisionStatusType = Literal["active", "superseded", "disputed"]
RelationshipType = Literal[
    "duplicate_merge",
    "related",
    "supersedes",
    "conflicts_with",
    "uncertain_merge",
]


class LinkerConfig(BaseModel):
    """Configurable thresholds and versioning for ReasoningLinkerAgent."""

    linker_version: str = Field(default="1.0.0", min_length=1, max_length=32)
    duplicate_merge_threshold: float = Field(default=0.72, ge=0.0, le=1.0)
    uncertain_lower_threshold: float = Field(default=0.45, ge=0.0, le=1.0)
    related_threshold: float = Field(default=0.30, ge=0.0, le=1.0)
    min_action_similarity_for_merge: float = Field(default=0.25, ge=0.0, le=1.0)
    time_window_days: int = Field(default=21, ge=1, le=365)
    supersession_min_entity_overlap: float = Field(default=0.25, ge=0.0, le=1.0)
    conflict_min_entity_overlap: float = Field(default=0.25, ge=0.0, le=1.0)
    low_confidence_review_threshold: float = Field(default=0.65, ge=0.0, le=1.0)


@dataclass(frozen=True)
class CandidateInput:
    """Normalized read-only projection of a DecisionCandidate row."""

    id: str
    workspace_id: str
    title: str
    summary: str
    rationale: list[str]
    options_considered: list[dict[str, Any]]
    decided_by: list[str]
    decided_at: str | None
    decision_status: str
    confidence: float
    evidence: list[dict[str, Any]]
    source: str
    source_id: str
    channel_or_subject: str | None
    author: str | None
    url: str | None
    source_timestamp: str | None
    raw_item_id: str
    clean_item_id: str
    clean_hash: str
    created_at: str
    acl_scope: dict[str, Any] = field(
        default_factory=lambda: {"visibility": "org", "person_ids": [], "group_ids": []}
    )


@dataclass(frozen=True)
class SimilarityBreakdown:
    entity_overlap: float
    semantic_similarity: float
    title_rationale_similarity: float
    non_entity_topic_similarity: float
    time_proximity: float
    shared_evidence_score: float
    composite_score: float
    shared_entities: list[str]
    time_delta_days: float | None


@dataclass(frozen=True)
class RelationshipProposal:
    source_candidate_id: str
    target_candidate_id: str
    relationship_type: RelationshipType
    confidence: float
    detection_reason: str
    evidence: list[dict[str, Any]]
    shared_entities: list[str]
    score_breakdown: dict[str, Any]
    graph_hint: dict[str, Any]


@dataclass
class CandidateCluster:
    cluster_key: str
    primary_candidate_id: str
    candidate_ids: list[str]
    merged_title: str
    merged_summary: str
    merged_rationale: list[str]
    merged_options_considered: list[dict[str, Any]]
    merged_decided_by: list[str]
    decided_at: str
    status: DecisionStatusType
    confidence: float
    tags: list[str]
    merged_evidence: list[dict[str, Any]]
    history: list[dict[str, Any]]
    dependencies: list[dict[str, Any]]
    clean_hash_signature: str
    superseded_by_cluster_key: str | None = None
    supersedes_cluster_keys: list[str] = field(default_factory=list)
    conflicts_with_cluster_keys: list[str] = field(default_factory=list)
    needs_review: bool = False
    review_reasons: list[str] = field(default_factory=list)
    primary_source: str = "slack"
    primary_source_label: str | None = None


@dataclass
class LinkingResult:
    linker_version: str
    clusters: list[CandidateCluster]
    relationships: list[RelationshipProposal]
    graph_ready_edges: list[dict[str, Any]]
