from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.ai.errors import AIProviderError, ai_error_to_http_status
from app.db.postgres import get_db
from app.models.workspace import User
from app.schemas.embedding import (
    AsyncEmbeddingResponse,
    EmbeddingDeleteResponse,
    EmbeddingRunRequest,
    EmbeddingRunSummaryResponse,
    EmbeddingStatsResponse,
)
from app.services.embedder_service import (
    EmbedderPersistenceError,
    EmbedderService,
    EmbeddingCredentialsError,
    EmbeddingDimensionError,
    EmbeddingNotFoundError,
    EmbeddingProviderError,
)
from app.services.rbac import get_current_user, require_admin
from app.tasks.embedding import embed_clean_items_task

router = APIRouter(prefix="/embedding", tags=["embedding"])


@router.post("/run", response_model=EmbeddingRunSummaryResponse)
def run_embedding(
    payload: EmbeddingRunRequest | None = None,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> EmbeddingRunSummaryResponse:
    """Chunk, embed, and upsert workspace CleanItems synchronously to ChromaDB."""
    req = payload or EmbeddingRunRequest()
    try:
        return EmbedderService.embed_workspace(
            db,
            workspace_id=current_user.workspace_id,
            clean_item_ids=req.clean_item_ids,
            limit=req.limit,
            force=req.force,
            chunk_target_tokens=req.chunk_target_tokens,
            chunk_overlap_tokens=req.chunk_overlap_tokens,
            actor_user_id=current_user.id,
        )
    except EmbeddingNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except AIProviderError as exc:
        raise HTTPException(status_code=ai_error_to_http_status(exc), detail=str(exc)) from exc
    except EmbeddingCredentialsError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    except (EmbeddingDimensionError, EmbeddingProviderError, EmbedderPersistenceError) as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post(
    "/run/async",
    response_model=AsyncEmbeddingResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def run_embedding_async(
    payload: EmbeddingRunRequest | None = None,
    current_user: User = Depends(require_admin),
) -> AsyncEmbeddingResponse:
    """Enqueue Embedder Agent task onto Celery/Redis."""
    req = payload or EmbeddingRunRequest()
    task = embed_clean_items_task.delay(
        workspace_id=current_user.workspace_id,
        clean_item_ids=req.clean_item_ids,
        limit=req.limit,
        force=req.force,
        chunk_target_tokens=req.chunk_target_tokens,
        chunk_overlap_tokens=req.chunk_overlap_tokens,
        actor_user_id=current_user.id,
    )
    return AsyncEmbeddingResponse(
        status="queued",
        task_id=str(task.id),
        workspace_id=current_user.workspace_id,
    )


@router.get("/stats", response_model=EmbeddingStatsResponse)
def get_embedding_stats(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> EmbeddingStatsResponse:
    """Return ChromaDB `org_chunks` counts isolated to the authenticated workspace."""
    try:
        return EmbedderService.get_stats(workspace_id=current_user.workspace_id, db=db)
    except EmbedderPersistenceError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc


@router.delete("/sources/{source_id}", response_model=EmbeddingDeleteResponse)
def delete_source_embeddings(
    source_id: str,
    source: str | None = Query(default=None),
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> EmbeddingDeleteResponse:
    """Delete all ChromaDB vector chunks belonging to `source_id` in the workspace."""
    try:
        return EmbedderService.delete_source_chunks(
            db,
            workspace_id=current_user.workspace_id,
            source_id=source_id,
            source=source,
            actor_user_id=current_user.id,
        )
    except EmbedderPersistenceError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
