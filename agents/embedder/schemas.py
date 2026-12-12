"""Schemas and DTOs for the Embedder Agent."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class CleanItemEmbedInput:
    """Normalized projection of a CleanItem with linked Decision IDs."""

    id: str
    workspace_id: str
    raw_item_id: str
    source: str
    source_id: str
    cleaned_text: str
    clean_hash: str
    author: str | None = None
    channel_or_subject: str | None = None
    url: str | None = None
    source_timestamp: str | None = None
    access_scope: list[str] = field(default_factory=list)
    acl_scope: dict[str, Any] | None = None
    offset_map: list[dict[str, Any]] = field(default_factory=list)
    decision_ids: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class TextChunk:
    """Deterministic text chunk carrying cleaned & raw character offset provenance."""

    chunk_id: str
    chunk_index: int
    chunk_count: int
    text: str
    token_count: int
    clean_start: int
    clean_end: int
    raw_start: int | None
    raw_end: int | None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class EmbedRunResult:
    workspace_id: str
    embedder_version: str
    embedding_model: str
    items_processed: int
    items_updated: int
    items_skipped: int
    chunks_upserted: int
    chunks_deleted: int
    chunk_ids: list[str] = field(default_factory=list)


@dataclass
class EmbeddingStats:
    workspace_id: str
    collection_name: str
    total_chunks: int
    chunks_by_source: dict[str, int]
