from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.core.config import get_settings
from app.core.rate_limit import rate_limit_dependency
from app.core.security import create_access_token, verify_password
from app.db.postgres import get_db
from app.models.governance import AuditLog
from app.models.workspace import User
from app.schemas.auth import LoginRequest, LoginResponse, UserPublic
from app.schemas.org import SignupOrgRequest, SignupOrgResponse
from app.services.org_service import signup_organization
from app.services.rbac import get_current_user, get_membership, resolve_org_role

router = APIRouter(prefix="/auth", tags=["auth"])

_login_rate_limit = rate_limit_dependency(
    "auth_login",
    limit_selector=lambda: (
        get_settings().auth_rate_limit_requests,
        get_settings().auth_rate_limit_window_seconds,
    ),
)
_signup_rate_limit = rate_limit_dependency(
    "auth_signup_org",
    limit_selector=lambda: (
        get_settings().auth_rate_limit_requests,
        get_settings().auth_rate_limit_window_seconds,
    ),
)


@router.post("/login", response_model=LoginResponse, dependencies=[Depends(_login_rate_limit)])
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)) -> LoginResponse:
    """Authenticate user credentials and issue a signed JWT access token (spec.md §9)."""
    user = db.scalar(
        select(User)
        .options(joinedload(User.role), joinedload(User.workspace))
        .where(User.email == payload.email.lower())
    )
    if user is None or not user.is_active or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    membership = get_membership(db, user.workspace_id, user.id)
    if membership is not None and membership.status != "active":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Workspace membership is deactivated",
        )

    org_role = resolve_org_role(user, db)
    token_version = membership.token_version if membership is not None else 1
    token = create_access_token(
        subject=user.id,
        workspace_id=user.workspace_id,
        role=org_role,
        token_version=token_version,
    )

    ip_address = request.client.host if request.client else None
    db.add(
        AuditLog(
            workspace_id=user.workspace_id,
            actor_user_id=user.id,
            action="auth.login",
            resource_type="user",
            resource_id=user.id,
            details={"provider": payload.provider},
            ip_address=ip_address,
        )
    )
    db.commit()

    return LoginResponse(
        access_token=token,
        token_type="bearer",
        user=UserPublic(
            **user.to_public_dict(),
            org_role=org_role,
            membership_status=membership.status if membership is not None else "active",
        ),
    )


@router.post(
    "/signup-org",
    response_model=SignupOrgResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(_signup_rate_limit)],
)
def signup_org(
    payload: SignupOrgRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> SignupOrgResponse:
    """Self-serve organization signup creating workspace, ADMIN user, and membership."""
    ip_address = request.client.host if request.client else None
    return signup_organization(db, payload, ip_address=ip_address)


@router.get("/me", response_model=UserPublic)
def read_me(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserPublic:
    """Return the authenticated user's profile, workspace, and role."""
    membership = get_membership(db, current_user.workspace_id, current_user.id)
    org_role = resolve_org_role(current_user, db)
    return UserPublic(
        **current_user.to_public_dict(),
        org_role=org_role,
        membership_status=membership.status if membership is not None else "active",
    )
