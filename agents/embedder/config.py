"""Configuration for the OrgMind Embedder Agent."""

from __future__ import annotations

from pydantic import BaseModel, Field, model_validator


class EmbedderConfig(BaseModel):
    """Configurable chunking, provider, dimension, and retry settings."""

    embedder_version: str = Field(default="1.0.0", min_length=1, max_length=32)
    chunk_target_tokens: int = Field(default=400, ge=20, le=1000)
    chunk_min_tokens: int = Field(default=300, ge=10, le=800)
    chunk_max_tokens: int = Field(default=500, ge=30, le=1200)
    chunk_overlap_tokens: int = Field(default=60, ge=0, le=300)
    embedding_provider: str = Field(default="openai", min_length=1, max_length=32)
    embedding_model: str = Field(default="text-embedding-3-small", min_length=1, max_length=128)
    embedding_dimensions: int = Field(default=1536, ge=4, le=8192)
    batch_size: int = Field(default=32, ge=1, le=256)
    max_retries: int = Field(default=3, ge=1, le=10)
    retry_base_delay_seconds: float = Field(default=0.25, ge=0.0, le=10.0)

    @model_validator(mode="after")
    def _validate_bounds(self) -> EmbedderConfig:
        if self.chunk_max_tokens < self.chunk_target_tokens:
            raise ValueError("chunk_max_tokens must be >= chunk_target_tokens")
        if self.chunk_overlap_tokens >= self.chunk_target_tokens:
            raise ValueError("chunk_overlap_tokens must be < chunk_target_tokens")
        return self
