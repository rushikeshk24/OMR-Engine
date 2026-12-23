from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.ai.errors import AIProviderError, ai_error_to_http_status
from app.db.postgres import get_db
from app.models.workspace import User
from app.schemas.extraction import (
    AsyncExtractionResponse,
    DecisionCandidateResponse,
    ExtractionRunRequest,
    ExtractionRunSummary,
)
from app.security.acl import resolve_user_acl
from app.services.extractor_service import (
    ExtractionEligibilityError,
    ExtractionNotFoundError,
    ExtractorCredentialsError,
    ExtractorOutputError,
    ExtractorProviderError,
    ExtractorService,
)
from app.services.rbac import get_current_user, require_admin
from app.tasks.extraction import extract_decision_candidates_task

router = APIRouter(prefix="/extraction", tags=["extraction"])


def _to_response(row) -> DecisionCandidateResponse:
    return DecisionCandidateResponse(
        id=row.id,
        workspace_id=row.workspace_id,
        clean_item_id=row.clean_item_id,
        classification_result_id=row.classification_result_id,
        raw_item_id=row.raw_item_id,
        source=row.source,
        source_id=row.source_id,
        author=row.author,
        channel_or_subject=row.channel_or_subject,
        url=row.url,
        source_timestamp=row.source_timestamp,
        title=row.title,
        summary=row.summary,
        rationale=list(row.rationale or []),
        options_considered=list(row.options_considered or []),
        decided_by=list(row.decided_by or []),
        decided_at=row.decided_at,
        decision_status=row.decision_status,
        confidence=row.confidence,
        evidence=list(row.evidence or []),
        extraction_status=row.extraction_status,
        rejection_reason=row.rejection_reason,
        extractor_version=row.extractor_version,
        provider_name=row.provider_name,
        model_name=row.model_name,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


@router.post("/run", response_model=ExtractionRunSummary)
def run_extraction(
    payload: ExtractionRunRequest | None = None,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> ExtractionRunSummary:
    """Run Decision Extractor Agent synchronously on decision-relevant CleanItems."""
    req = payload or ExtractionRunRequest()
    try:
        return ExtractorService.extract_workspace_batch(
            db,
            workspace_id=current_user.workspace_id,
            clean_item_ids=req.clean_item_ids,
            limit=req.limit,
            force=req.force,
            extractor_version=req.extractor_version,
            model_name=req.model_name,
            actor_user_id=current_user.id,
        )
    except AIProviderError as exc:
        raise HTTPException(status_code=ai_error_to_http_status(exc), detail=str(exc)) from exc
    except ExtractionNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ExtractionEligibilityError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except ExtractorCredentialsError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    except (ExtractorOutputError, ExtractorProviderError) as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc


@router.post(
    "/run/async",
    response_model=AsyncExtractionResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def run_extraction_async(
    payload: ExtractionRunRequest | None = None,
    current_user: User = Depends(require_admin),
) -> AsyncExtractionResponse:
    """Enqueue Decision Extractor Agent task onto Celery/Redis."""
    req = payload or ExtractionRunRequest()
    task = extract_decision_candidates_task.delay(
        workspace_id=current_user.workspace_id,
        clean_item_ids=req.clean_item_ids,
        limit=req.limit,
        force=req.force,
        extractor_version=req.extractor_version,
        model_name=req.model_name,
        actor_user_id=current_user.id,
    )
    return AsyncExtractionResponse(
        status="queued",
        task_id=str(task.id),
        workspace_id=current_user.workspace_id,
    )


@router.get("/candidates", response_model=list[DecisionCandidateResponse])
def list_candidates(
    extraction_status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[DecisionCandidateResponse]:
    """List extracted DecisionCandidate records isolated to workspace and caller ACL."""
    user_acl = resolve_user_acl(db, current_user)
    rows = ExtractorService.list_candidates(
        db,
        workspace_id=current_user.workspace_id,
        extraction_status=extraction_status,
        limit=limit,
        offset=offset,
        user_acl=user_acl,
    )
    return [_to_response(r) for r in rows]


@router.get("/candidates/{candidate_id}", response_model=DecisionCandidateResponse)
def get_candidate(
    candidate_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DecisionCandidateResponse:
    """Fetch a single DecisionCandidate with evidence spans and raw source offsets."""
    user_acl = resolve_user_acl(db, current_user)
    try:
        row = ExtractorService.get_candidate(
            db,
            workspace_id=current_user.workspace_id,
            candidate_id=candidate_id,
            user_acl=user_acl,
        )
    except AIProviderError as exc:
        raise HTTPException(status_code=ai_error_to_http_status(exc), detail=str(exc)) from exc
    except ExtractionNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return _to_response(row)
