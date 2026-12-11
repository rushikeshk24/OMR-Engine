"""Citation Verifier Agent validating synthesized claims against exact spans & semantics."""

from __future__ import annotations

from pydantic import ValidationError

from agents.citation_verifier.config import CitationVerifierConfig
from agents.citation_verifier.provider import (
    BaseSemanticVerifierProvider,
    CitationVerifierOutputError,
)
from agents.citation_verifier.schemas import (
    AnswerVerificationResult,
    ClaimVerificationInput,
    ClaimVerificationResult,
    ClaimVerificationStatus,
    OverallVerificationStatus,
    RawSemanticVerdictPayload,
    SourceRecordSnapshot,
    VerificationSummary,
)
from agents.citation_verifier.verification import verify_claim_structure_and_quote
from agents.retrieval.schemas import EvidenceItemSchema, SynthesizedAnswer


class CitationVerifierAgent:
    """Validates synthesized answer claims structurally and semantically before presentation."""

    def __init__(
        self,
        *,
        provider: BaseSemanticVerifierProvider,
        config: CitationVerifierConfig | None = None,
    ) -> None:
        self.provider = provider
        self.config = config or CitationVerifierConfig(
            provider_name=provider.provider_name,
            model_name=provider.model_name,
        )

    def _verify_single_claim(
        self,
        *,
        claim_input: ClaimVerificationInput,
        expected_workspace_id: str,
        catalog_by_source_id: dict[str, list[EvidenceItemSchema]],
        snapshots_by_source_id: dict[str, SourceRecordSnapshot],
    ) -> ClaimVerificationResult:
        structural = verify_claim_structure_and_quote(
            claim_input=claim_input,
            expected_workspace_id=expected_workspace_id,
            catalog_by_source_id=catalog_by_source_id,
            snapshots_by_source_id=snapshots_by_source_id,
        )
        if not structural.passed:
            return ClaimVerificationResult(
                claim=claim_input.claim,
                source_id=claim_input.source_id,
                source=claim_input.source,
                quote=claim_input.quote,
                decision_id=claim_input.decision_id,
                status=structural.failure_status,  # type: ignore[arg-type]
                semantic_label=None,
                confidence=0.0,
                explanation=structural.explanation,
                quote_matched=structural.quote_matched,
                offsets_valid=structural.offsets_valid,
                workspace_verified=structural.workspace_verified,
                clean_start=structural.resolved_clean_start,
                clean_end=structural.resolved_clean_end,
                raw_start=structural.resolved_raw_start,
                raw_end=structural.resolved_raw_end,
            )

        raw_verdict = self.provider.verify_entailment(
            claim=claim_input.claim,
            quote=claim_input.quote,
        )
        try:
            verdict = RawSemanticVerdictPayload.model_validate(raw_verdict)
        except ValidationError as exc:
            raise CitationVerifierOutputError(
                f"Citation verifier payload failed schema validation: {exc}"
            ) from exc

        final_status: ClaimVerificationStatus
        explanation = verdict.explanation
        if verdict.entailment in {"contradicts", "unrelated"}:
            final_status = "unsupported"
        elif verdict.entailment == "partially_supports":
            final_status = (
                "partially_supported"
                if verdict.confidence >= self.config.partial_confidence_threshold
                else "unsupported"
            )
        else:
            # "supports" requires meeting support_confidence_threshold to achieve "verified"
            if verdict.confidence >= self.config.support_confidence_threshold:
                final_status = "verified"
            elif verdict.confidence >= self.config.partial_confidence_threshold:
                final_status = "partially_supported"
                explanation = (
                    f"{verdict.explanation} (Confidence {verdict.confidence:.2f} below verified threshold "
                    f"{self.config.support_confidence_threshold:.2f}; qualified as partially supported.)"
                )
            else:
                final_status = "unsupported"

        return ClaimVerificationResult(
            claim=claim_input.claim,
            source_id=claim_input.source_id,
            source=claim_input.source,
            quote=claim_input.quote,
            decision_id=claim_input.decision_id,
            status=final_status,
            semantic_label=verdict.entailment,
            confidence=verdict.confidence,
            explanation=explanation,
            quote_matched=structural.quote_matched,
            offsets_valid=structural.offsets_valid,
            workspace_verified=structural.workspace_verified,
            clean_start=structural.resolved_clean_start,
            clean_end=structural.resolved_clean_end,
            raw_start=structural.resolved_raw_start,
            raw_end=structural.resolved_raw_end,
        )

    def verify_answer(
        self,
        *,
        workspace_id: str,
        synthesized: SynthesizedAnswer,
        evidence_catalog: list[EvidenceItemSchema],
        snapshots_by_source_id: dict[str, SourceRecordSnapshot],
        explicit_claims: list[ClaimVerificationInput] | None = None,
    ) -> AnswerVerificationResult:
        """Verify all claim citations and aggregate a trustworthy, qualified verified_answer."""
        if synthesized.insufficient_evidence and not synthesized.claim_links and not explicit_claims:
            summary = VerificationSummary(
                overall_status="insufficient_evidence",
                total_claims=0,
                verified_count=0,
                partially_supported_count=0,
                unsupported_count=0,
                invalid_reference_count=0,
                unverifiable_count=0,
                verified_confidence=0.0,
                explanation="Answer reported insufficient evidence; no claims required verification.",
            )
            return AnswerVerificationResult(
                original_answer=synthesized.answer,
                verified_answer=synthesized.answer,
                citation_verification_status="insufficient_evidence",
                verification_explanation=summary.explanation,
                summary=summary,
                provider_name=self.provider.provider_name,
                model_name=self.provider.model_name,
                verifier_version=self.config.verifier_version,
            )

        catalog_by_source_id: dict[str, list[EvidenceItemSchema]] = {}
        for ev in evidence_catalog:
            catalog_by_source_id.setdefault(ev.source_id, []).append(ev)

        inputs: list[ClaimVerificationInput] = list(explicit_claims or [])
        if not inputs:
            for link in synthesized.claim_links:
                candidates = catalog_by_source_id.get(link.source_id) or []
                ref_ev = None
                for cand in candidates:
                    if (
                        link.raw_start is not None
                        and link.raw_end is not None
                        and cand.raw_start == link.raw_start
                        and cand.raw_end == link.raw_end
                    ) or cand.quote.strip() == link.quote.strip():
                        ref_ev = cand
                        break
                if ref_ev is None and candidates:
                    ref_ev = candidates[0]

                exact_ev_match = (
                    ref_ev is not None and ref_ev.quote.strip() == link.quote.strip()
                )
                inputs.append(
                    ClaimVerificationInput(
                        claim=link.claim,
                        quote=link.quote,
                        source=ref_ev.source if ref_ev else None,
                        source_id=link.source_id,
                        decision_id=link.decision_id,
                        clean_start=ref_ev.clean_start if exact_ev_match else None,
                        clean_end=ref_ev.clean_end if exact_ev_match else None,
                        raw_start=link.raw_start,
                        raw_end=link.raw_end,
                        workspace_id=workspace_id,
                    )
                )

        if not inputs:
            summary = VerificationSummary(
                overall_status="unverified",
                total_claims=0,
                verified_count=0,
                partially_supported_count=0,
                unsupported_count=0,
                invalid_reference_count=0,
                unverifiable_count=0,
                verified_confidence=0.0,
                explanation="Synthesized answer provided no verifiable claim-to-citation links.",
            )
            return AnswerVerificationResult(
                original_answer=synthesized.answer,
                verified_answer=(
                    "Answer could not be verified because no cited source claims were provided."
                ),
                citation_verification_status="unverified",
                verification_explanation=summary.explanation,
                summary=summary,
                provider_name=self.provider.provider_name,
                model_name=self.provider.model_name,
                verifier_version=self.config.verifier_version,
            )

        results = [
            self._verify_single_claim(
                claim_input=ci,
                expected_workspace_id=workspace_id,
                catalog_by_source_id=catalog_by_source_id,
                snapshots_by_source_id=snapshots_by_source_id,
            )
            for ci in inputs
        ]

        verified = [r for r in results if r.status == "verified"]
        partial = [r for r in results if r.status == "partially_supported"]
        unsupported = [r for r in results if r.status == "unsupported"]
        invalid_refs = [r for r in results if r.status == "invalid_reference"]
        unverifiable = [r for r in results if r.status == "unverifiable"]

        # Filter verified_evidence strictly to verified or partially supported references
        allowed_ev_keys = {(r.source_id, r.raw_start, r.raw_end) for r in [*verified, *partial]}
        allowed_quotes_by_src: dict[str, list[str]] = {}
        for r in [*verified, *partial]:
            allowed_quotes_by_src.setdefault(r.source_id, []).append(r.quote.strip())

        verified_evidence: list[EvidenceItemSchema] = []
        for ev in evidence_catalog:
            ev_key = (ev.source_id, ev.raw_start, ev.raw_end)
            src_quotes = allowed_quotes_by_src.get(ev.source_id, [])
            ev_q = ev.quote.strip()
            quote_matches = any(q and (q == ev_q or q in ev_q or ev_q in q) for q in src_quotes)
            if (ev.raw_start is not None and ev_key in allowed_ev_keys) or quote_matches:
                verified_evidence.append(ev)

        total = len(results)
        overall_status: OverallVerificationStatus
        if len(verified) == total:
            overall_status = "verified"
            verified_answer = synthesized.answer
            explanation = f"All {total} cited claims were verified against exact workspace source spans."
        elif len(verified) + len(partial) == 0:
            overall_status = "unverified"
            verified_answer = (
                "Unable to verify synthesized answer: no cited claims passed source span and semantic "
                "entailment verification."
            )
            explanation = (
                f"0 of {total} claims verified "
                f"(unsupported={len(unsupported)}, invalid_reference={len(invalid_refs)}, "
                f"unverifiable={len(unverifiable)})."
            )
        else:
            overall_status = "partially_verified"
            parts: list[str] = []
            if verified:
                parts.append(
                    "Verified findings:\n"
                    + "\n".join(f"- {r.claim} [{r.source_id}]" for r in verified)
                )
            if partial:
                parts.append(
                    "Partially supported findings (qualified):\n"
                    + "\n".join(f"- {r.claim} (Qualification: {r.explanation})" for r in partial)
                )
            dropped_count = len(unsupported) + len(invalid_refs) + len(unverifiable)
            if dropped_count:
                parts.append(
                    f"Note: {dropped_count} unverified/unsupported claim(s) were omitted from the verified answer."
                )
            verified_answer = "\n\n".join(parts)
            explanation = (
                f"{len(verified)} verified, {len(partial)} partially supported, "
                f"{len(unsupported)} unsupported, {len(invalid_refs)} invalid reference, "
                f"{len(unverifiable)} unverifiable."
            )

        usable = [*verified, *partial]
        verified_conf = (
            round(sum(r.confidence for r in usable) / len(usable), 4) if usable else 0.0
        )

        summary = VerificationSummary(
            overall_status=overall_status,
            total_claims=total,
            verified_count=len(verified),
            partially_supported_count=len(partial),
            unsupported_count=len(unsupported),
            invalid_reference_count=len(invalid_refs),
            unverifiable_count=len(unverifiable),
            verified_confidence=verified_conf,
            explanation=explanation,
        )

        return AnswerVerificationResult(
            original_answer=synthesized.answer,
            verified_answer=verified_answer,
            citation_verification_status=overall_status,
            verification_explanation=explanation,
            claim_results=results,
            verified_evidence=verified_evidence,
            unsupported_claims=unsupported,
            partially_supported_claims=partial,
            unverifiable_claims=unverifiable,
            invalid_reference_claims=invalid_refs,
            summary=summary,
            provider_name=self.provider.provider_name,
            model_name=self.provider.model_name,
            verifier_version=self.config.verifier_version,
        )
