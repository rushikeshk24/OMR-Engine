import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.governance import AuditLog
from app.models.ingestion import Connection, RawItem
from app.models.workspace import Workspace
from app.schemas.ingestion import CollectorIngestResult, RawItemIngest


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

    @classmethod
    def ingest_item(
        cls,
        db: Session,
        *,
        workspace_id: str,
        payload: RawItemIngest,
        default_connection_id: str | None = None,
    ) -> IngestOutcome:
        """Persist one normalized item idempotently within a workspace."""
        target_conn_id = payload.connection_id or default_connection_id
        cls._validate_workspace_and_connection(db, workspace_id, target_conn_id)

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
            access_scope=payload.access_scope,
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
    ) -> list[RawItem]:
        """List raw items strictly isolated to `workspace_id`."""
        stmt = select(RawItem).where(RawItem.workspace_id == workspace_id)
        if source:
            stmt = stmt.where(RawItem.source == source.strip().lower())
        stmt = stmt.order_by(RawItem.created_at.desc()).offset(offset).limit(limit)
        return list(db.scalars(stmt).all())
