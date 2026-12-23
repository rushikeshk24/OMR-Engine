import sys
from pathlib import Path
from typing import Any

import structlog
from agents.acl import normalize_acl_scope
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.ai import (
    AIProviderError,
    RegistryExtractionProvider,
    build_chat_provider,
)
from app.ai.agent_bridges import _map_to_agent_error
from app.core.config import get_settings
from app.models.decision import DecisionCandidate
from app.models.governance import AuditLog
from app.models.ingestion import ClassificationResult, CleanItem
from app.models.workspace import Workspace
from app.schemas.extraction import ExtractionRunSummary
from app.security.acl import AclUserContext, can_view_evidence, sql_acl_predicate

logger = structlog.get_logger(__name__)


def _ensure_agents_importable() -> None:
    try:
        import agents.extractor  # noqa: F401
    except ModuleNotFoundError:
        repo_root = Path(__file__).resolve().parents[3]
        if str(repo_root) not in sys.path:
            sys.path.insert(0, str(repo_root))


_ensure_agents_importable()

from agents.extractor import (  # noqa: E402
    AnthropicClaudeProvider,
    BaseExtractionProvider,
    ExtractorAgent,
    ExtractorConfig,
    ExtractorCredentialsError,
    ExtractorOutputError,
    ExtractorProviderError,
    OllamaExtractorProvider,
)
from agents.ollama import resolve_ollama_model  # noqa: E402


class ExtractionNotFoundError(LookupError):
    """Raised when a workspace, CleanItem, or DecisionCandidate cannot be found."""


class ExtractionEligibilityError(ValueError):
    """Raised when a CleanItem is not decision-relevant and therefore ineligible."""


def build_default_provider(
    *,
    model_name: str | None = None,
    max_retries: int | None = None,
) -> BaseExtractionProvider:
    settings = get_settings()
    provider_name = settings.extractor_provider.strip().lower()
    retries = max_retries if max_retries is not None else settings.extractor_max_retries
    if provider_name == "ollama":
        resolved_model = resolve_ollama_model(
            model_name or settings.extractor_model,
            settings.ollama_model,
        )
        return OllamaExtractorProvider(
            base_url=settings.ollama_base_url,
            model_name=resolved_model,
            max_retries=retries,
            timeout_seconds=max(90.0, settings.ollama_timeout_seconds),
        )
    if provider_name == "anthropic":
        return AnthropicClaudeProvider(
            api_key=settings.anthropic_api_key,
            model_name=model_name or settings.extractor_model,
            max_retries=retries,
        )
    try:
        chat = build_chat_provider(capability="extraction", settings=settings)
    except AIProviderError as exc:
        raise _map_to_agent_error(exc, kind="extractor") from exc
    if model_name and model_name.strip():
        chat.model_name = model_name.strip()
    return RegistryExtractionProvider(chat, max_retries=retries)


_ORIG_BUILD_DEFAULT_EXTRACTOR_PROVIDER = build_default_provider


class ExtractorService:
    """Persists idempotent, version-aware DecisionCandidate rows for decision-relevant CleanItems."""

    @staticmethod
    def _resolve_provider(
        db: Session,
        *,
        workspace_id: str,
        model_name: str | None = None,
        provider: BaseExtractionProvider | None = None,
    ) -> BaseExtractionProvider:
        if provider is not None:
            return provider
        if build_default_provider is not _ORIG_BUILD_DEFAULT_EXTRACTOR_PROVIDER:
            return build_default_provider(model_name=model_name)
        settings = get_settings()
        try:
            chat = build_chat_provider(
                db=db,
                workspace_id=workspace_id,
                capability="extraction",
                settings=settings,
            )
        except AIProviderError as exc:
            raise _map_to_agent_error(exc, kind="extractor") from exc
        if model_name and model_name.strip():
            chat.model_name = model_name.strip()
        return RegistryExtractionProvider(
            chat,
            db=db,
            workspace_id=workspace_id,
            max_retries=settings.extractor_max_retries,
        )

    @staticmethod
    def _build_agent(
        *,
        db: Session | None = None,
        workspace_id: str | None = None,
        extractor_version: str | None = None,
        model_name: str | None = None,
        provider: BaseExtractionProvider | None = None,
    ) -> ExtractorAgent:
        settings = get_settings()
        if provider is not None:
            resolved_provider = provider
        elif db is not None and workspace_id is not None:
            resolved_provider = ExtractorService._resolve_provider(
                db,
                workspace_id=workspace_id,
                model_name=model_name,
            )
        else:
            resolved_provider = build_default_provider(model_name=model_name)
        cfg = ExtractorConfig(
            extractor_version=extractor_version or settings.extractor_version,
            provider_name=resolved_provider.provider_name,
            model_name=model_name or resolved_provider.model_name,
            max_retries=settings.extractor_max_retries,
        )
        return ExtractorAgent(provider=resolved_provider, config=cfg)

    @classmethod
    def extract_clean_item(
        cls,
        db: Session,
        *,
        workspace_id: str,
        clean_item_id: str,
        force: bool = False,
        extractor_version: str | None = None,
        model_name: str | None = None,
        provider: BaseExtractionProvider | None = None,
    ) -> tuple[DecisionCandidate, str]:
        """Extract one decision-relevant CleanItem idempotently without modifying source records."""
        workspace = db.get(Workspace, workspace_id)
        if workspace is None:
            raise ExtractionNotFoundError(f"Workspace '{workspace_id}' not found")

        clean_item = db.scalar(
            select(CleanItem).where(
                CleanItem.id == clean_item_id,
                CleanItem.workspace_id == workspace_id,
            )
        )
        if clean_item is None:
            raise ExtractionNotFoundError(
                f"CleanItem '{clean_item_id}' not found in workspace '{workspace_id}'"
            )

        classification = db.scalar(
            select(ClassificationResult).where(
                ClassificationResult.workspace_id == workspace_id,
                ClassificationResult.clean_item_id == clean_item.id,
            )
        )
        if classification is None or not classification.is_decision_relevant:
            raise ExtractionEligibilityError(
                f"CleanItem '{clean_item_id}' is not marked is_decision_relevant=true"
            )

        agent = cls._build_agent(
            db=db,
            workspace_id=workspace_id,
            extractor_version=extractor_version,
            model_name=model_name,
            provider=provider,
        )

        existing = db.scalar(
            select(DecisionCandidate).where(
                DecisionCandidate.workspace_id == workspace_id,
                DecisionCandidate.clean_item_id == clean_item.id,
            )
        )
        clean_acl = normalize_acl_scope(clean_item.acl_scope, fallback_tags=clean_item.access_scope)
        if (
            existing is not None
            and not force
            and existing.clean_hash == clean_item.clean_hash
            and existing.extractor_version == agent.config.extractor_version
            and existing.model_name == agent.config.model_name
        ):
            if existing.acl_scope != clean_acl:
                existing.acl_scope = clean_acl
                updated_ev = []
                for ev in existing.evidence or []:
                    ev_copy = dict(ev)
                    ev_copy["access_scope"] = clean_acl
                    updated_ev.append(ev_copy)
                existing.evidence = updated_ev
                db.flush()
            return existing, "skipped"

        result = agent.extract(
            cleaned_text=clean_item.cleaned_text,
            offset_map=list(clean_item.offset_map or []),
            source=clean_item.source,
            source_id=clean_item.source_id,
            channel_or_subject=clean_item.channel_or_subject,
            author=clean_item.author,
            url=clean_item.url,
            source_timestamp=(
                clean_item.source_timestamp.isoformat() if clean_item.source_timestamp else None
            ),
            access_scope=clean_acl,
        )

        candidate = result.candidate
        fields: dict[str, Any]
        if result.status == "extracted" and candidate is not None:
            fields = {
                "title": candidate.title,
                "summary": candidate.summary,
                "rationale": list(candidate.rationale),
                "options_considered": [opt.model_dump() for opt in candidate.options_considered],
                "decided_by": list(candidate.decided_by),
                "decided_at": candidate.decided_at,
                "decision_status": candidate.status,
                "confidence": candidate.confidence,
                "evidence": [ev.model_dump() for ev in candidate.evidence],
                "extraction_status": "extracted",
                "rejection_reason": None,
            }
        else:
            fields = {
                "title": None,
                "summary": None,
                "rationale": [],
                "options_considered": [],
                "decided_by": [],
                "decided_at": None,
                "decision_status": "active",
                "confidence": 0.0,
                "evidence": [],
                "extraction_status": "rejected_unsupported",
                "rejection_reason": result.rejection_reason
                or "Rejected extraction due to missing grounded evidence.",
            }

        if existing is not None:
            existing.classification_result_id = classification.id
            existing.raw_item_id = clean_item.raw_item_id
            existing.source = clean_item.source
            existing.source_id = clean_item.source_id
            existing.author = clean_item.author
            existing.channel_or_subject = clean_item.channel_or_subject
            existing.url = clean_item.url
            existing.source_timestamp = clean_item.source_timestamp
            for k, v in fields.items():
                setattr(existing, k, v)
            existing.extractor_version = result.extractor_version
            existing.provider_name = result.provider_name
            existing.model_name = result.model_name
            existing.clean_hash = clean_item.clean_hash
            existing.acl_scope = clean_acl
            db.flush()
            logger.info(
                "decision_candidate_updated",
                workspace_id=workspace_id,
                clean_item_id=clean_item.id,
                candidate_id=existing.id,
                extraction_status=existing.extraction_status,
                evidence_count=len(existing.evidence),
                extractor_version=existing.extractor_version,
                model_name=existing.model_name,
            )
            return existing, "updated"

        row = DecisionCandidate(
            workspace_id=workspace_id,
            clean_item_id=clean_item.id,
            classification_result_id=classification.id,
            raw_item_id=clean_item.raw_item_id,
            source=clean_item.source,
            source_id=clean_item.source_id,
            author=clean_item.author,
            channel_or_subject=clean_item.channel_or_subject,
            url=clean_item.url,
            source_timestamp=clean_item.source_timestamp,
            extractor_version=result.extractor_version,
            provider_name=result.provider_name,
            model_name=result.model_name,
            clean_hash=clean_item.clean_hash,
            acl_scope=clean_acl,
            **fields,
        )
        try:
            with db.begin_nested():
                db.add(row)
                db.flush()
            logger.info(
                "decision_candidate_created",
                workspace_id=workspace_id,
                clean_item_id=clean_item.id,
                candidate_id=row.id,
                extraction_status=row.extraction_status,
                evidence_count=len(row.evidence),
                extractor_version=row.extractor_version,
                model_name=row.model_name,
            )
            return row, "created"
        except IntegrityError:
            existing_after = db.scalar(
                select(DecisionCandidate).where(
                    DecisionCandidate.workspace_id == workspace_id,
                    DecisionCandidate.clean_item_id == clean_item.id,
                )
            )
            if existing_after is not None:
                return existing_after, "skipped"
            raise

    @classmethod
    def extract_workspace_batch(
        cls,
        db: Session,
        *,
        workspace_id: str,
        clean_item_ids: list[str] | None = None,
        limit: int = 50,
        force: bool = False,
        extractor_version: str | None = None,
        model_name: str | None = None,
        actor_user_id: str | None = None,
        provider: BaseExtractionProvider | None = None,
    ) -> ExtractionRunSummary:
        """Extract DecisionCandidates for decision-relevant CleanItems in `workspace_id`."""
        workspace = db.get(Workspace, workspace_id)
        if workspace is None:
            raise ExtractionNotFoundError(f"Workspace '{workspace_id}' not found")

        settings = get_settings()
        target_version = extractor_version or settings.extractor_version
        resolved_provider = cls._resolve_provider(
            db,
            workspace_id=workspace_id,
            model_name=model_name,
            provider=provider,
        )
        target_model = model_name or resolved_provider.model_name

        if clean_item_ids:
            targets = list(
                db.scalars(
                    select(CleanItem)
                    .join(
                        ClassificationResult,
                        ClassificationResult.clean_item_id == CleanItem.id,
                    )
                    .where(
                        CleanItem.workspace_id == workspace_id,
                        CleanItem.id.in_(clean_item_ids),
                        ClassificationResult.workspace_id == workspace_id,
                        ClassificationResult.is_decision_relevant.is_(True),
                    )
                    .order_by(CleanItem.created_at.asc())
                ).all()
            )
        elif force:
            targets = list(
                db.scalars(
                    select(CleanItem)
                    .join(
                        ClassificationResult,
                        ClassificationResult.clean_item_id == CleanItem.id,
                    )
                    .where(
                        CleanItem.workspace_id == workspace_id,
                        ClassificationResult.workspace_id == workspace_id,
                        ClassificationResult.is_decision_relevant.is_(True),
                    )
                    .order_by(CleanItem.created_at.asc())
                    .limit(limit)
                ).all()
            )
        else:
            up_to_date_subq = select(DecisionCandidate.clean_item_id).where(
                DecisionCandidate.workspace_id == workspace_id,
                DecisionCandidate.extractor_version == target_version,
                DecisionCandidate.model_name == target_model,
            )
            targets = list(
                db.scalars(
                    select(CleanItem)
                    .join(
                        ClassificationResult,
                        ClassificationResult.clean_item_id == CleanItem.id,
                    )
                    .where(
                        CleanItem.workspace_id == workspace_id,
                        ClassificationResult.workspace_id == workspace_id,
                        ClassificationResult.is_decision_relevant.is_(True),
                        CleanItem.id.not_in(up_to_date_subq),
                    )
                    .order_by(CleanItem.created_at.asc())
                    .limit(limit)
                ).all()
            )

        extracted_count = 0
        rejected_count = 0
        skipped_count = 0
        candidate_ids: list[str] = []

        for clean_item in targets:
            row, action_status = cls.extract_clean_item(
                db,
                workspace_id=workspace_id,
                clean_item_id=clean_item.id,
                force=force,
                extractor_version=target_version,
                model_name=target_model,
                provider=resolved_provider,
            )
            candidate_ids.append(row.id)
            if action_status == "skipped":
                skipped_count += 1
            elif row.extraction_status == "extracted":
                extracted_count += 1
            else:
                rejected_count += 1

        db.add(
            AuditLog(
                workspace_id=workspace_id,
                actor_user_id=actor_user_id,
                action="extraction.batch_completed",
                resource_type="extraction_batch",
                resource_id=None,
                details={
                    "processed_count": len(targets),
                    "extracted_count": extracted_count,
                    "rejected_count": rejected_count,
                    "skipped_count": skipped_count,
                    "extractor_version": target_version,
                    "model_name": target_model,
                },
            )
        )
        db.commit()

        return ExtractionRunSummary(
            workspace_id=workspace_id,
            processed_count=len(targets),
            extracted_count=extracted_count,
            rejected_count=rejected_count,
            skipped_count=skipped_count,
            candidate_ids=candidate_ids,
        )

    @staticmethod
    def list_candidates(
        db: Session,
        *,
        workspace_id: str,
        extraction_status: str | None = None,
        limit: int = 50,
        offset: int = 0,
        user_acl: AclUserContext | None = None,
    ) -> list[DecisionCandidate]:
        stmt = select(DecisionCandidate).where(DecisionCandidate.workspace_id == workspace_id)
        if user_acl is not None:
            stmt = stmt.join(CleanItem, CleanItem.id == DecisionCandidate.clean_item_id).where(
                sql_acl_predicate(user_acl, CleanItem, db=db)
            )
        if extraction_status:
            stmt = stmt.where(DecisionCandidate.extraction_status == extraction_status.strip())
        stmt = stmt.order_by(DecisionCandidate.created_at.desc()).offset(offset).limit(limit)
        return list(db.scalars(stmt).all())

    @staticmethod
    def get_candidate(
        db: Session,
        *,
        workspace_id: str,
        candidate_id: str,
        user_acl: AclUserContext | None = None,
    ) -> DecisionCandidate:
        row = db.scalar(
            select(DecisionCandidate).where(
                DecisionCandidate.id == candidate_id,
                DecisionCandidate.workspace_id == workspace_id,
            )
        )
        if row is None:
            raise ExtractionNotFoundError(
                f"DecisionCandidate '{candidate_id}' not found in workspace '{workspace_id}'"
            )
        if user_acl is not None:
            clean = db.get(CleanItem, row.clean_item_id)
            if clean is not None and not can_view_evidence(
                user_acl, clean.acl_scope or clean.access_scope, workspace_id=workspace_id
            ):
                raise ExtractionNotFoundError(
                    f"DecisionCandidate '{candidate_id}' not found in workspace '{workspace_id}'"
                )
        return row


__all__ = [
    "ExtractionEligibilityError",
    "ExtractionNotFoundError",
    "ExtractorCredentialsError",
    "ExtractorOutputError",
    "ExtractorProviderError",
    "ExtractorService",
]
