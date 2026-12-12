import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from agents.acl import (
    acl_to_legacy_tags,
    default_org_acl,
    normalize_acl_scope,
    union_acl_scopes,
    union_legacy_tags,
)
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.decision import DecisionCandidate
from app.models.governance import AuditLog
from app.models.ingestion import CleanItem, Connection, RawItem
from app.models.workspace import Workspace
from app.schemas.ingestion import CollectorIngestResult, RawItemIngest
from app.security.acl import AclUserContext, sql_acl_predicate
from app.services.identity_service import IdentityService, extract_normalized_email


def compute_content_hash(source: str, raw_text: str) -> str:
    """Compute a deterministic SHA-256 content hash for workspace-scoped deduplication."""
    normalized = f"{source.strip().lower()}:{' '.join(raw_text.split())}"
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


@dataclass
class IngestOutcome:
    item: RawItem
    created: bool


class CollectorValidationError(ValueError):
    """Raised when workspace or connection invariants fail during collection."""


class CollectorService:
    """Foundational Collector persisting normalized source items to `raw_items`."""

    @staticmethod
    def _validate_workspace_and_connection(
        db: Session, workspace_id: str, connection_id: str | None
    ) -> Connection | None:
        workspace = db.get(Workspace, workspace_id)
        if workspace is None:
            raise CollectorValidationError(f"Workspace '{workspace_id}' does not exist")

        if not connection_id:
            return None

        conn = db.get(Connection, connection_id)
        if conn is None or conn.workspace_id != workspace_id:
            raise CollectorValidationError(
                f"Connection '{connection_id}' not found in workspace '{workspace_id}'"
            )
        return conn

    @staticmethod
    def _resolve_acl_for_item(
        db: Session, *, workspace_id: str, payload: RawItemIngest
    ) -> tuple[dict[str, Any], list[str]]:
        """Resolve identities & compute `{visibility, person_ids, group_ids}` at ingestion."""
        meta = dict(payload.source_metadata or {})
        base_acl = normalize_acl_scope(payload.acl_scope, fallback_tags=payload.access_scope)
        person_ids: list[str] = list(base_acl["person_ids"])
        group_ids: list[str] = list(base_acl["group_ids"])
        legacy_tags = list(payload.access_scope or [])
        meta_acl = meta.get("acl") if isinstance(meta.get("acl"), dict) else None

        if payload.source == "slack":
            meta_is_restricted = (
                meta_acl is not None and normalize_acl_scope(meta_acl)["visibility"] == "restricted"
            )
            is_private = (
                bool(meta.get("is_private"))
                or base_acl["visibility"] == "restricted"
                or meta_is_restricted
            )
            if not is_private:
                return default_org_acl(), legacy_tags or ["workspace:public"]
            member_emails = meta.get("member_emails") or {}
            members = list(meta.get("channel_members") or [])
            for uid in members:
                uid_str = str(uid).strip()
                if not uid_str:
                    continue
                ident = IdentityService.resolve_identity(
                    db,
                    workspace_id=workspace_id,
                    provider="slack",
                    external_id=uid_str,
                    email=member_emails.get(uid_str) if isinstance(member_emails, dict) else None,
                )
                if ident.person_id not in person_ids:
                    person_ids.append(ident.person_id)
            acl = {
                "visibility": "restricted",
                "person_ids": sorted(dict.fromkeys(person_ids)),
                "group_ids": sorted(dict.fromkeys(group_ids)),
            }
            return acl, union_legacy_tags(legacy_tags, acl_to_legacy_tags(acl))

        if payload.source == "gmail":
            raw_participants = [
                meta.get("from_email"),
                *(meta.get("to_emails") or []),
                *(meta.get("cc_emails") or []),
                *(meta.get("participants") or []),
            ]
            if not raw_participants and payload.author and "@" in payload.author:
                raw_participants.append(payload.author)
            resolved_any = False
            for raw_p in raw_participants:
                addr = extract_normalized_email(str(raw_p)) if raw_p else None
                if not addr:
                    continue
                resolved_any = True
                ident = IdentityService.resolve_identity(
                    db,
                    workspace_id=workspace_id,
                    provider="google",
                    external_id=addr,
                    email=addr,
                )
                if ident.person_id not in person_ids:
                    person_ids.append(ident.person_id)
            if resolved_any or base_acl["visibility"] == "restricted":
                acl = {
                    "visibility": "restricted",
                    "person_ids": sorted(dict.fromkeys(person_ids)),
                    "group_ids": sorted(dict.fromkeys(group_ids)),
                }
                return acl, union_legacy_tags(
                    [t for t in legacy_tags if t != "workspace:public"],
                    acl_to_legacy_tags(acl),
                )
            return default_org_acl(), legacy_tags or ["workspace:public"]

        if payload.source == "drive":
            permissions = meta.get("permissions")
            if isinstance(permissions, list) and permissions:
                domain_shared = any(
                    str(p.get("type") or "").lower() in {"domain", "anyone"}
                    for p in permissions
                    if isinstance(p, dict)
                )
                if domain_shared:
                    return default_org_acl(), union_legacy_tags(legacy_tags, ["workspace:public"])
                for p in permissions:
                    if not isinstance(p, dict):
                        continue
                    ptype = str(p.get("type") or "").lower()
                    email_val = extract_normalized_email(p.get("emailAddress") or p.get("email"))
                    ext_id = str(p.get("id") or email_val or "").strip()
                    if ptype == "user" and ext_id:
                        ident = IdentityService.resolve_identity(
                            db,
                            workspace_id=workspace_id,
                            provider="google",
                            external_id=ext_id,
                            email=email_val,
                        )
                        if ident.person_id not in person_ids:
                            person_ids.append(ident.person_id)
                    elif ptype == "group":
                        gid = str(email_val or p.get("id") or "").strip().lower()
                        if gid and gid not in group_ids:
                            group_ids.append(gid)
                acl = {
                    "visibility": "restricted",
                    "person_ids": sorted(dict.fromkeys(person_ids)),
                    "group_ids": sorted(dict.fromkeys(group_ids)),
                }
                return acl, union_legacy_tags(
                    [t for t in legacy_tags if t != "workspace:public"],
                    acl_to_legacy_tags(acl),
                )

        if payload.source in {"meet", "meetings"}:
            raw_attendees = [
                meta.get("organizer"),
                *(meta.get("attendees") or []),
            ]
            resolved_any = False
            for raw_att in raw_attendees:
                raw_str = str(raw_att or "").strip()
                if not raw_str:
                    continue
                resolved_any = True
                addr = extract_normalized_email(raw_str)
                ident = IdentityService.resolve_identity(
                    db,
                    workspace_id=workspace_id,
                    provider="meet",
                    external_id=addr or raw_str,
                    email=addr,
                    display_name=None if addr else raw_str,
                )
                if ident.person_id not in person_ids:
                    person_ids.append(ident.person_id)
            if resolved_any or base_acl["visibility"] == "restricted":
                acl = {
                    "visibility": "restricted",
                    "person_ids": sorted(dict.fromkeys(person_ids)),
                    "group_ids": sorted(dict.fromkeys(group_ids)),
                }
                return acl, union_legacy_tags(
                    [t for t in legacy_tags if t != "workspace:public"],
                    acl_to_legacy_tags(acl),
                )

        if meta_acl is not None:
            norm_meta = normalize_acl_scope(meta_acl)
            return norm_meta, union_legacy_tags(legacy_tags, acl_to_legacy_tags(norm_meta))

        return base_acl, legacy_tags or ["workspace:public"]

    @staticmethod
    def _merge_existing_acl(
        db: Session,
        *,
        workspace_id: str,
        existing: RawItem,
        incoming_acl: dict[str, Any],
        incoming_legacy: list[str],
    ) -> None:
        merged_acl = union_acl_scopes(existing.acl_scope, incoming_acl)
        merged_legacy = union_legacy_tags(existing.access_scope, incoming_legacy)
        if merged_acl == existing.acl_scope and merged_legacy == existing.access_scope:
            return
        existing.acl_scope = merged_acl
        existing.access_scope = merged_legacy
        for clean_row in db.scalars(
            select(CleanItem).where(
                CleanItem.workspace_id == workspace_id,
                CleanItem.raw_item_id == existing.id,
            )
        ).all():
            clean_row.acl_scope = merged_acl
            clean_row.access_scope = merged_legacy
        for cand in db.scalars(
            select(DecisionCandidate).where(
                DecisionCandidate.workspace_id == workspace_id,
                DecisionCandidate.raw_item_id == existing.id,
            )
        ).all():
            cand.acl_scope = merged_acl
            updated_ev: list[dict[str, Any]] = []
            for ev in cand.evidence or []:
                ev_copy = dict(ev)
                ev_copy["access_scope"] = merged_acl
                updated_ev.append(ev_copy)
            cand.evidence = updated_ev
        db.flush()

    @classmethod
    def ingest_item(
        cls,
        db: Session,
        *,
        workspace_id: str,
        payload: RawItemIngest,
        default_connection_id: str | None = None,
    ) -> IngestOutcome:
        """Persist one normalized item idempotently with ACL capture and dedupe union."""
        target_conn_id = payload.connection_id or default_connection_id
        cls._validate_workspace_and_connection(db, workspace_id, target_conn_id)

        resolved_acl, resolved_legacy = cls._resolve_acl_for_item(
            db, workspace_id=workspace_id, payload=payload
        )
        content_hash = compute_content_hash(payload.source, payload.raw_text)

        existing = db.scalar(
            select(RawItem).where(
                RawItem.workspace_id == workspace_id,
                or_(
                    (RawItem.source == payload.source) & (RawItem.source_id == payload.source_id),
                    RawItem.content_hash == content_hash,
                ),
            )
        )
        if existing is not None:
            cls._merge_existing_acl(
                db,
                workspace_id=workspace_id,
                existing=existing,
                incoming_acl=resolved_acl,
                incoming_legacy=resolved_legacy,
            )
            return IngestOutcome(item=existing, created=False)

        row = RawItem(
            workspace_id=workspace_id,
            connection_id=target_conn_id,
            source=payload.source,
            source_id=payload.source_id,
            author=payload.author,
            channel_or_subject=payload.channel_or_subject,
            url=payload.url,
            raw_text=payload.raw_text,
            content_hash=content_hash,
            access_scope=resolved_legacy,
            acl_scope=resolved_acl,
            source_metadata=payload.source_metadata,
            source_timestamp=payload.source_timestamp or datetime.now(UTC),
        )

        try:
            with db.begin_nested():
                db.add(row)
                db.flush()
            return IngestOutcome(item=row, created=True)
        except IntegrityError:
            # Concurrent worker inserted the same workspace item between select and flush.
            existing_after = db.scalar(
                select(RawItem).where(
                    RawItem.workspace_id == workspace_id,
                    or_(
                        (RawItem.source == payload.source) & (RawItem.source_id == payload.source_id),
                        RawItem.content_hash == content_hash,
                    ),
                )
            )
            if existing_after is not None:
                cls._merge_existing_acl(
                    db,
                    workspace_id=workspace_id,
                    existing=existing_after,
                    incoming_acl=resolved_acl,
                    incoming_legacy=resolved_legacy,
                )
                return IngestOutcome(item=existing_after, created=False)
            raise

    @classmethod
    def ingest_batch(
        cls,
        db: Session,
        *,
        workspace_id: str,
        items: list[RawItemIngest],
        connection_id: str | None = None,
        actor_user_id: str | None = None,
    ) -> CollectorIngestResult:
        """Ingest a batch of normalized items, updating connection counters and audit log."""
        conn = cls._validate_workspace_and_connection(db, workspace_id, connection_id)

        ingested_count = 0
        duplicate_count = 0
        item_ids: list[str] = []

        for item in items:
            outcome = cls.ingest_item(
                db,
                workspace_id=workspace_id,
                payload=item,
                default_connection_id=connection_id,
            )
            item_ids.append(outcome.item.id)
            if outcome.created:
                ingested_count += 1
            else:
                duplicate_count += 1

        if conn is not None and ingested_count > 0:
            conn.items_ingested += ingested_count
            conn.last_sync = datetime.now(UTC)

        db.add(
            AuditLog(
                workspace_id=workspace_id,
                actor_user_id=actor_user_id,
                action="ingestion.collected",
                resource_type="raw_item_batch",
                resource_id=connection_id,
                details={
                    "total_received": len(items),
                    "ingested_count": ingested_count,
                    "duplicate_count": duplicate_count,
                },
            )
        )
        db.commit()

        return CollectorIngestResult(
            workspace_id=workspace_id,
            total_received=len(items),
            ingested_count=ingested_count,
            duplicate_count=duplicate_count,
            item_ids=item_ids,
        )

    @staticmethod
    def list_raw_items(
        db: Session,
        *,
        workspace_id: str,
        source: str | None = None,
        limit: int = 50,
        offset: int = 0,
        user_acl: AclUserContext | None = None,
    ) -> list[RawItem]:
        """List raw items strictly isolated to `workspace_id` and caller ACL."""
        stmt = select(RawItem).where(RawItem.workspace_id == workspace_id)
        if user_acl is not None:
            stmt = stmt.where(sql_acl_predicate(user_acl, RawItem, db=db))
        if source:
            stmt = stmt.where(RawItem.source == source.strip().lower())
        stmt = stmt.order_by(RawItem.created_at.desc()).offset(offset).limit(limit)
        return list(db.scalars(stmt).all())
