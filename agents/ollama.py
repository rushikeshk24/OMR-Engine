"""Shared local Ollama HTTP API helpers for OrgMind LLM agents."""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from typing import Any

import httpx

DEFAULT_OLLAMA_BASE_URL = "http://host.docker.internal:11434"
DEFAULT_OLLAMA_MODEL = "qwen2.5:1.5b"


class OllamaError(RuntimeError):
    """Base error raised when interacting with a local Ollama server."""


class OllamaConfigError(OllamaError):
    """Raised when required Ollama URL or model configuration is missing."""


class OllamaUnavailableError(OllamaError):
    """Raised when Ollama cannot be reached, times out, or returns 5xx errors."""


class OllamaOutputError(OllamaError):
    """Raised when Ollama returns empty or malformed JSON output."""


def normalize_ollama_base_url(base_url: str | None) -> str:
    """Validate and normalize an Ollama base URL without a trailing slash."""
    cleaned = (base_url or "").strip().rstrip("/")
    if not cleaned:
        raise OllamaConfigError(
            "Missing OLLAMA_BASE_URL. Set OLLAMA_BASE_URL (default "
            f"'{DEFAULT_OLLAMA_BASE_URL}') to call local Ollama."
        )
    return cleaned


def resolve_ollama_model(model_name: str | None, fallback: str = DEFAULT_OLLAMA_MODEL) -> str:
    """Resolve an Ollama model name, falling back cleanly if blank or Anthropic-default."""
    candidate = (model_name or "").strip()
    if not candidate or candidate.startswith("claude-"):
        return fallback
    return candidate


def strip_markdown_fences(raw_text: str) -> str:
    """Remove wrapping markdown code fences if a local model emits them around JSON."""
    text = raw_text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    return text


def parse_ollama_json_object(raw_text: str, *, context_label: str = "Ollama") -> dict[str, Any]:
    """Parse raw model text strictly into a JSON object, raising `OllamaOutputError` on failure."""
    text = strip_markdown_fences(raw_text)
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise OllamaOutputError(f"{context_label} returned invalid JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise OllamaOutputError(f"{context_label} JSON output must be an object")
    return parsed


def _extract_ollama_error_detail(resp: httpx.Response) -> str:
    try:
        payload = resp.json()
        if isinstance(payload, dict) and payload.get("error"):
            return str(payload["error"])
    except (ValueError, AttributeError):
        pass
    text = resp.text.strip()
    return text[:300] if text else "Unknown Ollama error"


def ollama_chat_json(
    *,
    base_url: str,
    model_name: str,
    system_prompt: str,
    user_prompt: str,
    max_retries: int = 3,
    timeout_seconds: float = 60.0,
    temperature: float = 0.0,
    context_label: str = "Ollama",
) -> dict[str, Any]:
    """Call Ollama `/api/chat` with `format='json'`, retries, and strict JSON validation."""
    resolved_url = normalize_ollama_base_url(base_url)
    resolved_model = (model_name or "").strip()
    if not resolved_model:
        raise OllamaConfigError("Missing Ollama model name.")

    url = f"{resolved_url}/api/chat"
    body = {
        "model": resolved_model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "stream": False,
        "format": "json",
        "options": {"temperature": temperature},
    }

    attempts = max(1, max_retries)
    last_exc: Exception | None = None

    for attempt in range(1, attempts + 1):
        try:
            with httpx.Client(timeout=timeout_seconds) as client:
                resp = client.post(url, json=body)

            if resp.status_code in {429, 500, 502, 503, 504} and attempt < attempts:
                time.sleep(min(2.0, 0.25 * (2 ** (attempt - 1))))
                continue

            if resp.status_code == 404:
                detail = _extract_ollama_error_detail(resp)
                raise OllamaError(
                    f"Ollama model or endpoint not found ({resp.status_code}): {detail}. "
                    f"Ensure '{resolved_model}' is pulled on Ollama."
                )

            if resp.status_code >= 500:
                detail = _extract_ollama_error_detail(resp)
                raise OllamaUnavailableError(
                    f"Ollama server error ({resp.status_code}): {detail}"
                )

            if resp.status_code >= 400:
                detail = _extract_ollama_error_detail(resp)
                raise OllamaError(f"Ollama HTTP error ({resp.status_code}): {detail}")

            try:
                data = resp.json()
            except ValueError as exc:
                raise OllamaOutputError(
                    f"{context_label} returned non-JSON HTTP response body: {exc}"
                ) from exc

            if not isinstance(data, dict):
                raise OllamaOutputError(f"{context_label} HTTP response payload must be a JSON object")

            message = data.get("message")
            raw_content = message.get("content", "") if isinstance(message, dict) else ""
            if not isinstance(raw_content, str) or not raw_content.strip():
                raise OllamaOutputError(f"{context_label} returned empty assistant message content")

            return parse_ollama_json_object(raw_content, context_label=context_label)

        except (httpx.TimeoutException, httpx.TransportError, httpx.RequestError) as exc:
            last_exc = exc
            if attempt < attempts:
                time.sleep(min(2.0, 0.25 * (2 ** (attempt - 1))))
                continue
            raise OllamaUnavailableError(
                f"Ollama unreachable at {resolved_url} after {attempts} attempts: {exc}"
            ) from exc

    raise OllamaUnavailableError(
        f"Ollama request at {resolved_url} failed after {attempts} attempts: {last_exc}"
    ) from last_exc


def ollama_chat_stream(
    *,
    base_url: str,
    model_name: str,
    system_prompt: str,
    user_prompt: str,
    timeout_seconds: float = 90.0,
    temperature: float = 0.0,
) -> Iterator[str]:
    """Stream text chunks from Ollama `/api/chat` NDJSON response."""
    resolved_url = normalize_ollama_base_url(base_url)
    resolved_model = (model_name or "").strip()
    if not resolved_model:
        raise OllamaConfigError("Missing Ollama model name.")

    url = f"{resolved_url}/api/chat"
    body = {
        "model": resolved_model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "stream": True,
        "options": {"temperature": temperature},
    }

    try:
        with httpx.Client(timeout=timeout_seconds) as client:
            with client.stream("POST", url, json=body) as resp:
                if resp.status_code == 404:
                    detail = _extract_ollama_error_detail(resp)
                    raise OllamaError(
                        f"Ollama model or endpoint not found ({resp.status_code}): {detail}"
                    )
                if resp.status_code >= 500:
                    detail = _extract_ollama_error_detail(resp)
                    raise OllamaUnavailableError(
                        f"Ollama server error ({resp.status_code}): {detail}"
                    )
                if resp.status_code >= 400:
                    detail = _extract_ollama_error_detail(resp)
                    raise OllamaError(f"Ollama streaming HTTP error ({resp.status_code}): {detail}")

                for line in resp.iter_lines():
                    if not line or not line.strip():
                        continue
                    try:
                        chunk_obj = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(chunk_obj, dict):
                        continue
                    msg = chunk_obj.get("message")
                    if isinstance(msg, dict):
                        piece = msg.get("content")
                        if isinstance(piece, str) and piece:
                            yield piece
                    if chunk_obj.get("done") is True:
                        break
    except (httpx.TimeoutException, httpx.TransportError, httpx.RequestError) as exc:
        raise OllamaUnavailableError(
            f"Ollama streaming failed at {resolved_url}: {exc}"
        ) from exc


def check_ollama_health(
    *,
    base_url: str | None,
    model_name: str | None = None,
    timeout_seconds: float = 2.0,
) -> tuple[bool, str | None]:
    """Verify Ollama `/api/tags` reachability and optional downloaded model presence."""
    cleaned = (base_url or "").strip().rstrip("/")
    if not cleaned:
        return False, "Missing OLLAMA_BASE_URL"
    try:
        with httpx.Client(timeout=timeout_seconds) as client:
            resp = client.get(f"{cleaned}/api/tags")
        if resp.status_code >= 400:
            return False, f"HTTP {resp.status_code}"
        data = resp.json()
        if model_name:
            target = model_name.strip().lower()
            models = data.get("models") if isinstance(data, dict) else None
            names: set[str] = set()
            if isinstance(models, list):
                for entry in models:
                    if isinstance(entry, dict):
                        for key in ("name", "model"):
                            val = entry.get(key)
                            if isinstance(val, str) and val.strip():
                                names.add(val.strip().lower())
            if names and target not in names and f"{target}:latest" not in names:
                return False, f"Model '{model_name}' not found in Ollama /api/tags"
        return True, None
    except Exception as exc:
        return False, str(exc)
