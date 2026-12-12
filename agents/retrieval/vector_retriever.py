"""Workspace-isolated, ACL-aware ChromaDB semantic retriever."""

from __future__ import annotations

import json

from agents.acl import AclUserContext, can_view_evidence, normalize_acl_scope
from agents.embedder.embedder import ChromaVectorRepository
from agents.embedder.embedding_provider import BaseEmbeddingProvider
from agents.query_router.schemas import QueryRoutingPlan
from agents.retrieval.config import RetrievalConfig
from agents.retrieval.schemas import VectorChunkHit, VectorRetrievalResult


class WorkspaceVectorRetriever:
    """Embeds queries via configured provider and searches `org_chunks` with strict ACL filters."""

    def __init__(
        self,
        *,
        repository: ChromaVectorRepository,
        embedding_provider: BaseEmbeddingProvider,
        config: RetrievalConfig | None = None,
    ) -> None:
        self.repository = repository
        self.embedding_provider = embedding_provider
        self.config = config or RetrievalConfig()

    def retrieve(
        self,
        *,
        workspace_id: str,
        plan: QueryRoutingPlan,
        user_acl: AclUserContext | None = None,
        allowed_access_scope: set[str] | None = None,
    ) -> VectorRetrievalResult:
        query_vectors = self.embedding_provider.embed_texts([plan.normalized_query])
        query_vec = query_vectors[0]

        raw_hits: list[dict] = []
        seen_ids: set[str] = set()

        # If router resolved explicit decision IDs, prioritize chunks tied to them first
        for dec_id in plan.decision_ids[:3]:
            for hit in self.repository.query_chunks(
                workspace_id=workspace_id,
                query_embedding=query_vec,
                n_results=self.config.vector_top_k,
                user_acl=user_acl,
                allowed_access_scope=allowed_access_scope,
                decision_id=dec_id,
            ):
                if hit["chunk_id"] not in seen_ids:
                    seen_ids.add(hit["chunk_id"])
                    raw_hits.append(hit)

        # Also query workspace-wide semantically so supporting unlinked context isn't missed
        for hit in self.repository.query_chunks(
            workspace_id=workspace_id,
            query_embedding=query_vec,
            n_results=self.config.vector_top_k,
            user_acl=user_acl,
            allowed_access_scope=allowed_access_scope,
        ):
            if hit["chunk_id"] not in seen_ids:
                seen_ids.add(hit["chunk_id"])
                raw_hits.append(hit)

        formatted: list[VectorChunkHit] = []
        for hit in raw_hits:
            meta = dict(hit.get("metadata") or {})
            if user_acl is not None and not can_view_evidence(
                user_acl, meta, workspace_id=workspace_id
            ):
                continue
            dist = float(hit.get("distance") or 0.0)
            sim = round(1.0 - dist, 4)
            if sim < self.config.vector_similarity_threshold:
                continue

            dec_ids = json.loads(meta.get("decision_ids_json") or "[]")
            scope = json.loads(meta.get("access_scope_json") or "[]")
            acl_dict = normalize_acl_scope(
                {
                    "visibility": meta.get("visibility"),
                    "person_ids": json.loads(meta.get("person_ids_json") or "[]"),
                    "group_ids": json.loads(meta.get("group_ids_json") or "[]"),
                }
                if ("visibility" in meta or "person_ids_json" in meta or "group_ids_json" in meta)
                else scope
            )
            raw_s = meta.get("raw_start")
            raw_e = meta.get("raw_end")
            clean_s = meta.get("clean_start")
            clean_e = meta.get("clean_end")

            formatted.append(
                VectorChunkHit(
                    chunk_id=str(hit["chunk_id"]),
                    text=str(hit.get("document") or ""),
                    similarity=sim,
                    distance=round(dist, 4),
                    source=str(meta.get("source") or "unknown"),
                    source_id=str(meta.get("source_id") or ""),
                    url=meta.get("url") or None,
                    author=meta.get("author") or None,
                    timestamp=meta.get("timestamp") or None,
                    channel_or_subject=meta.get("channel_or_subject") or None,
                    clean_start=int(clean_s) if clean_s is not None and int(clean_s) >= 0 else None,
                    clean_end=int(clean_e) if clean_e is not None and int(clean_e) > 0 else None,
                    raw_start=int(raw_s) if raw_s is not None and int(raw_s) >= 0 else None,
                    raw_end=int(raw_e) if raw_e is not None and int(raw_e) > 0 else None,
                    decision_ids=list(dec_ids),
                    access_scope=list(scope),
                    acl_scope=acl_dict,
                )
            )

        formatted.sort(key=lambda c: c.similarity, reverse=True)
        return VectorRetrievalResult(chunks=formatted[: self.config.vector_top_k])
