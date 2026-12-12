import json

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.rate_limit import rate_limit_dependency
from app.db.postgres import get_db
from app.models.workspace import User
from app.schemas.org import (
    AcceptInviteRequest,
    AcceptInviteResponse,
    MemberPatchRequest,
    MembersInviteRequest,
    MembersInviteResponse,
    MembersListResponse,
    MemberSummaryResponse,
)
from app.services.email_sender import BaseEmailSender, build_email_sender
from app.services.org_service import (
    accept_invitation,
    invite_members,
    list_members_and_invitations,
    parse_invite_csv,
    remove_member,
    update_member,
)
from app.services.rbac import require_admin

router = APIRouter(tags=["members & invitations"])

_invite_rate_limit = rate_limit_dependency(
    "members_invite",
    limit_selector=lambda: (
        get_settings().invite_rate_limit_requests,
        get_settings().invite_rate_limit_window_seconds,
    ),
)
_accept_invite_rate_limit = rate_limit_dependency(
    "invitations_accept",
    limit_selector=lambda: (
        get_settings().invite_rate_limit_requests,
        get_settings().invite_rate_limit_window_seconds,
    ),
)


def get_email_sender() -> BaseEmailSender:
    """Return configured email sender (overridable in tests)."""
    return build_email_sender()


@router.get("/members", response_model=MembersListResponse)
def list_members(
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> MembersListResponse:
    """List all members and invitations in the caller's workspace (ADMIN only)."""
    return list_members_and_invitations(db, workspace_id=current_user.workspace_id)


@router.post(
    "/members/invite",
    response_model=MembersInviteResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(_invite_rate_limit)],
)
async def invite_workspace_members(
    request: Request,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
    email_sender: BaseEmailSender = Depends(get_email_sender),
) -> MembersInviteResponse:
    """Invite members via JSON email list or uploaded CSV (ADMIN only)."""
    content_type = (request.headers.get("content-type") or "").lower()
    if "multipart/form-data" in content_type:
        form = await request.form()
        uploaded = form.get("file")
        if uploaded is None or not hasattr(uploaded, "read"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Expected multipart form field 'file' with CSV data",
            )
        filename = getattr(uploaded, "filename", "") or ""
        if filename and not filename.lower().endswith(".csv"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Only .csv files are supported for bulk member invites",
            )
        csv_bytes = await uploaded.read()
        entries = parse_invite_csv(csv_bytes)
    else:
        raw_body = await request.body()
        if not raw_body:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Request body is required",
            )
        try:
            body_json = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Invalid JSON payload",
            ) from exc
        try:
            parsed = MembersInviteRequest.model_validate(body_json)
        except ValidationError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=exc.errors(),
            ) from exc
        entries = parsed.invites

    ip_address = request.client.host if request.client else None
    return invite_members(
        db,
        workspace_id=current_user.workspace_id,
        inviter=current_user,
        entries=entries,
        email_sender=email_sender,
        ip_address=ip_address,
    )


@router.patch("/members/{member_id}", response_model=MemberSummaryResponse)
def patch_member(
    member_id: str,
    payload: MemberPatchRequest,
    request: Request,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> MemberSummaryResponse:
    """Update a workspace member's role or active/deactivated status (ADMIN only)."""
    ip_address = request.client.host if request.client else None
    return update_member(
        db,
        workspace_id=current_user.workspace_id,
        actor=current_user,
        member_id=member_id,
        role=payload.role,
        member_status=payload.status,
        ip_address=ip_address,
    )


@router.delete("/members/{member_id}")
def delete_member(
    member_id: str,
    request: Request,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """Remove a member from the workspace (ADMIN only, last-ADMIN protected)."""
    ip_address = request.client.host if request.client else None
    return remove_member(
        db,
        workspace_id=current_user.workspace_id,
        actor=current_user,
        member_id=member_id,
        ip_address=ip_address,
    )


@router.post(
    "/invitations/{token}/accept",
    response_model=AcceptInviteResponse,
    dependencies=[Depends(_accept_invite_rate_limit)],
)
def accept_invite_token(
    token: str,
    payload: AcceptInviteRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> AcceptInviteResponse:
    """Accept a single-use invitation token, create user & membership, and return JWT."""
    ip_address = request.client.host if request.client else None
    return accept_invitation(
        db,
        raw_token=token,
        payload=payload,
        ip_address=ip_address,
    )
