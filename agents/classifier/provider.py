"""Provider abstraction for deterministic baseline and optional LLM classification."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ProviderClassification:
    """Structured output returned by a classification provider."""

    relevance_score: float
    classification_label: str
    reasoning: str
    detected_signals: dict[str, Any]
    strategy: str


class BaseClassifierProvider(ABC):
    """Interface allowing heuristic baseline or small-LLM classification strategies."""

    @abstractmethod
    def classify(
        self,
        *,
        cleaned_text: str,
        channel_or_subject: str | None = None,
        source: str | None = None,
    ) -> ProviderClassification:
        """Score and label cleaned organizational content."""


class LLMClassifierProvider(BaseClassifierProvider):
    """Adapter for an optional small LLM classifier (configured in Phases 3-4).

    This class never invents synthetic LLM responses: if no live client callable is
    supplied, it raises `RuntimeError` so callers must explicitly wire a real model.
    """

    def __init__(self, *, model_name: str, invoke_fn: Any = None) -> None:
        self.model_name = model_name
        self._invoke_fn = invoke_fn

    def classify(
        self,
        *,
        cleaned_text: str,
        channel_or_subject: str | None = None,
        source: str | None = None,
    ) -> ProviderClassification:
        if self._invoke_fn is None:
            raise RuntimeError(
                f"LLMClassifierProvider('{self.model_name}') requires a configured invoke_fn "
                "or live LLM API client; use HeuristicClassifierProvider for deterministic baseline."
            )
        raw_result = self._invoke_fn(
            cleaned_text=cleaned_text,
            channel_or_subject=channel_or_subject,
            source=source,
            model_name=self.model_name,
        )
        score = max(0.0, min(1.0, float(raw_result["relevance_score"])))
        return ProviderClassification(
            relevance_score=score,
            classification_label=str(raw_result["classification_label"]),
            reasoning=str(raw_result["reasoning"]),
            detected_signals=dict(raw_result.get("detected_signals") or {}),
            strategy=f"llm:{self.model_name}",
        )
