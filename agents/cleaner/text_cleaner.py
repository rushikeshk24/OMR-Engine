"""Cleaner & PII Redaction Agent transforming RawItem into CleanItem with exact offset mapping."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Any

from agents.cleaner.config import CleanerConfig, PiiPattern

_LINE_WITH_NL_RE = re.compile(r"[^\n]*\n?")

_SIGNATURE_START_RE = re.compile(
    r"^\s*(?:--\s*$|---+\s*$|"
    r"(?:best|warm|kind)?\s*regards[,!]?\s*$|"
    r"(?:thanks|thank you|cheers|sincerely|best)[,!]?\s*$|"
    r"sent from my (?:iphone|ipad|android|pixel|mobile).*$)",
    re.IGNORECASE,
)

_REPLY_HEADER_RE = re.compile(
    r"^\s*(?:"
    r"on\s+.{4,120}\s+wrote:\s*$|"
    r"-{2,}\s*original message\s*-{2,}\s*$|"
    r"-{2,}\s*forwarded message\s*-{2,}\s*$|"
    r"from:\s+.+\bsent:\s+.+|"
    r"________________________________+"
    r")",
    re.IGNORECASE,
)

_QUOTED_LINE_RE = re.compile(r"^\s*>+")


@dataclass(frozen=True)
class OffsetSegment:
    """Maps a contiguous slice of `cleaned_text` back to `raw_text`."""

    clean_start: int
    clean_end: int
    raw_start: int
    raw_end: int
    kind: str  # "verbatim" or "redacted:<pii_type>"

    def to_dict(self) -> dict[str, Any]:
        return {
            "clean_start": self.clean_start,
            "clean_end": self.clean_end,
            "raw_start": self.raw_start,
            "raw_end": self.raw_end,
            "kind": self.kind,
        }


@dataclass
class CleanerResult:
    """Output produced by CleanerAgent without mutating the source RawItem."""

    cleaned_text: str
    cleaned_author: str | None
    clean_hash: str
    status: str  # "cleaned" or "empty"
    offset_map: list[OffsetSegment] = field(default_factory=list)
    redaction_summary: dict[str, Any] = field(default_factory=dict)


def map_clean_span_to_raw(
    offset_map: list[dict[str, Any]] | list[OffsetSegment],
    clean_start: int,
    clean_end: int,
) -> tuple[int, int] | None:
    """Translate a character span `[clean_start, clean_end)` back to `RawItem.raw_text` offsets."""
    if clean_start < 0 or clean_end <= clean_start or not offset_map:
        return None

    raw_starts: list[int] = []
    raw_ends: list[int] = []

    for seg in offset_map:
        c_start = seg.clean_start if isinstance(seg, OffsetSegment) else int(seg["clean_start"])
        c_end = seg.clean_end if isinstance(seg, OffsetSegment) else int(seg["clean_end"])
        r_start = seg.raw_start if isinstance(seg, OffsetSegment) else int(seg["raw_start"])
        r_end = seg.raw_end if isinstance(seg, OffsetSegment) else int(seg["raw_end"])
        kind = seg.kind if isinstance(seg, OffsetSegment) else str(seg["kind"])

        if c_end <= clean_start or c_start >= clean_end:
            continue

        if kind == "verbatim":
            delta_start = max(0, clean_start - c_start)
            delta_end = min(c_end - c_start, clean_end - c_start)
            raw_starts.append(r_start + delta_start)
            raw_ends.append(r_start + delta_end)
        else:
            raw_starts.append(r_start)
            raw_ends.append(r_end)

    if not raw_starts:
        return None
    return min(raw_starts), max(raw_ends)


def _find_pii_matches(
    text: str, patterns: tuple[PiiPattern, ...]
) -> list[tuple[int, int, PiiPattern]]:
    raw_matches: list[tuple[int, int, PiiPattern]] = []
    for p in patterns:
        for match in p.pattern.finditer(text):
            raw_matches.append((match.start(), match.end(), p))

    # Sort by earliest start, then longest match, and resolve overlaps non-destructively
    raw_matches.sort(key=lambda item: (item[0], -(item[1] - item[0])))
    selected: list[tuple[int, int, PiiPattern]] = []
    cursor = 0
    for start, end, p in raw_matches:
        if start < cursor:
            continue
        selected.append((start, end, p))
        cursor = end
    return selected


class CleanerAgent:
    """Deterministic noise-removal and PII-redaction agent preserving provenance spans."""

    def __init__(self, config: CleanerConfig | None = None) -> None:
        self.config = config or CleanerConfig()

    def redact_string(self, text: str | None) -> str | None:
        """Redact PII from short metadata fields such as author strings."""
        if not text:
            return text
        if not self.config.redact_pii:
            return text
        matches = _find_pii_matches(text, self.config.active_patterns)
        if not matches:
            return text
        parts: list[str] = []
        cursor = 0
        for start, end, pat in matches:
            if start > cursor:
                parts.append(text[cursor:start])
            parts.append(pat.placeholder)
            cursor = end
        if cursor < len(text):
            parts.append(text[cursor:])
        return "".join(parts)

    def clean_text(self, raw_text: str, *, author: str | None = None) -> CleanerResult:
        """Clean `raw_text` and return cleaned text, exact offset map, and redaction counts."""
        if not raw_text or not raw_text.strip():
            empty_hash = hashlib.sha256(b"").hexdigest()
            return CleanerResult(
                cleaned_text="",
                cleaned_author=self.redact_string(author),
                clean_hash=empty_hash,
                status="empty",
                offset_map=[],
                redaction_summary={
                    "pii_counts": {},
                    "total_pii_redacted": 0,
                    "signatures_removed": 0,
                    "quotes_removed": 0,
                    "repeated_lines_removed": 0,
                    "pii_redacted": self.config.redact_pii,
                },
            )

        # Split into exact line slices preserving raw character indices
        line_spans: list[tuple[int, int, str]] = []
        for m in _LINE_WITH_NL_RE.finditer(raw_text):
            if m.start() == m.end():
                continue
            line_spans.append((m.start(), m.end(), m.group(0)))

        kept_spans: list[tuple[int, int]] = []
        signatures_removed = 0
        quotes_removed = 0
        repeated_lines_removed = 0

        in_quoted_reply_tail = False
        in_signature_tail = False
        last_kept_normalized: str | None = None

        for idx, (start, end, line) in enumerate(line_spans):
            content = line.rstrip("\r\n")
            stripped = content.strip()

            if in_quoted_reply_tail:
                quotes_removed += 1
                continue

            if in_signature_tail:
                signatures_removed += 1
                continue

            if self.config.remove_quoted_replies:
                if _QUOTED_LINE_RE.match(content):
                    quotes_removed += 1
                    continue
                if _REPLY_HEADER_RE.match(content):
                    in_quoted_reply_tail = True
                    quotes_removed += 1
                    continue

            if self.config.remove_signatures and _SIGNATURE_START_RE.match(content):
                # Only treat sign-off words (Regards/Thanks/--) as signature if near tail or <= 5 lines left
                remaining = len(line_spans) - idx - 1
                is_explicit_sep = content.strip().startswith("--") or "sent from my" in content.lower()
                if is_explicit_sep or remaining <= 6:
                    in_signature_tail = True
                    signatures_removed += 1
                    continue

            if self.config.deduplicate_repeated_lines and stripped:
                norm = " ".join(stripped.lower().split())
                if norm == last_kept_normalized:
                    repeated_lines_removed += 1
                    continue
                last_kept_normalized = norm
            elif not stripped:
                # Collapse consecutive blank lines
                if kept_spans and not raw_text[kept_spans[-1][0] : kept_spans[-1][1]].strip():
                    repeated_lines_removed += 1
                    continue

            kept_spans.append((start, end))

        # Trim leading/trailing blank-only kept spans
        while kept_spans and not raw_text[kept_spans[0][0] : kept_spans[0][1]].strip():
            kept_spans.pop(0)
        while kept_spans and not raw_text[kept_spans[-1][0] : kept_spans[-1][1]].strip():
            kept_spans.pop()

        # Merge adjacent kept spans into contiguous raw blocks for clean PII scanning
        merged_blocks: list[tuple[int, int]] = []
        for s, e in kept_spans:
            if merged_blocks and merged_blocks[-1][1] == s:
                merged_blocks[-1] = (merged_blocks[-1][0], e)
            else:
                merged_blocks.append((s, e))

        cleaned_parts: list[str] = []
        offset_map: list[OffsetSegment] = []
        pii_counts: dict[str, int] = {}
        clean_cursor = 0

        for block_idx, (b_start, b_end) in enumerate(merged_blocks):
            if block_idx > 0 and cleaned_parts and not cleaned_parts[-1].endswith("\n"):
                cleaned_parts.append("\n")
                clean_cursor += 1

            block_text = raw_text[b_start:b_end]
            # Strip trailing newline on the very last block if present
            if block_idx == len(merged_blocks) - 1:
                trimmed = block_text.rstrip("\r\n")
                b_end = b_start + len(trimmed)
                block_text = trimmed

            if not block_text:
                continue

            matches = (
                _find_pii_matches(block_text, self.config.active_patterns)
                if self.config.redact_pii
                else []
            )
            local_cursor = 0
            for m_start, m_end, pat in matches:
                if m_start > local_cursor:
                    seg_text = block_text[local_cursor:m_start]
                    cleaned_parts.append(seg_text)
                    seg_len = len(seg_text)
                    offset_map.append(
                        OffsetSegment(
                            clean_start=clean_cursor,
                            clean_end=clean_cursor + seg_len,
                            raw_start=b_start + local_cursor,
                            raw_end=b_start + m_start,
                            kind="verbatim",
                        )
                    )
                    clean_cursor += seg_len

                placeholder = pat.placeholder
                cleaned_parts.append(placeholder)
                p_len = len(placeholder)
                offset_map.append(
                    OffsetSegment(
                        clean_start=clean_cursor,
                        clean_end=clean_cursor + p_len,
                        raw_start=b_start + m_start,
                        raw_end=b_start + m_end,
                        kind=f"redacted:{pat.name}",
                    )
                )
                clean_cursor += p_len
                pii_counts[pat.name] = pii_counts.get(pat.name, 0) + 1
                local_cursor = m_end

            if local_cursor < len(block_text):
                tail_text = block_text[local_cursor:]
                cleaned_parts.append(tail_text)
                tail_len = len(tail_text)
                offset_map.append(
                    OffsetSegment(
                        clean_start=clean_cursor,
                        clean_end=clean_cursor + tail_len,
                        raw_start=b_start + local_cursor,
                        raw_end=b_end,
                        kind="verbatim",
                    )
                )
                clean_cursor += tail_len

        cleaned_text = "".join(cleaned_parts)
        status = "cleaned" if cleaned_text.strip() else "empty"
        clean_hash = hashlib.sha256(cleaned_text.encode("utf-8")).hexdigest()

        return CleanerResult(
            cleaned_text=cleaned_text,
            cleaned_author=self.redact_string(author),
            clean_hash=clean_hash,
            status=status,
            offset_map=offset_map,
            redaction_summary={
                "pii_counts": pii_counts,
                "total_pii_redacted": sum(pii_counts.values()),
                "signatures_removed": signatures_removed,
                "quotes_removed": quotes_removed,
                "repeated_lines_removed": repeated_lines_removed,
                "pii_redacted": self.config.redact_pii,
            },
        )
