"""Configuration and regex pattern registry for the Cleaner & PII Redaction Agent."""

from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass(frozen=True)
class PiiPattern:
    """Named regex pattern mapped to a deterministic redaction placeholder."""

    name: str
    pattern: re.Pattern[str]
    placeholder: str


DEFAULT_PII_PATTERNS: tuple[PiiPattern, ...] = (
    # Secrets / API keys first so tokens containing digits/emails aren't partially masked
    PiiPattern(
        name="secret",
        pattern=re.compile(
            r"\b(?:sk-[A-Za-z0-9_-]{16,}|xox[baprs]-[A-Za-z0-9-]{10,}|"
            r"ghp_[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_-]{20,}|AKIA[0-9A-Z]{16})\b"
            r"|Bearer\s+[A-Za-z0-9._-]{16,}"
        ),
        placeholder="[REDACTED_SECRET]",
    ),
    PiiPattern(
        name="email",
        pattern=re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
        placeholder="[REDACTED_EMAIL]",
    ),
    PiiPattern(
        name="ssn",
        pattern=re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
        placeholder="[REDACTED_SSN]",
    ),
    PiiPattern(
        name="credit_card",
        pattern=re.compile(r"\b(?:\d{4}[-\s]?){3}\d{4}\b"),
        placeholder="[REDACTED_CARD]",
    ),
    PiiPattern(
        name="phone",
        pattern=re.compile(
            r"(?<!\w)(?:"
            r"\+\d{1,3}[\s.-]?(?:\(\d{1,4}\)|\d{1,4})(?:[\s.-]?\d{2,4}){2,3}"
            r"|"
            r"\(\d{3}\)[\s.-]?\d{3}[\s.-]?\d{4}"
            r"|"
            r"\b\d{3}[-.\s]\d{3}[-.\s]\d{4}\b"
            r")(?!\w)"
        ),
        placeholder="[REDACTED_PHONE]",
    ),
)


@dataclass
class CleanerConfig:
    """Runtime policy for the Cleaner & PII Redaction Agent."""

    redact_pii: bool = True
    remove_signatures: bool = True
    remove_quoted_replies: bool = True
    deduplicate_repeated_lines: bool = True
    custom_patterns: list[PiiPattern] = field(default_factory=list)
    cleaner_version: str = "1.0.0"

    @property
    def active_patterns(self) -> tuple[PiiPattern, ...]:
        return DEFAULT_PII_PATTERNS + tuple(self.custom_patterns)
