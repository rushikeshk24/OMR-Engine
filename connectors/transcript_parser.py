"""Meeting transcript parser and validator (.txt and .vtt)."""

from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ALLOWED_TRANSCRIPT_EXTENSIONS = {".txt", ".vtt"}
MAX_TRANSCRIPT_BYTES = 5 * 1024 * 1024  # 5 MB

_VTT_TIMESTAMP_RE = re.compile(
    r"^\s*\d{2}:\d{2}(?::\d{2})?[.,]\d{3}\s*-->\s*\d{2}:\d{2}(?::\d{2})?[.,]\d{3}.*$"
)
_VTT_TAG_RE = re.compile(r"<v\s+([^>]+)>")
_SPEAKER_PREFIX_RE = re.compile(r"^(?:\[\d{1,2}:\d{2}(?::\d{2})?\]\s*)?([A-Za-z][A-Za-z0-9 ._-]{1,40}):\s+(.+)$")


class TranscriptValidationError(ValueError):
    """Raised when an uploaded transcript fails extension, size, or encoding checks."""


def parse_transcript_upload(
    *,
    filename: str,
    raw_bytes: bytes,
    title: str | None = None,
    meeting_date: datetime | None = None,
) -> dict[str, Any]:
    """Validate `.txt`/`.vtt` upload bytes and normalize to a Collector `RawItemIngest` dict."""
    clean_name = Path(filename or "").name.strip()
    ext = Path(clean_name).suffix.lower()
    if ext not in ALLOWED_TRANSCRIPT_EXTENSIONS:
        raise TranscriptValidationError(
            f"Unsupported transcript format '{ext or 'none'}'. Allowed formats: .txt, .vtt"
        )

    if not raw_bytes:
        raise TranscriptValidationError("Uploaded transcript file is empty")

    if len(raw_bytes) > MAX_TRANSCRIPT_BYTES:
        raise TranscriptValidationError(
            f"Transcript file exceeds maximum allowed size of {MAX_TRANSCRIPT_BYTES // (1024 * 1024)} MB"
        )

    try:
        decoded = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise TranscriptValidationError("Transcript file must be valid UTF-8 text") from exc

    speakers: list[str] = []
    cleaned_lines: list[str] = []
    cue_count = 0

    for line in decoded.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if ext == ".vtt":
            if stripped.upper().startswith("WEBVTT") or stripped.startswith("NOTE"):
                continue
            if stripped.isdigit():
                continue
            if _VTT_TIMESTAMP_RE.match(stripped):
                cue_count += 1
                continue
            vtt_speaker = _VTT_TAG_RE.search(stripped)
            if vtt_speaker:
                speaker_name = vtt_speaker.group(1).strip()
                if speaker_name and speaker_name not in speakers:
                    speakers.append(speaker_name)
                stripped = _VTT_TAG_RE.sub(f"{speaker_name}: ", stripped).replace("</v>", "").strip()

        speaker_match = _SPEAKER_PREFIX_RE.match(stripped)
        if speaker_match:
            sp_name = speaker_match.group(1).strip()
            if sp_name and sp_name not in speakers:
                speakers.append(sp_name)

        cleaned_lines.append(stripped)

    normalized_text = "\n".join(cleaned_lines).strip()
    if not normalized_text:
        raise TranscriptValidationError("Transcript contains no readable dialogue or text")

    digest = hashlib.sha256(normalized_text.encode("utf-8")).hexdigest()[:16]
    stem = Path(clean_name).stem or "transcript"
    source_id = f"transcript_{stem}_{digest}"

    source_ts = meeting_date or datetime.now(UTC)
    if source_ts.tzinfo is None:
        source_ts = source_ts.replace(tzinfo=UTC)
    else:
        source_ts = source_ts.astimezone(UTC)

    return {
        "source": "meetings",
        "source_id": source_id,
        "author": speakers[0] if speakers else None,
        "channel_or_subject": (title or stem).strip(),
        "url": None,
        "access_scope": ["workspace:public", "source:meetings"],
        "raw_text": normalized_text,
        "source_timestamp": source_ts,
        "source_metadata": {
            "file_name": clean_name,
            "file_ext": ext,
            "size_bytes": len(raw_bytes),
            "speakers": speakers,
            "cue_count": cue_count if ext == ".vtt" else None,
            "line_count": len(cleaned_lines),
        },
    }
