"""Configuration for the OrgMind Classifier Agent."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class ClassifierConfig:
    """Configurable thresholds, version tag, and provider mode for classification."""

    relevance_threshold: float = 0.55
    classifier_version: str = "1.0.0"
    provider_mode: Literal["heuristic", "llm"] = "heuristic"

    def __post_init__(self) -> None:
        if not 0.0 <= self.relevance_threshold <= 1.0:
            raise ValueError("relevance_threshold must be between 0.0 and 1.0")
        if not self.classifier_version.strip():
            raise ValueError("classifier_version must not be empty")
