import sys
from pathlib import Path
from typing import Any

import structlog
from agents.acl import normalize_acl_scope
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.decision import Decision, DecisionCandidate, DecisionLink, ReviewQueueItem
from app.models.governance import AuditLog
from app.models.workspace import Workspace
from app.schemas.linking import LinkingRunSummary
from app.security.acl import (
    AclUserContext,
    can_view_decision,
    load_clean_acl_map,
)

logger = structlog.get_logger(__name__)


def _ensure_agents_importable() -> None:
    try:
        import agents.linker  # noqa: F401
    except ModuleNotFoundError:
        repo_root = Path(__file__).resolve().parents[3]
        if str(repo_root) not in sys.path:
            sys.path.insert(0, str(repo_root))


_ensure_agents_importable()

from agents.linker import CandidateInput, LinkerConfig, ReasoningLinkerAgent  # noqa: E402


class LinkingNotFoundError(LookupError):
    """Raised when a workspace, Decision, DecisionLink, or ReviewQueueItem cannot be found."""


class LinkerService:
    """Clusters extracted DecisionCandidates into canonical Decisions, DecisionLinks, and review items."""

    @staticmethod
    def _build_agent(
        *,
        linker_version: str | None = None,
        duplicate_merge_threshold: float | None = None,
        uncertain_lower_threshold: float | None = None,
        related_threshold: float | None = None,
        time_window_days: int | None = None,
    ) -> ReasoningLinkerAgent:
        settings = get_settings()
        cfg = LinkerConfig(
            linker_version=linker_version or settings.linker_version,
            duplicate_merge_threshold=(
                duplicate_merge_threshold
                if duplicate_merge_threshold is not None
                else settings.linker_duplicate_threshold
            ),
            uncertain_lower_threshold=(
                uncertain_lower_threshold
                if uncertain_lower_threshold is not None
                else settings.linker_uncertain_threshold
            ),
            related_threshold=(
                related_threshold
                if related_threshold is not None
                else settings.linker_related_threshold
            ),
            time_window_days=(
                time_window_days
                if time_window_days is not None
                else settings.linker_time_window_days
            ),
            low_confidence_review_threshold=settings.linker_low_confidence_threshold,
        )
        return ReasoningLinkerAgent(config=cfg)

    @staticmethod
    def _to_candidate_input(row: DecisionCandidate) -> CandidateInput:
        return CandidateInput(
            id=row.id,
            workspace_id=row.workspace_id,
            title=row.title or "",
            summary=row.summary or "",
            rationale=list(row.rationale or []),
            options_considered=list(row.options_considered or []),
            decided_by=list(row.decided_by or []),
            decided_at=row.decided_at,
            decision_status=row.decision_status,
            confidence=row.confidence,
            evidence=list(row.evidence or []),
            source=row.source,
            source_id=row.source_id,
            channel_or_subject=row.channel_or_subject,
            author=row.author,
            url=row.url,
            source_timestamp=row.source_timestamp.isoformat() if row.source_timestamp else None,
            raw_item_id=row.raw_item_id,
            clean_item_id=row.clean_item_id,
            clean_hash=row.clean_hash,
            created_at=row.created_at.isoformat(),
            acl_scope=normalize_acl_scope(row.acl_scope),
        )

    @classmethod
    def link_workspace(
        cls,
        db: Session,
        *,
        workspace_id: str,
        candidate_ids: list[str] | None = None,
        force: bool = False,
        linker_version: str | None = None,
        duplicate_merge_threshold: float | None = None,
        uncertain_lower_threshold: float | None = None,
        related_threshold: float | None = None,
        time_window_days: int | None = None,
        actor_user_id: str | None = None,
    ) -> LinkingRunSummary:
        """Link extracted DecisionCandidates idempotently inside `workspace_id`."""
        workspace = db.get(Workspace, workspace_id)
        if workspace is None:
            raise LinkingNotFoundError(f"Workspace '{workspace_id}' not found")

        stmt = select(DecisionCandidate).where(
            DecisionCandidate.workspace_id == workspace_id,
            DecisionCandidate.extraction_status == "extracted",
            DecisionCandidate.title.is_not(None),
        )
        if candidate_ids:
            stmt = stmt.where(DecisionCandidate.id.in_(candidate_ids))
        stmt = stmt.order_by(DecisionCandidate.created_at.asc())
        candidate_rows = list(db.scalars(stmt).all())

        agent = cls._build_agent(
            linker_version=linker_version,
            duplicate_merge_threshold=duplicate_merge_threshold,
            uncertain_lower_threshold=uncertain_lower_threshold,
            related_threshold=related_threshold,
            time_window_days=time_window_days,
        )
        inputs = [cls._to_candidate_input(r) for r in candidate_rows]
        result = agent.link(inputs)

        existing_decisions = list(
            db.scalars(
                select(Decision).where(
                    Decision.workspace_id == workspace_id,
                    Decision.cluster_key.is_not(None),
                )
            ).all()
        )
        decision_by_cluster: dict[str, Decision] = {
            d.cluster_key: d for d in existing_decisions if d.cluster_key
        }

        decisions_created = 0
        decisions_updated = 0
        decisions_skipped = 0
        cluster_key_to_decision_id: dict[str, str] = {}
        cand_to_decision_id: dict[str, str] = {}
        processed_decisions: list[tuple[Any, Decision, bool]] = []

        # Remove stale un-verified Decisions whose cluster membership changed (e.g. merged together)
        new_cluster_keys = {cl.cluster_key for cl in result.clusters}
        evaluated_cand_set = {c.id for c in inputs}
        for old_dec in existing_decisions:
            old_cids = set(old_dec.candidate_ids or [])
            if (
                old_dec.cluster_key
                and old_dec.cluster_key not in new_cluster_keys
                and old_cids
                and (old_cids <= evaluated_cand_set or bool(old_cids & evaluated_cand_set))
            ):
                db.delete(old_dec)
        db.flush()

        # Pass 1: Create or match Decision records so every cluster gets its Decision.id
        for cl in result.clusters:
            existing = decision_by_cluster.get(cl.cluster_key)
            if (
                existing is not None
                and not force
                and existing.clean_hash_signature == cl.clean_hash_signature
                and existing.linker_version == result.linker_version
                and existing.status == cl.status
            ):
                cluster_key_to_decision_id[cl.cluster_key] = existing.id
                for cid in cl.candidate_ids:
                    cand_to_decision_id[cid] = existing.id
                processed_decisions.append((cl, existing, False))
                continue

            if existing is not None:
                existing.title = cl.merged_title
                existing.summary = cl.merged_summary
                existing.rationale = cl.merged_rationale
                existing.options_considered = cl.merged_options_considered
                existing.decided_by = cl.merged_decided_by
                existing.decided_at = cl.decided_at
                existing.status = cl.status
                existing.confidence = cl.confidence
                existing.tags = cl.tags
                existing.evidence = cl.merged_evidence
                existing.history = cl.history
                existing.candidate_ids = cl.candidate_ids
                existing.linker_version = result.linker_version
                existing.clean_hash_signature = cl.clean_hash_signature
                db.flush()
                dec_row = existing
                decisions_updated += 1
                changed = True
            else:
                dec_row = Decision(
                    workspace_id=workspace_id,
                    title=cl.merged_title,
                    summary=cl.merged_summary,
                    rationale=cl.merged_rationale,
                    options_considered=cl.merged_options_considered,
                    decided_by=cl.merged_decided_by,
                    decided_at=cl.decided_at,
                    status=cl.status,
                    confidence=cl.confidence,
                    tags=cl.tags,
                    evidence=cl.merged_evidence,
                    dependencies=[],
                    history=cl.history,
                    cluster_key=cl.cluster_key,
                    linker_version=result.linker_version,
                    candidate_ids=cl.candidate_ids,
                    clean_hash_signature=cl.clean_hash_signature,
                )
                db.add(dec_row)
                db.flush()
                decisions_created += 1
                changed = True

            cluster_key_to_decision_id[cl.cluster_key] = dec_row.id
            for cid in cl.candidate_ids:
                cand_to_decision_id[cid] = dec_row.id
            processed_decisions.append((cl, dec_row, changed))

        # Pass 2: Resolve dependency target IDs from cluster_key -> Decision.id
        for cl, dec_row, was_changed in processed_decisions:
            resolved_deps = []
            for dep in cl.dependencies:
                dep_copy = dict(dep)
                target_id = cluster_key_to_decision_id.get(str(dep.get("id") or ""))
                if target_id:
                    dep_copy["id"] = target_id
                resolved_deps.append(dep_copy)

            if was_changed or dec_row.dependencies != resolved_deps:
                if not was_changed:
                    decisions_updated += 1
                dec_row.dependencies = resolved_deps
            else:
                decisions_skipped += 1

        db.flush()

        # Pass 3: Upsert DecisionLink rows and preserve Graph Builder payload
        links_created = 0
        links_updated = 0
        link_ids: list[str] = []

        for prop in result.relationships:
            src_dec_id = cand_to_decision_id.get(prop.source_candidate_id)
            tgt_dec_id = cand_to_decision_id.get(prop.target_candidate_id)
            graph_payload = {
                **prop.graph_hint,
                "source_decision_id": src_dec_id,
                "target_decision_id": tgt_dec_id,
                "shared_entities": prop.shared_entities,
            }
            existing_link = db.scalar(
                select(DecisionLink).where(
                    DecisionLink.workspace_id == workspace_id,
                    DecisionLink.source_candidate_id == prop.source_candidate_id,
                    DecisionLink.target_candidate_id == prop.target_candidate_id,
                    DecisionLink.relationship_type == prop.relationship_type,
                )
            )
            if existing_link is not None:
                needs_update = (
                    force
                    or existing_link.linker_version != result.linker_version
                    or existing_link.source_decision_id != src_dec_id
                    or existing_link.target_decision_id != tgt_dec_id
                    or abs(existing_link.confidence - prop.confidence) > 1e-6
                )
                if needs_update:
                    existing_link.source_decision_id = src_dec_id
                    existing_link.target_decision_id = tgt_dec_id
                    existing_link.confidence = prop.confidence
                    existing_link.evidence = prop.evidence
                    existing_link.detection_reason = prop.detection_reason
                    existing_link.score_breakdown = prop.score_breakdown
                    existing_link.graph_payload = graph_payload
                    existing_link.linker_version = result.linker_version
                    db.flush()
                    links_updated += 1
                link_ids.append(existing_link.id)
                continue

            link_row = DecisionLink(
                workspace_id=workspace_id,
                source_candidate_id=prop.source_candidate_id,
                target_candidate_id=prop.target_candidate_id,
                source_decision_id=src_dec_id,
                target_decision_id=tgt_dec_id,
                relationship_type=prop.relationship_type,
                confidence=prop.confidence,
                evidence=prop.evidence,
                detection_reason=prop.detection_reason,
                score_breakdown=prop.score_breakdown,
                graph_payload=graph_payload,
                linker_version=result.linker_version,
            )
            try:
                with db.begin_nested():
                    db.add(link_row)
                    db.flush()
                links_created += 1
                link_ids.append(link_row.id)
            except IntegrityError:
                after = db.scalar(
                    select(DecisionLink).where(
                        DecisionLink.workspace_id == workspace_id,
                        DecisionLink.source_candidate_id == prop.source_candidate_id,
                        DecisionLink.target_candidate_id == prop.target_candidate_id,
                        DecisionLink.relationship_type == prop.relationship_type,
                    )
                )
                if after is not None:
                    link_ids.append(after.id)

        # Pass 4: Route uncertain merges, conflicts, and low-confidence clusters to ReviewQueueItem
        review_queue_queued = 0
        for cl, dec_row, _ in processed_decisions:
            if not cl.needs_review:
                continue
            reason_text = "; ".join(cl.review_reasons) or "Flagged for human verification."
            existing_rq = db.scalar(
                select(ReviewQueueItem).where(
                    ReviewQueueItem.workspace_id == workspace_id,
                    ReviewQueueItem.decision_id == dec_row.id,
                    ReviewQueueItem.status == "pending",
                )
            )
            if existing_rq is not None:
                existing_rq.title = dec_row.title
                existing_rq.reason = reason_text
                existing_rq.confidence = dec_row.confidence
                existing_rq.source = cl.primary_source
                existing_rq.source_label = cl.primary_source_label
            else:
                resolved_rq = db.scalar(
                    select(ReviewQueueItem).where(
                        ReviewQueueItem.workspace_id == workspace_id,
                        ReviewQueueItem.decision_id == dec_row.id,
                        ReviewQueueItem.status.in_(["approved", "rejected"]),
                    )
                )
                if resolved_rq is not None and not force:
                    continue
                db.add(
                    ReviewQueueItem(
                        workspace_id=workspace_id,
                        decision_id=dec_row.id,
                        title=dec_row.title,
                        reason=reason_text,
                        source=cl.primary_source,
                        source_label=cl.primary_source_label,
                        confidence=dec_row.confidence,
                        status="pending",
                    )
                )
                review_queue_queued += 1

        db.add(
            AuditLog(
                workspace_id=workspace_id,
                actor_user_id=actor_user_id,
                action="linking.workspace_completed",
                resource_type="linking_batch",
                resource_id=None,
                details={
                    "linker_version": result.linker_version,
                    "candidates_evaluated": len(inputs),
                    "decisions_created": decisions_created,
                    "decisions_updated": decisions_updated,
                    "decisions_skipped": decisions_skipped,
                    "links_created": links_created,
                    "links_updated": links_updated,
                    "review_queue_queued": review_queue_queued,
                    "graph_ready_edge_count": len(result.graph_ready_edges),
                },
            )
        )
        db.commit()

        logger.info(
            "linking_workspace_completed",
            workspace_id=workspace_id,
            linker_version=result.linker_version,
            candidates_evaluated=len(inputs),
            decisions_created=decisions_created,
            decisions_updated=decisions_updated,
            decisions_skipped=decisions_skipped,
            links_created=links_created,
            review_queue_queued=review_queue_queued,
        )

        return LinkingRunSummary(
            workspace_id=workspace_id,
            linker_version=result.linker_version,
            candidates_evaluated=len(inputs),
            decisions_created=decisions_created,
            decisions_updated=decisions_updated,
            decisions_skipped=decisions_skipped,
            links_created=links_created,
            links_updated=links_updated,
            review_queue_queued=review_queue_queued,
            decision_ids=[dec.id for _, dec, _ in processed_decisions],
            link_ids=link_ids,
            graph_ready_edge_count=len(result.graph_ready_edges),
        )

    @staticmethod
    def list_links(
        db: Session,
        *,
        workspace_id: str,
        relationship_type: str | None = None,
        candidate_id: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[DecisionLink]:
        stmt = select(DecisionLink).where(DecisionLink.workspace_id == workspace_id)
        if relationship_type:
            stmt = stmt.where(DecisionLink.relationship_type == relationship_type.strip())
        if candidate_id:
            stmt = stmt.where(
                (DecisionLink.source_candidate_id == candidate_id)
                | (DecisionLink.target_candidate_id == candidate_id)
            )
        stmt = stmt.order_by(DecisionLink.created_at.desc()).offset(offset).limit(limit)
        return list(db.scalars(stmt).all())

    @staticmethod
    def list_decisions(
        db: Session,
        *,
        workspace_id: str,
        status_filter: str | None = None,
        tag: str | None = None,
        q: str | None = None,
        limit: int = 50,
        offset: int = 0,
        user_acl: AclUserContext | None = None,
    ) -> list[Decision]:
        stmt = select(Decision).where(Decision.workspace_id == workspace_id)
        if status_filter:
            stmt = stmt.where(Decision.status == status_filter.strip())
        if q:
            like = f"%{q.strip()}%"
            stmt = stmt.where(Decision.title.ilike(like) | Decision.summary.ilike(like))
        stmt = stmt.order_by(Decision.created_at.desc())
        rows = list(db.scalars(stmt).all())
        if tag:
            norm_tag = tag.strip().lower()
            rows = [r for r in rows if any(str(t).lower() == norm_tag for t in (r.tags or []))]
        if user_acl is not None and rows:
            src_ids = {
                str(ev.get("source_id") or "")
                for r in rows
                for ev in (r.evidence or [])
                if ev.get("source_id")
            }
            acl_map = load_clean_acl_map(db, workspace_id=workspace_id, source_ids=src_ids)
            rows = [
                r
                for r in rows
                if can_view_decision(user_acl, r.evidence, clean_acl_by_source=acl_map)
            ]
        return rows[offset : offset + limit]

    @staticmethod
    def get_decision(
        db: Session,
        *,
        workspace_id: str,
        decision_id: str,
        user_acl: AclUserContext | None = None,
    ) -> Decision:
        row = db.scalar(
            select(Decision).where(
                Decision.id == decision_id,
                Decision.workspace_id == workspace_id,
            )
        )
        if row is None:
            raise LinkingNotFoundError(
                f"Decision '{decision_id}' not found in workspace '{workspace_id}'"
            )
        if user_acl is not None:
            src_ids = {
                str(ev.get("source_id") or "")
                for ev in (row.evidence or [])
                if ev.get("source_id")
            }
            acl_map = load_clean_acl_map(db, workspace_id=workspace_id, source_ids=src_ids)
            if not can_view_decision(user_acl, row.evidence, clean_acl_by_source=acl_map):
                raise LinkingNotFoundError(
                    f"Decision '{decision_id}' not found in workspace '{workspace_id}'"
                )
        return row

    @staticmethod
    def patch_decision(
        db: Session,
        *,
        workspace_id: str,
        decision_id: str,
        actor_user_id: str | None = None,
        action: str | None = None,
        status_val: str | None = None,
        title: str | None = None,
        summary: str | None = None,
        rationale: list[str] | None = None,
    ) -> Decision:
        dec = LinkerService.get_decision(db, workspace_id=workspace_id, decision_id=decision_id)
        if title is not None:
            dec.title = title.strip()
        if summary is not None:
            dec.summary = summary
        if rationale is not None:
            dec.rationale = rationale
        if status_val is not None:
            dec.status = status_val

        if action in {"approve", "edit", "reject"}:
            rq_rows = list(
                db.scalars(
                    select(ReviewQueueItem).where(
                        ReviewQueueItem.workspace_id == workspace_id,
                        ReviewQueueItem.decision_id == dec.id,
                        ReviewQueueItem.status == "pending",
                    )
                ).all()
            )
            new_rq_status = "rejected" if action == "reject" else "approved"
            for rq in rq_rows:
                rq.status = new_rq_status
            if action == "approve" and dec.status == "disputed" and status_val is None:
                dec.status = "active"

        db.add(
            AuditLog(
                workspace_id=workspace_id,
                actor_user_id=actor_user_id,
                action=f"decision.{action or 'updated'}",
                resource_type="decision",
                resource_id=dec.id,
                details={"status": dec.status},
            )
        )
        db.commit()
        db.refresh(dec)
        return dec

    @staticmethod
    def list_review_queue(
        db: Session,
        *,
        workspace_id: str,
        status_filter: str | None = "pending",
        limit: int = 50,
        offset: int = 0,
    ) -> list[ReviewQueueItem]:
        stmt = select(ReviewQueueItem).where(ReviewQueueItem.workspace_id == workspace_id)
        if status_filter and status_filter != "all":
            stmt = stmt.where(ReviewQueueItem.status == status_filter.strip())
        stmt = stmt.order_by(ReviewQueueItem.created_at.desc()).offset(offset).limit(limit)
        return list(db.scalars(stmt).all())
