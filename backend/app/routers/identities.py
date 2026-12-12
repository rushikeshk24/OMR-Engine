from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from app.db.postgres import get_db
from app.models.workspace import User
from app.schemas.identities import (
    IdentitiesListResponse,
    IdentityLinkRequest,
    PersonIdentityResponse,
)
from app.services.identity_service import IdentityService
from app.services.rbac import require_admin

router = APIRouter(prefix="/identities", tags=["identities"])


@router.get("", response_model=IdentitiesListResponse)
def list_identities(
    status_filter: str | None = Query(default=None, alias="status"),
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> IdentitiesListResponse:
    """List matched and unmatched person identities in the workspace (ADMIN only)."""
    return IdentityService.list_identities(
        db,
        workspace_id=current_user.workspace_id,
        status_filter=status_filter,
    )


@router.post("/link", response_model=PersonIdentityResponse)
def link_identity(
    payload: IdentityLinkRequest,
    request: Request,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> PersonIdentityResponse:
    """Manually link an external identity to a workspace User or Person ID (ADMIN only)."""
    ip_address = request.client.host if request.client else None
    return IdentityService.link_identity(
        db,
        workspace_id=current_user.workspace_id,
        actor_user_id=current_user.id,
        payload=payload,
        ip_address=ip_address,
    )
