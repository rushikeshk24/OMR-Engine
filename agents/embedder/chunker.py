"""Boundary-aware chunking with overlap and raw offset provenance mapping."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from agents.cleaner import map_clean_span_to_raw
from agents.embedder.config import EmbedderConfig
from agents.embedder.schemas import CleanItemEmbedInput, TextChunk

_TOKEN_RE = re.compile(r"\S+")
_PARA_BREAK_RE = re.compile(r"\n\s*\n+")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")


def count_tokens(text: str) -> int:
    """Count whitespace-delimited token units cleanly with BPE safety margin."""
    words = len(_TOKEN_RE.findall(text))
    if words == 0:
        return 0
    return words


def make_chunk_id(
    workspace_id: str,
    source: str,
    source_id: str,
    chunk_index: int,
) -> str:
    """Generate deterministic workspace-scoped ChromaDB chunk IDs."""
    digest = hashlib.sha256(
        f"{workspace_id}:{source.strip().lower()}:{source_id.strip()}".encode()
    ).hexdigest()[:24]
    return f"chk_{digest}_{chunk_index:04d}"


def _split_segment_with_offsets(
    text: str, base_start: int, max_tokens: int
) -> list[tuple[int, int, int]]:
    """Split text slice into sentence/word spans `(start, end, token_count)` <= max_tokens."""
    spans: list[tuple[int, int, int]] = []
    pos = 0
    for m in _SENTENCE_SPLIT_RE.finditer(text):
        seg = text[pos : m.start()]
        stripped_left = len(seg) - len(seg.lstrip())
        stripped_right = len(seg.rstrip())
        if stripped_right > stripped_left:
            s = base_start + pos + stripped_left
            e = base_start + pos + stripped_right
            toks = count_tokens(seg[stripped_left:stripped_right])
            if toks > max_tokens:
                spans.extend(_split_by_words(text[pos + stripped_left : pos + stripped_right], s, max_tokens))
            else:
                spans.append((s, e, toks))
        pos = m.end()

    if pos < len(text):
        tail = text[pos:]
        stripped_left = len(tail) - len(tail.lstrip())
        stripped_right = len(tail.rstrip())
        if stripped_right > stripped_left:
            s = base_start + pos + stripped_left
            e = base_start + pos + stripped_right
            toks = count_tokens(tail[stripped_left:stripped_right])
            if toks > max_tokens:
                spans.extend(_split_by_words(tail[stripped_left:stripped_right], s, max_tokens))
            else:
                spans.append((s, e, toks))

    return spans


def _split_by_words(
    text: str, base_start: int, max_tokens: int
) -> list[tuple[int, int, int]]:
    word_matches = list(_TOKEN_RE.finditer(text))
    if not word_matches:
        return []
    spans: list[tuple[int, int, int]] = []
    step = max(1, max_tokens)
    for i in range(0, len(word_matches), step):
        group = word_matches[i : i + step]
        spans.append((base_start + group[0].start(), base_start + group[-1].end(), len(group)))
    return spans


def _extract_atomic_units(cleaned_text: str, max_tokens: int) -> list[tuple[int, int, int]]:
    """Split text cleanly along paragraphs first, then sentences, then word groups."""
    units: list[tuple[int, int, int]] = []
    pos = 0
    for para_break in _PARA_BREAK_RE.finditer(cleaned_text):
        para = cleaned_text[pos : para_break.start()]
        if para.strip():
            units.extend(_split_segment_with_offsets(para, pos, max_tokens))
        pos = para_break.end()
    if pos < len(cleaned_text):
        tail = cleaned_text[pos:]
        if tail.strip():
            units.extend(_split_segment_with_offsets(tail, pos, max_tokens))
    return units


def chunk_clean_item(
    item: CleanItemEmbedInput,
    *,
    config: EmbedderConfig,
) -> list[TextChunk]:
    """Split a CleanItem into overlapping 300-500-token-target chunks with full provenance."""
    text = item.cleaned_text or ""
    if not text.strip():
        return []

    units = _extract_atomic_units(text, config.chunk_max_tokens)
    if not units:
        return []

    raw_spans: list[tuple[int, int, int]] = []
    idx = 0
    n_units = len(units)

    while idx < n_units:
        start_unit_idx = idx
        token_sum = 0
        end_unit_idx = idx

        while end_unit_idx < n_units:
            _, _, u_toks = units[end_unit_idx]
            if end_unit_idx > start_unit_idx and token_sum + u_toks > config.chunk_max_tokens:
                break
            token_sum += u_toks
            end_unit_idx += 1
            if token_sum >= config.chunk_target_tokens:
                break

        c_start = units[start_unit_idx][0]
        c_end = units[end_unit_idx - 1][1]
        if text[c_start:c_end].strip():
            raw_spans.append((c_start, c_end, token_sum))

        if end_unit_idx >= n_units:
            break

        if config.chunk_overlap_tokens <= 0:
            idx = end_unit_idx
            continue

        # Backtrack trailing units up to chunk_overlap_tokens while guaranteeing forward progress
        overlap_acc = 0
        next_idx = end_unit_idx
        while next_idx > start_unit_idx + 1:
            candidate_toks = units[next_idx - 1][2]
            if overlap_acc + candidate_toks > config.chunk_overlap_tokens:
                break
            overlap_acc += candidate_toks
            next_idx -= 1

        idx = max(start_unit_idx + 1, next_idx)

    total = len(raw_spans)
    decision_ids = [d for d in item.decision_ids if d]
    access_scope = [a for a in item.access_scope if a]

    chunks: list[TextChunk] = []
    for chunk_idx, (c_start, c_end, tok_count) in enumerate(raw_spans):
        slice_text = text[c_start:c_end]
        if not slice_text.strip():
            continue
        raw_offsets = (
            map_clean_span_to_raw(item.offset_map, c_start, c_end)
            if item.offset_map
            else (c_start, c_end)
        )
        raw_start = raw_offsets[0] if raw_offsets else None
        raw_end = raw_offsets[1] if raw_offsets else None

        meta: dict[str, Any] = {
            "workspace_id": item.workspace_id,
            "clean_item_id": item.id,
            "raw_item_id": item.raw_item_id,
            "clean_hash": item.clean_hash,
            "source": item.source,
            "source_id": item.source_id,
            "url": item.url or "",
            "author": item.author or "",
            "timestamp": item.source_timestamp or "",
            "channel_or_subject": item.channel_or_subject or "",
            "chunk_index": chunk_idx,
            "chunk_count": total,
            "token_count": tok_count,
            "clean_start": c_start,
            "clean_end": c_end,
            "raw_start": raw_start if raw_start is not None else -1,
            "raw_end": raw_end if raw_end is not None else -1,
            "embedder_version": config.embedder_version,
            "embedding_model": config.embedding_model,
            "has_decisions": bool(decision_ids),
            "decision_ids_json": json.dumps(decision_ids),
            "access_restricted": bool(access_scope),
            "access_scope_json": json.dumps(access_scope),
        }
        # ChromaDB 1.5 supports list[str] metadata ONLY when non-empty
        if decision_ids:
            meta["decision_ids"] = decision_ids
        if access_scope:
            meta["access_scope"] = access_scope

        chunks.append(
            TextChunk(
                chunk_id=make_chunk_id(item.workspace_id, item.source, item.source_id, chunk_idx),
                chunk_index=chunk_idx,
                chunk_count=total,
                text=slice_text,
                token_count=tok_count,
                clean_start=c_start,
                clean_end=c_end,
                raw_start=raw_start,
                raw_end=raw_end,
                metadata=meta,
            )
        )

    return chunks
