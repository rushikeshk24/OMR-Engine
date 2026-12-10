"""Configurable vector embedding providers (OpenAI, Voyage AI, and test double)."""

from __future__ import annotations

import hashlib
import math
import time
from abc import ABC, abstractmethod
from typing import Any

import httpx


class EmbeddingProviderError(RuntimeError):
    """Base error raised by vector embedding providers."""


class EmbeddingCredentialsError(EmbeddingProviderError):
    """Raised when production embedding API credentials are missing or invalid."""


class EmbeddingDimensionError(EmbeddingProviderError):
    """Raised when returned vector dimensions do not match configured dimensions."""


def _validate_vectors(
    vectors: list[list[float]], *, expected_count: int, expected_dims: int
) -> list[list[float]]:
    if len(vectors) != expected_count:
        raise EmbeddingProviderError(
            f"Expected {expected_count} embedding vectors, received {len(vectors)}"
        )
    for idx, vec in enumerate(vectors):
        if len(vec) != expected_dims:
            raise EmbeddingDimensionError(
                f"Embedding vector {idx} has dimension {len(vec)}, expected {expected_dims}"
            )
    return vectors


class BaseEmbeddingProvider(ABC):
    """Interface for text-to-vector embedding models."""

    provider_name: str
    model_name: str
    dimensions: int

    @abstractmethod
    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """Embed a batch of texts into float vectors of length `self.dimensions`."""


class _HttpRetryEmbeddingProvider(BaseEmbeddingProvider):
    """Shared retry + dimension validation logic for REST embedding providers."""

    api_url: str
    env_var_name: str

    def __init__(
        self,
        *,
        api_key: str,
        model_name: str,
        dimensions: int,
        max_retries: int = 3,
        retry_base_delay_seconds: float = 0.25,
        timeout_seconds: float = 30.0,
    ) -> None:
        self.api_key = api_key.strip()
        self.model_name = model_name
        self.dimensions = dimensions
        self.max_retries = max(1, max_retries)
        self.retry_base_delay_seconds = retry_base_delay_seconds
        self.timeout_seconds = timeout_seconds

    def _build_request(self, texts: list[str]) -> tuple[dict[str, str], dict[str, Any]]:
        raise NotImplementedError

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        if not self.api_key:
            raise EmbeddingCredentialsError(
                f"Missing {self.env_var_name}. Set {self.env_var_name} in .env "
                f"(see .env.example) to generate production embeddings with '{self.provider_name}'."
            )

        headers, body = self._build_request(texts)
        last_exc: Exception | None = None

        for attempt in range(1, self.max_retries + 1):
            try:
                with httpx.Client(timeout=self.timeout_seconds) as client:
                    resp = client.post(self.api_url, headers=headers, json=body)
                if resp.status_code in {429, 500, 502, 503} and attempt < self.max_retries:
                    delay = self.retry_base_delay_seconds * (2 ** (attempt - 1))
                    if delay > 0:
                        time.sleep(delay)
                    continue
                if resp.status_code == 401:
                    raise EmbeddingCredentialsError(
                        f"{self.provider_name} API rejected {self.env_var_name} (401)"
                    )
                if resp.status_code >= 400:
                    raise EmbeddingProviderError(
                        f"{self.provider_name} API error ({resp.status_code})"
                    )
                data = resp.json()
                raw_items = sorted(data.get("data") or [], key=lambda d: d.get("index", 0))
                vectors = [list(map(float, item.get("embedding") or [])) for item in raw_items]
                return _validate_vectors(
                    vectors, expected_count=len(texts), expected_dims=self.dimensions
                )
            except (httpx.RequestError, ValueError) as exc:
                last_exc = exc
                if attempt >= self.max_retries:
                    break
                delay = self.retry_base_delay_seconds * (2 ** (attempt - 1))
                if delay > 0:
                    time.sleep(delay)

        raise EmbeddingProviderError(
            f"{self.provider_name} embedding request failed after {self.max_retries} attempts: {last_exc}"
        ) from last_exc


class OpenAIEmbeddingProvider(_HttpRetryEmbeddingProvider):
    """OpenAI text embeddings provider (`text-embedding-3-small`, configurable dimensions)."""

    provider_name = "openai"
    api_url = "https://api.openai.com/v1/embeddings"
    env_var_name = "OPENAI_API_KEY"

    def _build_request(self, texts: list[str]) -> tuple[dict[str, str], dict[str, Any]]:
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        body: dict[str, Any] = {
            "model": self.model_name,
            "input": texts,
            "dimensions": self.dimensions,
        }
        return headers, body


class VoyageEmbeddingProvider(_HttpRetryEmbeddingProvider):
    """Voyage AI embedding provider (Anthropic's recommended partner for RAG embeddings)."""

    provider_name = "voyage"
    api_url = "https://api.voyageai.com/v1/embeddings"
    env_var_name = "VOYAGE_API_KEY"

    def _build_request(self, texts: list[str]) -> tuple[dict[str, str], dict[str, Any]]:
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        body = {
            "model": self.model_name,
            "input": texts,
            "input_type": "document",
        }
        return headers, body


class DeterministicTestEmbeddingProvider(BaseEmbeddingProvider):
    """Deterministic unit-normalized hash embedding provider strictly for offline/test runs."""

    provider_name = "test-deterministic"

    def __init__(
        self,
        *,
        model_name: str = "test-deterministic-hash",
        dimensions: int = 32,
    ) -> None:
        self.model_name = model_name
        self.dimensions = dimensions

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for text in texts:
            vec = [0.0] * self.dimensions
            tokens = [t for t in text.lower().split() if t] or ["__empty__"]
            for tok in tokens:
                digest = hashlib.sha256(tok.encode("utf-8")).digest()
                bucket = int.from_bytes(digest[:4], "big") % self.dimensions
                sign = 1.0 if digest[4] % 2 == 0 else -1.0
                vec[bucket] += sign
            norm = math.sqrt(sum(v * v for v in vec))
            if norm > 0:
                vec = [round(v / norm, 6) for v in vec]
            out.append(vec)
        return _validate_vectors(out, expected_count=len(texts), expected_dims=self.dimensions)
