from pydantic import BaseModel, Field


class EmbeddingRunRequest(BaseModel):
    clean_item_ids: list[str] | None = None
    limit: int = Field(default=100, ge=1, le=500)
    force: bool = False
    chunk_target_tokens: int | None = Field(default=None, ge=20, le=1000)
    chunk_overlap_tokens: int | None = Field(default=None, ge=0, le=300)


class EmbeddingRunSummaryResponse(BaseModel):
    workspace_id: str
    embedder_version: str
    embedding_model: str
    items_processed: int
    items_updated: int
    items_skipped: int
    chunks_upserted: int
    chunks_deleted: int
    chunk_ids: list[str]


class AsyncEmbeddingResponse(BaseModel):
    status: str = "queued"
    task_id: str
    workspace_id: str


class EmbeddingStatsResponse(BaseModel):
    workspace_id: str
    collection_name: str
    total_chunks: int
    chunks_by_source: dict[str, int]


class EmbeddingDeleteResponse(BaseModel):
    workspace_id: str
    source_id: str
    deleted_chunks: int
