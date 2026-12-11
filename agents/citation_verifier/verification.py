"""Deterministic structural, workspace, exact-quote, and offset-mapping checks."""

from __future__ import annotations

from dataclasses import dataclass

from agents.citation_verifier.schemas import (
    ClaimVerificationInput,
    SourceRecordSnapshot,
)
from agents.cleaner import map_clean_span_to_raw
from agents.retrieval.schemas import EvidenceItemSchema


@dataclass(frozen=True)
class StructuralCheckOutcome:
    passed: bool
    failure_status: str | None  # "invalid_reference" | "unverifiable" | "unsupported"
    explanation: str
    quote_matched: bool
    offsets_valid: bool
    workspace_verified: bool
    resolved_clean_start: int | None
    resolved_clean_end: int | None
    resolved_raw_start: int | None
    resolved_raw_end: int | None


def verify_claim_structure_and_quote(
    *,
    claim_input: ClaimVerificationInput,
    expected_workspace_id: str,
    catalog_by_source_id: dict[str, list[EvidenceItemSchema]],
    snapshots_by_source_id: dict[str, SourceRecordSnapshot],
) -> StructuralCheckOutcome:
    """Deterministically verify workspace ownership, source ref, quote verbatim match, and offsets."""
    if claim_input.workspace_id != expected_workspace_id:
        return StructuralCheckOutcome(
            passed=False,
            failure_status="invalid_reference",
            explanation="Citation claim workspace_id does not match authenticated workspace.",
            quote_matched=False,
            offsets_valid=False,
            workspace_verified=False,
            resolved_clean_start=claim_input.clean_start,
            resolved_clean_end=claim_input.clean_end,
            resolved_raw_start=claim_input.raw_start,
            resolved_raw_end=claim_input.raw_end,
        )

    src_id = claim_input.source_id.strip()
    if not src_id or src_id not in catalog_by_source_id:
        return StructuralCheckOutcome(
            passed=False,
            failure_status="invalid_reference",
            explanation=f"Referenced source_id '{src_id}' is missing from retrieved workspace evidence.",
            quote_matched=False,
            offsets_valid=False,
            workspace_verified=False,
            resolved_clean_start=claim_input.clean_start,
            resolved_clean_end=claim_input.clean_end,
            resolved_raw_start=claim_input.raw_start,
            resolved_raw_end=claim_input.raw_end,
        )

    snapshot = snapshots_by_source_id.get(src_id)
    if snapshot is None:
        return StructuralCheckOutcome(
            passed=False,
            failure_status="unverifiable",
            explanation=f"Source content snapshot for '{src_id}' is unavailable.",
            quote_matched=False,
            offsets_valid=False,
            workspace_verified=True,
            resolved_clean_start=claim_input.clean_start,
            resolved_clean_end=claim_input.clean_end,
            resolved_raw_start=claim_input.raw_start,
            resolved_raw_end=claim_input.raw_end,
        )

    if snapshot.workspace_id != expected_workspace_id:
        return StructuralCheckOutcome(
            passed=False,
            failure_status="invalid_reference",
            explanation="Underlying source record belongs to a different workspace.",
            quote_matched=False,
            offsets_valid=False,
            workspace_verified=False,
            resolved_clean_start=claim_input.clean_start,
            resolved_clean_end=claim_input.clean_end,
            resolved_raw_start=claim_input.raw_start,
            resolved_raw_end=claim_input.raw_end,
        )

    if not snapshot.available or (snapshot.cleaned_text is None and snapshot.raw_text is None):
        return StructuralCheckOutcome(
            passed=False,
            failure_status="unverifiable",
            explanation=f"Source text for '{src_id}' is no longer available in storage.",
            quote_matched=False,
            offsets_valid=False,
            workspace_verified=True,
            resolved_clean_start=claim_input.clean_start,
            resolved_clean_end=claim_input.clean_end,
            resolved_raw_start=claim_input.raw_start,
            resolved_raw_end=claim_input.raw_end,
        )

    quote = claim_input.quote.strip()
    if not quote:
        return StructuralCheckOutcome(
            passed=False,
            failure_status="unsupported",
            explanation="Citation lacks a non-empty verbatim quote.",
            quote_matched=False,
            offsets_valid=False,
            workspace_verified=True,
            resolved_clean_start=claim_input.clean_start,
            resolved_clean_end=claim_input.clean_end,
            resolved_raw_start=claim_input.raw_start,
            resolved_raw_end=claim_input.raw_end,
        )

    cleaned = snapshot.cleaned_text or ""
    raw = snapshot.raw_text or ""

    # 1. Exact span verification when explicit offsets were asserted
    c_start = claim_input.clean_start
    c_end = claim_input.clean_end
    r_start = claim_input.raw_start
    r_end = claim_input.raw_end

    if c_start is not None or c_end is not None:
        if (
            c_start is None
            or c_end is None
            or not (0 <= c_start < c_end <= len(cleaned))
            or cleaned[c_start:c_end] != quote
        ):
            return StructuralCheckOutcome(
                passed=False,
                failure_status="invalid_reference",
                explanation="Provided clean_start/clean_end offsets do not match the cited quote verbatim.",
                quote_matched=quote in cleaned or quote in raw,
                offsets_valid=False,
                workspace_verified=True,
                resolved_clean_start=c_start,
                resolved_clean_end=c_end,
                resolved_raw_start=r_start,
                resolved_raw_end=r_end,
            )

    # 2. Locate exact quote cleanly if offsets were not provided or validate offset_map consistency
    found_in_clean = cleaned.find(quote) if cleaned else -1
    found_in_raw = raw.find(quote) if raw else -1

    if found_in_clean == -1 and found_in_raw == -1:
        return StructuralCheckOutcome(
            passed=False,
            failure_status="unsupported",
            explanation="Cited quote was not found verbatim in retrieved source text.",
            quote_matched=False,
            offsets_valid=False,
            workspace_verified=True,
            resolved_clean_start=c_start,
            resolved_clean_end=c_end,
            resolved_raw_start=r_start,
            resolved_raw_end=r_end,
        )

    if c_start is None and found_in_clean != -1:
        c_start = found_in_clean
        c_end = found_in_clean + len(quote)
        # If raw_start/raw_end were provided and offset_map exists, prefer an occurrence matching raw offsets
        if r_start is not None and r_end is not None and snapshot.offset_map:
            pos = found_in_clean
            while pos != -1:
                cand_end = pos + len(quote)
                if map_clean_span_to_raw(snapshot.offset_map, pos, cand_end) == (r_start, r_end):
                    c_start, c_end = pos, cand_end
                    break
                pos = cleaned.find(quote, pos + 1)

    # 3. Validate CleanItem -> RawItem offset mapping consistency and raw bounds/match
    mapped: tuple[int, int] | None = None
    if c_start is not None and c_end is not None and snapshot.offset_map:
        mapped = map_clean_span_to_raw(snapshot.offset_map, c_start, c_end)

    if r_start is not None or r_end is not None:
        if r_start is None or r_end is None or not (0 <= r_start < r_end <= len(raw)):
            return StructuralCheckOutcome(
                passed=False,
                failure_status="invalid_reference",
                explanation="Provided raw_start/raw_end offsets are out of bounds for RawItem.",
                quote_matched=True,
                offsets_valid=False,
                workspace_verified=True,
                resolved_clean_start=c_start,
                resolved_clean_end=c_end,
                resolved_raw_start=r_start,
                resolved_raw_end=r_end,
            )
        if mapped is not None:
            if (r_start, r_end) != mapped:
                return StructuralCheckOutcome(
                    passed=False,
                    failure_status="invalid_reference",
                    explanation="Asserted raw offsets disagree with CleanItem->RawItem offset_map.",
                    quote_matched=True,
                    offsets_valid=False,
                    workspace_verified=True,
                    resolved_clean_start=c_start,
                    resolved_clean_end=c_end,
                    resolved_raw_start=r_start,
                    resolved_raw_end=r_end,
                )
        elif raw[r_start:r_end] != quote:
            return StructuralCheckOutcome(
                passed=False,
                failure_status="invalid_reference",
                explanation="Provided raw_start/raw_end offsets do not match the original RawItem text verbatim.",
                quote_matched=True,
                offsets_valid=False,
                workspace_verified=True,
                resolved_clean_start=c_start,
                resolved_clean_end=c_end,
                resolved_raw_start=r_start,
                resolved_raw_end=r_end,
            )
    elif mapped is not None:
        r_start, r_end = mapped

    if r_start is None and found_in_raw != -1:
        r_start = found_in_raw
        r_end = found_in_raw + len(quote)

    return StructuralCheckOutcome(
        passed=True,
        failure_status=None,
        explanation="Exact quote and workspace provenance verified.",
        quote_matched=True,
        offsets_valid=True,
        workspace_verified=True,
        resolved_clean_start=c_start,
        resolved_clean_end=c_end,
        resolved_raw_start=r_start,
        resolved_raw_end=r_end,
    )
