import csv
import io
import secrets
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException, status
from pydantic import TypeAdapter, ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.core.config import get_settings
from app.core.security import create_access_token, hash_invite_token, hash_password
from app.models.governance import AuditLog
from app.models.workspace import Invitation, Membership, PersonIdentity, User, Workspace
from app.schemas.auth import UserPublic, WorkspaceResponse
from app.schemas.org import (
    AcceptInviteRequest,
    AcceptInviteResponse,
    InvitationSummaryResponse,
    InviteMemberEntry,
    MembersInviteResponse,
    MembersListResponse,
    MemberSummaryResponse,
    SignupOrgRequest,
    SignupOrgResponse,
)
from app.services.email_sender import BaseEmailSender, InviteEmailPayload, build_email_sender
from app.services.rbac import (
    ORG_ROLE_ADMIN,
    ORG_ROLE_EMPLOYEE,
    map_legacy_role_to_org_role,
    map_org_role_to_legacy_role,
    seed_roles,
)

INVITE_TTL_DAYS = 7
_EMAIL_ADAPTER = TypeAdapter(str)


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _ensure_aware(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt


def _member_summary(membership: Membership, user: User) -> MemberSummaryResponse:
    legacy_role = user.role.name if user.role else map_org_role_to_legacy_role(membership.role)
    return MemberSummaryResponse(
        id=membership.id,
        user_id=user.id,
        workspace_id=membership.workspace_id,
        name=user.name,
        email=user.email,
        role="ADMIN" if membership.role == ORG_ROLE_ADMIN else ORG_ROLE_EMPLOYEE,
        legacy_role=legacy_role,
        status="active" if membership.status == "active" else "deactivated",
        token_version=membership.token_version,
        created_at=membership.created_at,
        updated_at=membership.updated_at,
    )


def _invitation_summary(invitation: Invitation, now: datetime | None = None) -> InvitationSummaryResponse:
    ref_now = now or _utcnow()
    if invitation.accepted_at is not None:
        inv_status = "accepted"
    elif _ensure_aware(invitation.expires_at) <= ref_now:
        inv_status = "expired"
    else:
        inv_status = "pending"
    return InvitationSummaryResponse(
        id=invitation.id,
        workspace_id=invitation.workspace_id,
        email=invitation.email,
        role="ADMIN" if invitation.role == ORG_ROLE_ADMIN else ORG_ROLE_EMPLOYEE,
        status=inv_status,
        expires_at=invitation.expires_at,
        accepted_at=invitation.accepted_at,
        created_at=invitation.created_at,
    )


def _record_audit(
    db: Session,
    *,
    workspace_id: str,
    actor_user_id: str | None,
    action: str,
    resource_type: str,
    resource_id: str | None,
    details: dict | None = None,
    ip_address: str | None = None,
) -> None:
    db.add(
        AuditLog(
            workspace_id=workspace_id,
            actor_user_id=actor_user_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            details=details or {},
            ip_address=ip_address,
        )
    )


def _active_admin_count(db: Session, workspace_id: str, *, exclude_user_id: str | None = None) -> int:
    stmt = (
        select(func.count(Membership.id))
        .where(
            Membership.workspace_id == workspace_id,
            Membership.role == ORG_ROLE_ADMIN,
            Membership.status == "active",
        )
    )
    if exclude_user_id is not None:
        stmt = stmt.where(Membership.user_id != exclude_user_id)
    return int(db.scalar(stmt) or 0)


def ensure_not_last_admin(
    db: Session,
    *,
    workspace_id: str,
    target_membership: Membership,
    next_role: str | None = None,
    next_status: str | None = None,
    deleting: bool = False,
) -> None:
    """Prevent demoting, deactivating, or removing the last active ADMIN of a workspace."""
    is_currently_active_admin = (
        target_membership.role == ORG_ROLE_ADMIN and target_membership.status == "active"
    )
    if not is_currently_active_admin:
        return

    losing_admin = deleting or (
        (next_role is not None and next_role != ORG_ROLE_ADMIN)
        or (next_status is not None and next_status != "active")
    )
    if not losing_admin:
        return

    remaining_admins = _active_admin_count(
        db, workspace_id, exclude_user_id=target_membership.user_id
    )
    if remaining_admins < 1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot remove, demote, or deactivate the last active ADMIN in the workspace",
        )


def parse_invite_csv(csv_bytes: bytes) -> list[InviteMemberEntry]:
    """Parse uploaded CSV bytes containing email addresses and optional role column."""
    try:
        text = csv_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="CSV file must be valid UTF-8 text",
        ) from exc

    rows = [row for row in csv.reader(io.StringIO(text)) if any(cell.strip() for cell in row)]
    if not rows:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="CSV file contains no rows",
        )

    entries: list[InviteMemberEntry] = []
    seen: set[str] = set()
    start_idx = 0
    header = [col.strip().lower() for col in rows[0]]
    email_idx = 0
    role_idx: int | None = 1 if len(header) > 1 else None
    if "email" in header:
        start_idx = 1
        email_idx = header.index("email")
        role_idx = header.index("role") if "role" in header else None

    for line_no, row in enumerate(rows[start_idx:], start=start_idx + 1):
        if email_idx >= len(row):
            continue
        raw_email = row[email_idx].strip().lower()
        if not raw_email:
            continue
        if "@" not in raw_email or "." not in raw_email.split("@")[-1]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid email on CSV row {line_no}: {raw_email}",
            )
        raw_role = ORG_ROLE_EMPLOYEE
        if role_idx is not None and role_idx < len(row) and row[role_idx].strip():
            candidate_role = row[role_idx].strip().upper()
            if candidate_role not in {ORG_ROLE_ADMIN, ORG_ROLE_EMPLOYEE}:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Invalid role on CSV row {line_no}: {row[role_idx].strip()}",
                )
            raw_role = candidate_role

        if raw_email not in seen:
            try:
                _EMAIL_ADAPTER.validate_python(raw_email)
                entries.append(InviteMemberEntry(email=raw_email, role=raw_role))
            except ValidationError as exc:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Invalid email on CSV row {line_no}: {raw_email}",
                ) from exc
            seen.add(raw_email)

    if not entries:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="CSV file contains no valid email addresses",
        )
    return entries


def signup_organization(
    db: Session,
    payload: SignupOrgRequest,
    *,
    ip_address: str | None = None,
) -> SignupOrgResponse:
    """Create a new workspace, initial ADMIN user, and active ADMIN membership."""
    roles = seed_roles(db)
    normalized_email = payload.admin_email.lower()
    existing_user = db.scalar(select(User).where(User.email == normalized_email))
    if existing_user is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists",
        )

    workspace = Workspace(
        name=payload.org_name,
        domain=payload.domain,
        settings={},
    )
    db.add(workspace)
    db.flush()

    user = User(
        workspace_id=workspace.id,
        role_id=roles["Admin"].id,
        name=payload.admin_name,
        email=normalized_email,
        hashed_password=hash_password(payload.admin_password),
        is_active=True,
    )
    db.add(user)
    db.flush()

    workspace.created_by = user.id
    membership = Membership(
        workspace_id=workspace.id,
        user_id=user.id,
        role=ORG_ROLE_ADMIN,
        status="active",
        token_version=1,
    )
    db.add(membership)
    db.flush()

    _record_audit(
        db,
        workspace_id=workspace.id,
        actor_user_id=user.id,
        action="org.signup",
        resource_type="workspace",
        resource_id=workspace.id,
        details={"domain": workspace.domain, "role": ORG_ROLE_ADMIN},
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(workspace)
    db.refresh(user)
    db.refresh(membership)

    token = create_access_token(
        subject=user.id,
        workspace_id=workspace.id,
        role=ORG_ROLE_ADMIN,
        token_version=membership.token_version,
    )
    return SignupOrgResponse(
        access_token=token,
        token_type="bearer",
        workspace=WorkspaceResponse.model_validate(workspace, from_attributes=True),
        user=UserPublic(**user.to_public_dict()),
        membership=_member_summary(membership, user),
    )


def list_members_and_invitations(db: Session, *, workspace_id: str) -> MembersListResponse:
    """List workspace memberships and invitations scoped strictly by workspace_id."""
    memberships = db.scalars(
        select(Membership)
        .options(joinedload(Membership.user).joinedload(User.role))
        .where(Membership.workspace_id == workspace_id)
        .order_by(Membership.created_at)
    ).all()

    invitations = db.scalars(
        select(Invitation)
        .where(Invitation.workspace_id == workspace_id)
        .order_by(Invitation.created_at.desc())
    ).all()

    now = _utcnow()
    return MembersListResponse(
        members=[_member_summary(m, m.user) for m in memberships if m.user is not None],
        invitations=[_invitation_summary(inv, now=now) for inv in invitations],
    )


def invite_members(
    db: Session,
    *,
    workspace_id: str,
    inviter: User,
    entries: list[InviteMemberEntry],
    email_sender: BaseEmailSender | None = None,
    ip_address: str | None = None,
) -> MembersInviteResponse:
    """Create hashed single-use invitations expiring in 7 days and send invite emails."""
    settings = get_settings()
    sender = email_sender or build_email_sender()
    workspace = db.get(Workspace, workspace_id)
    workspace_name = workspace.name if workspace else "OrgMind Workspace"

    now = _utcnow()
    expires_at = now + timedelta(days=INVITE_TTL_DAYS)
    existing_emails = {
        email.lower()
        for email in db.scalars(
            select(User.email).where(User.workspace_id == workspace_id)
        ).all()
    }
    existing_global_emails = {
        email.lower()
        for email in db.scalars(select(User.email)).all()
    }

    created_invitations: list[Invitation] = []
    outbound_payloads: list[InviteEmailPayload] = []
    skipped: list[str] = []

    for entry in entries:
        normalized_email = str(entry.email).strip().lower()
        if normalized_email in existing_emails or normalized_email in existing_global_emails:
            skipped.append(normalized_email)
            continue

        # Invalidate any unaccepted prior invites for the same workspace + email cleanly
        prior_pending = db.scalars(
            select(Invitation).where(
                Invitation.workspace_id == workspace_id,
                Invitation.email == normalized_email,
                Invitation.accepted_at.is_(None),
            )
        ).all()
        for prior in prior_pending:
            prior.expires_at = now

        raw_token = secrets.token_urlsafe(32)
        invitation = Invitation(
            workspace_id=workspace_id,
            email=normalized_email,
            role=entry.role,
            token_hash=hash_invite_token(raw_token),
            expires_at=expires_at,
            invited_by=inviter.id,
        )
        db.add(invitation)
        db.flush()
        created_invitations.append(invitation)

        invite_url = f"{settings.app_base_url.rstrip('/')}/invite/{raw_token}"
        outbound_payloads.append(
            InviteEmailPayload(
                to_email=normalized_email,
                workspace_name=workspace_name,
                role=entry.role,
                inviter_name=inviter.name,
                invite_url=invite_url,
                expires_at=expires_at,
            )
        )

        _record_audit(
            db,
            workspace_id=workspace_id,
            actor_user_id=inviter.id,
            action="member.invited",
            resource_type="invitation",
            resource_id=invitation.id,
            details={"email": normalized_email, "role": entry.role},
            ip_address=ip_address,
        )

    db.commit()
    for inv in created_invitations:
        db.refresh(inv)
    for mail_payload in outbound_payloads:
        sender.send_invite_email(mail_payload)

    return MembersInviteResponse(
        invited_count=len(created_invitations),
        skipped_emails=skipped,
        invitations=[_invitation_summary(inv, now=now) for inv in created_invitations],
    )


def accept_invitation(
    db: Session,
    *,
    raw_token: str,
    payload: AcceptInviteRequest,
    ip_address: str | None = None,
) -> AcceptInviteResponse:
    """Validate hashed single-use invite token, create user & membership, and issue JWT."""
    token_digest = hash_invite_token(raw_token)
    invitation = db.scalar(
        select(Invitation)
        .options(joinedload(Invitation.workspace))
        .where(Invitation.token_hash == token_digest)
    )
    if invitation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Invitation token is invalid",
        )

    now = _utcnow()
    if invitation.accepted_at is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Invitation token has already been used",
        )
    if _ensure_aware(invitation.expires_at) <= now:
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="Invitation token has expired",
        )

    existing_user = db.scalar(select(User).where(User.email == invitation.email.lower()))
    if existing_user is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account for this email already exists",
        )

    roles = seed_roles(db)
    org_role = map_legacy_role_to_org_role(invitation.role)
    legacy_role_name = map_org_role_to_legacy_role(org_role)
    password_secret = payload.password or secrets.token_urlsafe(32)

    user = User(
        workspace_id=invitation.workspace_id,
        role_id=roles[legacy_role_name].id,
        name=payload.name,
        email=invitation.email.lower(),
        hashed_password=hash_password(password_secret),
        is_active=True,
    )
    db.add(user)
    db.flush()

    membership = Membership(
        workspace_id=invitation.workspace_id,
        user_id=user.id,
        role=org_role,
        status="active",
        token_version=1,
    )
    db.add(membership)
    db.flush()

    if payload.sso_provider and payload.sso_subject:
        db.add(
            PersonIdentity(
                workspace_id=invitation.workspace_id,
                person_id=user.id,
                provider=payload.sso_provider.strip().lower(),
                external_id=payload.sso_subject.strip(),
                email=user.email,
                display_name=user.name,
                status="matched",
            )
        )

    invitation.accepted_at = now
    _record_audit(
        db,
        workspace_id=invitation.workspace_id,
        actor_user_id=user.id,
        action="invitation.accepted",
        resource_type="membership",
        resource_id=membership.id,
        details={
            "invitation_id": invitation.id,
            "role": org_role,
            "auth_method": "sso" if payload.sso_provider else "password",
        },
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(user)
    db.refresh(membership)

    token = create_access_token(
        subject=user.id,
        workspace_id=user.workspace_id,
        role=org_role,
        token_version=membership.token_version,
    )
    workspace_name = invitation.workspace.name if invitation.workspace else ""
    return AcceptInviteResponse(
        access_token=token,
        token_type="bearer",
        user=UserPublic(**user.to_public_dict()),
        membership=_member_summary(membership, user),
        workspace_name=workspace_name,
    )


def _find_membership_or_404(db: Session, *, workspace_id: str, member_or_user_id: str) -> Membership:
    membership = db.scalar(
        select(Membership)
        .options(joinedload(Membership.user).joinedload(User.role))
        .where(
            Membership.workspace_id == workspace_id,
            (Membership.id == member_or_user_id) | (Membership.user_id == member_or_user_id),
        )
    )
    if membership is None or membership.user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Member not found")
    return membership


def update_member(
    db: Session,
    *,
    workspace_id: str,
    actor: User,
    member_id: str,
    role: str | None = None,
    member_status: str | None = None,
    ip_address: str | None = None,
) -> MemberSummaryResponse:
    """Update a member's ADMIN/EMPLOYEE role or active/deactivated status."""
    membership = _find_membership_or_404(
        db, workspace_id=workspace_id, member_or_user_id=member_id
    )
    ensure_not_last_admin(
        db,
        workspace_id=workspace_id,
        target_membership=membership,
        next_role=role,
        next_status=member_status,
    )

    roles = seed_roles(db)
    user = membership.user

    if role is not None and role != membership.role:
        membership.role = role
        legacy_name = map_org_role_to_legacy_role(role)
        user.role_id = roles[legacy_name].id
        _record_audit(
            db,
            workspace_id=workspace_id,
            actor_user_id=actor.id,
            action="member.role_updated",
            resource_type="membership",
            resource_id=membership.id,
            details={"user_id": user.id, "role": role},
            ip_address=ip_address,
        )

    if member_status is not None and member_status != membership.status:
        membership.status = member_status
        user.is_active = member_status == "active"
        if member_status == "deactivated":
            membership.token_version += 1
        _record_audit(
            db,
            workspace_id=workspace_id,
            actor_user_id=actor.id,
            action="member.deactivated" if member_status == "deactivated" else "member.reactivated",
            resource_type="membership",
            resource_id=membership.id,
            details={"user_id": user.id, "status": member_status},
            ip_address=ip_address,
        )

    db.commit()
    db.refresh(membership)
    db.refresh(user)
    return _member_summary(membership, user)


def remove_member(
    db: Session,
    *,
    workspace_id: str,
    actor: User,
    member_id: str,
    ip_address: str | None = None,
) -> dict[str, str]:
    """Remove a workspace member and immediately revoke active sessions (last-ADMIN safe)."""
    membership = _find_membership_or_404(
        db, workspace_id=workspace_id, member_or_user_id=member_id
    )
    ensure_not_last_admin(
        db,
        workspace_id=workspace_id,
        target_membership=membership,
        deleting=True,
    )

    user = membership.user
    removed_user_id = user.id
    removed_membership_id = membership.id

    _record_audit(
        db,
        workspace_id=workspace_id,
        actor_user_id=actor.id,
        action="member.removed",
        resource_type="membership",
        resource_id=removed_membership_id,
        details={"user_id": removed_user_id},
        ip_address=ip_address,
    )
    db.delete(membership)
    db.delete(user)
    db.commit()
    return {"status": "removed", "member_id": removed_membership_id, "user_id": removed_user_id}
