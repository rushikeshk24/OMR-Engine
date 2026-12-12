from email.utils import parseaddr
from typing import Any
from uuid import uuid4

from agents.acl import normalize_acl_scope
from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.decision import DecisionCandidate
from app.models.governance import AuditLog
from app.models.ingestion import CleanItem, RawItem
from app.models.workspace import PersonIdentity, User
from app.schemas.identities import (
    IdentitiesListResponse,
    IdentityLinkRequest,
    PersonIdentityResponse,
)


def extract_normalized_email(raw_value: str | None) -> str | None:
    """Extract and lowercase an email address from raw headers or strings."""
    if not raw_value:
        return None
    _, addr = parseaddr(str(raw_value).strip())
    candidate = (addr or str(raw_value)).strip().lower()
    if "@" not in candidate or "." not in candidate.split("@")[-1]:
        return None
    return candidate


def _to_response(row: PersonIdentity) -> PersonIdentityResponse:
    return PersonIdentityResponse(
        id=row.id,
        workspace_id=row.workspace_id,
        person_id=row.person_id,
        provider=row.provider,
        external_id=row.external_id,
        email=row.email,
        display_name=row.display_name,
        status="matched" if row.status == "matched" else "external",
        created_at=row.created_at,
    )


class IdentityService:
    """Resolves external Slack/Google/Meet identities to workspace Person IDs."""

    @staticmethod
    def resolve_identity(
        db: Session,
        *,
        workspace_id: str,
        provider: str,
        external_id: str,
        email: str | None = None,
        display_name: str | None = None,
    ) -> PersonIdentity:
        """Resolve or create a workspace-scoped PersonIdentity by lowercase company email."""
        norm_provider = provider.strip().lower()
        norm_external = external_id.strip()
        if not norm_external:
            raise ValueError("external_id must not be blank")

        norm_email = extract_normalized_email(email)
        if norm_email is None and "@" in norm_external:
            norm_email = extract_normalized_email(norm_external)
        clean_name = display_name.strip() if display_name and display_name.strip() else None

        existing = db.scalar(
            select(PersonIdentity).where(
                PersonIdentity.workspace_id == workspace_id,
                PersonIdentity.provider == norm_provider,
                PersonIdentity.external_id == norm_external,
            )
        )

        # Resolve target person_id & matched status when email is present
        matched_user: User | None = None
        sibling_by_email: PersonIdentity | None = None
        if norm_email is not None:
            matched_user = db.scalar(
                select(User).where(
                    User.workspace_id == workspace_id,
                    func.lower(User.email) == norm_email,
                )
            )
            if matched_user is None:
                sibling_by_email = db.scalar(
                    select(PersonIdentity).where(
                        PersonIdentity.workspace_id == workspace_id,
                        func.lower(PersonIdentity.email) == norm_email,
                    )
                )

        if existing is not None:
            if norm_email and not existing.email:
                existing.email = norm_email
            if clean_name and not existing.display_name:
                existing.display_name = clean_name
            if matched_user is not None and (
                existing.person_id != matched_user.id or existing.status != "matched"
            ):
                existing.person_id = matched_user.id
                existing.status = "matched"
            elif sibling_by_email is not None and existing.id != sibling_by_email.id:
                existing.person_id = sibling_by_email.person_id
                if sibling_by_email.status == "matched":
                    existing.status = "matched"
            db.flush()
            return existing

        if matched_user is not None:
            person_id = matched_user.id
            ident_status = "matched"
            if not clean_name:
                clean_name = matched_user.name
        elif sibling_by_email is not None:
            person_id = sibling_by_email.person_id
            ident_status = "matched" if sibling_by_email.status == "matched" else "external"
        else:
            person_id = str(uuid4())
            ident_status = "external"

        row = PersonIdentity(
            workspace_id=workspace_id,
            person_id=person_id,
            provider=norm_provider,
            external_id=norm_external,
            email=norm_email,
            display_name=clean_name,
            status=ident_status,
        )
        try:
            with db.begin_nested():
                db.add(row)
                db.flush()
            return row
        except IntegrityError:
            found = db.scalar(
                select(PersonIdentity).where(
                    PersonIdentity.workspace_id == workspace_id,
                    PersonIdentity.provider == norm_provider,
                    PersonIdentity.external_id == norm_external,
                )
            )
            if found is not None:
                return found
            raise

    @staticmethod
    def list_identities(
        db: Session,
        *,
        workspace_id: str,
        status_filter: str | None = None,
    ) -> IdentitiesListResponse:
        stmt = (
            select(PersonIdentity)
            .where(PersonIdentity.workspace_id == workspace_id)
            .order_by(PersonIdentity.created_at.desc())
        )
        if status_filter:
            stmt = stmt.where(PersonIdentity.status == status_filter.strip().lower())
        rows = list(db.scalars(stmt).all())
        serialized = [_to_response(r) for r in rows]
        matched = [r for r in serialized if r.status == "matched"]
        unmatched = [r for r in serialized if r.status != "matched"]
        return IdentitiesListResponse(
            total=len(serialized),
            matched=matched,
            unmatched=unmatched,
            items=serialized,
        )

    @staticmethod
    def _replace_person_id_in_acls(
        db: Session,
        *,
        workspace_id: str,
        old_person_id: str,
        new_person_id: str,
    ) -> None:
        if not old_person_id or old_person_id == new_person_id:
            return

        def _rewrite(acl_dict: dict[str, Any]) -> dict[str, Any] | None:
            norm = normalize_acl_scope(acl_dict)
            if old_person_id not in norm["person_ids"]:
                return None
            updated_ids = sorted(
                {new_person_id if pid == old_person_id else pid for pid in norm["person_ids"]}
            )
            return {
                "visibility": norm["visibility"],
                "person_ids": updated_ids,
                "group_ids": list(norm["group_ids"]),
            }

        for row in db.scalars(select(RawItem).where(RawItem.workspace_id == workspace_id)).all():
            rewritten = _rewrite(row.acl_scope)
            if rewritten is not None:
                row.acl_scope = rewritten

        for row in db.scalars(select(CleanItem).where(CleanItem.workspace_id == workspace_id)).all():
            rewritten = _rewrite(row.acl_scope)
            if rewritten is not None:
                row.acl_scope = rewritten

        for cand in db.scalars(
            select(DecisionCandidate).where(DecisionCandidate.workspace_id == workspace_id)
        ).all():
            rewritten = _rewrite(cand.acl_scope)
            if rewritten is not None:
                cand.acl_scope = rewritten

    @classmethod
    def link_identity(
        cls,
        db: Session,
        *,
        workspace_id: str,
        actor_user_id: str,
        payload: IdentityLinkRequest,
        ip_address: str | None = None,
    ) -> PersonIdentityResponse:
        identity = db.scalar(
            select(PersonIdentity).where(
                PersonIdentity.id == payload.identity_id,
                PersonIdentity.workspace_id == workspace_id,
            )
        )
        if identity is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Identity '{payload.identity_id}' not found",
            )

        target_person_id: str | None = None
        target_email: str | None = None

        if payload.target_user_id:
            user = db.scalar(
                select(User).where(
                    User.id == payload.target_user_id,
                    User.workspace_id == workspace_id,
                )
            )
            if user is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Target workspace user not found",
                )
            target_person_id = user.id
            target_email = user.email.lower()
        elif payload.target_person_id:
            user = db.scalar(
                select(User).where(
                    User.id == payload.target_person_id,
                    User.workspace_id == workspace_id,
                )
            )
            if user is not None:
                target_person_id = user.id
                target_email = user.email.lower()
            else:
                other = db.scalar(
                    select(PersonIdentity).where(
                        PersonIdentity.workspace_id == workspace_id,
                        PersonIdentity.person_id == payload.target_person_id,
                    )
                )
                if other is None:
                    raise HTTPException(
                        status_code=status.HTTP_404_NOT_FOUND,
                        detail="Target person_id not found in workspace",
                    )
                target_person_id = other.person_id
                target_email = other.email
        elif payload.email:
            norm = extract_normalized_email(payload.email)
            if norm is None:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Invalid target email format",
                )
            user = db.scalar(
                select(User).where(
                    User.workspace_id == workspace_id,
                    func.lower(User.email) == norm,
                )
            )
            if user is not None:
                target_person_id = user.id
                target_email = user.email.lower()
            else:
                other = db.scalar(
                    select(PersonIdentity).where(
                        PersonIdentity.workspace_id == workspace_id,
                        func.lower(PersonIdentity.email) == norm,
                    )
                )
                if other is None:
                    raise HTTPException(
                        status_code=status.HTTP_404_NOT_FOUND,
                        detail="No workspace user or person identity matches that email",
                    )
                target_person_id = other.person_id
                target_email = other.email

        assert target_person_id is not None
        old_person_id = identity.person_id
        identity.person_id = target_person_id
        identity.status = "matched"
        if target_email and not identity.email:
            identity.email = target_email

        if old_person_id != target_person_id:
            siblings = db.scalars(
                select(PersonIdentity).where(
                    PersonIdentity.workspace_id == workspace_id,
                    PersonIdentity.person_id == old_person_id,
                    PersonIdentity.id != identity.id,
                )
            ).all()
            for sib in siblings:
                sib.person_id = target_person_id
                sib.status = "matched"
            cls._replace_person_id_in_acls(
                db,
                workspace_id=workspace_id,
                old_person_id=old_person_id,
                new_person_id=target_person_id,
            )

        db.add(
            AuditLog(
                workspace_id=workspace_id,
                actor_user_id=actor_user_id,
                action="identity.linked",
                resource_type="person_identity",
                resource_id=identity.id,
                details={
                    "old_person_id": old_person_id,
                    "new_person_id": target_person_id,
                    "provider": identity.provider,
                },
                ip_address=ip_address,
            )
        )
        db.commit()
        db.refresh(identity)
        return _to_response(identity)
