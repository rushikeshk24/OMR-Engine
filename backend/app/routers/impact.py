from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.db.postgres import get_db
from app.models.workspace import User
from app.schemas.impact import ImpactReportResponse, ImpactRequest
from app.services.impact_service import (
    GraphBuilderPersistenceError,
    ImpactAnalysisService,
    ImpactTargetNotFoundError,
    ImpactWorkspaceNotFoundError,
)
from app.services.rbac import require_capability

router = APIRouter(tags=["impact"])


@router.post("/impact", response_model=ImpactReportResponse)
def analyze_impact(
    payload: ImpactRequest,
    current_user: User = Depends(require_capability("ask_and_inspect")),
    db: Session = Depends(get_db),
) -> ImpactReportResponse:
    """Traverse Neo4j dependency & provenance paths and return a scored Impact Analysis report."""
    try:
        return ImpactAnalysisService.analyze_impact(
            db,
            workspace_id=current_user.workspace_id,
            user=current_user,
            entity_id=payload.entity_id,
            depth=payload.depth,
        )
    except (ImpactTargetNotFoundError, ImpactWorkspaceNotFoundError) as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except GraphBuilderPersistenceError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
