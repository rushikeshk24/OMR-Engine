from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.ai.errors import AIProviderError, ai_error_to_http_status
from app.db.postgres import get_db
from app.models.workspace import User
from app.schemas.query_router import QueryRouteRequest, QueryRouteResponse
from app.services.query_router_service import (
    QueryRouterCredentialsError,
    QueryRouterNotFoundError,
    QueryRouterOutputError,
    QueryRouterProviderError,
    QueryRouterService,
)
from app.services.rbac import require_capability

router = APIRouter(prefix="/query", tags=["query-router"])


@router.post("/route", response_model=QueryRouteResponse)
def route_query(
    payload: QueryRouteRequest,
    current_user: User = Depends(require_capability("ask_and_inspect")),
    db: Session = Depends(get_db),
) -> QueryRouteResponse:
    """Classify an organizational question into an intent and validated GraphRAG retrieval plan."""
    try:
        return QueryRouterService.route_query(
            db,
            workspace_id=current_user.workspace_id,
            query=payload.query,
            explicit_decision_ids=payload.decision_ids,
            actor_user_id=current_user.id,
        )
    except AIProviderError as exc:
        raise HTTPException(status_code=ai_error_to_http_status(exc), detail=str(exc)) from exc
    except QueryRouterNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except QueryRouterCredentialsError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    except (QueryRouterOutputError, QueryRouterProviderError) as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
