"""Workspace-isolated Neo4j Cypher retriever driven by QueryRoutingPlan."""

from __future__ import annotations

import re
from typing import Any

from agents.acl import AclUserContext, build_cypher_acl_clause, can_view_evidence
from agents.graph_builder.neo4j_client import Neo4jGraphRepository
from agents.query_router.schemas import QueryRoutingPlan
from agents.retrieval.config import RetrievalConfig
from agents.retrieval.schemas import (
    GraphDecisionEvidence,
    GraphDecisionRecord,
    GraphRetrievalResult,
)

_SEARCH_STOPWORDS = frozenset(
    {
        "why",
        "what",
        "who",
        "when",
        "how",
        "which",
        "did",
        "does",
        "was",
        "were",
        "are",
        "the",
        "for",
        "and",
        "with",
        "about",
        "over",
        "from",
        "into",
        "this",
        "that",
        "select",
        "selected",
        "choose",
        "chose",
        "approved",
        "decision",
        "decisions",
        "change",
        "breaks",
    }
)


def _search_terms(plan: QueryRoutingPlan) -> list[str]:
    terms: list[str] = [e.strip().lower() for e in plan.entities if e.strip()]
    for tok in re.findall(r"[a-z0-9][a-z0-9_-]*", plan.normalized_query.lower()):
        if len(tok) >= 3 and tok not in _SEARCH_STOPWORDS and tok not in terms:
            terms.append(tok)
    return terms[:10]


class WorkspaceGraphRetriever:
    """Executes parameterized, workspace-scoped Neo4j graph queries based on QueryRoutingPlan."""

    def __init__(
        self,
        *,
        repository: Neo4jGraphRepository,
        config: RetrievalConfig | None = None,
    ) -> None:
        self.repository = repository
        self.config = config or RetrievalConfig()

    def retrieve(
        self,
        *,
        workspace_id: str,
        plan: QueryRoutingPlan,
        user_acl: AclUserContext | None = None,
    ) -> GraphRetrievalResult:
        terms = _search_terms(plan)
        decision_ids = list(plan.decision_ids)
        depth = max(
            1, min(4, plan.reasoning_requirements.traversal_depth or self.config.default_traversal_depth)
        )
        limit = self.config.max_graph_decisions
        executed: list[str] = []
        acl_clause = ""
        acl_params: dict[str, Any] = {}
        dec_acl_filter = ""
        if user_acl is not None:
            acl_clause, acl_params = build_cypher_acl_clause(user_acl, node_var="src")
            dec_acl_filter = (
                " AND (NOT EXISTS { MATCH (d)-[:SUPPORTED_BY]->() } OR EXISTS { "
                f"MATCH (d)-[:SUPPORTED_BY]->(src {{workspace_id: $workspace_id}}) WHERE {acl_clause}"
                " })"
            )

        def _query(tx: Any) -> list[GraphDecisionRecord]:
            # Step 1: Select candidate Decision IDs strictly inside workspace_id (+ ACL when provided)
            if decision_ids:
                cypher_match = (
                    "MATCH (d:Decision {workspace_id: $workspace_id}) "
                    "WHERE d.id IN $decision_ids" + dec_acl_filter + " "
                    "RETURN d.id AS id ORDER BY d.decided_at DESC LIMIT $limit"
                )
                executed.append(cypher_match)
                rows = list(
                    tx.run(
                        cypher_match,
                        workspace_id=workspace_id,
                        decision_ids=decision_ids,
                        limit=limit,
                        **acl_params,
                    )
                )
                matched_ids = [r["id"] for r in rows]
            else:
                cypher_match = (
                    "MATCH (d:Decision {workspace_id: $workspace_id}) "
                    "OPTIONAL MATCH (d)-[:ABOUT]->(e {workspace_id: $workspace_id}) "
                    "OPTIONAL MATCH (d)-[:REJECTED]->(o:Option {workspace_id: $workspace_id}) "
                    "OPTIONAL MATCH (p:Person {workspace_id: $workspace_id})-[:MADE]->(d) "
                    "WITH d, "
                    "toLower(coalesce(d.title,'') + ' ' + coalesce(d.summary,'') + ' ' + "
                    "coalesce(e.name,'') + ' ' + coalesce(o.name,'') + ' ' + coalesce(p.name,'')) AS hay "
                    "WHERE (size($terms) = 0 OR any(term IN $terms WHERE hay CONTAINS term))"
                    + dec_acl_filter
                    + " RETURN DISTINCT d.id AS id ORDER BY id LIMIT $limit"
                )
                executed.append(cypher_match)
                rows = list(
                    tx.run(
                        cypher_match,
                        workspace_id=workspace_id,
                        terms=terms,
                        limit=limit,
                        **acl_params,
                    )
                )
                matched_ids = [r["id"] for r in rows]

            if not matched_ids:
                return []

            # Step 2: Hydrate Decisions + workspace-scoped & ACL-filtered neighbors
            sup_acl_where = f" WHERE {acl_clause}" if acl_clause else ""
            cypher_hydrate = (
                "MATCH (d:Decision {workspace_id: $workspace_id}) "
                "WHERE d.id IN $matched_ids "
                "OPTIONAL MATCH (p:Person {workspace_id: $workspace_id})-[:MADE]->(d) "
                "OPTIONAL MATCH (p)-[:MEMBER_OF]->(t:Team {workspace_id: $workspace_id}) "
                "OPTIONAL MATCH (d)-[:ABOUT]->(ent {workspace_id: $workspace_id}) "
                "OPTIONAL MATCH (d)-[rej:REJECTED]->(opt:Option {workspace_id: $workspace_id}) "
                f"OPTIONAL MATCH (d)-[sup:SUPPORTED_BY]->(src {{workspace_id: $workspace_id}}){sup_acl_where} "
                "OPTIONAL MATCH (d)-[c_rel:CONFLICTS_WITH]-(conf:Decision {workspace_id: $workspace_id}) "
                "RETURN d, "
                "collect(DISTINCT p.name) AS people, "
                "collect(DISTINCT t.name) AS teams, "
                "collect(DISTINCT {labels: labels(ent), name: ent.name}) AS about_entities, "
                "collect(DISTINCT {name: opt.name, rejected_because: rej.rejected_because}) AS rejected_opts, "
                "collect(DISTINCT {source: src.source, source_id: src.source_id, author: src.author, "
                "channel_or_subject: src.channel_or_subject, url: src.url, timestamp: coalesce(sup.timestamp, src.timestamp), "
                "claim: sup.claim, clean_start: sup.clean_start, clean_end: sup.clean_end, "
                "raw_start: sup.raw_start, raw_end: sup.raw_end, "
                "access_scope: {visibility: coalesce(src.visibility, 'org'), person_ids: coalesce(src.person_ids, []), group_ids: coalesce(src.group_ids, [])}}) AS evidence_refs, "
                "collect(DISTINCT {decision_id: conf.id, title: conf.title, status: conf.status, "
                "reason: c_rel.detection_reason}) AS conflicts"
            )
            executed.append(cypher_hydrate)
            hydrated_rows = list(
                tx.run(
                    cypher_hydrate,
                    workspace_id=workspace_id,
                    matched_ids=matched_ids,
                    **acl_params,
                )
            )

            records_by_id: dict[str, GraphDecisionRecord] = {}
            for rec in hydrated_rows:
                d_node = dict(rec["d"])
                did = str(d_node.get("id"))
                vendors: list[str] = []
                projects: list[str] = []
                features: list[str] = []
                topics: list[str] = []
                for ent in rec["about_entities"] or []:
                    name = (ent or {}).get("name")
                    lbls = set((ent or {}).get("labels") or [])
                    if not name:
                        continue
                    if "Vendor" in lbls:
                        vendors.append(name)
                    elif "Project" in lbls:
                        projects.append(name)
                    elif "Feature" in lbls:
                        features.append(name)
                    else:
                        topics.append(name)

                rejected = [
                    r for r in (rec["rejected_opts"] or []) if r and r.get("name")
                ]
                raw_ev_rows = [
                    GraphDecisionEvidence(**ev)
                    for ev in (rec["evidence_refs"] or [])
                    if ev and ev.get("source") and ev.get("source_id")
                ]
                if user_acl is not None:
                    ev_refs = [
                        ev
                        for ev in raw_ev_rows
                        if can_view_evidence(user_acl, ev.access_scope, workspace_id=workspace_id)
                    ]
                    if raw_ev_rows and not ev_refs:
                        continue
                else:
                    ev_refs = raw_ev_rows
                conflicts = [
                    c for c in (rec["conflicts"] or []) if c and c.get("decision_id")
                ]

                records_by_id[did] = GraphDecisionRecord(
                    decision_id=did,
                    title=str(d_node.get("title") or ""),
                    summary=str(d_node.get("summary") or ""),
                    status=str(d_node.get("status") or "active"),
                    confidence=float(d_node.get("confidence") or 0.0),
                    decided_at=str(d_node.get("decided_at") or ""),
                    decided_by=sorted({p for p in (rec["people"] or []) if p}),
                    teams=sorted({t for t in (rec["teams"] or []) if t}),
                    selected_options=sorted(set(vendors)),
                    rejected_options=rejected,
                    vendors=sorted(set(vendors)),
                    projects=sorted(set(projects)),
                    features=sorted(set(features)),
                    topics=sorted(set(topics)),
                    conflicts=conflicts,
                    evidence_refs=ev_refs,
                )

            # Step 3: Intent-specific dependency & supersession traversals (strictly workspace + ACL isolated)
            other_acl = (
                " AND (NOT EXISTS { MATCH (other)-[:SUPPORTED_BY]->() } OR EXISTS { "
                f"MATCH (other)-[:SUPPORTED_BY]->(src {{workspace_id: $workspace_id}}) WHERE {acl_clause}"
                " })"
                if acl_clause
                else ""
            )
            hist_acl = (
                " AND (NOT EXISTS { MATCH (hist)-[:SUPPORTED_BY]->() } OR EXISTS { "
                f"MATCH (hist)-[:SUPPORTED_BY]->(src {{workspace_id: $workspace_id}}) WHERE {acl_clause}"
                " })"
                if acl_clause
                else ""
            )
            if plan.intent == "impact" or plan.reasoning_requirements.needs_dependency_traversal:
                cypher_impact = (
                    f"MATCH (d:Decision {{workspace_id: $workspace_id}})-[rel:DEPENDS_ON|SUPERSEDES*1..{depth}]-(other:Decision {{workspace_id: $workspace_id}}) "
                    "WHERE d.id IN $matched_ids AND other.id <> d.id" + other_acl + " "
                    "RETURN DISTINCT d.id AS origin_id, other.id AS decision_id, other.title AS title, "
                    "other.status AS status, type(rel[-1]) AS relation"
                )
                executed.append(cypher_impact)
                for dep in tx.run(
                    cypher_impact, workspace_id=workspace_id, matched_ids=matched_ids, **acl_params
                ):
                    origin = records_by_id.get(dep["origin_id"])
                    if origin is not None:
                        origin.dependencies.append(
                            {
                                "decision_id": dep["decision_id"],
                                "title": dep["title"],
                                "status": dep["status"],
                                "relation": dep["relation"],
                            }
                        )
            else:
                cypher_deps = (
                    "MATCH (d:Decision {workspace_id: $workspace_id})-[rel:DEPENDS_ON|SUPERSEDES]-(other:Decision {workspace_id: $workspace_id}) "
                    "WHERE d.id IN $matched_ids AND other.id <> d.id" + other_acl + " "
                    "RETURN DISTINCT d.id AS origin_id, other.id AS decision_id, other.title AS title, "
                    "other.status AS status, other.decided_at AS decided_at, type(rel) AS relation "
                    "ORDER BY decided_at ASC"
                )
                executed.append(cypher_deps)
                for dep in tx.run(
                    cypher_deps, workspace_id=workspace_id, matched_ids=matched_ids, **acl_params
                ):
                    origin = records_by_id.get(dep["origin_id"])
                    if origin is None:
                        continue
                    item = {
                        "decision_id": dep["decision_id"],
                        "title": dep["title"],
                        "status": dep["status"],
                        "decided_at": dep["decided_at"],
                        "relation": dep["relation"],
                    }
                    if dep["relation"] == "SUPERSEDES":
                        origin.history_chain.append(item)
                    else:
                        origin.dependencies.append(item)

            if plan.intent == "history" or plan.reasoning_requirements.needs_timeline_chain:
                cypher_hist = (
                    f"MATCH (d:Decision {{workspace_id: $workspace_id}})-[:SUPERSEDES*1..{depth}]-(hist:Decision {{workspace_id: $workspace_id}}) "
                    "WHERE d.id IN $matched_ids AND hist.id <> d.id" + hist_acl + " "
                    "RETURN DISTINCT d.id AS origin_id, hist.id AS decision_id, hist.title AS title, "
                    "hist.status AS status, hist.decided_at AS decided_at "
                    "ORDER BY hist.decided_at ASC"
                )
                executed.append(cypher_hist)
                for hrow in tx.run(
                    cypher_hist, workspace_id=workspace_id, matched_ids=matched_ids, **acl_params
                ):
                    origin = records_by_id.get(hrow["origin_id"])
                    if origin is not None and not any(
                        existing.get("decision_id") == hrow["decision_id"]
                        for existing in origin.history_chain
                    ):
                        origin.history_chain.append(
                            {
                                "decision_id": hrow["decision_id"],
                                "title": hrow["title"],
                                "status": hrow["status"],
                                "decided_at": hrow["decided_at"],
                                "relation": "SUPERSEDES",
                            }
                        )

            return list(records_by_id.values())

        decisions = self.repository._run_with_retry(
            lambda session: session.execute_read(_query)
        )
        return GraphRetrievalResult(
            decisions=decisions,
            cypher_queries_executed=executed,
        )
