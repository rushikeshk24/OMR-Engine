"""Conditional LangGraph routing rules between OrgMind processing stages."""

from __future__ import annotations

from agents.orchestrator.state import PipelineState


def _stage_failed(state: PipelineState, stage: str) -> bool:
    info = (state.get("stage_statuses") or {}).get(stage) or {}
    return info.get("status") == "failed"


def route_after_cleaner(state: PipelineState) -> str:
    """Terminate safely on cleaner failure or zero non-empty cleaned items."""
    if _stage_failed(state, "cleaner"):
        return "finalize"
    non_empty = state.get("non_empty_clean_item_ids") or []
    if not non_empty:
        return "finalize"
    return "classifier"


def route_after_classifier(state: PipelineState) -> str:
    """Route decision-relevant items to Extractor; skip extraction/linking for noise -> Embedder."""
    if _stage_failed(state, "classifier"):
        return "finalize"
    relevant = state.get("relevant_clean_item_ids") or []
    if relevant:
        return "extractor"
    # Non-decision content skips extraction, linking, and graph building but still indexes chunks
    non_empty = state.get("non_empty_clean_item_ids") or []
    return "embedder" if non_empty else "finalize"


def route_after_extractor(state: PipelineState) -> str:
    """Stop downstream linking on extractor failure; skip linking when 0 extracted candidates exist."""
    if _stage_failed(state, "extractor"):
        return "finalize"
    extracted = state.get("extracted_candidate_ids") or []
    if extracted:
        return "linker"
    non_empty = state.get("non_empty_clean_item_ids") or []
    return "embedder" if non_empty else "finalize"


def route_after_linker(state: PipelineState) -> str:
    """Run Graph Builder only when canonical decisions/links exist; otherwise route to Embedder."""
    if _stage_failed(state, "linker"):
        return "finalize"
    decisions = state.get("decision_ids") or []
    links = state.get("link_ids") or []
    if decisions or links:
        return "graph_builder"
    non_empty = state.get("non_empty_clean_item_ids") or []
    return "embedder" if non_empty else "finalize"


def route_after_graph_builder(state: PipelineState) -> str:
    """Allow Embedder to run independently even if Graph Builder encountered a retryable error."""
    non_empty = state.get("non_empty_clean_item_ids") or []
    return "embedder" if non_empty else "finalize"
