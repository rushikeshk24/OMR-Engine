"""Embedder Agent package for chunking and vector indexing into ChromaDB."""

from agents.embedder.chunker import chunk_clean_item, count_tokens, make_chunk_id
from agents.embedder.config import EmbedderConfig
from agents.embedder.embedder import (
    ChromaVectorRepository,
    EmbedderAgent,
    EmbedderPersistenceError,
)
from agents.embedder.embedding_provider import (
    BaseEmbeddingProvider,
    DeterministicTestEmbeddingProvider,
    EmbeddingCredentialsError,
    EmbeddingDimensionError,
    EmbeddingProviderError,
    OpenAIEmbeddingProvider,
    VoyageEmbeddingProvider,
)
from agents.embedder.schemas import (
    CleanItemEmbedInput,
    EmbeddingStats,
    EmbedRunResult,
    TextChunk,
)

__all__ = [
    "BaseEmbeddingProvider",
    "ChromaVectorRepository",
    "CleanItemEmbedInput",
    "DeterministicTestEmbeddingProvider",
    "EmbedRunResult",
    "EmbedderAgent",
    "EmbedderConfig",
    "EmbedderPersistenceError",
    "EmbeddingCredentialsError",
    "EmbeddingDimensionError",
    "EmbeddingProviderError",
    "EmbeddingStats",
    "OpenAIEmbeddingProvider",
    "TextChunk",
    "VoyageEmbeddingProvider",
    "chunk_clean_item",
    "count_tokens",
    "make_chunk_id",
]
