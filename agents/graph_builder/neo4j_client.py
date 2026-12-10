"""Transactional Neo4j repository for GraphBuilder reads and idempotent MERGE writes."""

from __future__ import annotations

import time
from typing import Any

from neo4j import Driver
from neo4j.exceptions import ServiceUnavailable, SessionExpired, TransientError

from agents.graph_builder.schemas import (
    ALLOWED_NODE_LABELS,
    ALLOWED_RELATIONSHIP_TYPES,
    GraphBuilderConfig,
    GraphPlan,
)

_TRANSIENT_NEO4J_ERRORS = (ServiceUnavailable, SessionExpired, TransientError, ConnectionError, TimeoutError)


class GraphBuilderPersistenceError(RuntimeError):
    """Raised when Neo4j writes fail after configured retries."""


def _validate_label(label: str) -> str:
    if label not in ALLOWED_NODE_LABELS:
        raise ValueError(f"Unsupported Neo4j node label: {label}")
    return label


def _validate_rel_type(rel_type: str) -> str:
    if rel_type not in ALLOWED_RELATIONSHIP_TYPES:
        raise ValueError(f"Unsupported Neo4j relationship type: {rel_type}")
    return rel_type


class Neo4jGraphRepository:
    """Parameterized, workspace-isolated Neo4j read/write client with retry handling."""

    def __init__(self, driver: Driver, config: GraphBuilderConfig | None = None) -> None:
        self.driver = driver
        self.config = config or GraphBuilderConfig()

    def ensure_constraints(self) -> None:
        def _create(tx: Any) -> None:
            for label in ALLOWED_NODE_LABELS:
                stmt = (
                    f"CREATE CONSTRAINT {label.lower()}_id_unique IF NOT EXISTS "
                    f"FOR (n:{label}) REQUIRE n.id IS UNIQUE"
                )
                tx.run(stmt)

        self._run_with_retry(lambda session: session.execute_write(_create))

    def _run_with_retry(self, fn: Any) -> Any:
        last_exc: Exception | None = None
        for attempt in range(1, self.config.max_retries + 1):
            try:
                with self.driver.session() as session:
                    return fn(session)
            except _TRANSIENT_NEO4J_ERRORS as exc:
                last_exc = exc
                if attempt >= self.config.max_retries:
                    break
                delay = self.config.retry_base_delay_seconds * (2 ** (attempt - 1))
                if delay > 0:
                    time.sleep(delay)
            except Exception as exc:
                raise GraphBuilderPersistenceError(f"Neo4j operation failed: {exc}") from exc
        raise GraphBuilderPersistenceError(
            f"Neo4j operation failed after {self.config.max_retries} attempts: {last_exc}"
        ) from last_exc

    def upsert_plan(self, plan: GraphPlan) -> tuple[int, int, int, int]:
        """Execute all node and relationship MERGE batches in an atomic write transaction."""
        nodes_by_label: dict[str, list[dict[str, Any]]] = {}
        for node in plan.nodes:
            label = _validate_label(node.label)
            props = {k: v for k, v in node.properties.items() if v is not None}
            props["workspace_id"] = plan.workspace_id
            nodes_by_label.setdefault(label, []).append({"id": node.id, "props": props})

        edges_by_group: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
        for edge in plan.edges:
            if edge.workspace_id != plan.workspace_id:
                continue
            from_label = _validate_label(edge.from_label)
            to_label = _validate_label(edge.to_label)
            rel_type = _validate_rel_type(edge.relationship_type)
            props = {k: v for k, v in edge.properties.items() if v is not None}
            props["workspace_id"] = plan.workspace_id
            edges_by_group.setdefault((from_label, rel_type, to_label), []).append(
                {"from_id": edge.from_id, "to_id": edge.to_id, "props": props}
            )

        def _tx_upsert(tx: Any) -> tuple[int, int, int, int]:
            nodes_upserted = 0
            nodes_created = 0
            rels_upserted = 0
            rels_created = 0

            for label, rows in nodes_by_label.items():
                cypher = (
                    f"UNWIND $rows AS row "
                    f"MERGE (n:{label} {{id: row.id}}) "
                    f"SET n += row.props, n.workspace_id = $workspace_id"
                )
                result = tx.run(cypher, rows=rows, workspace_id=plan.workspace_id)
                nodes_upserted += len(rows)
                consume = getattr(result, "consume", None)
                if callable(consume):
                    summary = consume()
                    counters = getattr(summary, "counters", None)
                    if counters is not None and isinstance(getattr(counters, "nodes_created", None), int):
                        nodes_created += counters.nodes_created

            for (from_label, rel_type, to_label), rows in edges_by_group.items():
                cypher = (
                    f"UNWIND $rows AS row "
                    f"MATCH (a:{from_label} {{id: row.from_id, workspace_id: $workspace_id}}) "
                    f"MATCH (b:{to_label} {{id: row.to_id, workspace_id: $workspace_id}}) "
                    f"MERGE (a)-[r:{rel_type}]->(b) "
                    f"SET r += row.props, r.workspace_id = $workspace_id"
                )
                result = tx.run(cypher, rows=rows, workspace_id=plan.workspace_id)
                rels_upserted += len(rows)
                consume = getattr(result, "consume", None)
                if callable(consume):
                    summary = consume()
                    counters = getattr(summary, "counters", None)
                    if counters is not None and isinstance(
                        getattr(counters, "relationships_created", None), int
                    ):
                        rels_created += counters.relationships_created

            return nodes_upserted, nodes_created, rels_upserted, rels_created

        return self._run_with_retry(lambda session: session.execute_write(_tx_upsert))

    def list_nodes(
        self,
        *,
        workspace_id: str,
        label: str | None = None,
        search_query: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        label_clause = f":{_validate_label(label)}" if label else ""
        q = (search_query or "").strip().lower()

        def _read(tx: Any) -> list[dict[str, Any]]:
            cypher = (
                f"MATCH (n{label_clause} {{workspace_id: $workspace_id}}) "
                "WHERE $q = '' OR toLower(coalesce(n.title, n.name, n.source_id, n.id)) CONTAINS $q "
                "RETURN n.id AS id, labels(n) AS labels, properties(n) AS props "
                "ORDER BY id SKIP $offset LIMIT $limit"
            )
            res = tx.run(
                cypher,
                workspace_id=workspace_id,
                q=q,
                offset=offset,
                limit=limit,
            )
            return [
                {
                    "id": rec["id"],
                    "labels": list(rec["labels"] or []),
                    "properties": dict(rec["props"] or {}),
                }
                for rec in res
            ]

        return self._run_with_retry(lambda session: session.execute_read(_read))

    def list_relationships(
        self,
        *,
        workspace_id: str,
        rel_type: str | None = None,
        decision_id: str | None = None,
        limit: int = 200,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        rel_clause = f":{_validate_rel_type(rel_type)}" if rel_type else ""
        dec_id = (decision_id or "").strip()

        def _read(tx: Any) -> list[dict[str, Any]]:
            cypher = (
                f"MATCH (a {{workspace_id: $workspace_id}})-[r{rel_clause}]->(b {{workspace_id: $workspace_id}}) "
                "WHERE ($dec_id = '' OR a.id = $dec_id OR b.id = $dec_id) "
                "RETURN a.id AS source_id, labels(a) AS source_labels, "
                "type(r) AS relationship_type, b.id AS target_id, labels(b) AS target_labels, "
                "properties(r) AS props "
                "ORDER BY relationship_type, source_id, target_id SKIP $offset LIMIT $limit"
            )
            res = tx.run(
                cypher,
                workspace_id=workspace_id,
                dec_id=dec_id,
                offset=offset,
                limit=limit,
            )
            return [
                {
                    "source_id": rec["source_id"],
                    "source_labels": list(rec["source_labels"] or []),
                    "relationship_type": rec["relationship_type"],
                    "target_id": rec["target_id"],
                    "target_labels": list(rec["target_labels"] or []),
                    "properties": dict(rec["props"] or {}),
                }
                for rec in res
            ]

        return self._run_with_retry(lambda session: session.execute_read(_read))

    def get_decision_subgraph(
        self, *, workspace_id: str, decision_id: str
    ) -> dict[str, Any] | None:
        def _read(tx: Any) -> dict[str, Any] | None:
            center_res = tx.run(
                "MATCH (d:Decision {id: $decision_id, workspace_id: $workspace_id}) "
                "RETURN d.id AS id, labels(d) AS labels, properties(d) AS props",
                decision_id=decision_id,
                workspace_id=workspace_id,
            )
            center_rec = center_res.single()
            if center_rec is None:
                return None

            center = {
                "id": center_rec["id"],
                "labels": list(center_rec["labels"] or []),
                "properties": dict(center_rec["props"] or {}),
            }

            edge_res = tx.run(
                "MATCH (d:Decision {id: $decision_id, workspace_id: $workspace_id})-[r]-(n {workspace_id: $workspace_id}) "
                "RETURN startNode(r).id AS source_id, labels(startNode(r)) AS source_labels, "
                "type(r) AS relationship_type, endNode(r).id AS target_id, labels(endNode(r)) AS target_labels, "
                "properties(r) AS rprops, n.id AS neighbor_id, labels(n) AS neighbor_labels, properties(n) AS nprops",
                decision_id=decision_id,
                workspace_id=workspace_id,
            )
            neighbors: dict[str, dict[str, Any]] = {}
            relationships: list[dict[str, Any]] = []
            for rec in edge_res:
                nid = rec["neighbor_id"]
                if nid not in neighbors:
                    neighbors[nid] = {
                        "id": nid,
                        "labels": list(rec["neighbor_labels"] or []),
                        "properties": dict(rec["nprops"] or {}),
                    }
                relationships.append(
                    {
                        "source_id": rec["source_id"],
                        "source_labels": list(rec["source_labels"] or []),
                        "relationship_type": rec["relationship_type"],
                        "target_id": rec["target_id"],
                        "target_labels": list(rec["target_labels"] or []),
                        "properties": dict(rec["rprops"] or {}),
                    }
                )
            return {
                "decision": center,
                "neighbors": list(neighbors.values()),
                "relationships": relationships,
            }

        return self._run_with_retry(lambda session: session.execute_read(_read))

    def get_stats(self, *, workspace_id: str) -> dict[str, Any]:
        def _read(tx: Any) -> dict[str, Any]:
            node_rows = tx.run(
                "MATCH (n {workspace_id: $workspace_id}) "
                "UNWIND labels(n) AS lbl "
                "RETURN lbl AS label, count(*) AS cnt",
                workspace_id=workspace_id,
            )
            node_counts = {rec["label"]: int(rec["cnt"]) for rec in node_rows}

            rel_rows = tx.run(
                "MATCH (a {workspace_id: $workspace_id})-[r]->(b {workspace_id: $workspace_id}) "
                "RETURN type(r) AS rel_type, count(r) AS cnt",
                workspace_id=workspace_id,
            )
            rel_counts = {rec["rel_type"]: int(rec["cnt"]) for rec in rel_rows}
            return {
                "workspace_id": workspace_id,
                "total_nodes": sum(node_counts.values()),
                "total_relationships": sum(rel_counts.values()),
                "node_counts_by_label": node_counts,
                "relationship_counts_by_type": rel_counts,
            }

        return self._run_with_retry(lambda session: session.execute_read(_read))

    def delete_workspace_graph(self, *, workspace_id: str) -> int:
        def _write(tx: Any) -> int:
            res = tx.run(
                "MATCH (n {workspace_id: $workspace_id}) DETACH DELETE n RETURN count(n) AS deleted",
                workspace_id=workspace_id,
            )
            rec = res.single()
            return int(rec["deleted"]) if rec else 0

        return self._run_with_retry(lambda session: session.execute_write(_write))
