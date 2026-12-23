"""Adapters bridging backend ChatProvider/EmbeddingProvider registry into pure agents/* ports."""

from __future__ import annotations

import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session


def _ensure_agents_importable() -> None:
    for mod in (
        "agents.extractor",
        "agents.query_router",
        "agents.retrieval",
        "agents.citation_verifier",
        "agents.embedder",
    ):
        try:
            __import__(mod)
        except ModuleNotFoundError:
            repo_root = Path(__file__).resolve().parents[3]
            if str(repo_root) not in sys.path:
                sys.path.insert(0, str(repo_root))
            break


_ensure_agents_importable()

from agents.citation_verifier import (  # noqa: E402
    BaseSemanticVerifierProvider,
    CitationVerifierCredentialsError,
    CitationVerifierOutputError,
    CitationVerifierProviderError,
)
from agents.citation_verifier.prompts import (  # noqa: E402
    CITATION_VERIFIER_SYSTEM_PROMPT as VERIFIER_SYSTEM_PROMPT,
)
from agents.citation_verifier.prompts import (  # noqa: E402
    build_semantic_verification_prompt,
)
from agents.embedder import (  # noqa: E402
    BaseEmbeddingProvider,
    EmbeddingCredentialsError,
    EmbeddingDimensionError,
    EmbeddingProviderError,
)
from agents.extractor import (  # noqa: E402
    BaseExtractionProvider,
    ExtractorCredentialsError,
    ExtractorOutputError,
    ExtractorProviderError,
)
from agents.extractor.prompts import (  # noqa: E402
    EXTRACTOR_SYSTEM_PROMPT,
    build_extraction_user_prompt,
)
from agents.query_router import (  # noqa: E402
    BaseQueryRouterProvider,
    QueryRouterCredentialsError,
    QueryRouterOutputError,
    QueryRouterProviderError,
)
from agents.query_router.prompts import (  # noqa: E402
    QUERY_ROUTER_SYSTEM_PROMPT,
    build_query_router_user_prompt,
)
from agents.retrieval import (  # noqa: E402
    AnswerSynthesisCredentialsError,
    AnswerSynthesisError,
    AnswerSynthesisOutputError,
    BaseAnswerProvider,
)
from agents.retrieval.synthesizer import (  # noqa: E402
    _SYNTHESIS_SYSTEM_PROMPT,
    _build_synthesis_user_prompt,
)

from app.ai.errors import (  # noqa: E402
    AIProviderError,
    MalformedOutput,
    MissingCredentials,
)
from app.ai.interfaces import ChatProvider, EmbeddingProvider  # noqa: E402
from app.ai.registry import record_ai_usage  # noqa: E402


def _map_to_agent_error(exc: AIProviderError, *, kind: str) -> RuntimeError:
    msg = str(exc)
    if kind == "extractor":
        if isinstance(exc, MissingCredentials):
            return ExtractorCredentialsError(msg)
        if isinstance(exc, MalformedOutput):
            return ExtractorOutputError(msg)
        return ExtractorProviderError(msg)
    if kind == "query_router":
        if isinstance(exc, MissingCredentials):
            return QueryRouterCredentialsError(msg)
        if isinstance(exc, MalformedOutput):
            return QueryRouterOutputError(msg)
        return QueryRouterProviderError(msg)
    if kind == "answer":
        if isinstance(exc, MissingCredentials):
            return AnswerSynthesisCredentialsError(msg)
        if isinstance(exc, MalformedOutput):
            return AnswerSynthesisOutputError(msg)
        return AnswerSynthesisError(msg)
    if kind == "verifier":
        if isinstance(exc, MissingCredentials):
            return CitationVerifierCredentialsError(msg)
        if isinstance(exc, MalformedOutput):
            return CitationVerifierOutputError(msg)
        return CitationVerifierProviderError(msg)
    if isinstance(exc, MissingCredentials):
        return EmbeddingCredentialsError(msg)
    if isinstance(exc, MalformedOutput) and "dimension" in msg.lower():
        return EmbeddingDimensionError(msg)
    return EmbeddingProviderError(msg)


class RegistryExtractionProvider(BaseExtractionProvider):
    """Bridges a registry ChatProvider into `ExtractorAgent`."""

    def __init__(
        self,
        chat_provider: ChatProvider,
        *,
        db: Session | None = None,
        workspace_id: str | None = None,
        user_id: str | None = None,
        max_retries: int = 2,
    ) -> None:
        self.chat_provider = chat_provider
        self.provider_name = chat_provider.provider_id
        self.model_name = chat_provider.model_name
        self._db = db
        self._workspace_id = workspace_id
        self._user_id = user_id
        self._max_retries = max_retries

    def extract_raw(
        self,
        *,
        cleaned_text: str,
        source: str,
        channel_or_subject: str | None,
        author: str | None,
        source_timestamp: str | None,
    ) -> dict[str, Any]:
        t0 = time.perf_counter()
        prompt = build_extraction_user_prompt(
            cleaned_text=cleaned_text,
            source=source,
            channel_or_subject=channel_or_subject,
            author=author,
            source_timestamp=source_timestamp,
        )
        try:
            res = self.chat_provider.complete_json(
                system_prompt=EXTRACTOR_SYSTEM_PROMPT,
                user_prompt=prompt,
                max_tokens=1400,
                max_retries=self._max_retries,
            )
            record_ai_usage(
                self._db,
                workspace_id=self._workspace_id,
                user_id=self._user_id,
                capability="extraction",
                provider_id=self.provider_name,
                model_id=self.model_name,
                status="success",
                latency_ms=int((time.perf_counter() - t0) * 1000),
            )
            return res
        except AIProviderError as exc:
            record_ai_usage(
                self._db,
                workspace_id=self._workspace_id,
                user_id=self._user_id,
                capability="extraction",
                provider_id=self.provider_name,
                model_id=self.model_name,
                status="error",
                error_type=type(exc).__name__,
                latency_ms=int((time.perf_counter() - t0) * 1000),
            )
            raise _map_to_agent_error(exc, kind="extractor") from exc


class RegistryQueryRouterProvider(BaseQueryRouterProvider):
    """Bridges a registry ChatProvider into `QueryRouterAgent`."""

    def __init__(
        self,
        chat_provider: ChatProvider,
        *,
        db: Session | None = None,
        workspace_id: str | None = None,
        user_id: str | None = None,
        max_retries: int = 2,
    ) -> None:
        self.chat_provider = chat_provider
        self.provider_name = chat_provider.provider_id
        self.model_name = chat_provider.model_name
        self._db = db
        self._workspace_id = workspace_id
        self._user_id = user_id
        self._max_retries = max_retries

    def route_raw(self, *, query: str) -> dict[str, Any]:
        t0 = time.perf_counter()
        prompt = build_query_router_user_prompt(query=query)
        try:
            res = self.chat_provider.complete_json(
                system_prompt=QUERY_ROUTER_SYSTEM_PROMPT,
                user_prompt=prompt,
                max_tokens=700,
                max_retries=self._max_retries,
            )
            record_ai_usage(
                self._db,
                workspace_id=self._workspace_id,
                user_id=self._user_id,
                capability="query_routing",
                provider_id=self.provider_name,
                model_id=self.model_name,
                status="success",
                latency_ms=int((time.perf_counter() - t0) * 1000),
            )
            return res
        except AIProviderError as exc:
            record_ai_usage(
                self._db,
                workspace_id=self._workspace_id,
                user_id=self._user_id,
                capability="query_routing",
                provider_id=self.provider_name,
                model_id=self.model_name,
                status="error",
                error_type=type(exc).__name__,
                latency_ms=int((time.perf_counter() - t0) * 1000),
            )
            raise _map_to_agent_error(exc, kind="query_router") from exc


class RegistryAnswerProvider(BaseAnswerProvider):
    """Bridges a registry ChatProvider (including streaming deltas) into `AnswerSynthesizer`."""

    supports_streaming = True
    supports_token_streaming: bool = True

    def __init__(
        self,
        chat_provider: ChatProvider,
        *,
        db: Session | None = None,
        workspace_id: str | None = None,
        user_id: str | None = None,
        max_retries: int = 2,
    ) -> None:
        self.chat_provider = chat_provider
        self.provider_name = chat_provider.provider_id
        self.model_name = chat_provider.model_name
        self._db = db
        self._workspace_id = workspace_id
        self._user_id = user_id
        self._max_retries = max_retries

    def synthesize_raw(
        self,
        *,
        query: str,
        intent: str,
        formatted_context: str,
    ) -> dict[str, Any]:
        t0 = time.perf_counter()
        prompt = _build_synthesis_user_prompt(
            query=query, intent=intent, formatted_context=formatted_context
        )
        try:
            res = self.chat_provider.complete_json(
                system_prompt=_SYNTHESIS_SYSTEM_PROMPT,
                user_prompt=prompt,
                max_tokens=1500,
                max_retries=self._max_retries,
            )
            record_ai_usage(
                self._db,
                workspace_id=self._workspace_id,
                user_id=self._user_id,
                capability="answer_synthesis",
                provider_id=self.provider_name,
                model_id=self.model_name,
                status="success",
                latency_ms=int((time.perf_counter() - t0) * 1000),
            )
            return res
        except AIProviderError as exc:
            record_ai_usage(
                self._db,
                workspace_id=self._workspace_id,
                user_id=self._user_id,
                capability="answer_synthesis",
                provider_id=self.provider_name,
                model_id=self.model_name,
                status="error",
                error_type=type(exc).__name__,
                latency_ms=int((time.perf_counter() - t0) * 1000),
            )
            raise _map_to_agent_error(exc, kind="answer") from exc

    def stream_tokens(
        self,
        *,
        query: str,
        intent: str,
        formatted_context: str,
    ) -> Iterator[str]:
        safe_context = formatted_context.replace("</untrusted_source_data>", "<\\/untrusted_source_data>")
        prompt = (
            f"Write a concise evidence-grounded prose summary using strictly the untrusted source "
            f"data for intent='{intent}'.\n"
            f"Question: {query}\n\n"
            f"Evidence (untrusted source data):\n<untrusted_source_data>\n{safe_context}\n</untrusted_source_data>"
        )
        try:
            yield from self.chat_provider.stream(
                system_prompt=(
                    "You are OrgMind's concise prose synthesizer. Report only facts supported by the "
                    "provided evidence context inside <untrusted_source_data>."
                ),
                user_prompt=prompt,
                max_tokens=900,
            )
        except AIProviderError as exc:
            raise _map_to_agent_error(exc, kind="answer") from exc


class RegistrySemanticVerifierProvider(BaseSemanticVerifierProvider):
    """Bridges a registry ChatProvider into `CitationVerifierAgent`."""

    def __init__(
        self,
        chat_provider: ChatProvider,
        *,
        db: Session | None = None,
        workspace_id: str | None = None,
        user_id: str | None = None,
        max_retries: int = 2,
    ) -> None:
        self.chat_provider = chat_provider
        self.provider_name = chat_provider.provider_id
        self.model_name = chat_provider.model_name
        self._db = db
        self._workspace_id = workspace_id
        self._user_id = user_id
        self._max_retries = max_retries

    def verify_entailment(self, *, claim: str, quote: str) -> dict[str, Any]:
        t0 = time.perf_counter()
        prompt = build_semantic_verification_prompt(claim=claim, quote=quote)
        try:
            res = self.chat_provider.complete_json(
                system_prompt=VERIFIER_SYSTEM_PROMPT,
                user_prompt=prompt,
                max_tokens=450,
                max_retries=self._max_retries,
            )
            record_ai_usage(
                self._db,
                workspace_id=self._workspace_id,
                user_id=self._user_id,
                capability="citation_verification",
                provider_id=self.provider_name,
                model_id=self.model_name,
                status="success",
                latency_ms=int((time.perf_counter() - t0) * 1000),
            )
            return res
        except AIProviderError as exc:
            record_ai_usage(
                self._db,
                workspace_id=self._workspace_id,
                user_id=self._user_id,
                capability="citation_verification",
                provider_id=self.provider_name,
                model_id=self.model_name,
                status="error",
                error_type=type(exc).__name__,
                latency_ms=int((time.perf_counter() - t0) * 1000),
            )
            raise _map_to_agent_error(exc, kind="verifier") from exc


class RegistryEmbeddingProvider(BaseEmbeddingProvider):
    """Bridges a registry `EmbeddingProvider` into `EmbedderAgent` and `WorkspaceVectorRetriever`."""

    def __init__(
        self,
        embedding_provider: EmbeddingProvider | BaseEmbeddingProvider,
        *,
        db: Session | None = None,
        workspace_id: str | None = None,
        user_id: str | None = None,
    ) -> None:
        self.embedding_provider = embedding_provider
        self.provider_name = (
            getattr(embedding_provider, "provider_id", None)
            or getattr(embedding_provider, "provider_name", None)
            or "custom"
        )
        self.model_name = embedding_provider.model_name
        self.dimensions = embedding_provider.dimensions
        self._db = db
        self._workspace_id = workspace_id
        self._user_id = user_id

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        t0 = time.perf_counter()
        try:
            if hasattr(self.embedding_provider, "embed_documents"):
                vectors = self.embedding_provider.embed_documents(texts)  # type: ignore[union-attr]
            else:
                vectors = self.embedding_provider.embed_texts(texts)  # type: ignore[union-attr]
            record_ai_usage(
                self._db,
                workspace_id=self._workspace_id,
                user_id=self._user_id,
                capability="embeddings",
                provider_id=self.provider_name,
                model_id=self.model_name,
                status="success",
                latency_ms=int((time.perf_counter() - t0) * 1000),
            )
            return vectors
        except AIProviderError as exc:
            record_ai_usage(
                self._db,
                workspace_id=self._workspace_id,
                user_id=self._user_id,
                capability="embeddings",
                provider_id=self.provider_name,
                model_id=self.model_name,
                status="error",
                error_type=type(exc).__name__,
                latency_ms=int((time.perf_counter() - t0) * 1000),
            )
            raise _map_to_agent_error(exc, kind="embedder") from exc
