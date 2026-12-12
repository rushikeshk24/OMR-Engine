"""Workspace-isolated Neo4j Impact Analysis Agent."""

from __future__ import annotations

from typing import Any

from agents.acl import AclUserContext, build_cypher_acl_clause, can_view_evidence
from agents.graph_builder.neo4j_client import Neo4jGraphRepository
from agents.impact_analysis.config import ImpactAnalysisConfig
from agents.impact_analysis.risk_scoring import compute_overall_risk, score_affected_item
from agents.impact_analysis.schemas import (
    ImpactAffectedItem,
    ImpactAnalysisResult,
    ImpactCategory,
    RelationshipPathHop,
    SupportingReference,
)


class ImpactTargetNotFoundError(LookupError):
    """Raised when the requested entity or decision ID is not found in the workspace graph."""


def _display_name(label: str, props: dict[str, Any], node_id: str) -> str:
    return str(
        props.get("title")
        or props.get("name")
        or props.get("channel_or_subject")
        or props.get("source_id")
        or node_id
    )


def _categorize_label(label: str) -> ImpactCategory | None:
    if label == "Decision":
        return "decision"
    if label in {"Team", "Person"}:
        return "team"
    if label in {"Document", "Message"}:
        return "document"
    if label in {"Feature", "Project", "Vendor", "Topic", "Option"}:
        return "integration"
    return None


def _build_relation_label(path: list[RelationshipPathHop]) -> str:
    if not path:
        return "RELATED"
    if len(path) == 1:
        h = path[0]
        if h.relationship_type == "DEPENDS_ON":
            return (
                "depended_on_by"
                if h.direction_from_source == "incoming"
                else "depends_on"
            )
        return h.relationship_type.lower()
    return " -> ".join(h.relationship_type for h in path)


class ImpactAnalyzerAgent:
    """Traverses workspace-scoped Neo4j dependency & provenance paths and scores blast radius."""

    def __init__(
        self,
        *,
        repository: Neo4jGraphRepository,
        config: ImpactAnalysisConfig | None = None,
    ) -> None:
        self.repository = repository
        self.config = config or ImpactAnalysisConfig()

    def analyze(
        self,
        *,
        workspace_id: str,
        entity_id: str,
        depth: int | None = None,
        user_acl: AclUserContext | None = None,
        blocked_source_ids: set[str] | None = None,
    ) -> ImpactAnalysisResult:
        clean_entity = entity_id.strip()
        if not clean_entity:
            raise ValueError("entity_id must be a non-empty identifier.")

        bounded_depth = max(
            1,
            min(
                self.config.max_depth,
                depth if depth is not None else self.config.default_depth,
            ),
        )
        blocked_ids = set(blocked_source_ids or ())

        acl_params: dict[str, Any] = {}
        root_acl_and = ""
        path_node_acl_and = ""
        if user_acl is not None:
            r_node_acl, acl_params = build_cypher_acl_clause(user_acl, node_var="root")
            r_ev_acl, _ = build_cypher_acl_clause(user_acl, node_var="acl_r_src")
            root_acl_and = (
                f" AND (NOT (root:Document OR root:Message OR root:Decision) "
                f"OR ((root:Document OR root:Message) AND {r_node_acl}) "
                f"OR (root:Decision AND (NOT EXISTS {{ MATCH (root)-[:SUPPORTED_BY]->() }} "
                f"OR EXISTS {{ MATCH (root)-[:SUPPORTED_BY]->(acl_r_src {{workspace_id: $workspace_id}}) WHERE {r_ev_acl} }})))"
            )
            p_node_acl, _ = build_cypher_acl_clause(user_acl, node_var="node")
            p_ev_acl, _ = build_cypher_acl_clause(user_acl, node_var="acl_p_src")
            path_node_acl_and = (
                f" AND (NOT (node:Document OR node:Message OR node:Decision) "
                f"OR ((node:Document OR node:Message) AND {p_node_acl}) "
                f"OR (node:Decision AND (NOT EXISTS {{ MATCH (node)-[:SUPPORTED_BY]->() }} "
                f"OR EXISTS {{ MATCH (node)-[:SUPPORTED_BY]->(acl_p_src {{workspace_id: $workspace_id}}) WHERE {p_ev_acl} }})))"
            )

        root_cypher = (
            "MATCH (root {workspace_id: $workspace_id}) "
            "WHERE (root.id = $entity_id "
            "   OR toLower(coalesce(root.name, '')) = toLower($entity_id) "
            "   OR toLower(coalesce(root.title, '')) = toLower($entity_id) "
            "   OR toLower(coalesce(root.source_id, '')) = toLower($entity_id))"
            f"{root_acl_and} "
            "RETURN root.id AS id, labels(root) AS labels, properties(root) AS props "
            "LIMIT 1"
        )

        paths_cypher = (
            f"MATCH p = (root {{id: $root_id, workspace_id: $workspace_id}})"
            f"-[*1..{bounded_depth}]-(target {{workspace_id: $workspace_id}}) "
            "WHERE target.id <> $root_id "
            f"  AND ALL(node IN nodes(p) WHERE node.workspace_id = $workspace_id{path_node_acl_and}) "
            "RETURN [n IN nodes(p) | {id: n.id, labels: labels(n), props: properties(n)}] AS nodes, "
            "[r IN relationships(p) | {type: type(r), start_id: startNode(r).id, end_id: endNode(r).id, props: properties(r)}] AS rels "
            "LIMIT $max_paths"
        )

        def _query(session: Any) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
            def _read(tx: Any) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
                rec = tx.run(
                    root_cypher,
                    workspace_id=workspace_id,
                    entity_id=clean_entity,
                    **acl_params,
                ).single()
                if rec is None:
                    return None, []

                root_info = {
                    "id": str(rec["id"]),
                    "labels": list(rec["labels"] or []),
                    "props": dict(rec["props"] or {}),
                }
                raw_paths = list(
                    tx.run(
                        paths_cypher,
                        workspace_id=workspace_id,
                        root_id=root_info["id"],
                        max_paths=self.config.max_paths_returned,
                        **acl_params,
                    )
                )
                return root_info, [
                    {"nodes": list(rp["nodes"] or []), "rels": list(rp["rels"] or [])}
                    for rp in raw_paths
                ]

            return session.execute_read(_read)

        root_info, raw_paths = self.repository._run_with_retry(_query)
        if root_info is None:
            raise ImpactTargetNotFoundError(
                f"Entity '{clean_entity}' was not found in workspace '{workspace_id}'."
            )

        def _source_node_visible(lbls: list[str], props: dict[str, Any]) -> bool:
            if not any(lbl in {"Document", "Message"} for lbl in lbls):
                return True
            src_id = str(props.get("source_id") or "")
            if src_id and src_id in blocked_ids:
                return False
            if user_acl is not None and not can_view_evidence(
                user_acl, props, workspace_id=workspace_id
            ):
                return False
            return True

        root_id = root_info["id"]
        root_label = (root_info["labels"] or ["Entity"])[0]
        root_props = root_info["props"]
        if not _source_node_visible(root_info["labels"], root_props):
            raise ImpactTargetNotFoundError(
                f"Entity '{clean_entity}' was not found in workspace '{workspace_id}'."
            )
        root_name = _display_name(root_label, root_props, root_id)

        # Defense-in-depth for unit-test graph mocks that don't parse Cypher ACL predicates:
        # identify any Decision whose discovered SUPPORTED_BY sources are ALL blocked.
        dec_has_any_sup: set[str] = set()
        dec_has_visible_sup: set[str] = set()
        for rp in raw_paths:
            nodes = rp["nodes"]
            rels = rp["rels"]
            if len(nodes) < 2 or len(rels) != len(nodes) - 1:
                continue
            nodes_by_id = {str(n["id"]): n for n in nodes}
            for r in rels:
                if str(r.get("type") or "") != "SUPPORTED_BY":
                    continue
                dec_node = nodes_by_id.get(str(r.get("start_id")))
                src_node = nodes_by_id.get(str(r.get("end_id")))
                if dec_node and "Decision" in (dec_node.get("labels") or []):
                    did = str(dec_node["id"])
                    dec_has_any_sup.add(did)
                    if src_node and _source_node_visible(
                        list(src_node.get("labels") or []),
                        dict(src_node.get("props") or {}),
                    ):
                        dec_has_visible_sup.add(did)
        hidden_decisions = dec_has_any_sup - dec_has_visible_sup
        if root_label == "Decision" and root_id in hidden_decisions:
            raise ImpactTargetNotFoundError(
                f"Entity '{clean_entity}' was not found in workspace '{workspace_id}'."
            )

        # Pick the shortest non-cyclic path per reachable target node
        best_path_by_target: dict[str, tuple[int, dict[str, Any], list[RelationshipPathHop]]] = {}
        node_props_by_id: dict[str, tuple[str, dict[str, Any]]] = {}

        for rp in raw_paths:
            nodes = rp["nodes"]
            rels = rp["rels"]
            if len(nodes) < 2 or len(rels) != len(nodes) - 1:
                continue
            # Ensure no workspace leak even from custom mocked Neo4j drivers
            if any(
                (n.get("props") or {}).get("workspace_id") not in (None, workspace_id)
                for n in nodes
            ):
                continue
            if any(
                not _source_node_visible(list(n.get("labels") or []), dict(n.get("props") or {}))
                or str(n["id"]) in hidden_decisions
                for n in nodes
            ):
                continue

            node_ids = [str(n["id"]) for n in nodes]
            if len(set(node_ids)) != len(node_ids):
                continue  # skip cyclic walks

            for n in nodes:
                n_lbl = (n.get("labels") or ["Entity"])[0]
                node_props_by_id[str(n["id"])] = (n_lbl, dict(n.get("props") or {}))

            target_node = nodes[-1]
            target_id = str(target_node["id"])
            hop_dist = len(rels)

            hops: list[RelationshipPathHop] = []
            for idx, r in enumerate(rels):
                left = nodes[idx]
                right = nodes[idx + 1]
                left_id = str(left["id"])
                right_id = str(right["id"])
                left_lbl = ((left.get("labels") or ["Entity"])[0])
                right_lbl = ((right.get("labels") or ["Entity"])[0])
                left_name = _display_name(left_lbl, left.get("props") or {}, left_id)
                right_name = _display_name(right_lbl, right.get("props") or {}, right_id)

                if str(r.get("start_id")) == left_id:
                    from_id, from_lbl, from_nm = left_id, left_lbl, left_name
                    to_id, to_lbl, to_nm = right_id, right_lbl, right_name
                    direction = "outgoing"
                else:
                    from_id, from_lbl, from_nm = right_id, right_lbl, right_name
                    to_id, to_lbl, to_nm = left_id, left_lbl, left_name
                    direction = "incoming"

                hops.append(
                    RelationshipPathHop(
                        from_id=from_id,
                        from_label=from_lbl,
                        from_name=from_nm,
                        relationship_type=str(r.get("type") or "RELATED"),
                        to_id=to_id,
                        to_label=to_lbl,
                        to_name=to_nm,
                        direction_from_source=direction,
                        properties=dict(r.get("props") or {}),
                    )
                )

            existing = best_path_by_target.get(target_id)
            if existing is None or hop_dist < existing[0]:
                best_path_by_target[target_id] = (hop_dist, target_node, hops)

        affected_decisions: list[ImpactAffectedItem] = []
        affected_teams: list[ImpactAffectedItem] = []
        affected_documents: list[ImpactAffectedItem] = []
        affected_integrations: list[ImpactAffectedItem] = []
        affected_projects: list[ImpactAffectedItem] = []
        affected_features: list[ImpactAffectedItem] = []
        all_items: list[ImpactAffectedItem] = []
        all_paths: list[list[RelationshipPathHop]] = []
        global_refs: list[SupportingReference] = []
        seen_global_refs: set[tuple[str, str, int | None, int | None]] = set()

        for target_id, (hop_dist, target_node, hops) in best_path_by_target.items():
            lbl = (target_node.get("labels") or ["Entity"])[0]
            props = dict(target_node.get("props") or {})
            category = _categorize_label(lbl)
            if category is None:
                continue

            name = _display_name(lbl, props, target_id)
            impact_type = "direct" if hop_dist == 1 else "indirect"
            # Multi-hop (>1) impacts are cascading/inferred unless they follow direct dependency edge at hop 1
            is_inferred = hop_dist > 1
            relation = _build_relation_label(hops)

            # Collect provenance references strictly from traversed Document/Message nodes or SUPPORTED_BY edges
            item_refs: list[SupportingReference] = []
            if lbl in {"Document", "Message"} and props.get("source_id"):
                sup_props = hops[-1].properties if hops else {}
                ref = SupportingReference(
                    source=str(props.get("source") or lbl.lower()),
                    source_id=str(props["source_id"]),
                    url=props.get("url"),
                    author=props.get("author"),
                    timestamp=sup_props.get("timestamp") or props.get("timestamp"),
                    claim=sup_props.get("claim"),
                    raw_start=sup_props.get("raw_start"),
                    raw_end=sup_props.get("raw_end"),
                )
                item_refs.append(ref)

            for hop in hops:
                if hop.relationship_type == "SUPPORTED_BY" and hop.to_id != target_id:
                    src_lbl, src_props = node_props_by_id.get(hop.to_id, ("Document", {}))
                    if src_props.get("source_id"):
                        item_refs.append(
                            SupportingReference(
                                source=str(src_props.get("source") or src_lbl.lower()),
                                source_id=str(src_props["source_id"]),
                                url=src_props.get("url"),
                                author=src_props.get("author"),
                                timestamp=hop.properties.get("timestamp") or src_props.get("timestamp"),
                                claim=hop.properties.get("claim"),
                                raw_start=hop.properties.get("raw_start"),
                                raw_end=hop.properties.get("raw_end"),
                            )
                        )

            for ref in item_refs:
                rk = (ref.source, ref.source_id, ref.raw_start, ref.raw_end)
                if rk not in seen_global_refs:
                    seen_global_refs.add(rk)
                    global_refs.append(ref)

            item_score, item_risk = score_affected_item(
                hop_distance=hop_dist,
                path=hops,
                node_label=lbl,
                node_props=props,
                is_inferred=is_inferred,
                config=self.config,
            )

            path_desc = " -> ".join(
                f"{h.from_name} [{h.relationship_type}] {h.to_name}" for h in hops
            )
            prefix = "Inferred cascading impact" if is_inferred else "Directly connected impact"
            explanation = f"{prefix} at {hop_dist} hop(s) via: {path_desc}."

            owner = props.get("author")
            summary_txt = props.get("summary")
            if not summary_txt and props.get("status"):
                summary_txt = f"{lbl} status: {props.get('status')}"
            if not summary_txt:
                summary_txt = explanation

            item = ImpactAffectedItem(
                id=target_id,
                name=name,
                node_label=lbl,
                category=category,
                impact_type=impact_type,
                is_inferred=is_inferred,
                hop_distance=hop_dist,
                risk=item_risk,
                risk_score=item_score,
                relation=relation,
                owner=owner,
                summary=summary_txt,
                explanation=explanation,
                url=props.get("url"),
                relationship_path=hops,
                supporting_references=item_refs,
            )
            all_items.append(item)
            all_paths.append(hops)

            if category == "decision":
                affected_decisions.append(item)
            elif category == "team":
                affected_teams.append(item)
            elif category == "document":
                affected_documents.append(item)
            else:
                affected_integrations.append(item)
                if lbl == "Project":
                    affected_projects.append(item)
                elif lbl == "Feature":
                    affected_features.append(item)

        # Sort deterministically by highest risk first, then hop distance and name
        for bucket in (
            affected_decisions,
            affected_teams,
            affected_documents,
            affected_integrations,
            affected_projects,
            affected_features,
        ):
            bucket.sort(key=lambda x: (-x.risk_score, x.hop_distance, x.name))

        risk_score, normalized_score, risk_level, factors = compute_overall_risk(
            root_label=root_label,
            root_props=root_props,
            items=all_items,
            config=self.config,
        )

        direct_cnt = sum(1 for i in all_items if i.impact_type == "direct")
        indirect_cnt = sum(1 for i in all_items if i.impact_type == "indirect")
        supported_cnt = sum(1 for i in all_items if not i.is_inferred)
        inferred_cnt = sum(1 for i in all_items if i.is_inferred)

        summary = (
            f"Impact analysis for {root_label} '{root_name}' (depth {bounded_depth}) identified "
            f"{len(all_items)} affected entities ({direct_cnt} direct, {indirect_cnt} indirect cascading): "
            f"{len(affected_decisions)} decisions, {len(affected_teams)} teams/owners, "
            f"{len(affected_documents)} documents/messages, {len(affected_integrations)} features/projects/vendors. "
            f"Overall risk: {risk_level} ({risk_score}/100)."
        )

        return ImpactAnalysisResult(
            workspace_id=workspace_id,
            entity_id=root_id,
            entity_name=root_name,
            entity_label=root_label,
            depth=bounded_depth,
            risk_level=risk_level,
            risk_score=risk_score,
            normalized_risk_score=normalized_score,
            summary=summary,
            affected_decisions=affected_decisions,
            affected_teams=affected_teams,
            affected_documents=affected_documents,
            affected_integrations=affected_integrations,
            affected_projects=affected_projects,
            affected_features=affected_features,
            risk_factors=factors,
            relationship_paths=all_paths,
            supporting_references=global_refs,
            direct_impact_count=direct_cnt,
            indirect_impact_count=indirect_cnt,
            supported_impact_count=supported_cnt,
            inferred_impact_count=inferred_cnt,
            analyzer_version=self.config.analyzer_version,
        )
