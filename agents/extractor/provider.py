"""LLM provider abstraction for DecisionCandidate extraction (Anthropic Claude + test double)."""

from __future__ import annotations

import json
import time
from abc import ABC, abstractmethod
from typing import Any

import httpx

from agents.extractor.prompts import EXTRACTOR_SYSTEM_PROMPT, build_extraction_user_prompt
from agents.ollama import (
    DEFAULT_OLLAMA_BASE_URL,
    DEFAULT_OLLAMA_MODEL,
    OllamaConfigError,
    OllamaError,
    OllamaOutputError,
    ollama_chat_json,
)


class ExtractorProviderError(RuntimeError):
    """Base error raised by extraction providers."""


class ExtractorCredentialsError(ExtractorProviderError):
    """Raised when required LLM API credentials (e.g. ANTHROPIC_API_KEY) are missing."""


class ExtractorOutputError(ExtractorProviderError):
    """Raised when LLM output is not valid JSON or fails schema validation."""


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
        raise ExtractorOutputError(f"Extractor returned invalid JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ExtractorOutputError("Extractor JSON output must be an object")
    return parsed


class BaseExtractionProvider(ABC):
    """Interface for structured decision extraction models."""

    provider_name: str
    model_name: str

    @abstractmethod
    def extract_raw(
        self,
        *,
        cleaned_text: str,
        source: str,
        channel_or_subject: str | None = None,
        author: str | None = None,
        source_timestamp: str | None = None,
    ) -> dict[str, Any]:
        """Return a raw dictionary adhering to DecisionCandidatePayload JSON schema."""


class AnthropicClaudeProvider(BaseExtractionProvider):
    """Anthropic Claude Messages API client with retry handling and strict JSON parsing."""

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

    def extract_raw(
        self,
        *,
        cleaned_text: str,
        source: str,
        channel_or_subject: str | None = None,
        author: str | None = None,
        source_timestamp: str | None = None,
    ) -> dict[str, Any]:
        if not self.api_key:
            raise ExtractorCredentialsError(
                "Missing ANTHROPIC_API_KEY. Set ANTHROPIC_API_KEY in .env (see .env.example) "
                "to run Claude decision extraction."
            )

        user_prompt = build_extraction_user_prompt(
            cleaned_text=cleaned_text,
            source=source,
            channel_or_subject=channel_or_subject,
            author=author,
            source_timestamp=source_timestamp,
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
            "system": EXTRACTOR_SYSTEM_PROMPT,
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
                    raise ExtractorCredentialsError("Anthropic API rejected ANTHROPIC_API_KEY (401)")
                if resp.status_code >= 400:
                    raise ExtractorProviderError(
                        f"Anthropic API error ({resp.status_code})"
                    )
                data = resp.json()
                content_blocks = data.get("content") or []
                text_parts = [
                    blk.get("text", "")
                    for blk in content_blocks
                    if isinstance(blk, dict) and blk.get("type") == "text"
                ]
                raw_output = "\n".join(text_parts).strip()
                if not raw_output:
                    raise ExtractorOutputError("Anthropic response contained no text content")
                return _parse_json_object(raw_output)
            except (httpx.TransportError, httpx.TimeoutException) as exc:
                last_exc = exc
                if attempt < self.max_retries:
                    time.sleep(min(2.0, 0.25 * (2 ** (attempt - 1))))
                    continue
                raise ExtractorProviderError(
                    f"Anthropic API transport failure after {self.max_retries} attempts: {exc}"
                ) from exc

        raise ExtractorProviderError(f"Extraction failed: {last_exc}")


class OllamaExtractorProvider(BaseExtractionProvider):
    """Local Ollama HTTP API client for structured DecisionCandidate extraction."""

    provider_name = "ollama"

    def __init__(
        self,
        *,
        base_url: str = DEFAULT_OLLAMA_BASE_URL,
        model_name: str = DEFAULT_OLLAMA_MODEL,
        max_retries: int = 3,
        timeout_seconds: float = 90.0,
    ) -> None:
        self.base_url = base_url.strip().rstrip("/")
        self.model_name = model_name.strip() or DEFAULT_OLLAMA_MODEL
        self.max_retries = max(1, max_retries)
        self.timeout_seconds = timeout_seconds

    def extract_raw(
        self,
        *,
        cleaned_text: str,
        source: str,
        channel_or_subject: str | None = None,
        author: str | None = None,
        source_timestamp: str | None = None,
    ) -> dict[str, Any]:
        user_prompt = build_extraction_user_prompt(
            cleaned_text=cleaned_text,
            source=source,
            channel_or_subject=channel_or_subject,
            author=author,
            source_timestamp=source_timestamp,
        )
        try:
            payload = ollama_chat_json(
                base_url=self.base_url,
                model_name=self.model_name,
                system_prompt=EXTRACTOR_SYSTEM_PROMPT,
                user_prompt=user_prompt,
                max_retries=self.max_retries,
                timeout_seconds=self.timeout_seconds,
                context_label="Ollama decision extractor",
            )
        except OllamaConfigError as exc:
            raise ExtractorCredentialsError(str(exc)) from exc
        except OllamaOutputError as exc:
            raise ExtractorOutputError(str(exc)) from exc
        except OllamaError as exc:
            raise ExtractorProviderError(str(exc)) from exc

        for list_field in ("rationale", "options_considered", "decided_by", "evidence"):
            if payload.get(list_field) is None:
                payload[list_field] = []
        return payload


class DeterministicTestExtractorProvider(BaseExtractionProvider):
    """Explicit unit-test provider; never masquerades as a live LLM response."""

    provider_name = "deterministic_test"

    def __init__(self, *, model_name: str = "test-fixture", responder: Any = None) -> None:
        self.model_name = model_name
        self._responder = responder

    def extract_raw(
        self,
        *,
        cleaned_text: str,
        source: str,
        channel_or_subject: str | None = None,
        author: str | None = None,
        source_timestamp: str | None = None,
    ) -> dict[str, Any]:
        if self._responder is not None:
            out = self._responder(
                cleaned_text=cleaned_text,
                source=source,
                channel_or_subject=channel_or_subject,
                author=author,
                source_timestamp=source_timestamp,
            )
            if isinstance(out, str):
                return _parse_json_object(out)
            return out

        first_line = next((ln.strip() for ln in cleaned_text.splitlines() if ln.strip()), "")
        if not first_line:
            return {
                "title": "No decision",
                "summary": "Empty text",
                "rationale": [],
                "options_considered": [],
                "decided_by": [],
                "decided_at": None,
                "status": "active",
                "confidence": 0.1,
                "evidence": [],
            }
        start = cleaned_text.find(first_line)
        return {
            "title": first_line[:120],
            "summary": first_line,
            "rationale": [],
            "options_considered": [],
            "decided_by": [author] if author else [],
            "decided_at": source_timestamp[:10] if source_timestamp else None,
            "status": "active",
            "confidence": 0.75,
            "evidence": [
                {
                    "claim": first_line[:120],
                    "quote": first_line,
                    "clean_start": start,
                    "clean_end": start + len(first_line),
                }
            ],
        }
