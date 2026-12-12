import sys
from pathlib import Path

import structlog
from agents.acl import normalize_acl_scope
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.governance import AuditLog
from app.models.ingestion import CleanItem, RawItem
from app.models.workspace import Workspace
from app.schemas.cleaning import CleanRunResult
from app.security.acl import AclUserContext, can_view_evidence, sql_acl_predicate

logger = structlog.get_logger(__name__)


def _ensure_agents_importable() -> None:
    try:
        import agents.cleaner  # noqa: F401
    except ModuleNotFoundError:
        repo_root = Path(__file__).resolve().parents[3]
        if str(repo_root) not in sys.path:
            sys.path.insert(0, str(repo_root))


_ensure_agents_importable()

from agents.cleaner import CleanerAgent, CleanerConfig, map_clean_span_to_raw  # noqa: E402


class CleanerNotFoundError(LookupError):
    """Raised when a workspace RawItem or CleanItem cannot be found."""


class CleanerAccessDeniedError(PermissionError):
    """Raised when caller lacks ACL permission to inspect a CleanItem or resolve its span."""


class CleanerService:
    """Persists idempotent, workspace-isolated CleanItem records from immutable RawItems."""

    @staticmethod
    def _build_agent(workspace: Workspace, custom_patterns=None) -> CleanerAgent:
        config = CleanerConfig(
            redact_pii=bool(workspace.auto_redact_pii),
            custom_patterns=list(custom_patterns or []),
        )
        return CleanerAgent(config=config)

    @classmethod
    def clean_raw_item(
        cls,
        db: Session,
        *,
        workspace_id: str,
        raw_item_id: str,
        force: bool = False,
        custom_patterns=None,
    ) -> tuple[CleanItem, bool]:
        """Clean one workspace RawItem into CleanItem without modifying RawItem."""
        workspace = db.get(Workspace, workspace_id)
        if workspace is None:
            raise CleanerNotFoundError(f"Workspace '{workspace_id}' not found")

        raw_item = db.scalar(
            select(RawItem).where(RawItem.id == raw_item_id, RawItem.workspace_id == workspace_id)
        )
        if raw_item is None:
            raise CleanerNotFoundError(
                f"RawItem '{raw_item_id}' not found in workspace '{workspace_id}'"
            )

        agent = cls._build_agent(workspace, custom_patterns=custom_patterns)
        existing = db.scalar(
            select(CleanItem).where(
                CleanItem.workspace_id == workspace_id,
                CleanItem.raw_item_id == raw_item.id,
            )
        )
        resolved_acl = normalize_acl_scope(raw_item.acl_scope, fallback_tags=raw_item.access_scope)
        resolved_legacy = list(raw_item.access_scope or [])
        if (
            existing is not None
            and not force
            and existing.source_content_hash == raw_item.content_hash
            and existing.cleaner_version == agent.config.cleaner_version
            and existing.redaction_summary.get("pii_redacted") == agent.config.redact_pii
        ):
            if existing.acl_scope != resolved_acl or existing.access_scope != resolved_legacy:
                existing.acl_scope = resolved_acl
                existing.access_scope = resolved_legacy
                db.flush()
            return existing, False

        result = agent.clean_text(raw_item.raw_text, author=raw_item.author)
        offset_dicts = [seg.to_dict() for seg in result.offset_map]

        if existing is not None:
            existing.cleaned_text = result.cleaned_text
            existing.author = result.cleaned_author
            existing.source_content_hash = raw_item.content_hash
            existing.clean_hash = result.clean_hash
            existing.access_scope = resolved_legacy
            existing.acl_scope = resolved_acl
            existing.offset_map = offset_dicts
            existing.redaction_summary = result.redaction_summary
            existing.cleaner_version = agent.config.cleaner_version
            existing.status = result.status
            db.flush()
            logger.info(
                "clean_item_updated",
                workspace_id=workspace_id,
                raw_item_id=raw_item.id,
                clean_item_id=existing.id,
                source=raw_item.source,
                status=result.status,
                redaction_summary=result.redaction_summary,
            )
            return existing, True

        row = CleanItem(
            workspace_id=workspace_id,
            raw_item_id=raw_item.id,
            connection_id=raw_item.connection_id,
            source=raw_item.source,
            source_id=raw_item.source_id,
            author=result.cleaned_author,
            channel_or_subject=raw_item.channel_or_subject,
            url=raw_item.url,
            cleaned_text=result.cleaned_text,
            source_content_hash=raw_item.content_hash,
            clean_hash=result.clean_hash,
            access_scope=resolved_legacy,
            acl_scope=resolved_acl,
            source_metadata=dict(raw_item.source_metadata or {}),
            source_timestamp=raw_item.source_timestamp,
            offset_map=offset_dicts,
            redaction_summary=result.redaction_summary,
            cleaner_version=agent.config.cleaner_version,
            status=result.status,
        )

        try:
            with db.begin_nested():
                db.add(row)
                db.flush()
            logger.info(
                "clean_item_created",
                workspace_id=workspace_id,
                raw_item_id=raw_item.id,
                clean_item_id=row.id,
                source=raw_item.source,
                status=result.status,
                redaction_summary=result.redaction_summary,
            )
            return row, True
        except IntegrityError:
            existing_after = db.scalar(
                select(CleanItem).where(
                    CleanItem.workspace_id == workspace_id,
                    CleanItem.raw_item_id == raw_item.id,
                )
            )
            if existing_after is not None:
                return existing_after, False
            raise

    @classmethod
    def clean_workspace_batch(
        cls,
        db: Session,
        *,
        workspace_id: str,
        raw_item_ids: list[str] | None = None,
        limit: int = 100,
        force: bool = False,
        actor_user_id: str | None = None,
        custom_patterns=None,
    ) -> CleanRunResult:
        """Clean pending or specified RawItems in `workspace_id` idempotently."""
        workspace = db.get(Workspace, workspace_id)
        if workspace is None:
            raise CleanerNotFoundError(f"Workspace '{workspace_id}' not found")

        if raw_item_ids:
            targets = list(
                db.scalars(
                    select(RawItem).where(
                        RawItem.workspace_id == workspace_id,
                        RawItem.id.in_(raw_item_ids),
                    )
                ).all()
            )
        elif force:
            targets = list(
                db.scalars(
                    select(RawItem)
                    .where(RawItem.workspace_id == workspace_id)
                    .order_by(RawItem.created_at.asc())
                    .limit(limit)
                ).all()
            )
        else:
            cleaned_subq = select(CleanItem.raw_item_id).where(
                CleanItem.workspace_id == workspace_id
            )
            targets = list(
                db.scalars(
                    select(RawItem)
                    .where(
                        RawItem.workspace_id == workspace_id,
                        RawItem.id.not_in(cleaned_subq),
                    )
                    .order_by(RawItem.created_at.asc())
                    .limit(limit)
                ).all()
            )

        created_count = 0
        skipped_count = 0
        empty_count = 0
        clean_item_ids: list[str] = []

        for raw in targets:
            clean_row, changed = cls.clean_raw_item(
                db,
                workspace_id=workspace_id,
                raw_item_id=raw.id,
                force=force,
                custom_patterns=custom_patterns,
            )
            clean_item_ids.append(clean_row.id)
            if changed:
                created_count += 1
            else:
                skipped_count += 1
            if clean_row.status == "empty":
                empty_count += 1

        db.add(
            AuditLog(
                workspace_id=workspace_id,
                actor_user_id=actor_user_id,
                action="cleaning.batch_completed",
                resource_type="clean_item_batch",
                resource_id=None,
                details={
                    "processed_count": len(targets),
                    "created_count": created_count,
                    "skipped_count": skipped_count,
                    "empty_count": empty_count,
                },
            )
        )
        db.commit()

        return CleanRunResult(
            workspace_id=workspace_id,
            processed_count=len(targets),
            created_count=created_count,
            skipped_count=skipped_count,
            empty_count=empty_count,
            clean_item_ids=clean_item_ids,
        )

    @staticmethod
    def list_clean_items(
        db: Session,
        *,
        workspace_id: str,
        source: str | None = None,
        status: str | None = None,
        limit: int = 50,
        offset: int = 0,
        user_acl: AclUserContext | None = None,
    ) -> list[CleanItem]:
        stmt = select(CleanItem).where(CleanItem.workspace_id == workspace_id)
        if user_acl is not None:
            stmt = stmt.where(sql_acl_predicate(user_acl, CleanItem, db=db))
        if source:
            stmt = stmt.where(CleanItem.source == source.strip().lower())
        if status:
            stmt = stmt.where(CleanItem.status == status.strip().lower())
        stmt = stmt.order_by(CleanItem.created_at.desc()).offset(offset).limit(limit)
        return list(db.scalars(stmt).all())

    @staticmethod
    def get_clean_item(
        db: Session,
        *,
        workspace_id: str,
        clean_item_id: str,
        user_acl: AclUserContext | None = None,
    ) -> CleanItem:
        row = db.scalar(
            select(CleanItem).where(
                CleanItem.id == clean_item_id,
                CleanItem.workspace_id == workspace_id,
            )
        )
        if row is None:
            raise CleanerNotFoundError(
                f"CleanItem '{clean_item_id}' not found in workspace '{workspace_id}'"
            )
        if user_acl is not None and not can_view_evidence(
            user_acl, row.acl_scope or row.access_scope, workspace_id=workspace_id
        ):
            raise CleanerAccessDeniedError("Restricted source")
        return row

    @staticmethod
    def resolve_raw_span(
        db: Session,
        *,
        workspace_id: str,
        clean_item_id: str,
        clean_start: int,
        clean_end: int,
        user_acl: AclUserContext | None = None,
    ) -> tuple[CleanItem, tuple[int, int] | None]:
        row = CleanerService.get_clean_item(
            db,
            workspace_id=workspace_id,
            clean_item_id=clean_item_id,
            user_acl=user_acl,
        )
        mapped = map_clean_span_to_raw(row.offset_map, clean_start, clean_end)
        return row, mapped
