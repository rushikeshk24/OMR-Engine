import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.chroma_client import get_or_create_org_chunks_collection
from app.models.decision import Decision, DecisionCandidate
from app.models.governance import AuditLog
from app.models.ingestion import CleanItem
from app.models.workspace import Workspace
from app.schemas.embedding import (
    EmbeddingDeleteResponse,
    EmbeddingRunSummaryResponse,
    EmbeddingStatsResponse,
)

logger = structlog.get_logger(__name__)


def _ensure_agents_importable() -> None:
    try:
        import agents.embedder  # noqa: F401
    except ModuleNotFoundError:
        repo_root = Path(__file__).resolve().parents[3]
        if str(repo_root) not in sys.path:
            sys.path.insert(0, str(repo_root))


_ensure_agents_importable()

from agents.embedder import (  # noqa: E402
    BaseEmbeddingProvider,
    ChromaVectorRepository,
    CleanItemEmbedInput,
    EmbedderAgent,
    EmbedderConfig,
    EmbedderPersistenceError,
    EmbeddingCredentialsError,
    EmbeddingDimensionError,
    EmbeddingProviderError,
    OpenAIEmbeddingProvider,
    VoyageEmbeddingProvider,
)


class EmbeddingNotFoundError(LookupError):
    """Raised when a workspace cannot be found for embedding operations."""


def build_default_embedding_provider() -> BaseEmbeddingProvider:
    settings = get_settings()
    provider_name = settings.embedding_provider.strip().lower()
    if provider_name == "openai":
        return OpenAIEmbeddingProvider(
            api_key=settings.openai_api_key,
            model_name=settings.embedding_model,
            dimensions=settings.embedding_dimensions,
            max_retries=settings.embedder_max_retries,
        )
    if provider_name == "voyage":
        return VoyageEmbeddingProvider(
            api_key=settings.voyage_api_key,
            model_name=settings.embedding_model,
            dimensions=settings.embedding_dimensions,
            max_retries=settings.embedder_max_retries,
        )
    raise EmbeddingProviderError(
        f"Unsupported embedding_provider '{settings.embedding_provider}'. Expected 'openai' or 'voyage'."
    )


class EmbedderService:
    """Orchestrates incremental CleanItem chunking, embedding, and ChromaDB upserts."""

    @staticmethod
    def _build_repository(collection: Any | None = None) -> ChromaVectorRepository:
        settings = get_settings()
        target_col = collection or get_or_create_org_chunks_collection()
        cfg = EmbedderConfig(
            embedder_version=settings.embedder_version,
            chunk_target_tokens=settings.embedder_chunk_target_tokens,
            chunk_overlap_tokens=settings.embedder_chunk_overlap_tokens,
            embedding_provider=settings.embedding_provider,
            embedding_model=settings.embedding_model,
            embedding_dimensions=settings.embedding_dimensions,
            max_retries=settings.embedder_max_retries,
        )
        return ChromaVectorRepository(collection=target_col, config=cfg)

    @staticmethod
    def _decision_ids_by_clean_item(
        db: Session, *, workspace_id: str, clean_item_ids: list[str]
    ) -> dict[str, list[str]]:
        if not clean_item_ids:
            return {}
        cand_rows = list(
            db.execute(
                select(DecisionCandidate.id, DecisionCandidate.clean_item_id).where(
                    DecisionCandidate.workspace_id == workspace_id,
                    DecisionCandidate.clean_item_id.in_(clean_item_ids),
                )
            ).all()
        )
        cand_to_clean: dict[str, str] = {cid: clean_id for cid, clean_id in cand_rows}
        if not cand_to_clean:
            return {}

        decisions = list(
            db.execute(
                select(Decision.id, Decision.candidate_ids).where(
                    Decision.workspace_id == workspace_id
                )
            ).all()
        )
        mapping: dict[str, list[str]] = defaultdict(list)
        for dec_id, dec_cids in decisions:
            for cid in dec_cids or []:
                clean_id = cand_to_clean.get(cid)
                if clean_id and dec_id not in mapping[clean_id]:
                    mapping[clean_id].append(dec_id)
        return dict(mapping)

    @classmethod
    def embed_workspace(
        cls,
        db: Session,
        *,
        workspace_id: str,
        clean_item_ids: list[str] | None = None,
        limit: int = 100,
        force: bool = False,
        chunk_target_tokens: int | None = None,
        chunk_overlap_tokens: int | None = None,
        actor_user_id: str | None = None,
        provider: BaseEmbeddingProvider | None = None,
        collection: Any | None = None,
    ) -> EmbeddingRunSummaryResponse:
        """Chunk and embed workspace CleanItems idempotently into `org_chunks`."""
        workspace = db.get(Workspace, workspace_id)
        if workspace is None:
            raise EmbeddingNotFoundError(f"Workspace '{workspace_id}' not found")

        resolved_provider = provider or build_default_embedding_provider()
        if isinstance(resolved_provider, (OpenAIEmbeddingProvider, VoyageEmbeddingProvider)) and not resolved_provider.api_key:
            raise EmbeddingCredentialsError(
                f"Missing {resolved_provider.env_var_name}. Set {resolved_provider.env_var_name} in .env "
                f"(see .env.example) to generate production embeddings with '{resolved_provider.provider_name}'."
            )

        settings = get_settings()
        cfg = EmbedderConfig(
            embedder_version=settings.embedder_version,
            chunk_target_tokens=(
                chunk_target_tokens
                if chunk_target_tokens is not None
                else settings.embedder_chunk_target_tokens
            ),
            chunk_overlap_tokens=(
                chunk_overlap_tokens
                if chunk_overlap_tokens is not None
                else settings.embedder_chunk_overlap_tokens
            ),
            embedding_provider=resolved_provider.provider_name,
            embedding_model=resolved_provider.model_name,
            embedding_dimensions=resolved_provider.dimensions,
            max_retries=settings.embedder_max_retries,
        )

        stmt = select(CleanItem).where(CleanItem.workspace_id == workspace_id)
        if clean_item_ids:
            stmt = stmt.where(CleanItem.id.in_(clean_item_ids))
        clean_rows = list(db.scalars(stmt.order_by(CleanItem.created_at.asc()).limit(limit)).all())

        dec_map = cls._decision_ids_by_clean_item(
            db,
            workspace_id=workspace_id,
            clean_item_ids=[r.id for r in clean_rows],
        )

        embed_inputs = [
            CleanItemEmbedInput(
                id=r.id,
                workspace_id=r.workspace_id,
                raw_item_id=r.raw_item_id,
                source=r.source,
                source_id=r.source_id,
                cleaned_text=r.cleaned_text,
                clean_hash=r.clean_hash,
                author=r.author,
                channel_or_subject=r.channel_or_subject,
                url=r.url,
                source_timestamp=r.source_timestamp.isoformat() if r.source_timestamp else None,
                access_scope=list(r.access_scope or []),
                offset_map=list(r.offset_map or []),
                decision_ids=dec_map.get(r.id, []),
            )
            for r in clean_rows
        ]

        repo = cls._build_repository(collection=collection)
        agent = EmbedderAgent(provider=resolved_provider, repository=repo, config=cfg)
        result = agent.embed_items(
            workspace_id=workspace_id,
            items=embed_inputs,
            force=force,
        )

        db.add(
            AuditLog(
                workspace_id=workspace_id,
                actor_user_id=actor_user_id,
                action="embedding.batch_completed",
                resource_type="vector_index",
                resource_id=None,
                details={
                    "embedder_version": result.embedder_version,
                    "embedding_model": result.embedding_model,
                    "items_processed": result.items_processed,
                    "items_updated": result.items_updated,
                    "items_skipped": result.items_skipped,
                    "chunks_upserted": result.chunks_upserted,
                    "chunks_deleted": result.chunks_deleted,
                },
            )
        )
        db.commit()

        logger.info(
            "embedding_batch_completed",
            workspace_id=workspace_id,
            embedding_model=result.embedding_model,
            items_processed=result.items_processed,
            items_updated=result.items_updated,
            items_skipped=result.items_skipped,
            chunks_upserted=result.chunks_upserted,
            chunks_deleted=result.chunks_deleted,
        )

        return EmbeddingRunSummaryResponse(
            workspace_id=result.workspace_id,
            embedder_version=result.embedder_version,
            embedding_model=result.embedding_model,
            items_processed=result.items_processed,
            items_updated=result.items_updated,
            items_skipped=result.items_skipped,
            chunks_upserted=result.chunks_upserted,
            chunks_deleted=result.chunks_deleted,
            chunk_ids=result.chunk_ids,
        )

    @classmethod
    def get_stats(
        cls, *, workspace_id: str, collection: Any | None = None
    ) -> EmbeddingStatsResponse:
        settings = get_settings()
        repo = cls._build_repository(collection=collection)
        stats = repo.get_stats(
            workspace_id=workspace_id, collection_name=settings.chroma_collection
        )
        return EmbeddingStatsResponse(
            workspace_id=stats.workspace_id,
            collection_name=stats.collection_name,
            total_chunks=stats.total_chunks,
            chunks_by_source=stats.chunks_by_source,
        )

    @classmethod
    def delete_source_chunks(
        cls,
        db: Session,
        *,
        workspace_id: str,
        source_id: str,
        source: str | None = None,
        actor_user_id: str | None = None,
        collection: Any | None = None,
    ) -> EmbeddingDeleteResponse:
        repo = cls._build_repository(collection=collection)
        deleted = repo.delete_source(
            workspace_id=workspace_id, source_id=source_id, source=source
        )
        db.add(
            AuditLog(
                workspace_id=workspace_id,
                actor_user_id=actor_user_id,
                action="embedding.source_deleted",
                resource_type="vector_source",
                resource_id=source_id,
                details={"deleted_chunks": deleted, "source": source},
            )
        )
        db.commit()
        logger.info(
            "embedding_source_deleted",
            workspace_id=workspace_id,
            source_id=source_id,
            deleted_chunks=deleted,
        )
        return EmbeddingDeleteResponse(
            workspace_id=workspace_id,
            source_id=source_id,
            deleted_chunks=deleted,
        )


__all__ = [
    "EmbedderPersistenceError",
    "EmbedderService",
    "EmbeddingCredentialsError",
    "EmbeddingDimensionError",
    "EmbeddingNotFoundError",
    "EmbeddingProviderError",
]
