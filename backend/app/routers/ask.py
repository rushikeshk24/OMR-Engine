import asyncio
import threading
from collections.abc import AsyncIterator
from contextlib import suppress
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.ai.errors import AIProviderError, ai_error_to_http_status
from app.db.postgres import get_db
from app.models.workspace import User
from app.schemas.ask import AskRequest, AskResponse
from app.services.ask_service import (
    AnswerSynthesisCredentialsError,
    AnswerSynthesisError,
    AnswerSynthesisOutputError,
    AskNotFoundError,
    AskService,
    AskStreamCancelledError,
    CitationVerifierCredentialsError,
    CitationVerifierOutputError,
    CitationVerifierProviderError,
    EmbeddingCredentialsError,
    EmbeddingDimensionError,
    EmbeddingProviderError,
    QueryRouterCredentialsError,
    QueryRouterOutputError,
    QueryRouterProviderError,
    RetrievalUnavailableError,
    format_sse_event,
)
from app.services.rbac import require_capability

router = APIRouter(tags=["ask"])

_STREAM_END = object()


def _error_status_and_payload(exc: Exception) -> tuple[int, dict[str, Any]]:
    if isinstance(exc, AIProviderError):
        code = ai_error_to_http_status(exc)
        return code, {
            "status_code": code,
            "error_type": type(exc).__name__,
            "message": str(exc),
        }
    if isinstance(
        exc,
        (
            QueryRouterCredentialsError,
            EmbeddingCredentialsError,
            AnswerSynthesisCredentialsError,
            CitationVerifierCredentialsError,
            RetrievalUnavailableError,
        ),
    ):
        return status.HTTP_503_SERVICE_UNAVAILABLE, {
            "status_code": 503,
            "error_type": type(exc).__name__,
            "message": str(exc),
        }
    if isinstance(
        exc,
        (
            QueryRouterOutputError,
            QueryRouterProviderError,
            EmbeddingDimensionError,
            EmbeddingProviderError,
            AnswerSynthesisOutputError,
            AnswerSynthesisError,
            CitationVerifierOutputError,
            CitationVerifierProviderError,
        ),
    ):
        return status.HTTP_502_BAD_GATEWAY, {
            "status_code": 502,
            "error_type": type(exc).__name__,
            "message": str(exc),
        }
    if isinstance(exc, ValueError):
        return status.HTTP_400_BAD_REQUEST, {
            "status_code": 400,
            "error_type": type(exc).__name__,
            "message": str(exc),
        }
    return status.HTTP_500_INTERNAL_SERVER_ERROR, {
        "status_code": 500,
        "error_type": type(exc).__name__,
        "message": str(exc),
    }


def _stream_ask_response(
    *,
    request: Request,
    db: Session,
    current_user: User,
    payload: AskRequest,
) -> StreamingResponse:
    """Create a non-blocking SSE StreamingResponse with disconnect cancellation & cleanup."""
    AskService.validate_stream_prerequisites(
        db,
        workspace_id=current_user.workspace_id,
        user=current_user,
        requested_provider=payload.provider,
        requested_model=payload.model,
    )
    workspace_id = current_user.workspace_id
    effective_query = payload.effective_query

    async def _event_generator() -> AsyncIterator[str]:
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[Any] = asyncio.Queue()
        cancel_event = threading.Event()

        def _emit(event_name: str, data: Any) -> None:
            loop.call_soon_threadsafe(queue.put_nowait, (event_name, data))

        def _worker() -> None:
            try:
                AskService._execute_pipeline(
                    db,
                    workspace_id=workspace_id,
                    user=current_user,
                    query=effective_query,
                    explicit_decision_ids=payload.decision_ids,
                    allowed_access_scope=payload.allowed_access_scope,
                    top_k=payload.top_k,
                    requested_provider=payload.provider,
                    requested_model=payload.model,
                    emit=_emit,
                    cancel_event=cancel_event,
                )
            except AskStreamCancelledError:
                pass
            except Exception as exc:
                _, err_payload = _error_status_and_payload(exc)
                loop.call_soon_threadsafe(queue.put_nowait, ("error", err_payload))
            finally:
                loop.call_soon_threadsafe(queue.put_nowait, _STREAM_END)

        worker_task = asyncio.create_task(asyncio.to_thread(_worker))
        try:
            while True:
                if await request.is_disconnected():
                    cancel_event.set()
                    break
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=0.25)
                except TimeoutError:
                    if worker_task.done() and queue.empty():
                        break
                    continue
                if item is _STREAM_END:
                    break
                ev_name, ev_data = item
                yield format_sse_event(ev_name, ev_data)
        except asyncio.CancelledError:
            cancel_event.set()
            raise
        finally:
            cancel_event.set()
            with suppress(BaseException):
                await worker_task

    return StreamingResponse(
        _event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/ask", response_model=AskResponse)
def ask_orgmind(
    request: Request,
    payload: AskRequest,
    current_user: User = Depends(require_capability("ask_and_inspect")),
    db: Session = Depends(get_db),
) -> AskResponse | StreamingResponse:
    """Answer an organizational question via Routing, GraphRAG, Synthesis & Verification.

    Returns JSON (`AskResponse`) by default for backward compatibility, or streams SSE
    when `Accept: text/event-stream` is requested.
    """
    try:
        if "text/event-stream" in request.headers.get("accept", "").lower():
            return _stream_ask_response(
                request=request, db=db, current_user=current_user, payload=payload
            )
        return AskService.answer_question(
            db,
            workspace_id=current_user.workspace_id,
            user=current_user,
            query=payload.effective_query,
            explicit_decision_ids=payload.decision_ids,
            allowed_access_scope=payload.allowed_access_scope,
            top_k=payload.top_k,
            requested_provider=payload.provider,
            requested_model=payload.model,
        )
    except AIProviderError as exc:
        raise HTTPException(status_code=ai_error_to_http_status(exc), detail=str(exc)) from exc
    except AskNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except (
        QueryRouterCredentialsError,
        EmbeddingCredentialsError,
        AnswerSynthesisCredentialsError,
        CitationVerifierCredentialsError,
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
        CitationVerifierOutputError,
        CitationVerifierProviderError,
    ) as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/ask/stream")
def ask_orgmind_stream(
    request: Request,
    payload: AskRequest,
    current_user: User = Depends(require_capability("ask_and_inspect")),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    """Dedicated Server-Sent Events (SSE) endpoint for the Ask pipeline."""
    try:
        return _stream_ask_response(
            request=request, db=db, current_user=current_user, payload=payload
        )
    except AIProviderError as exc:
        raise HTTPException(status_code=ai_error_to_http_status(exc), detail=str(exc)) from exc
    except AskNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except (
        QueryRouterCredentialsError,
        EmbeddingCredentialsError,
        AnswerSynthesisCredentialsError,
        CitationVerifierCredentialsError,
        RetrievalUnavailableError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
