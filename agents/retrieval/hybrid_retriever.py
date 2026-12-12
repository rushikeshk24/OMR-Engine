"""Hybrid GraphRAG Retriever combining Neo4j Graph and ChromaDB Vector retrieval."""

from __future__ import annotations

from typing import Any

from agents.acl import AclUserContext
from agents.embedder.embedding_provider import (
    EmbeddingCredentialsError,
    EmbeddingDimensionError,
    EmbeddingProviderError,
)
from agents.query_router.schemas import QueryRoutingPlan
from agents.retrieval.config import RetrievalConfig
from agents.retrieval.graph_retriever import WorkspaceGraphRetriever
from agents.retrieval.schemas import (
    EvidenceItemSchema,
    GraphDecisionRecord,
    HybridRetrievalResult,
    VectorChunkHit,
)
from agents.retrieval.vector_retriever import WorkspaceVectorRetriever


class RetrievalUnavailableError(RuntimeError):
    """Raised when all required retrieval backends fail and no evidence can be retrieved."""


class HybridRetriever:
    """Routes retrieval across Neo4j and ChromaDB according to QueryRoutingPlan."""

    def __init__(
        self,
        *,
        graph_retriever: WorkspaceGraphRetriever | None = None,
        vector_retriever: WorkspaceVectorRetriever | None = None,
        config: RetrievalConfig | None = None,
    ) -> None:
        self.graph_retriever = graph_retriever
        self.vector_retriever = vector_retriever
        self.config = config or RetrievalConfig()

    @staticmethod
    def _merge_and_dedupe_evidence(
        *,
        decisions: list[GraphDecisionRecord],
        chunks: list[VectorChunkHit],
    ) -> list[EvidenceItemSchema]:
        seen: set[tuple[Any, ...]] = set()
        merged: list[EvidenceItemSchema] = []

        # Index chunk texts by (source, source_id) so graph evidence references can carry chunk excerpts
        chunks_by_source: dict[tuple[str, str], list[VectorChunkHit]] = {}
        for ch in chunks:
            chunks_by_source.setdefault((ch.source, ch.source_id), []).append(ch)

        for dec in decisions:
            for ev in dec.evidence_refs:
                key = (
                    ev.source,
                    ev.source_id,
                    ev.clean_start,
                    ev.clean_end,
                    ev.raw_start,
                    ev.raw_end,
                )
                if key in seen:
                    continue
                seen.add(key)

                matching_chunks = chunks_by_source.get((ev.source, ev.source_id), [])
                quote = dec.summary or dec.title
                ev_c_start, ev_c_end = ev.clean_start, ev.clean_end
                ev_r_start, ev_r_end = ev.raw_start, ev.raw_end
                if matching_chunks:
                    ch0 = matching_chunks[0]
                    same_span = (
                        (ev.raw_start is not None and (ev.raw_start, ev.raw_end) == (ch0.raw_start, ch0.raw_end))
                        or (ev.clean_start is not None and (ev.clean_start, ev.clean_end) == (ch0.clean_start, ch0.clean_end))
                    )
                    no_span = ev.raw_start is None and ev.clean_start is None
                    if same_span or no_span:
                        quote = ch0.text[:360]
                        if no_span and len(ch0.text) <= 360:
                            ev_c_start, ev_c_end = ch0.clean_start, ch0.clean_end
                            ev_r_start, ev_r_end = ch0.raw_start, ch0.raw_end

                merged.append(
                    EvidenceItemSchema(
                        claim=ev.claim or dec.title,
                        quote=quote,
                        source=ev.source,
                        source_id=ev.source_id,
                        url=ev.url,
                        author=ev.author,
                        timestamp=ev.timestamp or dec.decided_at or None,
                        clean_start=ev_c_start,
                        clean_end=ev_c_end,
                        raw_start=ev_r_start,
                        raw_end=ev_r_end,
                        decision_id=dec.decision_id,
                        access_scope=ev.access_scope,
                    )
                )

        for ch in chunks:
            key = (
                ch.source,
                ch.source_id,
                ch.clean_start,
                ch.clean_end,
                ch.raw_start,
                ch.raw_end,
            )
            if key in seen:
                continue
            seen.add(key)
            merged.append(
                EvidenceItemSchema(
                    claim="semantic_chunk",
                    quote=ch.text[:360],
                    source=ch.source,
                    source_id=ch.source_id,
                    url=ch.url,
                    author=ch.author,
                    timestamp=ch.timestamp,
                    clean_start=ch.clean_start,
                    clean_end=ch.clean_end,
                    raw_start=ch.raw_start,
                    raw_end=ch.raw_end,
                    decision_id=ch.decision_ids[0] if ch.decision_ids else None,
                    access_scope=ch.acl_scope or ch.access_scope,
                )
            )

        return merged

    def retrieve(
        self,
        *,
        workspace_id: str,
        plan: QueryRoutingPlan,
        user_acl: AclUserContext | None = None,
        allowed_access_scope: set[str] | None = None,
    ) -> HybridRetrievalResult:
        required = list(plan.required_retrieval_sources)
        if plan.intent == "unsupported" or not required:
            return HybridRetrievalResult(plan_intent=plan.intent)

        decisions: list[GraphDecisionRecord] = []
        chunks: list[VectorChunkHit] = []
        sources_queried: list[str] = []
        partial_failures: list[str] = []
        errors: list[str] = []

        if "graph" in required:
            sources_queried.append("graph")
            if self.graph_retriever is None:
                partial_failures.append("graph")
                errors.append("Neo4j graph retriever is not configured.")
            else:
                try:
                    gres = self.graph_retriever.retrieve(
                        workspace_id=workspace_id,
                        plan=plan,
                        user_acl=user_acl,
                    )
                    decisions = gres.decisions
                except Exception as exc:
                    partial_failures.append("graph")
                    errors.append(f"Graph retrieval failed: {exc}")

        if "vector" in required:
            sources_queried.append("vector")
            if self.vector_retriever is None:
                partial_failures.append("vector")
                errors.append("ChromaDB vector retriever is not configured.")
            else:
                try:
                    vres = self.vector_retriever.retrieve(
                        workspace_id=workspace_id,
                        plan=plan,
                        user_acl=user_acl,
                        allowed_access_scope=allowed_access_scope,
                    )
                    chunks = vres.chunks
                except (EmbeddingCredentialsError, EmbeddingDimensionError):
                    # Missing credentials or dimension mismatches are configuration errors, not silent partial drops
                    raise
                except EmbeddingProviderError as exc:
                    partial_failures.append("vector")
                    errors.append(f"Embedding provider failed during vector retrieval: {exc}")
                except Exception as exc:
                    partial_failures.append("vector")
                    errors.append(f"Vector retrieval failed: {exc}")

        if sources_queried and len(partial_failures) == len(sources_queried):
            raise RetrievalUnavailableError(
                "All required retrieval sources failed: " + "; ".join(errors)
            )

        evidence_items = self._merge_and_dedupe_evidence(decisions=decisions, chunks=chunks)

        return HybridRetrievalResult(
            plan_intent=plan.intent,
            decisions=decisions,
            chunks=chunks,
            evidence_items=evidence_items,
            sources_queried=sources_queried,
            partial_failures=partial_failures,
            errors=errors,
        )
