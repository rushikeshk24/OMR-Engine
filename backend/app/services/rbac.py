from collections.abc import Callable

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.core.security import decode_access_token, hash_password
from app.db.postgres import get_db
from app.models.workspace import Membership, Role, User, Workspace

ORG_ROLE_ADMIN = "ADMIN"
ORG_ROLE_EMPLOYEE = "EMPLOYEE"
VALID_ORG_ROLES = {ORG_ROLE_ADMIN, ORG_ROLE_EMPLOYEE}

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


def map_legacy_role_to_org_role(role_name: str | None) -> str:
    """Map v1 roles (Admin, Editor, Viewer) or v2 role names to ADMIN / EMPLOYEE."""
    normalized = (role_name or "").strip().upper()
    if normalized == ORG_ROLE_ADMIN:
        return ORG_ROLE_ADMIN
    return ORG_ROLE_EMPLOYEE


def map_org_role_to_legacy_role(org_role: str) -> str:
    """Map v2 org role (ADMIN / EMPLOYEE) to a legacy roles-table name."""
    if org_role.strip().upper() == ORG_ROLE_ADMIN:
        return "Admin"
    return "Viewer"


def get_membership(db: Session, workspace_id: str, user_id: str) -> Membership | None:
    """Return the workspace membership record for a user if present."""
    return db.scalar(
        select(Membership).where(
            Membership.workspace_id == workspace_id,
            Membership.user_id == user_id,
        )
    )


def resolve_org_role(user: User, db: Session) -> str:
    """Resolve the user's effective v2 organization role (ADMIN or EMPLOYEE)."""
    membership = get_membership(db, user.workspace_id, user.id)
    if membership is not None:
        return map_legacy_role_to_org_role(membership.role)
    return map_legacy_role_to_org_role(user.role.name if user.role else None)


def bootstrap_workspace_and_admin(
    db: Session,
    *,
    workspace_name: str,
    admin_name: str,
    admin_email: str,
    admin_password: str,
    domain: str | None = None,
) -> tuple[Workspace, User]:
    """Create an initial workspace, Admin user, and ADMIN membership if not present."""
    roles = seed_roles(db)
    existing_user = db.scalar(
        select(User)
        .options(joinedload(User.role), joinedload(User.workspace))
        .where(User.email == admin_email.lower())
    )
    if existing_user is not None:
        if get_membership(db, existing_user.workspace_id, existing_user.id) is None:
            db.add(
                Membership(
                    workspace_id=existing_user.workspace_id,
                    user_id=existing_user.id,
                    role=map_legacy_role_to_org_role(
                        existing_user.role.name if existing_user.role else "Admin"
                    ),
                    status="active" if existing_user.is_active else "deactivated",
                    token_version=1,
                )
            )
            db.commit()
        return existing_user.workspace, existing_user

    workspace = Workspace(name=workspace_name, domain=domain, settings={})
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
    db.flush()

    workspace.created_by = user.id
    db.add(
        Membership(
            workspace_id=workspace.id,
            user_id=user.id,
            role=ORG_ROLE_ADMIN,
            status="active",
            token_version=1,
        )
    )
    db.commit()
    db.refresh(workspace)
    db.refresh(user)
    return workspace, user


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    """Validate Bearer JWT token and enforce active user and membership status on every request."""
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

    token_workspace_id = payload.get("workspace_id")
    if token_workspace_id and str(token_workspace_id) != user.workspace_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Workspace mismatch for authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    membership = get_membership(db, user.workspace_id, user.id)
    if membership is not None:
        if membership.status != "active":
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Workspace membership is deactivated",
                headers={"WWW-Authenticate": "Bearer"},
            )
        token_version = payload.get("token_version")
        if token_version is not None and int(token_version) != int(membership.token_version):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication token has been revoked",
                headers={"WWW-Authenticate": "Bearer"},
            )

    return user


def require_admin(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> User:
    """Enforce that the authenticated user holds active ADMIN membership in their workspace."""
    org_role = resolve_org_role(current_user, db)
    if org_role != ORG_ROLE_ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin role is required for this operation",
        )
    return current_user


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
