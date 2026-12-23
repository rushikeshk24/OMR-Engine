"""Concrete ChatProvider & EmbeddingProvider adapters for Ollama, Anthropic, OpenAI, and Gemini."""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Iterator
from typing import Any

import httpx
from pydantic import ValidationError

from app.ai.errors import (
    MalformedOutput,
    MissingCredentials,
    ProviderUnavailable,
    RateLimited,
    Timeout,
    UnsupportedModel,
)
from app.ai.interfaces import ChatProvider, EmbeddingProvider, TModel


def strip_markdown_fences(raw_text: str) -> str:
    text = (raw_text or "").strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    return text


def _parse_json_dict(raw_text: str, *, provider_id: str, model_id: str) -> dict[str, Any]:
    cleaned = strip_markdown_fences(raw_text)
    if not cleaned:
        raise MalformedOutput(
            f"{provider_id} model '{model_id}' returned empty output instead of JSON.",
            provider_id=provider_id,
            model_id=model_id,
        )
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise MalformedOutput(
            f"{provider_id} model '{model_id}' returned invalid JSON: {exc}",
            provider_id=provider_id,
            model_id=model_id,
        ) from exc
    if not isinstance(parsed, dict):
        raise MalformedOutput(
            f"{provider_id} model '{model_id}' JSON response must be an object.",
            provider_id=provider_id,
            model_id=model_id,
        )
    return parsed


def _run_json_with_retry(
    *,
    provider_id: str,
    model_id: str,
    invoke_raw: Callable[[], str],
    schema: type[TModel] | None,
    max_retries: int,
) -> dict[str, Any]:
    attempts = max(1, max_retries + 1)
    last_err: MalformedOutput | None = None
    for _ in range(attempts):
        raw_text = invoke_raw()
        try:
            parsed = _parse_json_dict(raw_text, provider_id=provider_id, model_id=model_id)
            if schema is not None:
                validated = schema.model_validate(parsed)
                return validated.model_dump()
            return parsed
        except ValidationError as exc:
            last_err = MalformedOutput(
                f"{provider_id} model '{model_id}' output failed schema validation: {exc}",
                provider_id=provider_id,
                model_id=model_id,
            )
        except MalformedOutput as exc:
            last_err = exc
    assert last_err is not None
    raise last_err


def _validate_vectors(
    raw_vectors: Any,
    *,
    expected_count: int,
    expected_dimensions: int,
    provider_id: str,
    model_id: str,
) -> list[list[float]]:
    if not isinstance(raw_vectors, list) or len(raw_vectors) != expected_count:
        got = len(raw_vectors) if isinstance(raw_vectors, list) else type(raw_vectors).__name__
        raise MalformedOutput(
            f"{provider_id} embedding count mismatch: expected {expected_count}, got {got}.",
            provider_id=provider_id,
            model_id=model_id,
        )
    normalized: list[list[float]] = []
    for idx, vec in enumerate(raw_vectors):
        if not isinstance(vec, list) or len(vec) != expected_dimensions:
            got_dim = len(vec) if isinstance(vec, list) else type(vec).__name__
            raise MalformedOutput(
                f"{provider_id} embedding dimension mismatch at item {idx} for '{model_id}': "
                f"expected {expected_dimensions}d, got {got_dim}.",
                provider_id=provider_id,
                model_id=model_id,
            )
        floats: list[float] = []
        for val in vec:
            if isinstance(val, bool) or not isinstance(val, (int, float)):
                raise MalformedOutput(
                    f"{provider_id} returned non-numeric embedding entry.",
                    provider_id=provider_id,
                    model_id=model_id,
                )
            fval = float(val)
            if not math.isfinite(fval):
                raise MalformedOutput(
                    f"{provider_id} returned non-finite embedding coordinate.",
                    provider_id=provider_id,
                    model_id=model_id,
                )
            floats.append(fval)
        normalized.append(floats)
    return normalized


def _map_http_status_error(
    resp: httpx.Response,
    *,
    provider_id: str,
    model_id: str,
) -> None:
    if resp.status_code < 400:
        return
    detail = ""
    try:
        data = resp.json()
        if isinstance(data, dict):
            err = data.get("error")
            if isinstance(err, dict):
                detail = str(err.get("message") or err)
            elif err:
                detail = str(err)
            elif data.get("detail"):
                detail = str(data["detail"])
    except Exception:
        detail = resp.text[:240]

    msg = f"{provider_id} HTTP {resp.status_code}" + (f": {detail}" if detail else "")
    if resp.status_code in {401, 403}:
        raise MissingCredentials(
            f"{provider_id} rejected configured API credentials ({msg}).",
            provider_id=provider_id,
            model_id=model_id,
        )
    if resp.status_code == 404:
        raise UnsupportedModel(
            f"{provider_id} reported model '{model_id}' not found ({msg}).",
            provider_id=provider_id,
            model_id=model_id,
        )
    if resp.status_code == 400 and "model" in detail.lower():
        raise UnsupportedModel(msg, provider_id=provider_id, model_id=model_id)
    if resp.status_code == 429:
        raise RateLimited(
            f"{provider_id} rate limit exceeded ({msg}).",
            provider_id=provider_id,
            model_id=model_id,
        )
    if resp.status_code >= 500:
        raise ProviderUnavailable(msg, provider_id=provider_id, model_id=model_id)
    raise ProviderUnavailable(msg, provider_id=provider_id, model_id=model_id)


def _raise_transport_error(
    exc: Exception,
    *,
    provider_id: str,
    model_id: str,
) -> None:
    if isinstance(exc, httpx.TimeoutException):
        raise Timeout(
            f"{provider_id} request timed out for model '{model_id}'.",
            provider_id=provider_id,
            model_id=model_id,
        ) from exc
    if isinstance(exc, httpx.HTTPError):
        raise ProviderUnavailable(
            f"{provider_id} connection error for model '{model_id}': {exc}",
            provider_id=provider_id,
            model_id=model_id,
        ) from exc


def probe_ollama_models(
    *,
    base_url: str,
    timeout_seconds: float = 2.0,
) -> tuple[bool, list[str], str | None]:
    """Probe local Ollama `/api/tags` endpoint without raising on connection unavailability."""
    cleaned = (base_url or "").strip().rstrip("/")
    if not cleaned:
        return False, [], "OLLAMA_BASE_URL is not configured."
    try:
        with httpx.Client(timeout=timeout_seconds) as client:
            resp = client.get(f"{cleaned}/api/tags")
            if resp.status_code >= 400:
                return False, [], f"Ollama HTTP {resp.status_code}"
            payload = resp.json()
    except httpx.TimeoutException:
        return False, [], f"Ollama timed out at {cleaned}"
    except httpx.HTTPError as exc:
        return False, [], f"Ollama unreachable at {cleaned}: {exc}"
    except Exception as exc:
        return False, [], str(exc)

    models_raw = payload.get("models") if isinstance(payload, dict) else []
    names: list[str] = []
    if isinstance(models_raw, list):
        for entry in models_raw:
            if isinstance(entry, dict) and entry.get("name"):
                names.append(str(entry["name"]))
    return True, names, None


class OllamaChatAdapter(ChatProvider):
    """Local-first Ollama `/api/chat` adapter supporting complete, streaming, and JSON mode."""

    provider_id = "ollama"

    def __init__(
        self,
        *,
        base_url: str,
        model_name: str = "qwen2.5:1.5b",
        timeout_seconds: float = 60.0,
    ) -> None:
        cleaned = (base_url or "").strip().rstrip("/")
        if not cleaned:
            raise ProviderUnavailable(
                "Missing OLLAMA_BASE_URL for local Ollama inference.",
                provider_id=self.provider_id,
                model_id=model_name,
            )
        self.base_url = cleaned
        self.model_name = model_name.strip() or "qwen2.5:1.5b"
        self.timeout_seconds = timeout_seconds

    def _chat_once(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float,
        max_tokens: int,
        json_mode: bool,
    ) -> str:
        body: dict[str, Any] = {
            "model": self.model_name,
            "stream": False,
            "options": {"temperature": temperature, "num_predict": max_tokens},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        if json_mode:
            body["format"] = "json"
        try:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                resp = client.post(f"{self.base_url}/api/chat", json=body)
                _map_http_status_error(resp, provider_id=self.provider_id, model_id=self.model_name)
                data = resp.json()
        except Exception as exc:
            _raise_transport_error(exc, provider_id=self.provider_id, model_id=self.model_name)
            if isinstance(exc, (ProviderUnavailable, Timeout, RateLimited, UnsupportedModel, MissingCredentials)):
                raise
            raise MalformedOutput(
                f"Ollama returned unreadable payload: {exc}",
                provider_id=self.provider_id,
                model_id=self.model_name,
            ) from exc

        msg = data.get("message") if isinstance(data, dict) else None
        content = msg.get("content") if isinstance(msg, dict) else None
        if not isinstance(content, str) or not content.strip():
            raise MalformedOutput(
                f"Ollama model '{self.model_name}' returned empty content.",
                provider_id=self.provider_id,
                model_id=self.model_name,
            )
        return content

    def complete(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.0,
        max_tokens: int = 1200,
    ) -> str:
        return self._chat_once(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=temperature,
            max_tokens=max_tokens,
            json_mode=False,
        )

    def stream(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.0,
        max_tokens: int = 1200,
    ) -> Iterator[str]:
        body: dict[str, Any] = {
            "model": self.model_name,
            "stream": True,
            "options": {"temperature": temperature, "num_predict": max_tokens},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        try:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                with client.stream("POST", f"{self.base_url}/api/chat", json=body) as resp:
                    if resp.status_code >= 400:
                        resp.read()
                        _map_http_status_error(
                            resp, provider_id=self.provider_id, model_id=self.model_name
                        )
                    for line in resp.iter_lines():
                        if not line:
                            continue
                        try:
                            chunk = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        msg = chunk.get("message") if isinstance(chunk, dict) else None
                        piece = msg.get("content") if isinstance(msg, dict) else None
                        if isinstance(piece, str) and piece:
                            yield piece
                        if isinstance(chunk, dict) and chunk.get("done") is True:
                            break
        except Exception as exc:
            _raise_transport_error(exc, provider_id=self.provider_id, model_id=self.model_name)
            raise

    def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema: type[TModel] | None = None,
        temperature: float = 0.0,
        max_tokens: int = 1400,
        max_retries: int = 2,
    ) -> dict[str, Any]:
        return _run_json_with_retry(
            provider_id=self.provider_id,
            model_id=self.model_name,
            invoke_raw=lambda: self._chat_once(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                temperature=temperature,
                max_tokens=max_tokens,
                json_mode=True,
            ),
            schema=schema,
            max_retries=max_retries,
        )


class OllamaEmbeddingAdapter(EmbeddingProvider):
    """Local-first Ollama `/api/embed` adapter defaulting to `nomic-embed-text:latest` (768d)."""

    provider_id = "ollama"

    def __init__(
        self,
        *,
        base_url: str,
        model_name: str = "nomic-embed-text:latest",
        dimensions: int = 768,
        timeout_seconds: float = 60.0,
    ) -> None:
        cleaned = (base_url or "").strip().rstrip("/")
        if not cleaned:
            raise ProviderUnavailable(
                "Missing OLLAMA_BASE_URL for local Ollama embeddings.",
                provider_id=self.provider_id,
                model_id=model_name,
            )
        self.base_url = cleaned
        self.model_name = model_name.strip() or "nomic-embed-text:latest"
        self.dimensions = dimensions
        self.timeout_seconds = timeout_seconds

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        try:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                resp = client.post(
                    f"{self.base_url}/api/embed",
                    json={"model": self.model_name, "input": texts},
                )
                _map_http_status_error(resp, provider_id=self.provider_id, model_id=self.model_name)
                data = resp.json()
        except Exception as exc:
            _raise_transport_error(exc, provider_id=self.provider_id, model_id=self.model_name)
            if isinstance(exc, (ProviderUnavailable, Timeout, RateLimited, UnsupportedModel, MissingCredentials)):
                raise
            raise MalformedOutput(
                f"Ollama embed returned unreadable JSON: {exc}",
                provider_id=self.provider_id,
                model_id=self.model_name,
            ) from exc

        raw_vectors = data.get("embeddings") if isinstance(data, dict) else None
        return _validate_vectors(
            raw_vectors,
            expected_count=len(texts),
            expected_dimensions=self.dimensions,
            provider_id=self.provider_id,
            model_id=self.model_name,
        )

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]


class AnthropicChatAdapter(ChatProvider):
    """Hosted Anthropic Messages adapter requiring Admin API key & explicit opt-in."""

    provider_id = "anthropic"
    endpoint = "https://api.anthropic.com/v1/messages"

    def __init__(
        self,
        *,
        api_key: str,
        model_name: str = "claude-sonnet-4-20250514",
        timeout_seconds: float = 45.0,
    ) -> None:
        if not api_key.strip():
            raise MissingCredentials(
                "Missing ANTHROPIC_API_KEY. Configure an Admin key in Settings -> AI Models or .env.",
                provider_id=self.provider_id,
                model_id=model_name,
            )
        self.api_key = api_key.strip()
        self.model_name = model_name.strip() or "claude-sonnet-4-20250514"
        self.timeout_seconds = timeout_seconds

    def _headers(self) -> dict[str, str]:
        return {
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }

    def complete(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.0,
        max_tokens: int = 1200,
    ) -> str:
        body = {
            "model": self.model_name,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "system": system_prompt,
            "messages": [{"role": "user", "content": user_prompt}],
        }
        try:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                resp = client.post(self.endpoint, headers=self._headers(), json=body)
                _map_http_status_error(resp, provider_id=self.provider_id, model_id=self.model_name)
                data = resp.json()
        except Exception as exc:
            _raise_transport_error(exc, provider_id=self.provider_id, model_id=self.model_name)
            if isinstance(exc, (ProviderUnavailable, Timeout, RateLimited, UnsupportedModel, MissingCredentials)):
                raise
            raise MalformedOutput(
                f"Anthropic returned unreadable payload: {exc}",
                provider_id=self.provider_id,
                model_id=self.model_name,
            ) from exc

        blocks = data.get("content") if isinstance(data, dict) else []
        texts = [
            str(b.get("text") or "")
            for b in (blocks or [])
            if isinstance(b, dict) and b.get("type") == "text"
        ]
        joined = "".join(texts).strip()
        if not joined:
            raise MalformedOutput(
                "Anthropic returned empty response content.",
                provider_id=self.provider_id,
                model_id=self.model_name,
            )
        return joined

    def stream(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.0,
        max_tokens: int = 1200,
    ) -> Iterator[str]:
        body = {
            "model": self.model_name,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "stream": True,
            "system": system_prompt,
            "messages": [{"role": "user", "content": user_prompt}],
        }
        try:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                with client.stream(
                    "POST", self.endpoint, headers=self._headers(), json=body
                ) as resp:
                    if resp.status_code >= 400:
                        resp.read()
                        _map_http_status_error(
                            resp, provider_id=self.provider_id, model_id=self.model_name
                        )
                    for raw_line in resp.iter_lines():
                        if not raw_line or not raw_line.startswith("data:"):
                            continue
                        payload_str = raw_line[len("data:") :].strip()
                        if not payload_str or payload_str == "[DONE]":
                            continue
                        try:
                            evt = json.loads(payload_str)
                        except json.JSONDecodeError:
                            continue
                        if isinstance(evt, dict) and evt.get("type") == "content_block_delta":
                            delta = evt.get("delta")
                            if isinstance(delta, dict) and isinstance(delta.get("text"), str):
                                yield delta["text"]
        except Exception as exc:
            _raise_transport_error(exc, provider_id=self.provider_id, model_id=self.model_name)
            raise

    def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema: type[TModel] | None = None,
        temperature: float = 0.0,
        max_tokens: int = 1400,
        max_retries: int = 2,
    ) -> dict[str, Any]:
        return _run_json_with_retry(
            provider_id=self.provider_id,
            model_id=self.model_name,
            invoke_raw=lambda: self.complete(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                temperature=temperature,
                max_tokens=max_tokens,
            ),
            schema=schema,
            max_retries=max_retries,
        )


class OpenAIChatAdapter(ChatProvider):
    """Hosted OpenAI Chat Completions adapter supporting JSON mode & streaming."""

    provider_id = "openai"
    endpoint = "https://api.openai.com/v1/chat/completions"

    def __init__(
        self,
        *,
        api_key: str,
        model_name: str = "gpt-4o-mini",
        timeout_seconds: float = 45.0,
    ) -> None:
        if not api_key.strip():
            raise MissingCredentials(
                "Missing OPENAI_API_KEY. Configure an Admin key in Settings -> AI Models or .env.",
                provider_id=self.provider_id,
                model_id=model_name,
            )
        self.api_key = api_key.strip()
        self.model_name = model_name.strip() or "gpt-4o-mini"
        self.timeout_seconds = timeout_seconds

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

    def _call(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float,
        max_tokens: int,
        json_mode: bool,
    ) -> str:
        body: dict[str, Any] = {
            "model": self.model_name,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        try:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                resp = client.post(self.endpoint, headers=self._headers(), json=body)
                _map_http_status_error(resp, provider_id=self.provider_id, model_id=self.model_name)
                data = resp.json()
        except Exception as exc:
            _raise_transport_error(exc, provider_id=self.provider_id, model_id=self.model_name)
            if isinstance(exc, (ProviderUnavailable, Timeout, RateLimited, UnsupportedModel, MissingCredentials)):
                raise
            raise MalformedOutput(
                f"OpenAI returned unreadable payload: {exc}",
                provider_id=self.provider_id,
                model_id=self.model_name,
            ) from exc

        choices = data.get("choices") if isinstance(data, dict) else None
        msg = choices[0].get("message") if isinstance(choices, list) and choices else None
        content = msg.get("content") if isinstance(msg, dict) else None
        if not isinstance(content, str) or not content.strip():
            raise MalformedOutput(
                "OpenAI returned empty choice content.",
                provider_id=self.provider_id,
                model_id=self.model_name,
            )
        return content

    def complete(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.0,
        max_tokens: int = 1200,
    ) -> str:
        return self._call(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=temperature,
            max_tokens=max_tokens,
            json_mode=False,
        )

    def stream(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.0,
        max_tokens: int = 1200,
    ) -> Iterator[str]:
        body: dict[str, Any] = {
            "model": self.model_name,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        try:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                with client.stream(
                    "POST", self.endpoint, headers=self._headers(), json=body
                ) as resp:
                    if resp.status_code >= 400:
                        resp.read()
                        _map_http_status_error(
                            resp, provider_id=self.provider_id, model_id=self.model_name
                        )
                    for raw_line in resp.iter_lines():
                        if not raw_line or not raw_line.startswith("data:"):
                            continue
                        payload_str = raw_line[len("data:") :].strip()
                        if not payload_str or payload_str == "[DONE]":
                            continue
                        try:
                            evt = json.loads(payload_str)
                        except json.JSONDecodeError:
                            continue
                        choices = evt.get("choices") if isinstance(evt, dict) else None
                        delta = choices[0].get("delta") if isinstance(choices, list) and choices else None
                        piece = delta.get("content") if isinstance(delta, dict) else None
                        if isinstance(piece, str) and piece:
                            yield piece
        except Exception as exc:
            _raise_transport_error(exc, provider_id=self.provider_id, model_id=self.model_name)
            raise

    def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema: type[TModel] | None = None,
        temperature: float = 0.0,
        max_tokens: int = 1400,
        max_retries: int = 2,
    ) -> dict[str, Any]:
        return _run_json_with_retry(
            provider_id=self.provider_id,
            model_id=self.model_name,
            invoke_raw=lambda: self._call(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                temperature=temperature,
                max_tokens=max_tokens,
                json_mode=True,
            ),
            schema=schema,
            max_retries=max_retries,
        )


class OpenAIEmbeddingAdapter(EmbeddingProvider):
    """Hosted OpenAI `/v1/embeddings` adapter."""

    provider_id = "openai"
    endpoint = "https://api.openai.com/v1/embeddings"

    def __init__(
        self,
        *,
        api_key: str,
        model_name: str = "text-embedding-3-small",
        dimensions: int = 1536,
        timeout_seconds: float = 45.0,
    ) -> None:
        if not api_key.strip():
            raise MissingCredentials(
                "Missing OPENAI_API_KEY. Configure an Admin key in Settings -> AI Models or .env.",
                provider_id=self.provider_id,
                model_id=model_name,
            )
        self.api_key = api_key.strip()
        self.model_name = model_name.strip() or "text-embedding-3-small"
        self.dimensions = dimensions
        self.timeout_seconds = timeout_seconds

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        try:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                resp = client.post(
                    self.endpoint,
                    headers={
                        "Authorization": f"Bearer {self.api_key}",
                        "Content-Type": "application/json",
                    },
                    json={"model": self.model_name, "input": texts},
                )
                _map_http_status_error(resp, provider_id=self.provider_id, model_id=self.model_name)
                data = resp.json()
        except Exception as exc:
            _raise_transport_error(exc, provider_id=self.provider_id, model_id=self.model_name)
            if isinstance(exc, (ProviderUnavailable, Timeout, RateLimited, UnsupportedModel, MissingCredentials)):
                raise
            raise MalformedOutput(
                f"OpenAI embeddings returned unreadable JSON: {exc}",
                provider_id=self.provider_id,
                model_id=self.model_name,
            ) from exc

        rows = data.get("data") if isinstance(data, dict) else None
        raw_vectors = [r.get("embedding") for r in rows] if isinstance(rows, list) else None
        return _validate_vectors(
            raw_vectors,
            expected_count=len(texts),
            expected_dimensions=self.dimensions,
            provider_id=self.provider_id,
            model_id=self.model_name,
        )

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]


class GeminiChatAdapter(ChatProvider):
    """Hosted Google Gemini Generative Language API adapter (header-based key, never query URL)."""

    provider_id = "gemini"
    base_url = "https://generativelanguage.googleapis.com/v1beta/models"

    def __init__(
        self,
        *,
        api_key: str,
        model_name: str = "gemini-2.5-flash",
        timeout_seconds: float = 45.0,
    ) -> None:
        if not api_key.strip():
            raise MissingCredentials(
                "Missing GEMINI_API_KEY. Configure an Admin key in Settings -> AI Models or .env.",
                provider_id=self.provider_id,
                model_id=model_name,
            )
        self.api_key = api_key.strip()
        self.model_name = model_name.strip() or "gemini-2.5-flash"
        self.timeout_seconds = timeout_seconds

    def _headers(self) -> dict[str, str]:
        return {
            "x-goog-api-key": self.api_key,
            "Content-Type": "application/json",
        }

    def _call(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float,
        max_tokens: int,
        json_mode: bool,
    ) -> str:
        gen_cfg: dict[str, Any] = {
            "temperature": temperature,
            "maxOutputTokens": max_tokens,
        }
        if json_mode:
            gen_cfg["responseMimeType"] = "application/json"
        body = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": gen_cfg,
        }
        url = f"{self.base_url}/{self.model_name}:generateContent"
        try:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                resp = client.post(url, headers=self._headers(), json=body)
                _map_http_status_error(resp, provider_id=self.provider_id, model_id=self.model_name)
                data = resp.json()
        except Exception as exc:
            _raise_transport_error(exc, provider_id=self.provider_id, model_id=self.model_name)
            if isinstance(exc, (ProviderUnavailable, Timeout, RateLimited, UnsupportedModel, MissingCredentials)):
                raise
            raise MalformedOutput(
                f"Gemini returned unreadable payload: {exc}",
                provider_id=self.provider_id,
                model_id=self.model_name,
            ) from exc

        candidates = data.get("candidates") if isinstance(data, dict) else None
        content_obj = candidates[0].get("content") if isinstance(candidates, list) and candidates else None
        parts = content_obj.get("parts") if isinstance(content_obj, dict) else None
        text = "".join(
            str(p.get("text") or "") for p in (parts or []) if isinstance(p, dict)
        ).strip()
        if not text:
            raise MalformedOutput(
                "Gemini returned empty candidate text.",
                provider_id=self.provider_id,
                model_id=self.model_name,
            )
        return text

    def complete(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.0,
        max_tokens: int = 1200,
    ) -> str:
        return self._call(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=temperature,
            max_tokens=max_tokens,
            json_mode=False,
        )

    def stream(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.0,
        max_tokens: int = 1200,
    ) -> Iterator[str]:
        body = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {"temperature": temperature, "maxOutputTokens": max_tokens},
        }
        url = f"{self.base_url}/{self.model_name}:streamGenerateContent?alt=sse"
        try:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                with client.stream("POST", url, headers=self._headers(), json=body) as resp:
                    if resp.status_code >= 400:
                        resp.read()
                        _map_http_status_error(
                            resp, provider_id=self.provider_id, model_id=self.model_name
                        )
                    for raw_line in resp.iter_lines():
                        if not raw_line or not raw_line.startswith("data:"):
                            continue
                        payload_str = raw_line[len("data:") :].strip()
                        if not payload_str or payload_str == "[DONE]":
                            continue
                        try:
                            evt = json.loads(payload_str)
                        except json.JSONDecodeError:
                            continue
                        cands = evt.get("candidates") if isinstance(evt, dict) else None
                        content_obj = cands[0].get("content") if isinstance(cands, list) and cands else None
                        parts = content_obj.get("parts") if isinstance(content_obj, dict) else None
                        piece = "".join(
                            str(p.get("text") or "") for p in (parts or []) if isinstance(p, dict)
                        )
                        if piece:
                            yield piece
        except Exception as exc:
            _raise_transport_error(exc, provider_id=self.provider_id, model_id=self.model_name)
            raise

    def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema: type[TModel] | None = None,
        temperature: float = 0.0,
        max_tokens: int = 1400,
        max_retries: int = 2,
    ) -> dict[str, Any]:
        return _run_json_with_retry(
            provider_id=self.provider_id,
            model_id=self.model_name,
            invoke_raw=lambda: self._call(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                temperature=temperature,
                max_tokens=max_tokens,
                json_mode=True,
            ),
            schema=schema,
            max_retries=max_retries,
        )


class GeminiEmbeddingAdapter(EmbeddingProvider):
    """Hosted Google Gemini `batchEmbedContents` adapter."""

    provider_id = "gemini"
    base_url = "https://generativelanguage.googleapis.com/v1beta/models"

    def __init__(
        self,
        *,
        api_key: str,
        model_name: str = "text-embedding-004",
        dimensions: int = 768,
        timeout_seconds: float = 45.0,
    ) -> None:
        if not api_key.strip():
            raise MissingCredentials(
                "Missing GEMINI_API_KEY. Configure an Admin key in Settings -> AI Models or .env.",
                provider_id=self.provider_id,
                model_id=model_name,
            )
        self.api_key = api_key.strip()
        self.model_name = model_name.strip() or "text-embedding-004"
        self.dimensions = dimensions
        self.timeout_seconds = timeout_seconds

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        url = f"{self.base_url}/{self.model_name}:batchEmbedContents"
        requests_payload = [
            {
                "model": f"models/{self.model_name}",
                "content": {"parts": [{"text": t}]},
                "outputDimensionality": self.dimensions,
            }
            for t in texts
        ]
        try:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                resp = client.post(
                    url,
                    headers={
                        "x-goog-api-key": self.api_key,
                        "Content-Type": "application/json",
                    },
                    json={"requests": requests_payload},
                )
                _map_http_status_error(resp, provider_id=self.provider_id, model_id=self.model_name)
                data = resp.json()
        except Exception as exc:
            _raise_transport_error(exc, provider_id=self.provider_id, model_id=self.model_name)
            if isinstance(exc, (ProviderUnavailable, Timeout, RateLimited, UnsupportedModel, MissingCredentials)):
                raise
            raise MalformedOutput(
                f"Gemini embeddings returned unreadable JSON: {exc}",
                provider_id=self.provider_id,
                model_id=self.model_name,
            ) from exc

        emb_list = data.get("embeddings") if isinstance(data, dict) else None
        raw_vectors = [
            item.get("values") if isinstance(item, dict) else None for item in emb_list
        ] if isinstance(emb_list, list) else None
        return _validate_vectors(
            raw_vectors,
            expected_count=len(texts),
            expected_dimensions=self.dimensions,
            provider_id=self.provider_id,
            model_id=self.model_name,
        )

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]
