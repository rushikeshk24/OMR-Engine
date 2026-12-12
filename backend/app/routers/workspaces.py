from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.core.security import hash_password
from app.db.postgres import get_db
from app.models.governance import AuditLog
from app.models.workspace import Membership, Role, User, Workspace
from app.schemas.auth import (
    AuditLogResponse,
    MemberCreateRequest,
    MemberRoleUpdateRequest,
    RoleResponse,
    UserPublic,
    WorkspaceResponse,
    WorkspaceUpdateRequest,
)
from app.services.org_service import ensure_not_last_admin
from app.services.rbac import (
    get_current_user,
    get_membership,
    map_legacy_role_to_org_role,
    require_admin,
    seed_roles,
)

router = APIRouter(tags=["workspaces & roles"])


@router.get("/roles", response_model=list[RoleResponse])
def list_roles(
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[Role]:
    """List workspace RBAC roles (Admin, Editor, Viewer)."""
    seed_roles(db)
    return list(db.scalars(select(Role).order_by(Role.name)).all())


@router.get("/workspaces/me", response_model=WorkspaceResponse)
def get_my_workspace(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Workspace:
    """Return the authenticated user's workspace settings."""
    ws = db.get(Workspace, current_user.workspace_id)
    if ws is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    return ws


@router.patch("/workspaces/me", response_model=WorkspaceResponse)
def update_my_workspace(
    payload: WorkspaceUpdateRequest,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> Workspace:
    """Update workspace governance and privacy preferences (Admin only)."""
    ws = db.get(Workspace, current_user.workspace_id)
    if ws is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")

    updates = payload.model_dump(exclude_unset=True)
    for field, value in updates.items():
        setattr(ws, field, value)

    db.add(
        AuditLog(
            workspace_id=ws.id,
            actor_user_id=current_user.id,
            action="workspace.update",
            resource_type="workspace",
            resource_id=ws.id,
            details={"updated_fields": sorted(updates.keys())},
        )
    )
    db.commit()
    db.refresh(ws)
    return ws


@router.get("/workspaces/members", response_model=list[UserPublic])
def list_workspace_members(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[UserPublic]:
    """List all members belonging to the current user's workspace."""
    users = db.scalars(
        select(User)
        .options(joinedload(User.role), joinedload(User.workspace))
        .where(User.workspace_id == current_user.workspace_id)
        .order_by(User.created_at)
    ).all()
    return [UserPublic(**u.to_public_dict()) for u in users]


@router.post("/workspaces/members", response_model=UserPublic, status_code=status.HTTP_201_CREATED)
def add_workspace_member(
    payload: MemberCreateRequest,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> UserPublic:
    """Create a member inside the caller's workspace with an assigned RBAC role (Admin only)."""
    roles = seed_roles(db)
    role = roles.get(payload.role_name)
    if role is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported role '{payload.role_name}'. Choose Admin, Editor, or Viewer.",
        )

    existing = db.scalar(select(User).where(User.email == payload.email.lower()))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A user with this email already exists",
        )

    member = User(
        workspace_id=current_user.workspace_id,
        role_id=role.id,
        name=payload.name,
        email=payload.email.lower(),
        hashed_password=hash_password(payload.password),
        is_active=True,
    )
    db.add(member)
    db.flush()

    db.add(
        Membership(
            workspace_id=current_user.workspace_id,
            user_id=member.id,
            role=map_legacy_role_to_org_role(role.name),
            status="active",
            token_version=1,
        )
    )

    db.add(
        AuditLog(
            workspace_id=current_user.workspace_id,
            actor_user_id=current_user.id,
            action="workspace.member_added",
            resource_type="user",
            resource_id=member.id,
            details={"role": role.name},
        )
    )
    db.commit()
    db.refresh(member)
    return UserPublic(**member.to_public_dict())


@router.patch("/workspaces/members/{user_id}/role", response_model=UserPublic)
def update_member_role(
    user_id: str,
    payload: MemberRoleUpdateRequest,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> UserPublic:
    """Assign a new role to a workspace member (Admin only, workspace-isolated)."""
    roles = seed_roles(db)
    role = roles.get(payload.role_name)
    if role is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported role '{payload.role_name}'. Choose Admin, Editor, or Viewer.",
        )

    member = db.scalar(
        select(User)
        .options(joinedload(User.role), joinedload(User.workspace))
        .where(User.id == user_id, User.workspace_id == current_user.workspace_id)
    )
    if member is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Member not found")

    next_org_role = map_legacy_role_to_org_role(role.name)
    membership = get_membership(db, current_user.workspace_id, member.id)
    if membership is not None:
        ensure_not_last_admin(
            db,
            workspace_id=current_user.workspace_id,
            target_membership=membership,
            next_role=next_org_role,
        )
        membership.role = next_org_role
    else:
        db.add(
            Membership(
                workspace_id=current_user.workspace_id,
                user_id=member.id,
                role=next_org_role,
                status="active" if member.is_active else "deactivated",
                token_version=1,
            )
        )

    member.role_id = role.id
    db.add(
        AuditLog(
            workspace_id=current_user.workspace_id,
            actor_user_id=current_user.id,
            action="workspace.member_role_updated",
            resource_type="user",
            resource_id=member.id,
            details={"role": role.name},
        )
    )
    db.commit()
    db.refresh(member)
    return UserPublic(**member.to_public_dict())


@router.get("/audit-log", response_model=list[AuditLogResponse])
def list_audit_logs(
    action: str | None = Query(default=None),
    actor_user_id: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[AuditLogResponse]:
    """List workspace audit trail entries newest-first (ADMIN only, spec §14)."""
    stmt = (
        select(AuditLog, User)
        .outerjoin(User, User.id == AuditLog.actor_user_id)
        .where(AuditLog.workspace_id == current_user.workspace_id)
    )
    if action and action.strip():
        stmt = stmt.where(AuditLog.action.ilike(f"%{action.strip()}%"))
    if actor_user_id and actor_user_id.strip():
        stmt = stmt.where(AuditLog.actor_user_id == actor_user_id.strip())
    rows = db.execute(
        stmt.order_by(AuditLog.created_at.desc()).offset(offset).limit(limit)
    ).all()
    return [
        AuditLogResponse(
            id=audit.id,
            workspace_id=audit.workspace_id,
            actor_user_id=audit.actor_user_id,
            actor_name=actor.name if actor else None,
            actor_email=actor.email if actor else None,
            action=audit.action,
            resource_type=audit.resource_type,
            resource_id=audit.resource_id,
            details=dict(audit.details or {}),
            ip_address=audit.ip_address,
            created_at=audit.created_at,
        )
        for audit, actor in rows
    ]
