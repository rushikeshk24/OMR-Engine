from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.db.postgres import get_db
from app.models.workspace import User
from app.schemas.ask import AskRequest, AskResponse
from app.services.ask_service import (
    AnswerSynthesisCredentialsError,
    AnswerSynthesisError,
    AnswerSynthesisOutputError,
    AskNotFoundError,
    AskService,
    EmbeddingCredentialsError,
    EmbeddingDimensionError,
    EmbeddingProviderError,
    QueryRouterCredentialsError,
    QueryRouterOutputError,
    QueryRouterProviderError,
    RetrievalUnavailableError,
)
from app.services.rbac import require_capability

router = APIRouter(tags=["ask"])


@router.post("/ask", response_model=AskResponse)
def ask_orgmind(
    payload: AskRequest,
    current_user: User = Depends(require_capability("ask_and_inspect")),
    db: Session = Depends(get_db),
) -> AskResponse:
    """Answer an organizational question via Query Routing, GraphRAG retrieval, and LLM synthesis."""
    try:
        return AskService.answer_question(
            db,
            workspace_id=current_user.workspace_id,
            user=current_user,
            query=payload.query,
            explicit_decision_ids=payload.decision_ids,
            allowed_access_scope=payload.allowed_access_scope,
            top_k=payload.top_k,
        )
    except AskNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except (
        QueryRouterCredentialsError,
        EmbeddingCredentialsError,
        AnswerSynthesisCredentialsError,
        RetrievalUnavailableError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    except (
        QueryRouterOutputError,
        QueryRouterProviderError,
        EmbeddingDimensionError,
        EmbeddingProviderError,
        AnswerSynthesisOutputError,
        AnswerSynthesisError,
    ) as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
