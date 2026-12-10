from collections.abc import Callable

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.core.security import decode_access_token, hash_password
from app.db.postgres import get_db
from app.models.workspace import Role, User, Workspace

bearer_scheme = HTTPBearer(auto_error=False)

DEFAULT_ROLES: dict[str, tuple[str, list[str]]] = {
    "Admin": (
        "Full workspace, connector, privacy, and member administration.",
        [
            "ask_and_inspect",
            "verify_and_edit_decisions",
            "manage_sources",
            "configure_privacy",
            "manage_members_and_keys",
        ],
    ),
    "Editor": (
        "Ask OrgMind and verify, edit, or flag extracted decisions.",
        [
            "ask_and_inspect",
            "verify_and_edit_decisions",
        ],
    ),
    "Viewer": (
        "Ask OrgMind and inspect permitted source citations.",
        [
            "ask_and_inspect",
        ],
    ),
}


def seed_roles(db: Session) -> dict[str, Role]:
    """Ensure Admin, Editor, and Viewer roles exist in PostgreSQL."""
    existing = {r.name: r for r in db.scalars(select(Role)).all()}
    changed = False
    for name, (description, permissions) in DEFAULT_ROLES.items():
        if name not in existing:
            role = Role(name=name, description=description, permissions=permissions)
            db.add(role)
            existing[name] = role
            changed = True
    if changed:
        db.commit()
        for role in existing.values():
            db.refresh(role)
    return existing


def bootstrap_workspace_and_admin(
    db: Session,
    *,
    workspace_name: str,
    admin_name: str,
    admin_email: str,
    admin_password: str,
    domain: str | None = None,
) -> tuple[Workspace, User]:
    """Create an initial workspace and Admin user if not already present."""
    roles = seed_roles(db)
    existing_user = db.scalar(
        select(User)
        .options(joinedload(User.role), joinedload(User.workspace))
        .where(User.email == admin_email.lower())
    )
    if existing_user is not None:
        return existing_user.workspace, existing_user

    workspace = Workspace(name=workspace_name, domain=domain)
    db.add(workspace)
    db.flush()

    user = User(
        workspace_id=workspace.id,
        role_id=roles["Admin"].id,
        name=admin_name,
        email=admin_email.lower(),
        hashed_password=hash_password(admin_password),
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(workspace)
    db.refresh(user)
    return workspace, user


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    """Validate Bearer JWT token and return the active User with workspace and role."""
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        payload = decode_access_token(credentials.credentials)
        user_id = payload.get("sub")
        if not user_id:
            raise ValueError("Missing subject claim")
    except (jwt.PyJWTError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    user = db.scalar(
        select(User)
        .options(joinedload(User.role), joinedload(User.workspace))
        .where(User.id == str(user_id))
    )
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or inactive",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def require_capability(capability: str) -> Callable[[User], User]:
    """Dependency enforcing that the authenticated user's role grants `capability`."""

    def _checker(current_user: User = Depends(get_current_user)) -> User:
        perms = set(current_user.role.permissions if current_user.role else [])
        if capability not in perms:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{current_user.role.name if current_user.role else 'Viewer'}' lacks capability '{capability}'",
            )
        return current_user

    return _checker
