"""Deterministic baseline Classifier Agent identifying decision-bearing CleanItems."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from agents.classifier.config import ClassifierConfig
from agents.classifier.provider import BaseClassifierProvider, ProviderClassification

_SIGNAL_RULES: dict[str, tuple[float, float, tuple[re.Pattern[str], ...]]] = {
    # (weight_per_match, max_category_weight, compiled_patterns)
    "decisions_and_approvals": (
        0.40,
        0.50,
        (
            re.compile(r"\b(?:decided|decision|final decision|final call)\b", re.I),
            re.compile(r"\b(?:approved|sign(?:ed)?\s+off|ratified)\b", re.I),
            re.compile(r"\b(?:adopt(?:ed|ing)?|select(?:ed|ing)?|chos(?:e|en)|we chose)\b", re.I),
            re.compile(r"\b(?:standardiz(?:e|ed|ing)\s+on|will use|agreed\s*[—:-])\b", re.I),
            re.compile(r"\b(?:set\s+to|mandat(?:e|ed)|paused|pause)\b", re.I),
        ),
    ),
    "rationale": (
        0.16,
        0.24,
        (
            re.compile(r"\b(?:because|due to|rationale|reason(?:s)?(?:\s+for)?)\b", re.I),
            re.compile(r"\b(?:out of the box|saving\s+~?\d+|latency|sla|compliance|residency)\b", re.I),
            re.compile(r"\b(?:required by|in order to|so that|margin targets?)\b", re.I),
        ),
    ),
    "alternatives": (
        0.18,
        0.24,
        (
            re.compile(r"\b(?:instead of|rather than|alternatives?|options considered)\b", re.I),
            re.compile(r"\b(?:evaluated|compared|versus|\bvs\.?\b)\b", re.I),
            re.compile(r"\bover\s+(?:vendor|in-house|custom|pure|single-az)\b", re.I),
        ),
    ),
    "rejected_options": (
        0.22,
        0.28,
        (
            re.compile(r"\b(?:rejected|ruled out|turned down|passed on|not chosen)\b", re.I),
            re.compile(r"\b(?:lacked|failed our|caused\s+two\s+p1|single point of failure)\b", re.I),
        ),
    ),
    "trade_offs": (
        0.16,
        0.22,
        (
            re.compile(r"\b(?:trade-?offs?|pros and cons|downside|upside)\b", re.I),
            re.compile(r"\b(?:despite|although|at the cost of|accepted\s+\+?\d+%)\b", re.I),
        ),
    ),
    "ownership": (
        0.12,
        0.18,
        (
            re.compile(r"\bowner\s*:|\b(?:decided by|owned by|approved by|signed by)\b", re.I),
            re.compile(r"\b(?:accountable|responsible team|steering committee|council)\b", re.I),
        ),
    ),
    "conflicts": (
        0.24,
        0.34,
        (
            re.compile(r"\b(?:disagree(?:d|ment)?|conflict(?:s|ing)?|disputed)\b", re.I),
            re.compile(r"\b(?:pushback|objection|opposed?|blocked by|unresolved)\b", re.I),
            re.compile(r"\b(?:concerns?\s+about|no consensus|contradict(?:s|ing)?)\b", re.I),
        ),
    ),
    "reversals": (
        0.28,
        0.38,
        (
            re.compile(r"\b(?:supersed(?:e|es|ed|ing)|revers(?:e|ed|ing)|walked back)\b", re.I),
            re.compile(r"\b(?:deprecat(?:e|ed|ing)|replac(?:e|ed|ing)\s+(?:the\s+)?(?:earlier|old|legacy|20\d\d))\b", re.I),
            re.compile(r"\b(?:overturn(?:ed)?|rolled back|rollback)\b", re.I),
        ),
    ),
}

_NOISE_PATTERNS: tuple[tuple[str, re.Pattern[str], float], ...] = (
    (
        "greeting",
        re.compile(
            r"\b(?:good morning|good afternoon|hey team|hi everyone|hello team|happy friday|"
            r"have a great weekend|how's everyone|welcome aboard)\b",
            re.I,
        ),
        0.25,
    ),
    (
        "scheduling",
        re.compile(
            r"\b(?:reschedule|calendar invite|zoom link|google meet link|join the call|"
            r"move our 1:1|running 5 min(?:utes)? late|out of office|pto today)\b",
            re.I,
        ),
        0.30,
    ),
    (
        "casual_ack",
        re.compile(r"^\s*(?:thanks!?|thank you!?|sounds good!?|got it!?|lgtm!?|\+1|ok(?:ay)?\.?)\s*$", re.I),
        0.40,
    ),
)


@dataclass(frozen=True)
class ClassificationOutput:
    """Structured result emitted by ClassifierAgent."""

    is_decision_relevant: bool
    relevance_score: float
    classification_label: str
    reasoning: str
    detected_signals: dict[str, Any] = field(default_factory=dict)
    classifier_version: str = "1.0.0"
    strategy: str = "heuristic_baseline"


class HeuristicClassifierProvider(BaseClassifierProvider):
    """Deterministic rule + weighted signal baseline classifier."""

    def classify(
        self,
        *,
        cleaned_text: str,
        channel_or_subject: str | None = None,
        source: str | None = None,
    ) -> ProviderClassification:
        text = (cleaned_text or "").strip()
        if not text:
            return ProviderClassification(
                relevance_score=0.0,
                classification_label="empty",
                reasoning="No readable text remained after cleaning.",
                detected_signals={"categories": {}, "noise": []},
                strategy="heuristic_baseline",
            )

        combined = f"{channel_or_subject}\n{text}" if channel_or_subject else text

        matched_categories: dict[str, list[str]] = {}
        raw_score = 0.0

        for category, (per_hit, cap, patterns) in _SIGNAL_RULES.items():
            hits: list[str] = []
            for pat in patterns:
                for m in pat.finditer(combined):
                    token = m.group(0).strip()
                    if token not in hits:
                        hits.append(token)
            if hits:
                matched_categories[category] = hits
                cat_score = min(cap, per_hit + max(0, len(hits) - 1) * (per_hit * 0.35))
                raw_score += cat_score

        noise_hits: list[str] = []
        noise_penalty = 0.0
        for noise_name, pat, penalty in _NOISE_PATTERNS:
            if pat.search(text):
                noise_hits.append(noise_name)
                noise_penalty += penalty

        word_count = len(text.split())
        if word_count < 5 and not matched_categories:
            noise_penalty += 0.25

        # Boost slightly if a decision signal appears alongside non-trivial context
        if matched_categories and word_count >= 12:
            raw_score += 0.05

        final_score = round(max(0.0, min(1.0, raw_score - noise_penalty)), 4)

        label = self._pick_label(
            score=final_score,
            matched_categories=matched_categories,
            noise_hits=noise_hits,
        )
        reasoning = self._build_reasoning(
            score=final_score,
            matched_categories=matched_categories,
            noise_hits=noise_hits,
            source=source,
        )

        return ProviderClassification(
            relevance_score=final_score,
            classification_label=label,
            reasoning=reasoning,
            detected_signals={
                "categories": matched_categories,
                "noise": noise_hits,
                "word_count": word_count,
            },
            strategy="heuristic_baseline",
        )

    @staticmethod
    def _pick_label(
        *,
        score: float,
        matched_categories: dict[str, list[str]],
        noise_hits: list[str],
    ) -> str:
        if not matched_categories or score < 0.35:
            if "scheduling" in noise_hits:
                return "scheduling_or_logistics"
            return "noise_or_chitchat"
        if "reversals" in matched_categories:
            return "decision_reversal"
        if "conflicts" in matched_categories:
            return "conflict_or_disputed"
        if "decisions_and_approvals" in matched_categories and (
            "rationale" in matched_categories
            or "alternatives" in matched_categories
            or "rejected_options" in matched_categories
            or "trade_offs" in matched_categories
        ):
            return "decision_with_rationale"
        if (
            "alternatives" in matched_categories
            or "rejected_options" in matched_categories
            or "trade_offs" in matched_categories
        ):
            return "alternative_or_tradeoff"
        if "decisions_and_approvals" in matched_categories:
            return "decision_made"
        return "noise_or_chitchat"

    @staticmethod
    def _build_reasoning(
        *,
        score: float,
        matched_categories: dict[str, list[str]],
        noise_hits: list[str],
        source: str | None,
    ) -> str:
        parts: list[str] = []
        if matched_categories:
            cat_summary = ", ".join(
                f"{cat} ({len(terms)})" for cat, terms in matched_categories.items()
            )
            parts.append(f"Detected decision signals: {cat_summary}.")
        else:
            parts.append("No decision, rationale, alternative, conflict, or reversal cues detected.")

        if noise_hits:
            parts.append(f"Penalized non-decision noise ({', '.join(noise_hits)}).")

        src_note = f" Source={source}." if source else ""
        parts.append(f"Score={score:.2f}.{src_note}".strip())
        return " ".join(parts)


class ClassifierAgent:
    """Classifies CleanItem text as decision-relevant or non-decision noise."""

    def __init__(
        self,
        config: ClassifierConfig | None = None,
        provider: BaseClassifierProvider | None = None,
    ) -> None:
        self.config = config or ClassifierConfig()
        self.provider = provider or HeuristicClassifierProvider()

    def classify(
        self,
        *,
        cleaned_text: str,
        channel_or_subject: str | None = None,
        source: str | None = None,
    ) -> ClassificationOutput:
        text = (cleaned_text or "").strip()
        if not text:
            return ClassificationOutput(
                is_decision_relevant=False,
                relevance_score=0.0,
                classification_label="empty",
                reasoning="Empty cleaned text cannot carry decision evidence.",
                detected_signals={"categories": {}, "noise": [], "word_count": 0},
                classifier_version=self.config.classifier_version,
                strategy="heuristic_baseline",
            )

        res = self.provider.classify(
            cleaned_text=text,
            channel_or_subject=channel_or_subject,
            source=source,
        )
        score = round(max(0.0, min(1.0, res.relevance_score)), 4)
        is_relevant = score >= self.config.relevance_threshold

        label = res.classification_label
        if not is_relevant and label not in {"noise_or_chitchat", "scheduling_or_logistics", "empty"}:
            label = "noise_or_chitchat"

        return ClassificationOutput(
            is_decision_relevant=is_relevant,
            relevance_score=score,
            classification_label=label,
            reasoning=res.reasoning,
            detected_signals=res.detected_signals,
            classifier_version=self.config.classifier_version,
            strategy=res.strategy,
        )
