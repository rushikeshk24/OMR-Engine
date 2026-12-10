import sys
from pathlib import Path

import structlog
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.governance import AuditLog
from app.models.ingestion import ClassificationResult, CleanItem
from app.models.workspace import Workspace
from app.schemas.classification import ClassificationRunSummary

logger = structlog.get_logger(__name__)


def _ensure_agents_importable() -> None:
    try:
        import agents.classifier  # noqa: F401
    except ModuleNotFoundError:
        repo_root = Path(__file__).resolve().parents[3]
        if str(repo_root) not in sys.path:
            sys.path.insert(0, str(repo_root))


_ensure_agents_importable()

from agents.classifier import BaseClassifierProvider, ClassifierAgent, ClassifierConfig  # noqa: E402


class ClassificationNotFoundError(LookupError):
    """Raised when a workspace, CleanItem, or ClassificationResult cannot be found."""


class ClassifierService:
    """Persists idempotent, version-aware ClassificationResult rows for CleanItems."""

    @staticmethod
    def _build_agent(
        *,
        relevance_threshold: float | None = None,
        classifier_version: str | None = None,
        provider: BaseClassifierProvider | None = None,
    ) -> ClassifierAgent:
        settings = get_settings()
        cfg = ClassifierConfig(
            relevance_threshold=(
                relevance_threshold
                if relevance_threshold is not None
                else settings.classifier_relevance_threshold
            ),
            classifier_version=classifier_version or settings.classifier_version,
        )
        return ClassifierAgent(config=cfg, provider=provider)

    @classmethod
    def classify_clean_item(
        cls,
        db: Session,
        *,
        workspace_id: str,
        clean_item_id: str,
        force: bool = False,
        relevance_threshold: float | None = None,
        classifier_version: str | None = None,
        provider: BaseClassifierProvider | None = None,
    ) -> tuple[ClassificationResult, str]:
        """Classify one workspace CleanItem idempotently without mutating RawItem or CleanItem."""
        workspace = db.get(Workspace, workspace_id)
        if workspace is None:
            raise ClassificationNotFoundError(f"Workspace '{workspace_id}' not found")

        clean_item = db.scalar(
            select(CleanItem).where(
                CleanItem.id == clean_item_id,
                CleanItem.workspace_id == workspace_id,
            )
        )
        if clean_item is None:
            raise ClassificationNotFoundError(
                f"CleanItem '{clean_item_id}' not found in workspace '{workspace_id}'"
            )

        agent = cls._build_agent(
            relevance_threshold=relevance_threshold,
            classifier_version=classifier_version,
            provider=provider,
        )

        existing = db.scalar(
            select(ClassificationResult).where(
                ClassificationResult.workspace_id == workspace_id,
                ClassificationResult.clean_item_id == clean_item.id,
            )
        )
        if (
            existing is not None
            and not force
            and existing.clean_hash == clean_item.clean_hash
            and existing.classifier_version == agent.config.classifier_version
        ):
            return existing, "skipped"

        output = agent.classify(
            cleaned_text=clean_item.cleaned_text,
            channel_or_subject=clean_item.channel_or_subject,
            source=clean_item.source,
        )

        if existing is not None:
            existing.is_decision_relevant = output.is_decision_relevant
            existing.relevance_score = output.relevance_score
            existing.classification_label = output.classification_label
            existing.reasoning = output.reasoning
            existing.detected_signals = output.detected_signals
            existing.classifier_version = output.classifier_version
            existing.clean_hash = clean_item.clean_hash
            db.flush()
            logger.info(
                "classification_updated",
                workspace_id=workspace_id,
                clean_item_id=clean_item.id,
                classification_id=existing.id,
                is_decision_relevant=output.is_decision_relevant,
                relevance_score=output.relevance_score,
                classification_label=output.classification_label,
                classifier_version=output.classifier_version,
            )
            return existing, "updated"

        row = ClassificationResult(
            workspace_id=workspace_id,
            clean_item_id=clean_item.id,
            is_decision_relevant=output.is_decision_relevant,
            relevance_score=output.relevance_score,
            classification_label=output.classification_label,
            reasoning=output.reasoning,
            detected_signals=output.detected_signals,
            classifier_version=output.classifier_version,
            clean_hash=clean_item.clean_hash,
        )
        try:
            with db.begin_nested():
                db.add(row)
                db.flush()
            logger.info(
                "classification_created",
                workspace_id=workspace_id,
                clean_item_id=clean_item.id,
                classification_id=row.id,
                is_decision_relevant=output.is_decision_relevant,
                relevance_score=output.relevance_score,
                classification_label=output.classification_label,
                classifier_version=output.classifier_version,
            )
            return row, "created"
        except IntegrityError:
            existing_after = db.scalar(
                select(ClassificationResult).where(
                    ClassificationResult.workspace_id == workspace_id,
                    ClassificationResult.clean_item_id == clean_item.id,
                )
            )
            if existing_after is not None:
                return existing_after, "skipped"
            raise

    @classmethod
    def classify_workspace_batch(
        cls,
        db: Session,
        *,
        workspace_id: str,
        clean_item_ids: list[str] | None = None,
        limit: int = 100,
        force: bool = False,
        relevance_threshold: float | None = None,
        classifier_version: str | None = None,
        actor_user_id: str | None = None,
        provider: BaseClassifierProvider | None = None,
    ) -> ClassificationRunSummary:
        """Classify pending, version-stale, or specified CleanItems in `workspace_id`."""
        workspace = db.get(Workspace, workspace_id)
        if workspace is None:
            raise ClassificationNotFoundError(f"Workspace '{workspace_id}' not found")

        settings = get_settings()
        target_version = classifier_version or settings.classifier_version

        if clean_item_ids:
            targets = list(
                db.scalars(
                    select(CleanItem).where(
                        CleanItem.workspace_id == workspace_id,
                        CleanItem.id.in_(clean_item_ids),
                    )
                ).all()
            )
        elif force:
            targets = list(
                db.scalars(
                    select(CleanItem)
                    .where(CleanItem.workspace_id == workspace_id)
                    .order_by(CleanItem.created_at.asc())
                    .limit(limit)
                ).all()
            )
        else:
            up_to_date_subq = select(ClassificationResult.clean_item_id).where(
                ClassificationResult.workspace_id == workspace_id,
                ClassificationResult.classifier_version == target_version,
            )
            targets = list(
                db.scalars(
                    select(CleanItem)
                    .where(
                        CleanItem.workspace_id == workspace_id,
                        CleanItem.id.not_in(up_to_date_subq),
                    )
                    .order_by(CleanItem.created_at.asc())
                    .limit(limit)
                ).all()
            )

        created_count = 0
        updated_count = 0
        skipped_count = 0
        relevant_count = 0
        classification_ids: list[str] = []

        for clean_item in targets:
            row, status_str = cls.classify_clean_item(
                db,
                workspace_id=workspace_id,
                clean_item_id=clean_item.id,
                force=force,
                relevance_threshold=relevance_threshold,
                classifier_version=target_version,
                provider=provider,
            )
            classification_ids.append(row.id)
            if status_str == "created":
                created_count += 1
            elif status_str == "updated":
                updated_count += 1
            else:
                skipped_count += 1
            if row.is_decision_relevant:
                relevant_count += 1

        db.add(
            AuditLog(
                workspace_id=workspace_id,
                actor_user_id=actor_user_id,
                action="classification.batch_completed",
                resource_type="classification_batch",
                resource_id=None,
                details={
                    "processed_count": len(targets),
                    "created_count": created_count,
                    "updated_count": updated_count,
                    "skipped_count": skipped_count,
                    "relevant_count": relevant_count,
                    "classifier_version": target_version,
                },
            )
        )
        db.commit()

        return ClassificationRunSummary(
            workspace_id=workspace_id,
            processed_count=len(targets),
            created_count=created_count,
            updated_count=updated_count,
            skipped_count=skipped_count,
            relevant_count=relevant_count,
            classification_ids=classification_ids,
        )

    @staticmethod
    def list_classifications(
        db: Session,
        *,
        workspace_id: str,
        is_decision_relevant: bool | None = None,
        label: str | None = None,
        min_score: float | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[ClassificationResult]:
        stmt = select(ClassificationResult).where(
            ClassificationResult.workspace_id == workspace_id
        )
        if is_decision_relevant is not None:
            stmt = stmt.where(ClassificationResult.is_decision_relevant == is_decision_relevant)
        if label:
            stmt = stmt.where(ClassificationResult.classification_label == label.strip())
        if min_score is not None:
            stmt = stmt.where(ClassificationResult.relevance_score >= min_score)
        stmt = stmt.order_by(ClassificationResult.created_at.desc()).offset(offset).limit(limit)
        return list(db.scalars(stmt).all())

    @staticmethod
    def get_classification(
        db: Session, *, workspace_id: str, classification_id: str
    ) -> ClassificationResult:
        row = db.scalar(
            select(ClassificationResult).where(
                ClassificationResult.id == classification_id,
                ClassificationResult.workspace_id == workspace_id,
            )
        )
        if row is None:
            raise ClassificationNotFoundError(
                f"ClassificationResult '{classification_id}' not found in workspace '{workspace_id}'"
            )
        return row
