"""Decision Extractor Agent enforcing grounded evidence spans and raw offset mapping."""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from agents.acl import normalize_acl_scope
from agents.cleaner import map_clean_span_to_raw
from agents.extractor.provider import BaseExtractionProvider, ExtractorOutputError
from agents.extractor.schemas import (
    DecisionCandidatePayload,
    ExtractedEvidenceSpan,
    ExtractionResult,
    ExtractorConfig,
)


def _anchor_quote_in_cleaned_text(
    cleaned_text: str,
    quote: str,
    clean_start: int | None,
    clean_end: int | None,
) -> tuple[int, int] | None:
    """Verify `quote` exists verbatim in `cleaned_text` and return exact `(start, end)`."""
    if (
        clean_start is not None
        and clean_end is not None
        and 0 <= clean_start < clean_end <= len(cleaned_text)
        and cleaned_text[clean_start:clean_end] == quote
    ):
        return clean_start, clean_end

    idx = cleaned_text.find(quote)
    if idx != -1:
        return idx, idx + len(quote)
    return None


class ExtractorAgent:
    """Extracts structured DecisionCandidate records verified against CleanItem & RawItem offsets."""

    def __init__(
        self,
        *,
        provider: BaseExtractionProvider,
        config: ExtractorConfig | None = None,
    ) -> None:
        self.provider = provider
        self.config = config or ExtractorConfig(
            provider_name=provider.provider_name,
            model_name=provider.model_name,
        )

    def extract(
        self,
        *,
        cleaned_text: str,
        offset_map: list[dict[str, Any]],
        source: str,
        source_id: str,
        channel_or_subject: str | None = None,
        author: str | None = None,
        url: str | None = None,
        source_timestamp: str | None = None,
        access_scope: dict[str, Any] | list[str] | None = None,
    ) -> ExtractionResult:
        if not cleaned_text or not cleaned_text.strip():
            return ExtractionResult(
                status="rejected_unsupported",
                candidate=None,
                rejection_reason="Cannot extract decision from empty cleaned text.",
                extractor_version=self.config.extractor_version,
                provider_name=self.provider.provider_name,
                model_name=self.provider.model_name,
            )

        raw_dict = self.provider.extract_raw(
            cleaned_text=cleaned_text,
            source=source,
            channel_or_subject=channel_or_subject,
            author=author,
            source_timestamp=source_timestamp,
        )

        try:
            parsed = DecisionCandidatePayload.model_validate(raw_dict)
        except ValidationError as exc:
            raise ExtractorOutputError(f"Extraction payload failed schema validation: {exc}") from exc

        resolved_acl = normalize_acl_scope(access_scope) if access_scope is not None else None
        verified_evidence: list[ExtractedEvidenceSpan] = []
        for span in parsed.evidence:
            anchored = _anchor_quote_in_cleaned_text(
                cleaned_text, span.quote, span.clean_start, span.clean_end
            )
            if anchored is None:
                # Drop unsupported/hallucinated evidence quotes
                continue
            c_start, c_end = anchored
            raw_offsets = map_clean_span_to_raw(offset_map, c_start, c_end)
            verified_evidence.append(
                ExtractedEvidenceSpan(
                    claim=span.claim,
                    quote=span.quote,
                    clean_start=c_start,
                    clean_end=c_end,
                    raw_start=raw_offsets[0] if raw_offsets else None,
                    raw_end=raw_offsets[1] if raw_offsets else None,
                    source=source,
                    source_id=source_id,
                    author=author,
                    url=url,
                    timestamp=source_timestamp,
                    access_scope=resolved_acl or span.access_scope,
                )
            )

        if not verified_evidence:
            return ExtractionResult(
                status="rejected_unsupported",
                candidate=None,
                rejection_reason="Rejected extraction: no evidence spans matched cleaned_text verbatim.",
                extractor_version=self.config.extractor_version,
                provider_name=self.provider.provider_name,
                model_name=self.provider.model_name,
            )

        grounded_candidate = parsed.model_copy(update={"evidence": verified_evidence})
        return ExtractionResult(
            status="extracted",
            candidate=grounded_candidate,
            rejection_reason=None,
            extractor_version=self.config.extractor_version,
            provider_name=self.provider.provider_name,
            model_name=self.provider.model_name,
        )
