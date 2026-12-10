"""Typed LangGraph pipeline state and injectable stage port abstractions."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, TypedDict

STAGE_ORDER = (
    "cleaner",
    "classifier",
    "extractor",
    "linker",
    "graph_builder",
    "embedder",
)


class PipelineState(TypedDict, total=False):
    """Strictly ID-based, workspace-isolated LangGraph StateGraph payload (no raw text/secrets)."""

    run_id: str
    workspace_id: str
    raw_item_ids: list[str]
    clean_item_ids: list[str]
    non_empty_clean_item_ids: list[str]
    relevant_clean_item_ids: list[str]
    classification_ids: list[str]
    decision_candidate_ids: list[str]
    extracted_candidate_ids: list[str]
    decision_ids: list[str]
    link_ids: list[str]
    chunk_ids: list[str]
    completed_stages: list[str]
    stage_statuses: dict[str, dict[str, Any]]
    graph_build_status: str
    embedding_status: str
    current_stage: str
    pipeline_status: str
    retry_count: int
    errors: list[dict[str, Any]]
    execution_metadata: dict[str, Any]
    force: bool
    _retry_stages: list[str]


@dataclass
class StagePorts:
    """Dependency-injected stage runners decoupled from ORM/HTTP internals inside agents/."""

    run_cleaner: Callable[[PipelineState], dict[str, Any]]
    run_classifier: Callable[[PipelineState], dict[str, Any]]
    run_extractor: Callable[[PipelineState], dict[str, Any]]
    run_linker: Callable[[PipelineState], dict[str, Any]]
    run_graph_builder: Callable[[PipelineState], dict[str, Any]]
    run_embedder: Callable[[PipelineState], dict[str, Any]]
    on_stage_transition: Callable[[PipelineState], None] | None = field(default=None)
