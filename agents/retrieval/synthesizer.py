"""Evidence-grounded LLM Answer Synthesis with Citation Verifier preparation."""

from __future__ import annotations

import json
import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from typing import Any

import httpx
from pydantic import ValidationError

from agents.query_router.schemas import QueryRoutingPlan
from agents.retrieval.config import RetrievalConfig
from agents.retrieval.schemas import (
    ClaimCitationLink,
    ContextBundle,
    EvidenceItemSchema,
    HybridRetrievalResult,
    RawAnswerPayload,
    SynthesizedAnswer,
)


class AnswerSynthesisError(RuntimeError):
    """Base error raised during answer synthesis."""


class AnswerSynthesisCredentialsError(AnswerSynthesisError):
    """Raised when required LLM credentials (e.g. ANTHROPIC_API_KEY) are missing."""


class AnswerSynthesisOutputError(AnswerSynthesisError):
    """Raised when synthesized output is malformed JSON or fails schema validation."""


_SYNTHESIS_SYSTEM_PROMPT = """You are OrgMind's Organizational Memory Reasoning & Answer Synthesizer.
Answer the user's question ONLY using the provided Retrieved Context.

Strict Rules:
1. Never invent decisions, people, dates, rationale, alternatives, quotes, or source IDs.
2. If the Retrieved Context does not contain enough evidence to answer safely, set `"insufficient_evidence": true`, `"confidence": 0.0`, explain what is missing, and return empty `cited_evidence`.
3. Distinguish confirmed facts (`status=active`) from superseded (`superseded`) or conflicting/disputed (`disputed`) decisions.
4. For every factual claim, include a supporting entry in `cited_evidence` referencing an exact `source_id` and substring quote present in the context.
5. Output ONLY valid JSON adhering to this schema:
{
  "answer": "clear structured markdown answer grounded strictly in evidence",
  "confidence": 0.0,
  "key_findings": ["string"],
  "supporting_decision_ids": ["string"],
  "cited_evidence": [{"claim": "string", "source_id": "string", "quote": "string", "decision_id": "string|null"}],
  "limitations": ["string"],
  "insufficient_evidence": false
}
"""


def _parse_json_object(raw_text: str) -> dict[str, Any]:
    text = raw_text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise AnswerSynthesisOutputError(f"Answer synthesizer returned invalid JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise AnswerSynthesisOutputError("Answer synthesizer output must be a JSON object")
    return parsed


class BaseAnswerProvider(ABC):
    provider_name: str
    model_name: str

    @abstractmethod
    def synthesize_raw(
        self,
        *,
        query: str,
        intent: str,
        formatted_context: str,
    ) -> dict[str, Any]:
        """Return raw JSON dict matching RawAnswerPayload."""


class AnthropicAnswerProvider(BaseAnswerProvider):
    """Anthropic Claude Messages API client for evidence-grounded answer synthesis."""

    provider_name = "anthropic"
    API_URL = "https://api.anthropic.com/v1/messages"

    def __init__(
        self,
        *,
        api_key: str,
        model_name: str = "claude-sonnet-4-20250514",
        max_retries: int = 3,
        timeout_seconds: float = 30.0,
    ) -> None:
        self.api_key = api_key.strip()
        self.model_name = model_name
        self.max_retries = max(1, max_retries)
        self.timeout_seconds = timeout_seconds

    def synthesize_raw(
        self,
        *,
        query: str,
        intent: str,
        formatted_context: str,
    ) -> dict[str, Any]:
        if not self.api_key:
            raise AnswerSynthesisCredentialsError(
                "Missing ANTHROPIC_API_KEY. Set ANTHROPIC_API_KEY in .env (see .env.example) "
                "to synthesize organizational answers with Claude."
            )

        user_prompt = (
            f"Query Intent: {intent}\n"
            f"Question: {query}\n\n"
            f"Retrieved Organizational Context:\n{formatted_context}"
        )
        headers = {
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        body = {
            "model": self.model_name,
            "max_tokens": 1200,
            "temperature": 0,
            "system": _SYNTHESIS_SYSTEM_PROMPT,
            "messages": [{"role": "user", "content": user_prompt}],
        }

        last_exc: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            try:
                with httpx.Client(timeout=self.timeout_seconds) as client:
                    resp = client.post(self.API_URL, headers=headers, json=body)
                if resp.status_code in {429, 500, 502, 503, 529} and attempt < self.max_retries:
                    time.sleep(min(2.0, 0.25 * (2 ** (attempt - 1))))
                    continue
                if resp.status_code == 401:
                    raise AnswerSynthesisCredentialsError(
                        "Anthropic API rejected ANTHROPIC_API_KEY (401)"
                    )
                if resp.status_code >= 400:
                    raise AnswerSynthesisError(f"Anthropic API error ({resp.status_code})")
                data = resp.json()
                blocks = data.get("content") or []
                text_parts = [
                    b.get("text", "")
                    for b in blocks
                    if isinstance(b, dict) and b.get("type") == "text"
                ]
                raw_out = "\n".join(text_parts).strip()
                if not raw_out:
                    raise AnswerSynthesisOutputError("Anthropic returned empty synthesis output")
                return _parse_json_object(raw_out)
            except (httpx.RequestError, ValueError) as exc:
                last_exc = exc
                if attempt < self.max_retries:
                    time.sleep(min(2.0, 0.25 * (2 ** (attempt - 1))))
                    continue
                break

        raise AnswerSynthesisError(
            f"Anthropic answer synthesis failed after {self.max_retries} attempts: {last_exc}"
        ) from last_exc


class DeterministicTestAnswerProvider(BaseAnswerProvider):
    """Deterministic test answer generator strictly for unit and container verification."""

    provider_name = "test-deterministic"

    def __init__(
        self,
        *,
        model_name: str = "test-synthesizer-v1",
        responder: Callable[[str, str, str], dict[str, Any]] | None = None,
    ) -> None:
        self.model_name = model_name
        self._responder = responder

    def synthesize_raw(
        self,
        *,
        query: str,
        intent: str,
        formatted_context: str,
    ) -> dict[str, Any]:
        if self._responder is not None:
            return self._responder(query, intent, formatted_context)
        lines = [ln.strip() for ln in formatted_context.splitlines() if ln.strip()][:3]
        summary = " ".join(lines) or "Synthesized from retrieved organizational records."
        return {
            "answer": f"Based on retrieved organizational records: {summary}",
            "confidence": 0.85,
            "key_findings": lines[:2],
            "supporting_decision_ids": [],
            "cited_evidence": [],
            "limitations": [],
            "insufficient_evidence": False,
        }


class AnswerSynthesizer:
    """Generates evidence-grounded answers and preserves claim-to-evidence provenance."""

    def __init__(
        self,
        *,
        provider: BaseAnswerProvider,
        config: RetrievalConfig | None = None,
    ) -> None:
        self.provider = provider
        self.config = config or RetrievalConfig()

    def synthesize(
        self,
        *,
        plan: QueryRoutingPlan,
        retrieval: HybridRetrievalResult,
        context: ContextBundle,
    ) -> SynthesizedAnswer:
        # Unsupported or empty retrieved context short-circuits safely with insufficient_evidence=True
        if plan.intent == "unsupported":
            return SynthesizedAnswer(
                answer="This question falls outside OrgMind's organizational decision memory scope.",
                intent=plan.intent,
                confidence=0.0,
                key_findings=[],
                supporting_decisions=[],
                evidence=[],
                claim_links=[],
                sources=[],
                limitations=["Query was classified as unsupported."],
                insufficient_evidence=True,
                provider_name=self.provider.provider_name,
                model_name=self.provider.model_name,
            )

        if not context.decisions_included and not context.chunks_included:
            limits = list(retrieval.errors) or [
                "No matching decisions, graph relationships, or permitted document chunks were found."
            ]
            return SynthesizedAnswer(
                answer=(
                    "Insufficient retrieved organizational evidence is available in this workspace "
                    "to answer the question reliably."
                ),
                intent=plan.intent,
                confidence=0.0,
                key_findings=[],
                supporting_decisions=[],
                evidence=[],
                claim_links=[],
                sources=[],
                limitations=limits,
                insufficient_evidence=True,
                provider_name=self.provider.provider_name,
                model_name=self.provider.model_name,
            )

        raw_dict = self.provider.synthesize_raw(
            query=plan.normalized_query,
            intent=plan.intent,
            formatted_context=context.formatted_context,
        )
        try:
            parsed = RawAnswerPayload.model_validate(raw_dict)
        except ValidationError as exc:
            raise AnswerSynthesisOutputError(
                f"Synthesized answer failed schema validation: {exc}"
            ) from exc

        # Reconcile supporting decisions against actually retrieved Decision nodes only
        dec_by_id = {d.decision_id: d for d in context.decisions_included}
        supporting_decisions: list[dict[str, Any]] = []
        included_dec_ids = [
            did for did in parsed.supporting_decision_ids if did in dec_by_id
        ] or [d.decision_id for d in context.decisions_included]
        for did in dict.fromkeys(included_dec_ids):
            d = dec_by_id.get(did)
            if d is not None:
                supporting_decisions.append(
                    {
                        "decision_id": d.decision_id,
                        "title": d.title,
                        "status": d.status,
                        "confidence": d.confidence,
                        "decided_at": d.decided_at,
                        "decided_by": d.decided_by,
                    }
                )

        # Anchor evidence & claim_links ONLY against retrieved catalog entries (never invented sources!)
        catalog_by_source_id: dict[str, list[EvidenceItemSchema]] = {}
        for ev in context.evidence_catalog:
            catalog_by_source_id.setdefault(ev.source_id, []).append(ev)

        final_evidence: list[EvidenceItemSchema] = list(context.evidence_catalog)
        claim_links: list[ClaimCitationLink] = []
        for c in parsed.cited_evidence:
            src_id = str(c.get("source_id") or "").strip()
            quote = str(c.get("quote") or "").strip()
            claim = str(c.get("claim") or "").strip()
            if not src_id or src_id not in catalog_by_source_id:
                continue
            ref = catalog_by_source_id[src_id][0]
            claim_links.append(
                ClaimCitationLink(
                    claim=claim or ref.claim,
                    source_id=src_id,
                    quote=quote or ref.quote,
                    decision_id=ref.decision_id,
                    raw_start=ref.raw_start,
                    raw_end=ref.raw_end,
                    verified_by_verifier=False,
                )
            )

        if not claim_links and final_evidence:
            for ev in final_evidence:
                claim_links.append(
                    ClaimCitationLink(
                        claim=ev.claim,
                        source_id=ev.source_id,
                        quote=ev.quote,
                        decision_id=ev.decision_id,
                        raw_start=ev.raw_start,
                        raw_end=ev.raw_end,
                        verified_by_verifier=False,
                    )
                )

        sources_summary: list[dict[str, Any]] = []
        seen_src: set[tuple[str, str]] = set()
        for ev in final_evidence:
            key = (ev.source, ev.source_id)
            if key in seen_src:
                continue
            seen_src.add(key)
            sources_summary.append(
                {
                    "source": ev.source,
                    "source_id": ev.source_id,
                    "url": ev.url,
                    "author": ev.author,
                    "timestamp": ev.timestamp,
                }
            )

        limitations = list(parsed.limitations)
        if retrieval.partial_failures:
            limitations.append(
                f"Partial retrieval failure ({', '.join(retrieval.partial_failures)}): "
                + "; ".join(retrieval.errors)
            )
        if context.truncated:
            limitations.append("Retrieved context was truncated to fit max_context_tokens.")

        return SynthesizedAnswer(
            answer=parsed.answer,
            intent=plan.intent,
            confidence=parsed.confidence,
            key_findings=parsed.key_findings,
            supporting_decisions=supporting_decisions,
            evidence=final_evidence,
            claim_links=claim_links,
            sources=sources_summary,
            limitations=limitations,
            insufficient_evidence=parsed.insufficient_evidence,
            citation_verification_status="unverified_pending_verifier",
            provider_name=self.provider.provider_name,
            model_name=self.provider.model_name,
        )
