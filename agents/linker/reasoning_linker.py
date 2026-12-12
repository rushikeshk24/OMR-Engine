"""Reasoning Linker Agent: clustering, supersession, conflict detection, and graph hints."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from typing import Any

from agents.acl import normalize_acl_scope
from agents.linker.schemas import (
    CandidateCluster,
    CandidateInput,
    DecisionStatusType,
    LinkerConfig,
    LinkingResult,
    RelationshipProposal,
)
from agents.linker.similarity import (
    build_idf,
    compute_similarity,
    effective_timestamp,
    extract_entities,
    extract_rejected_options,
    extract_selected_options,
    has_conflict_cue,
    has_supersession_cue,
)


def _dedupe_strings(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        s = item.strip()
        if s and s.lower() not in seen:
            seen.add(s.lower())
            out.append(s)
    return out


def _dedupe_options(options: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_name: dict[str, dict[str, Any]] = {}
    for opt in options:
        name = str(opt.get("name") or "").strip()
        if not name:
            continue
        key = name.lower()
        existing = by_name.get(key)
        if existing is None:
            by_name[key] = {
                "name": name,
                "selected": bool(opt.get("selected", False)),
                "rejected_because": opt.get("rejected_because"),
            }
        else:
            if opt.get("selected"):
                existing["selected"] = True
            if not existing.get("rejected_because") and opt.get("rejected_because"):
                existing["rejected_because"] = opt["rejected_because"]
    return list(by_name.values())


def _dedupe_evidence(items: list[dict[str, Any]], candidate: CandidateInput | None = None) -> list[dict[str, Any]]:
    seen: set[tuple[Any, ...]] = set()
    merged: list[dict[str, Any]] = []
    for raw_ev in items:
        ev = dict(raw_ev)
        if candidate is not None:
            ev.setdefault("candidate_id", candidate.id)
            ev.setdefault("source", candidate.source)
            ev.setdefault("source_id", candidate.source_id)
            if candidate.channel_or_subject and not ev.get("channel_or_subject"):
                ev["channel_or_subject"] = candidate.channel_or_subject
            if "span" not in ev and ev.get("raw_start") is not None and ev.get("raw_end") is not None:
                ev["span"] = [ev["raw_start"], ev["raw_end"]]
            ev["access_scope"] = normalize_acl_scope(
                ev.get("access_scope") if ev.get("access_scope") is not None else candidate.acl_scope
            )
        elif ev.get("access_scope") is not None:
            ev["access_scope"] = normalize_acl_scope(ev.get("access_scope"))
        key = (
            ev.get("source"),
            ev.get("source_id"),
            ev.get("raw_start"),
            ev.get("raw_end"),
            ev.get("quote"),
        )
        if key in seen:
            continue
        seen.add(key)
        merged.append(ev)
    return merged


def _cluster_key_for(candidate_ids: list[str]) -> str:
    digest = hashlib.sha256(",".join(sorted(candidate_ids)).encode("utf-8")).hexdigest()[:24]
    return f"cluster_{digest}"


def _format_decided_at(candidate: CandidateInput) -> str:
    if candidate.decided_at:
        return candidate.decided_at[:32]
    return effective_timestamp(candidate).date().isoformat()


class ReasoningLinkerAgent:
    """Clusters related DecisionCandidates, detects supersessions/conflicts, and flags uncertainty."""

    def __init__(self, config: LinkerConfig | None = None) -> None:
        self.config = config or LinkerConfig()

    def _classify_pair(
        self,
        earlier: CandidateInput,
        later: CandidateInput,
        *,
        idf: dict[str, float],
    ) -> RelationshipProposal | None:
        bd = compute_similarity(earlier, later, idf=idf, config=self.config)
        sel_e = extract_selected_options(earlier)
        sel_l = extract_selected_options(later)
        rej_l = extract_rejected_options(later)

        same_selected = bool(sel_e and sel_l and (sel_e == sel_l or (sel_e & sel_l)))
        disjoint_selected = bool(sel_e and sel_l and not (sel_e & sel_l))

        later_supersedes = has_supersession_cue(later)
        conflict_cue = has_conflict_cue(earlier) or has_conflict_cue(later)

        shared_topic_or_entity = (
            bd.entity_overlap >= self.config.supersession_min_entity_overlap
            or bd.semantic_similarity >= 0.35
            or bd.title_rationale_similarity >= 0.30
        )

        evidence_pair = _dedupe_evidence(list(earlier.evidence), earlier) + _dedupe_evidence(
            list(later.evidence), later
        )

        # 1. Explicit supersession: later confirmed candidate reverses/replaces earlier candidate
        if shared_topic_or_entity and (
            later_supersedes
            or (disjoint_selected and bool(sel_e & rej_l) and not conflict_cue)
        ):
            if bd.composite_score >= self.config.related_threshold or bd.entity_overlap >= self.config.supersession_min_entity_overlap:
                conf = round(min(0.98, max(0.75, bd.composite_score + 0.25)), 4)
                return RelationshipProposal(
                    source_candidate_id=later.id,
                    target_candidate_id=earlier.id,
                    relationship_type="supersedes",
                    confidence=conf,
                    detection_reason=(
                        f"Later candidate '{later.title}' supersedes '{earlier.title}' "
                        f"(shared entities={bd.shared_entities}, disjoint_options={disjoint_selected})."
                    ),
                    evidence=evidence_pair,
                    shared_entities=bd.shared_entities,
                    score_breakdown=bd.__dict__,
                    graph_hint={
                        "neo4j_rel": "SUPERSEDES",
                        "from_candidate_id": later.id,
                        "to_candidate_id": earlier.id,
                    },
                )

        # 2. Conflict / unresolved contradiction -> disputed
        if shared_topic_or_entity and (
            conflict_cue
            or (
                disjoint_selected
                and (
                    bd.non_entity_topic_similarity >= 0.22
                    or bd.semantic_similarity >= 0.35
                )
            )
        ):
            conf = round(min(0.95, max(0.70, bd.composite_score + 0.20)), 4)
            return RelationshipProposal(
                source_candidate_id=earlier.id,
                target_candidate_id=later.id,
                relationship_type="conflicts_with",
                confidence=conf,
                detection_reason=(
                    f"Conflicting or disputed positions between '{earlier.title}' and '{later.title}' "
                    f"(conflict_cue={conflict_cue}, disjoint_selected={disjoint_selected})."
                ),
                evidence=evidence_pair,
                shared_entities=bd.shared_entities,
                score_breakdown=bd.__dict__,
                graph_hint={
                    "neo4j_rel": "CONFLICTS_WITH",
                    "from_candidate_id": earlier.id,
                    "to_candidate_id": later.id,
                },
            )

        # 3. Same entity, different decision guard:
        # High entity overlap alone MUST NOT cause duplicate merge or uncertain merge
        # when non-entity topic/title rationale similarity shows unrelated actions/subjects.
        distinct_decision_same_entity = (
            bd.entity_overlap > 0.0
            and not same_selected
            and bd.non_entity_topic_similarity < self.config.min_action_similarity_for_merge
            and bd.title_rationale_similarity < self.config.min_action_similarity_for_merge
        )

        # 4. Duplicate merge (strictly high-confidence & compatible subject/option)
        can_merge_duplicate = (
            not distinct_decision_same_entity
            and not disjoint_selected
            and bd.composite_score >= self.config.duplicate_merge_threshold
            and (
                bd.title_rationale_similarity >= self.config.min_action_similarity_for_merge
                or bd.non_entity_topic_similarity >= self.config.min_action_similarity_for_merge
                or same_selected
            )
        )
        if can_merge_duplicate:
            return RelationshipProposal(
                source_candidate_id=earlier.id,
                target_candidate_id=later.id,
                relationship_type="duplicate_merge",
                confidence=bd.composite_score,
                detection_reason=(
                    f"High semantic/entity/rationale match ({bd.composite_score:.2f}) within time window; "
                    f"safe duplicate merge across sources."
                ),
                evidence=evidence_pair,
                shared_entities=bd.shared_entities,
                score_breakdown=bd.__dict__,
                graph_hint={
                    "neo4j_rel": "SUPPORTED_BY",
                    "merged_cluster": True,
                },
            )

        # 5. Uncertain relationship: do NOT merge automatically; route to review queue
        if (
            not distinct_decision_same_entity
            and not disjoint_selected
            and self.config.uncertain_lower_threshold <= bd.composite_score < self.config.duplicate_merge_threshold
            and (bd.entity_overlap >= 0.20 or bd.semantic_similarity >= 0.30)
        ):
            return RelationshipProposal(
                source_candidate_id=earlier.id,
                target_candidate_id=later.id,
                relationship_type="uncertain_merge",
                confidence=bd.composite_score,
                detection_reason=(
                    f"Borderline similarity ({bd.composite_score:.2f}); withheld auto-merge and routed to review queue."
                ),
                evidence=evidence_pair,
                shared_entities=bd.shared_entities,
                score_breakdown=bd.__dict__,
                graph_hint={
                    "neo4j_rel": "DEPENDS_ON",
                    "uncertain": True,
                },
            )

        # 6. Related decisions (including same entity but distinct decision!)
        if bd.entity_overlap > 0.0 and (
            bd.composite_score >= self.config.related_threshold
            or distinct_decision_same_entity
            or len(bd.shared_entities) >= 1
        ):
            reason = (
                f"Same shared entity {bd.shared_entities} but distinct decision scope; kept separate."
                if distinct_decision_same_entity
                else f"Related topic/entities ({bd.shared_entities}, score={bd.composite_score:.2f})."
            )
            rel_conf = round(max(bd.composite_score, bd.entity_overlap * 0.8), 4)
            return RelationshipProposal(
                source_candidate_id=earlier.id,
                target_candidate_id=later.id,
                relationship_type="related",
                confidence=rel_conf,
                detection_reason=reason,
                evidence=evidence_pair,
                shared_entities=bd.shared_entities,
                score_breakdown=bd.__dict__,
                graph_hint={
                    "neo4j_rel": "DEPENDS_ON",
                    "shared_entities": bd.shared_entities,
                },
            )

        return None

    def link(self, candidates: list[CandidateInput]) -> LinkingResult:
        """Cluster candidates, detect relationships/status transitions, and build graph hints."""
        if not candidates:
            return LinkingResult(
                linker_version=self.config.linker_version,
                clusters=[],
                relationships=[],
                graph_ready_edges=[],
            )

        ordered = sorted(
            candidates,
            key=lambda c: (effective_timestamp(c), c.created_at, c.id),
        )
        by_id = {c.id: c for c in ordered}
        idf = build_idf(ordered)

        relationships: list[RelationshipProposal] = []
        adj_merge: dict[str, set[str]] = defaultdict(set)
        blocked_merge_pairs: set[tuple[str, str]] = set()

        for i in range(len(ordered)):
            for j in range(i + 1, len(ordered)):
                earlier = ordered[i]
                later = ordered[j]
                prop = self._classify_pair(earlier, later, idf=idf)
                if prop is None:
                    continue
                relationships.append(prop)
                pair_key = (min(earlier.id, later.id), max(earlier.id, later.id))
                if prop.relationship_type == "duplicate_merge":
                    adj_merge[earlier.id].add(later.id)
                    adj_merge[later.id].add(earlier.id)
                elif prop.relationship_type in {"supersedes", "conflicts_with", "uncertain_merge"}:
                    blocked_merge_pairs.add(pair_key)

        # Build safe connected components for duplicate_merge without pulling blocked pairs together
        visited: set[str] = set()
        raw_groups: list[list[str]] = []

        for cand in ordered:
            if cand.id in visited:
                continue
            component: list[str] = [cand.id]
            visited.add(cand.id)
            queue = list(sorted(adj_merge.get(cand.id, set())))
            while queue:
                nxt = queue.pop(0)
                if nxt in visited:
                    continue
                if any((min(nxt, existing), max(nxt, existing)) in blocked_merge_pairs for existing in component):
                    continue
                visited.add(nxt)
                component.append(nxt)
                for nbr in sorted(adj_merge.get(nxt, set())):
                    if nbr not in visited:
                        queue.append(nbr)
            raw_groups.append(sorted(component, key=lambda cid: (effective_timestamp(by_id[cid]), cid)))

        # Assemble clusters cleanly preserving all evidence & provenance
        clusters: list[CandidateCluster] = []
        cand_to_cluster_key: dict[str, str] = {}

        for grp in raw_groups:
            members = [by_id[cid] for cid in grp]
            primary = max(members, key=lambda m: (len(m.rationale), len(m.options_considered), m.confidence, effective_timestamp(m)))
            latest = members[-1]
            c_key = _cluster_key_for(grp)
            for cid in grp:
                cand_to_cluster_key[cid] = c_key

            all_evidence: list[dict[str, Any]] = []
            for m in members:
                all_evidence.extend(_dedupe_evidence(list(m.evidence), m))
            merged_evidence = _dedupe_evidence(all_evidence)

            merged_rationale = _dedupe_strings(
                [r for m in members for r in m.rationale]
            )
            merged_options = _dedupe_options(
                [opt for m in members for opt in m.options_considered]
            )
            merged_decided_by = _dedupe_strings(
                [p for m in members for p in m.decided_by]
            )
            tags = _dedupe_strings([e for m in members for e in extract_entities(m)])[:12]

            summary_parts = _dedupe_strings([m.summary for m in members if m.summary])
            merged_summary = summary_parts[0] if len(summary_parts) == 1 else " ".join(summary_parts[:2])

            conf_avg = sum(m.confidence for m in members) / len(members)
            if len(members) > 1:
                conf_avg = min(0.99, conf_avg + 0.04)

            history = [
                {
                    "id": f"hist_{m.id[:12]}",
                    "timestamp": _format_decided_at(m),
                    "actor": (m.decided_by[0] if m.decided_by else m.author) or "OrgMind Linker",
                    "action": "extracted" if m.id == members[0].id else "corroborated",
                    "details": f"Source {m.source}:{m.source_id} — {m.title}",
                }
                for m in members
            ]

            initial_status: DecisionStatusType = "active"
            if any(m.decision_status == "disputed" or has_conflict_cue(m) for m in members):
                initial_status = "disputed"
            elif any(m.decision_status == "superseded" for m in members):
                initial_status = "superseded"

            clean_sig = hashlib.sha256(
                json.dumps(
                    sorted((m.id, m.clean_hash, m.confidence) for m in members),
                    sort_keys=True,
                ).encode("utf-8")
            ).hexdigest()

            cluster = CandidateCluster(
                cluster_key=c_key,
                primary_candidate_id=primary.id,
                candidate_ids=grp,
                merged_title=primary.title,
                merged_summary=merged_summary,
                merged_rationale=merged_rationale,
                merged_options_considered=merged_options,
                merged_decided_by=merged_decided_by,
                decided_at=_format_decided_at(latest),
                status=initial_status,
                confidence=round(conf_avg, 4),
                tags=tags,
                merged_evidence=merged_evidence,
                history=history,
                dependencies=[],
                clean_hash_signature=clean_sig,
                primary_source=primary.source,
                primary_source_label=primary.channel_or_subject or primary.source_id,
            )
            if cluster.confidence < self.config.low_confidence_review_threshold:
                cluster.needs_review = True
                cluster.review_reasons.append(
                    f"Low extraction confidence ({cluster.confidence:.2f} < {self.config.low_confidence_review_threshold:.2f})."
                )
            if cluster.status == "disputed":
                cluster.needs_review = True
                cluster.review_reasons.append("Candidate contains disputed or unresolved conflict signals.")

            clusters.append(cluster)

        cluster_by_key = {c.cluster_key: c for c in clusters}

        # Apply inter-cluster supersession, conflict, uncertain merge, and related links
        seen_deps: set[tuple[str, str, str]] = set()
        for prop in relationships:
            src_ck = cand_to_cluster_key[prop.source_candidate_id]
            tgt_ck = cand_to_cluster_key[prop.target_candidate_id]
            if src_ck == tgt_ck:
                continue
            src_cl = cluster_by_key[src_ck]
            tgt_cl = cluster_by_key[tgt_ck]

            if prop.relationship_type == "supersedes":
                tgt_cl.status = "superseded"
                tgt_cl.superseded_by_cluster_key = src_cl.cluster_key
                if tgt_cl.cluster_key not in src_cl.supersedes_cluster_keys:
                    src_cl.supersedes_cluster_keys.append(tgt_cl.cluster_key)
                tgt_cl.history.append(
                    {
                        "id": f"sup_{src_cl.cluster_key[-8:]}",
                        "timestamp": src_cl.decided_at,
                        "actor": src_cl.merged_decided_by[0] if src_cl.merged_decided_by else "OrgMind Linker",
                        "action": "superseded",
                        "details": f"Superseded by '{src_cl.merged_title}'.",
                    }
                )
                dep_key = (src_cl.cluster_key, tgt_cl.cluster_key, "SUPERSEDES")
                if dep_key not in seen_deps:
                    seen_deps.add(dep_key)
                    src_cl.dependencies.append(
                        {
                            "id": tgt_cl.cluster_key,
                            "title": tgt_cl.merged_title,
                            "relation": "SUPERSEDES",
                            "status": tgt_cl.status,
                        }
                    )
            elif prop.relationship_type == "conflicts_with":
                for cl, other in ((src_cl, tgt_cl), (tgt_cl, src_cl)):
                    if cl.status != "superseded":
                        cl.status = "disputed"
                    cl.needs_review = True
                    if other.cluster_key not in cl.conflicts_with_cluster_keys:
                        cl.conflicts_with_cluster_keys.append(other.cluster_key)
                    msg = f"Conflicts with decision '{other.merged_title}'."
                    if msg not in cl.review_reasons:
                        cl.review_reasons.append(msg)
                    cl.history.append(
                        {
                            "id": f"conf_{other.cluster_key[-8:]}",
                            "timestamp": other.decided_at,
                            "actor": "OrgMind Linker",
                            "action": "conflict_detected",
                            "details": prop.detection_reason,
                        }
                    )
            elif prop.relationship_type == "uncertain_merge":
                for cl, other in ((src_cl, tgt_cl), (tgt_cl, src_cl)):
                    cl.needs_review = True
                    msg = f"Uncertain merge candidate with '{other.merged_title}' ({prop.confidence:.2f})."
                    if msg not in cl.review_reasons:
                        cl.review_reasons.append(msg)
            elif prop.relationship_type == "related":
                dep_key = (src_cl.cluster_key, tgt_cl.cluster_key, "DEPENDS_ON")
                if dep_key not in seen_deps:
                    seen_deps.add(dep_key)
                    src_cl.dependencies.append(
                        {
                            "id": tgt_cl.cluster_key,
                            "title": tgt_cl.merged_title,
                            "relation": "DEPENDS_ON",
                            "status": tgt_cl.status,
                        }
                    )

        # Build graph-ready structured edges (does NOT write to Neo4j yet)
        graph_ready_edges: list[dict[str, Any]] = []
        for cl in clusters:
            for person in cl.merged_decided_by:
                graph_ready_edges.append(
                    {
                        "from_label": "Person",
                        "from_key": person,
                        "relation": "MADE",
                        "to_label": "Decision",
                        "to_key": cl.cluster_key,
                    }
                )
            for topic in cl.tags:
                graph_ready_edges.append(
                    {
                        "from_label": "Decision",
                        "from_key": cl.cluster_key,
                        "relation": "ABOUT",
                        "to_label": "Topic",
                        "to_key": topic,
                    }
                )
            for opt in cl.merged_options_considered:
                if opt.get("selected") is False or opt.get("rejected_because"):
                    graph_ready_edges.append(
                        {
                            "from_label": "Decision",
                            "from_key": cl.cluster_key,
                            "relation": "REJECTED",
                            "to_label": "Option",
                            "to_key": opt["name"],
                            "properties": {"rejected_because": opt.get("rejected_because")},
                        }
                    )
            for ev in cl.merged_evidence:
                src_label = "Document" if ev.get("source") == "drive" else "Message"
                graph_ready_edges.append(
                    {
                        "from_label": "Decision",
                        "from_key": cl.cluster_key,
                        "relation": "SUPPORTED_BY",
                        "to_label": src_label,
                        "to_key": str(ev.get("source_id") or ""),
                    }
                )
            for sup_ck in cl.supersedes_cluster_keys:
                graph_ready_edges.append(
                    {
                        "from_label": "Decision",
                        "from_key": cl.cluster_key,
                        "relation": "SUPERSEDES",
                        "to_label": "Decision",
                        "to_key": sup_ck,
                    }
                )

        return LinkingResult(
            linker_version=self.config.linker_version,
            clusters=clusters,
            relationships=relationships,
            graph_ready_edges=graph_ready_edges,
        )


__all__ = [
    "CandidateCluster",
    "CandidateInput",
    "LinkerConfig",
    "LinkingResult",
    "ReasoningLinkerAgent",
    "RelationshipProposal",
]
