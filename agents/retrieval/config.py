"""Configuration for GraphRAG Retrieval, Context Builder, and Answer Synthesis."""

from __future__ import annotations

from pydantic import BaseModel, Field


class RetrievalConfig(BaseModel):
    vector_top_k: int = Field(default=8, ge=1, le=50)
    vector_similarity_threshold: float = Field(default=0.0, ge=-1.0, le=1.0)
    max_graph_decisions: int = Field(default=12, ge=1, le=50)
    default_traversal_depth: int = Field(default=2, ge=1, le=5)
    max_context_tokens: int = Field(default=2400, ge=200, le=16000)
    answer_provider: str = Field(default="anthropic", min_length=1, max_length=32)
    answer_model: str = Field(default="claude-sonnet-4-20250514", min_length=1, max_length=128)
    answer_max_retries: int = Field(default=3, ge=1, le=10)
