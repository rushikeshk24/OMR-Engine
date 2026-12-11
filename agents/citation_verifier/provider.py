"""Semantic entailment provider abstraction (Anthropic Claude + deterministic test double)."""

from __future__ import annotations

import json
import re
import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from typing import Any

import httpx

from agents.citation_verifier.prompts import (
    CITATION_VERIFIER_SYSTEM_PROMPT,
    build_semantic_verification_prompt,
)
from agents.ollama import (
    DEFAULT_OLLAMA_BASE_URL,
    DEFAULT_OLLAMA_MODEL,
    OllamaConfigError,
    OllamaError,
    OllamaOutputError,
    ollama_chat_json,
)


class CitationVerifierProviderError(RuntimeError):
    """Base error raised by semantic citation verification providers."""


class CitationVerifierCredentialsError(CitationVerifierProviderError):
    """Raised when required LLM verification credentials (ANTHROPIC_API_KEY) are missing."""


class CitationVerifierOutputError(CitationVerifierProviderError):
    """Raised when LLM verifier output is invalid JSON or fails schema validation."""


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
        raise CitationVerifierOutputError(
            f"Citation verifier returned invalid JSON: {exc}"
        ) from exc
    if not isinstance(parsed, dict):
        raise CitationVerifierOutputError("Citation verifier output must be a JSON object")
    return parsed


class BaseSemanticVerifierProvider(ABC):
    provider_name: str
    model_name: str

    @abstractmethod
    def verify_entailment(self, *, claim: str, quote: str) -> dict[str, Any]:
        """Evaluate whether `quote` supports, partially supports, or contradicts `claim`."""


class AnthropicSemanticVerifierProvider(BaseSemanticVerifierProvider):
    """Anthropic Claude Messages API client for semantic claim verification."""

    provider_name = "anthropic"
    API_URL = "https://api.anthropic.com/v1/messages"

    def __init__(
        self,
        *,
        api_key: str,
        model_name: str = "claude-sonnet-4-20250514",
        max_retries: int = 3,
        timeout_seconds: float = 20.0,
    ) -> None:
        self.api_key = api_key.strip()
        self.model_name = model_name
        self.max_retries = max(1, max_retries)
        self.timeout_seconds = timeout_seconds

    def verify_entailment(self, *, claim: str, quote: str) -> dict[str, Any]:
        if not self.api_key:
            raise CitationVerifierCredentialsError(
                "Missing ANTHROPIC_API_KEY. Set ANTHROPIC_API_KEY in .env (see .env.example) "
                "to run semantic citation verification with Claude."
            )

        headers = {
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        body = {
            "model": self.model_name,
            "max_tokens": 350,
            "temperature": 0,
            "system": CITATION_VERIFIER_SYSTEM_PROMPT,
            "messages": [
                {
                    "role": "user",
                    "content": build_semantic_verification_prompt(claim=claim, quote=quote),
                }
            ],
        }

        last_exc: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            try:
                with httpx.Client(timeout=self.timeout_seconds) as client:
                    resp = client.post(self.API_URL, headers=headers, json=body)

                if resp.status_code in {429, 500, 502, 503, 529} and attempt < self.max_retries:
                    time.sleep(min(2.0, 0.25 * (2 ** (attempt - 1))))
                    continue

                if resp.status_code in {401, 403}:
                    raise CitationVerifierCredentialsError(
                        f"Anthropic authentication error: {resp.status_code} - {resp.text}"
                    )

                if resp.status_code >= 400:
                    raise CitationVerifierProviderError(
                        f"Anthropic API error ({resp.status_code}): {resp.text}"
                    )

                data = resp.json()
                blocks = data.get("content") or []
                text_parts = [
                    b.get("text", "")
                    for b in blocks
                    if isinstance(b, dict) and b.get("type") == "text"
                ]
                raw_out = "\n".join(text_parts).strip()
                if not raw_out:
                    raise CitationVerifierOutputError(
                        "Anthropic returned empty citation verification output"
                    )
                return _parse_json_object(raw_out)

            except (httpx.RequestError, ValueError) as exc:
                last_exc = exc
                if attempt < self.max_retries:
                    time.sleep(min(2.0, 0.25 * (2 ** (attempt - 1))))
                    continue
                break

        raise CitationVerifierProviderError(
            f"Anthropic citation verifier failed after {self.max_retries} attempts: {last_exc}"
        ) from last_exc


class OllamaSemanticVerifierProvider(BaseSemanticVerifierProvider):
    """Local Ollama HTTP API client for semantic claim-vs-evidence verification."""

    provider_name = "ollama"

    def __init__(
        self,
        *,
        base_url: str = DEFAULT_OLLAMA_BASE_URL,
        model_name: str = DEFAULT_OLLAMA_MODEL,
        max_retries: int = 3,
        timeout_seconds: float = 60.0,
    ) -> None:
        self.base_url = base_url.strip().rstrip("/")
        self.model_name = model_name.strip() or DEFAULT_OLLAMA_MODEL
        self.max_retries = max(1, max_retries)
        self.timeout_seconds = timeout_seconds

    def verify_entailment(self, *, claim: str, quote: str) -> dict[str, Any]:
        try:
            return ollama_chat_json(
                base_url=self.base_url,
                model_name=self.model_name,
                system_prompt=CITATION_VERIFIER_SYSTEM_PROMPT,
                user_prompt=build_semantic_verification_prompt(claim=claim, quote=quote),
                max_retries=self.max_retries,
                timeout_seconds=self.timeout_seconds,
                context_label="Ollama citation verifier",
            )
        except OllamaConfigError as exc:
            raise CitationVerifierCredentialsError(str(exc)) from exc
        except OllamaOutputError as exc:
            raise CitationVerifierOutputError(str(exc)) from exc
        except OllamaError as exc:
            raise CitationVerifierProviderError(str(exc)) from exc


_NEGATION_WORDS = frozenset(
    {"not", "never", "no", "rejected", "declined", "cancelled", "without"}
)
_TOKEN_RE = re.compile(r"[a-z0-9]+")


class DeterministicTestSemanticVerifierProvider(BaseSemanticVerifierProvider):
    """Deterministic lexical entailment provider strictly for unit/offline container testing."""

    provider_name = "test-deterministic"

    def __init__(
        self,
        *,
        model_name: str = "test-verifier-v1",
        responder: Callable[[str, str], dict[str, Any]] | None = None,
    ) -> None:
        self.model_name = model_name
        self._responder = responder

    def verify_entailment(self, *, claim: str, quote: str) -> dict[str, Any]:
        if self._responder is not None:
            return self._responder(claim, quote)

        c_tokens = set(_TOKEN_RE.findall(claim.lower()))
        q_tokens = set(_TOKEN_RE.findall(quote.lower()))
        if not c_tokens or not q_tokens:
            return {
                "entailment": "unrelated",
                "confidence": 0.1,
                "explanation": "Empty claim or quote cannot be verified.",
            }

        c_neg = bool(c_tokens & _NEGATION_WORDS)
        q_neg = bool(q_tokens & _NEGATION_WORDS)
        c_content = {t for t in c_tokens if len(t) >= 3} - _NEGATION_WORDS
        q_content = {t for t in q_tokens if len(t) >= 3} - _NEGATION_WORDS
        overlap = len(c_content & q_content) / max(1, len(c_content))

        if overlap >= 0.30 and c_neg != q_neg:
            return {
                "entailment": "contradicts",
                "confidence": 0.88,
                "explanation": "Claim polarity/negation contradicts retrieved source quote.",
            }
        if overlap >= 0.45:
            return {
                "entailment": "supports",
                "confidence": 0.90,
                "explanation": "Claim terms align closely with retrieved source quote.",
            }
        if overlap >= 0.20:
            return {
                "entailment": "partially_supports",
                "confidence": 0.62,
                "explanation": "Quote shares partial context but does not substantiate the full claim.",
            }
        return {
            "entailment": "unrelated",
            "confidence": 0.20,
            "explanation": "Quote lacks sufficient semantic overlap to support claim.",
        }