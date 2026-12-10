from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.core.security import create_access_token, verify_password
from app.db.postgres import get_db
from app.models.governance import AuditLog
from app.models.workspace import User
from app.schemas.auth import LoginRequest, LoginResponse, UserPublic
from app.services.rbac import get_current_user

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=LoginResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> LoginResponse:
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

    role_name = user.role.name if user.role else "Viewer"
    token = create_access_token(
        subject=user.id,
        workspace_id=user.workspace_id,
        role=role_name,
    )

    db.add(
        AuditLog(
            workspace_id=user.workspace_id,
            actor_user_id=user.id,
            action="auth.login",
            resource_type="user",
            resource_id=user.id,
            details={"provider": payload.provider},
        )
    )
    db.commit()

    return LoginResponse(
        access_token=token,
        token_type="bearer",
        user=UserPublic(**user.to_public_dict()),
    )


@router.get("/me", response_model=UserPublic)
def read_me(current_user: User = Depends(get_current_user)) -> UserPublic:
    """Return the authenticated user's profile, workspace, and role."""
    return UserPublic(**current_user.to_public_dict())
