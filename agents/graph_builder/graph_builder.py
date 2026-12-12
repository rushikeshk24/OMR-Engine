"""Graph Builder Agent converting workspace Decisions & DecisionLinks to a Neo4j graph plan."""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter

from agents.acl import normalize_acl_scope, union_acl_scopes
from agents.graph_builder.neo4j_client import Neo4jGraphRepository
from agents.graph_builder.schemas import (
    DecisionGraphInput,
    DecisionLinkGraphInput,
    GraphBuilderConfig,
    GraphBuildResult,
    GraphEdgeSpec,
    GraphNodeSpec,
    GraphPlan,
)

_KNOWN_VENDORS = frozenset(
    {
        "aws",
        "amazon neptune",
        "anthropic",
        "chargebee",
        "chromadb",
        "claude",
        "clickhouse",
        "cloudflare",
        "datadog",
        "docker",
        "fastapi",
        "flask",
        "gcp",
        "github",
        "google",
        "kafka",
        "memcached",
        "mysql",
        "neo4j",
        "neo4j 5",
        "openai",
        "openfeature",
        "paddle",
        "postgres",
        "postgresql",
        "postgresql 16",
        "rabbitmq",
        "redis",
        "redis sentinel",
        "slack",
        "snowflake",
        "stripe",
        "stripe billing",
        "supabase",
        "valkey",
        "vercel",
        "vendor x",
        "vendor y",
    }
)

_TEAM_KEYWORDS = ("team", "group", "squad", "committee", "guild", "org", "department")
_PROJECT_KEYWORDS = ("project", "initiative", "migration", "rollout", "adr-")
_FEATURE_KEYWORDS = (
    "feature",
    "checkout",
    "billing",
    "webhook",
    "webhooks",
    "metering",
    "failover",
    "flags",
    "flag",
    "auth",
    "search",
    "indexing",
    "cache",
    "payments",
    "payment",
    "storage",
)


def make_node_id(workspace_id: str, label: str, key: str) -> str:
    """Create a deterministic workspace-scoped Neo4j node ID preventing cross-workspace collisions."""
    clean_key = re.sub(r"\s+", " ", key.strip().lower())
    digest = hashlib.sha256(f"{workspace_id}:{label}:{clean_key}".encode()).hexdigest()[:24]
    return f"{label.lower()}_{digest}"


def _classify_about_label(
    name: str, *, vendor_names: set[str], option_names: set[str]
) -> str:
    lower = re.sub(r"\s+", " ", name.strip().lower())
    if lower in vendor_names or "vendor" in lower:
        return "Vendor"
    if any(k in lower for k in _PROJECT_KEYWORDS):
        return "Project"
    if any(k in lower for k in _FEATURE_KEYWORDS):
        return "Feature"
    if lower in option_names:
        return "Vendor"
    return "Topic"


def _is_team_actor(name: str) -> bool:
    lower = name.strip().lower()
    return any(re.search(rf"\b{re.escape(kw)}\b", lower) for kw in _TEAM_KEYWORDS)


class GraphBuilderAgent:
    """Constructs and persists idempotent, workspace-isolated Neo4j knowledge graphs."""

    def __init__(
        self,
        *,
        repository: Neo4jGraphRepository | None = None,
        config: GraphBuilderConfig | None = None,
    ) -> None:
        self.repository = repository
        self.config = config or GraphBuilderConfig()

    def build_plan(
        self,
        *,
        workspace_id: str,
        decisions: list[DecisionGraphInput],
        links: list[DecisionLinkGraphInput],
    ) -> GraphPlan:
        """Build deduplicated workspace-scoped nodes and relationships without sensitive raw text."""
        nodes_by_id: dict[str, GraphNodeSpec] = {}
        edges_by_key: dict[tuple[str, str, str, str], GraphEdgeSpec] = {}

        scoped_decisions = [d for d in decisions if d.workspace_id == workspace_id]
        decision_ids_in_ws = {d.id for d in scoped_decisions}

        def _put_node(spec: GraphNodeSpec) -> None:
            existing = nodes_by_id.get(spec.id)
            if existing is None:
                nodes_by_id[spec.id] = spec
            else:
                merged_props = {**existing.properties, **{k: v for k, v in spec.properties.items() if v is not None}}
                if existing.label in {"Message", "Document"} and (
                    "visibility" in existing.properties or "visibility" in spec.properties
                ):
                    merged_acl = union_acl_scopes(
                        {
                            "visibility": existing.properties.get("visibility", "org"),
                            "person_ids": existing.properties.get("person_ids", []),
                            "group_ids": existing.properties.get("group_ids", []),
                        },
                        {
                            "visibility": spec.properties.get("visibility", "org"),
                            "person_ids": spec.properties.get("person_ids", []),
                            "group_ids": spec.properties.get("group_ids", []),
                        },
                    )
                    merged_props["visibility"] = merged_acl["visibility"]
                    merged_props["person_ids"] = list(merged_acl["person_ids"])
                    merged_props["group_ids"] = list(merged_acl["group_ids"])
                    merged_props["access_scope_json"] = json.dumps(merged_acl)
                nodes_by_id[spec.id] = GraphNodeSpec(
                    id=spec.id,
                    label=spec.label,
                    workspace_id=spec.workspace_id,
                    properties=merged_props,
                )

        def _put_edge(spec: GraphEdgeSpec) -> None:
            key = (spec.from_id, spec.relationship_type, spec.to_id, spec.to_label)
            existing = edges_by_key.get(key)
            if existing is None:
                edges_by_key[key] = spec
            else:
                merged_props = {**existing.properties, **{k: v for k, v in spec.properties.items() if v is not None}}
                edges_by_key[key] = GraphEdgeSpec(
                    from_id=spec.from_id,
                    from_label=spec.from_label,
                    to_id=spec.to_id,
                    to_label=spec.to_label,
                    relationship_type=spec.relationship_type,
                    workspace_id=spec.workspace_id,
                    properties=merged_props,
                )

        for dec in scoped_decisions:
            _put_node(
                GraphNodeSpec(
                    id=dec.id,
                    label="Decision",
                    workspace_id=workspace_id,
                    properties={
                        "title": dec.title,
                        "summary": dec.summary,
                        "status": dec.status,
                        "confidence": dec.confidence,
                        "decided_at": dec.decided_at,
                        "cluster_key": dec.cluster_key,
                        "linker_version": dec.linker_version,
                        "graph_builder_version": self.config.graph_builder_version,
                    },
                )
            )

            # Determine explicit Team affiliations mentioned on the decision or tags
            team_names: list[str] = []
            person_names: list[str] = []
            for actor in dec.decided_by:
                clean_actor = actor.strip()
                if not clean_actor:
                    continue
                if _is_team_actor(clean_actor):
                    team_names.append(clean_actor)
                else:
                    person_names.append(clean_actor)

            for tag in dec.tags:
                clean_tag = tag.strip()
                if clean_tag and _is_team_actor(clean_tag):
                    team_names.append(clean_tag)

            # Upsert Teams cleanly
            team_ids: list[tuple[str, str]] = []
            for t_name in dict.fromkeys(team_names):
                t_id = make_node_id(workspace_id, "Team", t_name)
                _put_node(
                    GraphNodeSpec(
                        id=t_id,
                        label="Team",
                        workspace_id=workspace_id,
                        properties={"name": t_name},
                    )
                )
                team_ids.append((t_id, t_name))

            # If decision owner is exclusively a Team (no named person), still preserve attribution via Person/Team or Topic
            for p_name in dict.fromkeys(person_names):
                p_id = make_node_id(workspace_id, "Person", p_name)
                _put_node(
                    GraphNodeSpec(
                        id=p_id,
                        label="Person",
                        workspace_id=workspace_id,
                        properties={"name": p_name},
                    )
                )
                _put_edge(
                    GraphEdgeSpec(
                        from_id=p_id,
                        from_label="Person",
                        to_id=dec.id,
                        to_label="Decision",
                        relationship_type="MADE",
                        workspace_id=workspace_id,
                        properties={"decided_at": dec.decided_at},
                    )
                )
                for t_id, _ in team_ids:
                    _put_edge(
                        GraphEdgeSpec(
                            from_id=p_id,
                            from_label="Person",
                            to_id=t_id,
                            to_label="Team",
                            relationship_type="MEMBER_OF",
                            workspace_id=workspace_id,
                        )
                    )

            # Collect option names and handle Option REJECTED edges
            option_names_lower: set[str] = set()
            selected_option_names: list[str] = []
            for opt in dec.options_considered:
                opt_name = str(opt.get("name") or "").strip()
                if not opt_name:
                    continue
                option_names_lower.add(opt_name.lower())
                if opt.get("selected"):
                    selected_option_names.append(opt_name)
                else:
                    opt_id = make_node_id(workspace_id, "Option", opt_name)
                    _put_node(
                        GraphNodeSpec(
                            id=opt_id,
                            label="Option",
                            workspace_id=workspace_id,
                            properties={"name": opt_name},
                        )
                    )
                    _put_edge(
                        GraphEdgeSpec(
                            from_id=dec.id,
                            from_label="Decision",
                            to_id=opt_id,
                            to_label="Option",
                            relationship_type="REJECTED",
                            workspace_id=workspace_id,
                            properties={"rejected_because": opt.get("rejected_because")},
                        )
                    )

            # Classify ABOUT entities (Vendor, Project, Feature, Topic)
            about_candidates = list(dict.fromkeys([*selected_option_names, *dec.tags]))
            for raw_entity in about_candidates:
                ent_name = raw_entity.strip()
                if not ent_name or _is_team_actor(ent_name):
                    continue
                target_label = _classify_about_label(
                    ent_name,
                    vendor_names=set(_KNOWN_VENDORS),
                    option_names=option_names_lower,
                )
                ent_id = make_node_id(workspace_id, target_label, ent_name)
                _put_node(
                    GraphNodeSpec(
                        id=ent_id,
                        label=target_label,
                        workspace_id=workspace_id,
                        properties={"name": ent_name},
                    )
                )
                _put_edge(
                    GraphEdgeSpec(
                        from_id=dec.id,
                        from_label="Decision",
                        to_id=ent_id,
                        to_label=target_label,
                        relationship_type="ABOUT",
                        workspace_id=workspace_id,
                    )
                )

            # Supporting Evidence -> Message / Document nodes (provenance + ACL, zero raw text)
            for ev in dec.evidence:
                src = str(ev.get("source") or "").strip().lower()
                src_id = str(ev.get("source_id") or "").strip()
                if not src or not src_id:
                    continue
                ev_label = "Document" if src in {"drive", "docs", "doc"} else "Message"
                ev_node_id = make_node_id(workspace_id, ev_label, f"{src}:{src_id}")
                ev_acl = normalize_acl_scope(ev.get("access_scope"))
                _put_node(
                    GraphNodeSpec(
                        id=ev_node_id,
                        label=ev_label,
                        workspace_id=workspace_id,
                        properties={
                            "source": src,
                            "source_id": src_id,
                            "author": ev.get("author"),
                            "channel_or_subject": ev.get("channel_or_subject"),
                            "url": ev.get("url"),
                            "timestamp": ev.get("timestamp"),
                            "visibility": ev_acl["visibility"],
                            "person_ids": list(ev_acl["person_ids"]),
                            "group_ids": list(ev_acl["group_ids"]),
                            "access_scope_json": json.dumps(ev_acl),
                        },
                    )
                )
                _put_edge(
                    GraphEdgeSpec(
                        from_id=dec.id,
                        from_label="Decision",
                        to_id=ev_node_id,
                        to_label=ev_label,
                        relationship_type="SUPPORTED_BY",
                        workspace_id=workspace_id,
                        properties={
                            "claim": ev.get("claim"),
                            "raw_start": ev.get("raw_start"),
                            "raw_end": ev.get("raw_end"),
                            "clean_start": ev.get("clean_start"),
                            "clean_end": ev.get("clean_end"),
                            "source_id": src_id,
                            "timestamp": ev.get("timestamp"),
                        },
                    )
                )

            # Dependencies persisted on Decision
            for dep in dec.dependencies:
                target_id = str(dep.get("id") or "").strip()
                rel = str(dep.get("relation") or "").strip().upper()
                if target_id not in decision_ids_in_ws or target_id == dec.id:
                    continue
                if rel in {"SUPERSEDES", "DEPENDS_ON"}:
                    _put_edge(
                        GraphEdgeSpec(
                            from_id=dec.id,
                            from_label="Decision",
                            to_id=target_id,
                            to_label="Decision",
                            relationship_type=rel,
                            workspace_id=workspace_id,
                        )
                    )

        # Preserve DecisionLink relationships (SUPERSEDES, CONFLICTS_WITH, DEPENDS_ON) cleanly
        for link in links:
            if link.workspace_id != workspace_id:
                continue
            src_dec_id = link.source_decision_id
            tgt_dec_id = link.target_decision_id
            if (
                not src_dec_id
                or not tgt_dec_id
                or src_dec_id == tgt_dec_id
                or src_dec_id not in decision_ids_in_ws
                or tgt_dec_id not in decision_ids_in_ws
            ):
                continue

            rel_type: str | None = None
            if link.relationship_type == "supersedes":
                rel_type = "SUPERSEDES"
            elif link.relationship_type == "conflicts_with":
                rel_type = "CONFLICTS_WITH"
            elif link.relationship_type in {"related", "uncertain_merge"}:
                rel_type = "DEPENDS_ON"

            if rel_type is not None:
                _put_edge(
                    GraphEdgeSpec(
                        from_id=src_dec_id,
                        from_label="Decision",
                        to_id=tgt_dec_id,
                        to_label="Decision",
                        relationship_type=rel_type,
                        workspace_id=workspace_id,
                        properties={
                            "link_id": link.id,
                            "relationship_origin": link.relationship_type,
                            "confidence": link.confidence,
                            "detection_reason": link.detection_reason,
                        },
                    )
                )

        return GraphPlan(
            workspace_id=workspace_id,
            nodes=list(nodes_by_id.values()),
            edges=list(edges_by_key.values()),
        )

    def build_workspace_graph(
        self,
        *,
        workspace_id: str,
        decisions: list[DecisionGraphInput],
        links: list[DecisionLinkGraphInput],
        ensure_constraints: bool = True,
    ) -> GraphBuildResult:
        """Compile a deduplicated workspace GraphPlan and merge it transactionally into Neo4j."""
        if self.repository is None:
            raise ValueError("GraphBuilderAgent requires a Neo4jGraphRepository for persistence.")

        if ensure_constraints:
            self.repository.ensure_constraints()

        plan = self.build_plan(
            workspace_id=workspace_id,
            decisions=decisions,
            links=links,
        )
        nodes_upserted, nodes_created, rels_upserted, rels_created = self.repository.upsert_plan(
            plan
        )
        node_counts = dict(Counter(n.label for n in plan.nodes))
        rel_counts = dict(Counter(e.relationship_type for e in plan.edges))

        return GraphBuildResult(
            workspace_id=workspace_id,
            graph_builder_version=self.config.graph_builder_version,
            decisions_processed=sum(1 for d in decisions if d.workspace_id == workspace_id),
            links_processed=sum(1 for lk in links if lk.workspace_id == workspace_id),
            nodes_upserted=nodes_upserted,
            nodes_created=nodes_created,
            relationships_upserted=rels_upserted,
            relationships_created=rels_created,
            node_counts_by_label=node_counts,
            relationship_counts_by_type=rel_counts,
        )


__all__ = [
    "GraphBuildResult",
    "GraphBuilderAgent",
    "GraphBuilderConfig",
    "GraphPlan",
    "make_node_id",
]
