"""Token-bounded structured evidence Context Builder for Answer Synthesis."""

from __future__ import annotations

from agents.acl import AclUserContext, can_view_decision_evidence, can_view_evidence
from agents.embedder.chunker import count_tokens
from agents.retrieval.config import RetrievalConfig
from agents.retrieval.schemas import (
    ContextBundle,
    EvidenceItemSchema,
    GraphDecisionRecord,
    HybridRetrievalResult,
    VectorChunkHit,
)


def _format_decision_block(dec: GraphDecisionRecord, rationale_notes: list[str] | None = None) -> str:
    lines = [
        f"Decision [{dec.decision_id}]: {dec.title}",
        f"Status: {dec.status} | Confidence: {dec.confidence:.2f} | Decided At: {dec.decided_at or 'unknown'}",
    ]
    if dec.summary:
        lines.append(f"Summary: {dec.summary}")
    if rationale_notes:
        lines.append("Rationale: " + "; ".join(rationale_notes))
    if dec.decided_by:
        lines.append("Decided By: " + ", ".join(dec.decided_by))
    if dec.teams:
        lines.append("Teams: " + ", ".join(dec.teams))
    if dec.selected_options:
        lines.append("Selected Options: " + ", ".join(dec.selected_options))
    if dec.rejected_options:
        rej_str = ", ".join(
            f"{o['name']} (rejected because: {o.get('rejected_because') or 'unspecified'})"
            for o in dec.rejected_options
        )
        lines.append("Rejected Alternatives: " + rej_str)
    if dec.vendors:
        lines.append("Vendors: " + ", ".join(dec.vendors))
    if dec.projects:
        lines.append("Projects: " + ", ".join(dec.projects))
    if dec.features:
        lines.append("Features: " + ", ".join(dec.features))
    if dec.history_chain:
        hist_str = "; ".join(
            f"{h.get('relation', 'SUPERSEDES')} -> {h.get('title')} ({h.get('status')}, {h.get('decided_at')})"
            for h in dec.history_chain
        )
        lines.append("Decision History: " + hist_str)
    if dec.conflicts:
        conf_str = "; ".join(
            f"{c.get('title')} ({c.get('status')}): {c.get('reason') or 'conflict detected'}"
            for c in dec.conflicts
        )
        lines.append("Conflicts: " + conf_str)
    if dec.dependencies:
        dep_str = "; ".join(
            f"{d.get('relation', 'DEPENDS_ON')} -> {d.get('title')} ({d.get('status')})"
            for d in dec.dependencies
        )
        lines.append("Dependencies: " + dep_str)
    return "\n".join(lines)


def _format_chunk_block(idx: int, chunk: VectorChunkHit) -> str:
    offsets = (
        f"raw_span=[{chunk.raw_start},{chunk.raw_end}]"
        if chunk.raw_start is not None and chunk.raw_end is not None
        else f"clean_span=[{chunk.clean_start},{chunk.clean_end}]"
    )
    return (
        f"Excerpt [{idx}] ({chunk.source}:{chunk.source_id} | "
        f"author={chunk.author or 'unknown'} | channel={chunk.channel_or_subject or 'unknown'} | "
        f"timestamp={chunk.timestamp or 'unknown'} | {offsets} | url={chunk.url or 'none'} | "
        f"decisions={chunk.decision_ids}):\n{chunk.text}"
    )


class ContextBuilder:
    """Formats retrieved GraphRAG decisions and semantic chunks within token budgets."""

    def __init__(self, *, config: RetrievalConfig | None = None) -> None:
        self.config = config or RetrievalConfig()

    def build(
        self,
        *,
        workspace_id: str,
        retrieval: HybridRetrievalResult,
        decision_rationales: dict[str, list[str]] | None = None,
        user_acl: AclUserContext | None = None,
        allowed_access_scope: set[str] | None = None,
    ) -> ContextBundle:
        budget = self.config.max_context_tokens
        sections: list[str] = []
        used_tokens = 0
        truncated = False

        included_decisions: list[GraphDecisionRecord] = []
        included_chunks: list[VectorChunkHit] = []
        rationales_map = decision_rationales or {}

        for dec in retrieval.decisions:
            if user_acl is not None and dec.evidence_refs:
                ev_dicts = [{"source_id": e.source_id, "access_scope": e.access_scope} for e in dec.evidence_refs]
                if not can_view_decision_evidence(user_acl, ev_dicts):
                    continue
            block = _format_decision_block(dec, rationales_map.get(dec.decision_id))
            toks = count_tokens(block)
            if sections and used_tokens + toks > budget:
                truncated = True
                break
            sections.append(block)
            used_tokens += toks
            included_decisions.append(dec)

        for idx, ch in enumerate(retrieval.chunks, start=1):
            if user_acl is not None and not can_view_evidence(
                user_acl, ch.acl_scope or ch.access_scope, workspace_id=workspace_id
            ):
                continue
            block = _format_chunk_block(idx, ch)
            toks = count_tokens(block)
            if used_tokens + toks > budget:
                truncated = True
                continue
            sections.append(block)
            used_tokens += toks
            included_chunks.append(ch)

        if retrieval.partial_failures:
            note = (
                f"[Retrieval Warning: Partial failures in {retrieval.partial_failures}: "
                + "; ".join(retrieval.errors)
                + "]"
            )
            sections.append(note)
            used_tokens += count_tokens(note)

        # Keep only evidence catalog items backed by actually included decisions/chunks
        inc_dec_ids = {d.decision_id for d in included_decisions}
        inc_src_ids = {(c.source, c.source_id) for c in included_chunks}
        catalog: list[EvidenceItemSchema] = []
        for ev in retrieval.evidence_items:
            if (ev.decision_id and ev.decision_id in inc_dec_ids) or (
                (ev.source, ev.source_id) in inc_src_ids
            ):
                catalog.append(ev)

        return ContextBundle(
            formatted_context="\n\n---\n\n".join(sections),
            token_count=used_tokens,
            truncated=truncated,
            decisions_included=included_decisions,
            chunks_included=included_chunks,
            evidence_catalog=catalog,
            workspace_id=workspace_id,
            access_scope_applied=(
                sorted(allowed_access_scope) if allowed_access_scope is not None else None
            ),
        )
