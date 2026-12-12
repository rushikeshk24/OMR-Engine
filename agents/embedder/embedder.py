"""Embedder Agent and ChromaDB repository enforcing workspace isolation and ACL metadata."""

from __future__ import annotations

import json
import time
from typing import Any

from agents.acl import AclUserContext, build_chroma_filter, can_view_evidence
from agents.embedder.chunker import chunk_clean_item
from agents.embedder.config import EmbedderConfig
from agents.embedder.embedding_provider import BaseEmbeddingProvider
from agents.embedder.schemas import CleanItemEmbedInput, EmbeddingStats, EmbedRunResult, TextChunk


class EmbedderPersistenceError(RuntimeError):
    """Raised when ChromaDB vector persistence fails after retries."""


class ChromaVectorRepository:
    """Retry-capable ChromaDB `org_chunks` repository enforcing workspace and ACL filters."""

    def __init__(self, collection: Any, config: EmbedderConfig | None = None) -> None:
        self.collection = collection
        self.config = config or EmbedderConfig()

    def _run_with_retry(self, fn: Any) -> Any:
        last_exc: Exception | None = None
        for attempt in range(1, self.config.max_retries + 1):
            try:
                return fn()
            except Exception as exc:
                last_exc = exc
                if attempt >= self.config.max_retries:
                    break
                delay = self.config.retry_base_delay_seconds * (2 ** (attempt - 1))
                if delay > 0:
                    time.sleep(delay)
        raise EmbedderPersistenceError(
            f"ChromaDB operation failed after {self.config.max_retries} attempts: {last_exc}"
        ) from last_exc

    def get_existing_chunks_for_item(
        self, *, workspace_id: str, clean_item_id: str
    ) -> tuple[list[str], list[dict[str, Any]]]:
        where = {"$and": [{"workspace_id": workspace_id}, {"clean_item_id": clean_item_id}]}
        res = self._run_with_retry(
            lambda: self.collection.get(where=where, include=["metadatas"])
        )
        ids = list(res.get("ids") or [])
        metas = list(res.get("metadatas") or [])
        return ids, metas

    def upsert_chunks(
        self,
        *,
        chunks: list[TextChunk],
        embeddings: list[list[float]],
    ) -> None:
        if not chunks:
            return
        ids = [c.chunk_id for c in chunks]
        documents = [c.text for c in chunks]
        metadatas = [c.metadata for c in chunks]
        self._run_with_retry(
            lambda: self.collection.upsert(
                ids=ids,
                embeddings=embeddings,
                documents=documents,
                metadatas=metadatas,
            )
        )

    def delete_chunk_ids(self, chunk_ids: list[str]) -> int:
        if not chunk_ids:
            return 0
        self._run_with_retry(lambda: self.collection.delete(ids=chunk_ids))
        return len(chunk_ids)

    def delete_source(
        self,
        *,
        workspace_id: str,
        source_id: str,
        source: str | None = None,
    ) -> int:
        conditions: list[dict[str, Any]] = [
            {"workspace_id": workspace_id},
            {"source_id": source_id},
        ]
        if source:
            conditions.append({"source": source.strip().lower()})
        where = {"$and": conditions}
        existing = self._run_with_retry(
            lambda: self.collection.get(where=where, include=[])
        )
        ids = list(existing.get("ids") or [])
        if not ids:
            return 0
        self._run_with_retry(lambda: self.collection.delete(ids=ids))
        return len(ids)

    def get_stats(self, *, workspace_id: str, collection_name: str = "org_chunks") -> EmbeddingStats:
        res = self._run_with_retry(
            lambda: self.collection.get(
                where={"workspace_id": workspace_id},
                include=["metadatas"],
            )
        )
        metas = list(res.get("metadatas") or [])
        by_source: dict[str, int] = {}
        for m in metas:
            src = str((m or {}).get("source") or "unknown")
            by_source[src] = by_source.get(src, 0) + 1
        return EmbeddingStats(
            workspace_id=workspace_id,
            collection_name=collection_name,
            total_chunks=len(list(res.get("ids") or [])),
            chunks_by_source=by_source,
        )

    def query_chunks(
        self,
        *,
        workspace_id: str,
        query_embedding: list[float],
        n_results: int = 5,
        user_acl: AclUserContext | None = None,
        allowed_access_scope: set[str] | None = None,
        decision_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Retrieve workspace-isolated chunks respecting source access_scope permissions."""
        if user_acl is not None:
            where = build_chroma_filter(user_acl, decision_id=decision_id)
        elif allowed_access_scope is not None:
            legacy_acl = AclUserContext(
                user_id="",
                workspace_id=workspace_id,
                legacy_scopes=frozenset(allowed_access_scope),
            )
            where = build_chroma_filter(legacy_acl, decision_id=decision_id)
        elif decision_id:
            where = {
                "$and": [
                    {"workspace_id": workspace_id},
                    {"decision_ids": {"$contains": decision_id}},
                ]
            }
        else:
            where = {"workspace_id": workspace_id}

        raw = self._run_with_retry(
            lambda: self.collection.query(
                query_embeddings=[query_embedding],
                n_results=max(n_results * 2, n_results),
                where=where,
                include=["documents", "metadatas", "distances"],
            )
        )
        ids_batch = (raw.get("ids") or [[]])[0]
        docs_batch = (raw.get("documents") or [[]])[0]
        metas_batch = (raw.get("metadatas") or [[]])[0]
        dists_batch = (raw.get("distances") or [[]])[0]

        results: list[dict[str, Any]] = []
        for cid, doc, meta, dist in zip(
            ids_batch, docs_batch, metas_batch, dists_batch, strict=False
        ):
            m = dict(meta or {})
            if m.get("workspace_id") != workspace_id:
                continue
            if user_acl is not None:
                if not can_view_evidence(user_acl, m, workspace_id=workspace_id):
                    continue
            elif m.get("access_restricted") and allowed_access_scope is not None:
                chunk_scope = set(json.loads(m.get("access_scope_json") or "[]"))
                if chunk_scope and not (chunk_scope & allowed_access_scope):
                    continue
            results.append(
                {
                    "chunk_id": cid,
                    "document": doc,
                    "metadata": m,
                    "distance": dist,
                }
            )
            if len(results) >= n_results:
                break
        return results


class EmbedderAgent:
    """Chunks CleanItems, creates vector embeddings, and upserts incrementally to ChromaDB."""

    def __init__(
        self,
        *,
        provider: BaseEmbeddingProvider,
        repository: ChromaVectorRepository,
        config: EmbedderConfig | None = None,
    ) -> None:
        self.provider = provider
        self.repository = repository
        self.config = config or EmbedderConfig(
            embedding_provider=provider.provider_name,
            embedding_model=provider.model_name,
            embedding_dimensions=provider.dimensions,
        )

    def _is_up_to_date(
        self,
        *,
        item: CleanItemEmbedInput,
        chunks: list[TextChunk],
        existing_ids: list[str],
        existing_metas: list[dict[str, Any]],
    ) -> bool:
        expected_ids = {c.chunk_id for c in chunks}
        if set(existing_ids) != expected_ids or len(existing_ids) != len(chunks):
            return False
        expected_dec_json = json.dumps([d for d in item.decision_ids if d])
        expected_scope_json = json.dumps([a for a in item.access_scope if a])
        expected_meta = chunks[0].metadata if chunks else {}
        for meta in existing_metas:
            m = meta or {}
            if (
                m.get("clean_hash") != item.clean_hash
                or m.get("embedder_version") != self.config.embedder_version
                or m.get("embedding_model") != self.provider.model_name
                or m.get("decision_ids_json") != expected_dec_json
                or m.get("access_scope_json") != expected_scope_json
                or m.get("visibility") != expected_meta.get("visibility")
                or m.get("person_ids_json") != expected_meta.get("person_ids_json")
                or m.get("group_ids_json") != expected_meta.get("group_ids_json")
            ):
                return False
        return True

    def embed_items(
        self,
        *,
        workspace_id: str,
        items: list[CleanItemEmbedInput],
        force: bool = False,
    ) -> EmbedRunResult:
        """Chunk, embed, and upsert CleanItems incrementally without duplicate chunks."""
        scoped_items = [i for i in items if i.workspace_id == workspace_id]

        items_processed = 0
        items_updated = 0
        items_skipped = 0
        chunks_upserted = 0
        chunks_deleted = 0
        all_chunk_ids: list[str] = []

        for item in scoped_items:
            chunks = chunk_clean_item(item, config=self.config)
            # Ensure metadata records actual provider model_name even if config differed
            for c in chunks:
                c.metadata["embedding_model"] = self.provider.model_name

            existing_ids, existing_metas = self.repository.get_existing_chunks_for_item(
                workspace_id=workspace_id,
                clean_item_id=item.id,
            )

            if not chunks:
                if existing_ids:
                    chunks_deleted += self.repository.delete_chunk_ids(existing_ids)
                items_skipped += 1
                continue

            if not force and self._is_up_to_date(
                item=item,
                chunks=chunks,
                existing_ids=existing_ids,
                existing_metas=existing_metas,
            ):
                items_skipped += 1
                all_chunk_ids.extend(c.chunk_id for c in chunks)
                continue

            # Embed in configured batches
            vectors: list[list[float]] = []
            texts = [c.text for c in chunks]
            for start in range(0, len(texts), self.config.batch_size):
                batch_texts = texts[start : start + self.config.batch_size]
                vectors.extend(self.provider.embed_texts(batch_texts))

            # Remove obsolete chunk IDs if the document shrank or chunk boundaries changed
            new_ids = {c.chunk_id for c in chunks}
            obsolete_ids = [eid for eid in existing_ids if eid not in new_ids]
            if obsolete_ids:
                chunks_deleted += self.repository.delete_chunk_ids(obsolete_ids)

            self.repository.upsert_chunks(chunks=chunks, embeddings=vectors)
            chunks_upserted += len(chunks)
            all_chunk_ids.extend(c.chunk_id for c in chunks)
            if existing_ids:
                items_updated += 1
            else:
                items_processed += 1

        return EmbedRunResult(
            workspace_id=workspace_id,
            embedder_version=self.config.embedder_version,
            embedding_model=self.provider.model_name,
            items_processed=items_processed,
            items_updated=items_updated,
            items_skipped=items_skipped,
            chunks_upserted=chunks_upserted,
            chunks_deleted=chunks_deleted,
            chunk_ids=all_chunk_ids,
        )
