"""Stable capability interfaces and metadata types for OrgMind AI providers (spec §18)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator
from typing import Any, Literal, TypeVar

from pydantic import BaseModel, Field

CapabilityName = Literal[
    "extraction",
    "query_routing",
    "answer_synthesis",
    "citation_verification",
    "embeddings",
]

CHAT_CAPABILITIES: tuple[CapabilityName, ...] = (
    "extraction",
    "query_routing",
    "answer_synthesis",
    "citation_verification",
)
ALL_CAPABILITIES: tuple[CapabilityName, ...] = (*CHAT_CAPABILITIES, "embeddings")

AvailabilityStatus = Literal["available", "unavailable", "not_configured", "disabled"]

TModel = TypeVar("TModel", bound=BaseModel)


class ProviderCapabilityFlags(BaseModel):
    chat: bool = False
    structured_json: bool = False
    streaming: bool = False
    embeddings: bool = False


class ProviderModelSpec(BaseModel):
    provider_id: str
    model_id: str
    display_name: str
    capability_kind: Literal["chat", "embeddings"]
    capabilities: list[str] = Field(default_factory=list)
    dimensions: int | None = None
    is_billable: bool = False
    available: bool = True


class ProviderMetadata(BaseModel):
    provider_id: str
    display_name: str
    capabilities: ProviderCapabilityFlags
    supported_models: list[ProviderModelSpec] = Field(default_factory=list)
    supports_json: bool = False
    supports_streaming: bool = False
    requires_secret: bool = False
    is_billable: bool = False
    availability_status: AvailabilityStatus = "not_configured"
    has_secret: bool = False
    detail: str | None = None


class ChatProvider(ABC):
    """Unified interface for chat, streaming, and validated JSON-mode completions."""

    provider_id: str
    model_name: str

    @abstractmethod
    def complete(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.0,
        max_tokens: int = 1200,
    ) -> str:
        """Execute a standard text completion request."""

    @abstractmethod
    def stream(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.0,
        max_tokens: int = 1200,
    ) -> Iterator[str]:
        """Yield incremental text delta chunks cleanly."""

    @abstractmethod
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
        """Execute a structured JSON completion with bounded retry on malformed output."""


class EmbeddingProvider(ABC):
    """Unified interface for document and query embedding generation."""

    provider_id: str
    model_name: str
    dimensions: int

    @abstractmethod
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """Embed a batch of document chunks into float vectors of `self.dimensions`."""

    @abstractmethod
    def embed_query(self, text: str) -> list[float]:
        """Embed a single search query into a float vector of `self.dimensions`."""
