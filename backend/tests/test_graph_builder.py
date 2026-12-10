from types import SimpleNamespace
from typing import Any

import pytest
from agents.graph_builder import (
    DecisionGraphInput,
    DecisionLinkGraphInput,
    GraphBuilderAgent,
    GraphBuilderConfig,
    GraphBuilderPersistenceError,
    Neo4jGraphRepository,
    make_node_id,
)
from fastapi.testclient import TestClient
from neo4j.exceptions import ServiceUnavailable
from sqlalchemy.orm import Session

from app.models.decision import Decision, DecisionCandidate, DecisionLink
from app.models.ingestion import ClassificationResult, CleanItem, RawItem
from app.services.rbac import bootstrap_workspace_and_admin
from app.tasks.graph import build_workspace_graph_task


def _login(client: TestClient, email: str, password: str) -> str:
    resp = client.post("/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


class _FakeResult:
    def __init__(
        self,
        records: list[dict[str, Any]] | None = None,
        *,
        nodes_created: int = 0,
        rels_created: int = 0,
    ) -> None:
        self._records = records or []
        self._nodes_created = nodes_created
        self._rels_created = rels_created

    def __iter__(self):
        return iter(self._records)

    def single(self) -> dict[str, Any] | None:
        return self._records[0] if self._records else None

    def consume(self) -> Any:
        return SimpleNamespace(
            counters=SimpleNamespace(
                nodes_created=self._nodes_created,
                relationships_created=self._rels_created,
            )
        )


class _FakeTx:
    def __init__(self, store: "_FakeNeo4jStore") -> None:
        self.store = store

    def run(self, cypher: str, **params: Any) -> _FakeResult:
        return self.store.execute(cypher, params)


class _FakeSession:
    def __init__(self, store: "_FakeNeo4jStore") -> None:
        self.store = store

    def __enter__(self) -> "_FakeSession":
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def execute_write(self, fn: Any) -> Any:
        if self.store.failures_remaining > 0:
            self.store.failures_remaining -= 1
            raise ServiceUnavailable("Transient Neo4j unavailable")
        return fn(_FakeTx(self.store))

    def execute_read(self, fn: Any) -> Any:
        if self.store.failures_remaining > 0:
            self.store.failures_remaining -= 1
            raise ServiceUnavailable("Transient Neo4j unavailable")
        return fn(_FakeTx(self.store))


class _FakeNeo4jStore:
    """In-memory parameterized Cypher mock for isolated unit/API tests."""

    def __init__(self, *, fail_times: int = 0) -> None:
        self.nodes: dict[str, dict[str, Any]] = {}
        self.edges: dict[tuple[str, str, str], dict[str, Any]] = {}
        self.constraints: list[str] = []
        self.failures_remaining = fail_times

    def session(self) -> _FakeSession:
        return _FakeSession(self)

    def execute(self, cypher: str, params: dict[str, Any]) -> _FakeResult:
        if cypher.startswith("CREATE CONSTRAINT"):
            self.constraints.append(cypher)
            return _FakeResult()

        if "UNWIND $rows AS row" in cypher and "MERGE (n:" in cypher:
            label = cypher.split("MERGE (n:")[1].split(" ")[0]
            ws_id = params["workspace_id"]
            created = 0
            for row in params["rows"]:
                nid = row["id"]
                if nid not in self.nodes:
                    self.nodes[nid] = {
                        "id": nid,
                        "labels": [label],
                        "properties": {**row["props"], "workspace_id": ws_id},
                    }
                    created += 1
                else:
                    self.nodes[nid]["properties"].update(row["props"])
                    self.nodes[nid]["properties"]["workspace_id"] = ws_id
            return _FakeResult(nodes_created=created)

        if "UNWIND $rows AS row" in cypher and "MERGE (a)-[r:" in cypher:
            rel_type = cypher.split("MERGE (a)-[r:")[1].split("]")[0]
            ws_id = params["workspace_id"]
            created = 0
            for row in params["rows"]:
                fid = row["from_id"]
                tid = row["to_id"]
                fn = self.nodes.get(fid)
                tn = self.nodes.get(tid)
                if not fn or not tn:
                    continue
                if fn["properties"]["workspace_id"] != ws_id or tn["properties"]["workspace_id"] != ws_id:
                    continue
                key = (fid, rel_type, tid)
                if key not in self.edges:
                    self.edges[key] = {
                        "source_id": fid,
                        "source_labels": fn["labels"],
                        "relationship_type": rel_type,
                        "target_id": tid,
                        "target_labels": tn["labels"],
                        "properties": {**row["props"], "workspace_id": ws_id},
                    }
                    created += 1
                else:
                    self.edges[key]["properties"].update(row["props"])
                    self.edges[key]["properties"]["workspace_id"] = ws_id
            return _FakeResult(rels_created=created)

        ws_id = params.get("workspace_id")
        if "RETURN n.id AS id, labels(n) AS labels" in cypher:
            label_filter = None
            if "MATCH (n:" in cypher:
                label_filter = cypher.split("MATCH (n:")[1].split(" ")[0]
            q = params.get("q", "")
            matched = []
            for n in sorted(self.nodes.values(), key=lambda x: x["id"]):
                if n["properties"].get("workspace_id") != ws_id:
                    continue
                if label_filter and label_filter not in n["labels"]:
                    continue
                searchable = str(
                    n["properties"].get("title")
                    or n["properties"].get("name")
                    or n["properties"].get("source_id")
                    or n["id"]
                ).lower()
                if q and q not in searchable:
                    continue
                matched.append(
                    {"id": n["id"], "labels": n["labels"], "props": n["properties"]}
                )
            off = params.get("offset", 0)
            lim = params.get("limit", 100)
            return _FakeResult(matched[off : off + lim])

        if "RETURN a.id AS source_id" in cypher:
            rel_filter = None
            if "-[r:" in cypher:
                rel_filter = cypher.split("-[r:")[1].split("]")[0]
            dec_id = params.get("dec_id", "")
            matched_e = []
            for e in sorted(
                self.edges.values(),
                key=lambda x: (x["relationship_type"], x["source_id"], x["target_id"]),
            ):
                if e["properties"].get("workspace_id") != ws_id:
                    continue
                if rel_filter and e["relationship_type"] != rel_filter:
                    continue
                if dec_id and e["source_id"] != dec_id and e["target_id"] != dec_id:
                    continue
                matched_e.append(
                    {
                        "source_id": e["source_id"],
                        "source_labels": e["source_labels"],
                        "relationship_type": e["relationship_type"],
                        "target_id": e["target_id"],
                        "target_labels": e["target_labels"],
                        "props": e["properties"],
                    }
                )
            off = params.get("offset", 0)
            lim = params.get("limit", 200)
            return _FakeResult(matched_e[off : off + lim])

        if "MATCH (d:Decision {id: $decision_id" in cypher and "RETURN d.id AS id" in cypher:
            did = params["decision_id"]
            n = self.nodes.get(did)
            if not n or n["properties"].get("workspace_id") != ws_id:
                return _FakeResult([])
            return _FakeResult([{"id": n["id"], "labels": n["labels"], "props": n["properties"]}])

        if "RETURN startNode(r).id AS source_id" in cypher:
            did = params["decision_id"]
            recs = []
            for e in self.edges.values():
                if e["properties"].get("workspace_id") != ws_id:
                    continue
                if e["source_id"] == did:
                    nbr = self.nodes[e["target_id"]]
                elif e["target_id"] == did:
                    nbr = self.nodes[e["source_id"]]
                else:
                    continue
                recs.append(
                    {
                        "source_id": e["source_id"],
                        "source_labels": e["source_labels"],
                        "relationship_type": e["relationship_type"],
                        "target_id": e["target_id"],
                        "target_labels": e["target_labels"],
                        "rprops": e["properties"],
                        "neighbor_id": nbr["id"],
                        "neighbor_labels": nbr["labels"],
                        "nprops": nbr["properties"],
                    }
                )
            return _FakeResult(recs)

        if "RETURN lbl AS label, count(*) AS cnt" in cypher:
            counts: dict[str, int] = {}
            for n in self.nodes.values():
                if n["properties"].get("workspace_id") == ws_id:
                    for lbl in n["labels"]:
                        counts[lbl] = counts.get(lbl, 0) + 1
            return _FakeResult([{"label": k, "cnt": v} for k, v in counts.items()])

        if "RETURN type(r) AS rel_type, count(r) AS cnt" in cypher:
            rcounts: dict[str, int] = {}
            for e in self.edges.values():
                if e["properties"].get("workspace_id") == ws_id:
                    rt = e["relationship_type"]
                    rcounts[rt] = rcounts.get(rt, 0) + 1
            return _FakeResult([{"rel_type": k, "cnt": v} for k, v in rcounts.items()])

        return _FakeResult()


def test_graph_builder_entities_relationships_idempotency_and_missing_fields() -> None:
    store = _FakeNeo4jStore()
    repo = Neo4jGraphRepository(
        driver=store, config=GraphBuilderConfig(max_retries=2, retry_base_delay_seconds=0.0)
    )
    agent = GraphBuilderAgent(repository=repo)

    d1 = DecisionGraphInput(
        id="dec-1",
        workspace_id="ws-a",
        title="Adopt Stripe Billing for Q3 subscription metering",
        summary="Selected Stripe Billing over Chargebee for webhook support.",
        rationale=["Native webhooks save engineering time"],
        options_considered=[
            {"name": "Stripe Billing", "selected": True, "rejected_because": None},
            {"name": "Chargebee", "selected": False, "rejected_because": "Lacked EU residency"},
        ],
        decided_by=["Elena Rostova", "Payments Team"],
        decided_at="2026-06-10",
        status="superseded",
        confidence=0.92,
        tags=["Stripe Billing", "ADR-021 Rollout", "Checkout Feature", "Compliance"],
        evidence=[
            {
                "source": "slack",
                "source_id": "slack-msg-1",
                "author": "Elena Rostova",
                "channel_or_subject": "#payments",
                "claim": "title",
                "raw_start": 10,
                "raw_end": 75,
            }
        ],
        dependencies=[],
    )
    d2 = DecisionGraphInput(
        id="dec-2",
        workspace_id="ws-a",
        title="Migrate to Paddle for EU VAT",
        summary="Replaces Stripe Billing with Paddle due to EU VAT handling.",
        rationale=["Built-in merchant of record"],
        options_considered=[{"name": "Paddle", "selected": True, "rejected_because": None}],
        decided_by=["Elena Rostova"],
        decided_at="2026-06-20",
        status="active",
        confidence=0.89,
        tags=["Stripe Billing", "Paddle"],
        evidence=[
            {
                "source": "drive",
                "source_id": "drive-adr-21",
                "author": "Elena Rostova",
                "channel_or_subject": "ADR-021",
                "claim": "summary",
                "raw_start": 0,
                "raw_end": 55,
            }
        ],
        dependencies=[{"id": "dec-1", "relation": "SUPERSEDES"}],
    )
    # Missing optional metadata decision (no owner, no tags, no options, no evidence source_id)
    d_incomplete = DecisionGraphInput(
        id="dec-3",
        workspace_id="ws-a",
        title="Audit billing timeout retries",
        summary="Incomplete metadata record.",
        rationale=[],
        options_considered=[],
        decided_by=[],
        decided_at="2026-06-21",
        status="disputed",
        confidence=0.58,
        tags=[],
        evidence=[{"source": "slack", "source_id": ""}],
        dependencies=[],
    )
    links = [
        DecisionLinkGraphInput(
            id="lnk-sup",
            workspace_id="ws-a",
            source_candidate_id="c2",
            target_candidate_id="c1",
            source_decision_id="dec-2",
            target_decision_id="dec-1",
            relationship_type="supersedes",
            confidence=0.9,
            detection_reason="Replaced by Paddle",
            evidence=[],
            graph_payload={},
        ),
        DecisionLinkGraphInput(
            id="lnk-conf",
            workspace_id="ws-a",
            source_candidate_id="c2",
            target_candidate_id="c3",
            source_decision_id="dec-2",
            target_decision_id="dec-3",
            relationship_type="conflicts_with",
            confidence=0.81,
            detection_reason="Disputed timeout ownership",
            evidence=[],
            graph_payload={},
        ),
        # Cross-workspace link attempt must be safely filtered out
        DecisionLinkGraphInput(
            id="lnk-cross",
            workspace_id="ws-b",
            source_candidate_id="c9",
            target_candidate_id="c1",
            source_decision_id="dec-other-ws",
            target_decision_id="dec-1",
            relationship_type="conflicts_with",
            confidence=0.95,
            detection_reason="Cross-workspace should never appear",
            evidence=[],
            graph_payload={},
        ),
    ]

    res1 = agent.build_workspace_graph(workspace_id="ws-a", decisions=[d1, d2, d_incomplete], links=links)
    assert res1.decisions_processed == 3
    assert res1.nodes_created == res1.nodes_upserted
    assert res1.relationships_created == res1.relationships_upserted
    assert res1.node_counts_by_label["Decision"] == 3
    assert res1.node_counts_by_label["Person"] == 1  # Elena deduplicated across d1 & d2
    assert res1.node_counts_by_label["Team"] == 1
    assert res1.node_counts_by_label["Vendor"] >= 2  # Stripe Billing + Paddle deduplicated
    assert res1.node_counts_by_label["Project"] >= 1
    assert res1.node_counts_by_label["Feature"] >= 1
    assert res1.node_counts_by_label["Topic"] >= 1
    assert res1.node_counts_by_label["Option"] == 1  # Chargebee rejected
    assert res1.node_counts_by_label["Message"] == 1
    assert res1.node_counts_by_label["Document"] == 1
    assert res1.relationship_counts_by_type["MADE"] == 2
    assert res1.relationship_counts_by_type["MEMBER_OF"] == 1
    assert res1.relationship_counts_by_type["REJECTED"] == 1
    assert res1.relationship_counts_by_type["SUPPORTED_BY"] == 2
    assert res1.relationship_counts_by_type["SUPERSEDES"] == 1
    assert res1.relationship_counts_by_type["CONFLICTS_WITH"] == 1

    # Sensitive raw text should never be persisted in Neo4j properties
    for node in store.nodes.values():
        assert "raw_text" not in node["properties"]
        assert "cleaned_text" not in node["properties"]

    # Second identical execution must be idempotent (0 new nodes/relationships created)
    res2 = agent.build_workspace_graph(workspace_id="ws-a", decisions=[d1, d2, d_incomplete], links=links)
    assert res2.nodes_created == 0
    assert res2.relationships_created == 0
    assert res2.nodes_upserted == res1.nodes_upserted

    # Workspace-scoped node IDs prevent collisions between workspaces for identical entity names
    assert make_node_id("ws-a", "Vendor", "Stripe Billing") != make_node_id(
        "ws-b", "Vendor", "Stripe Billing"
    )


def test_graph_builder_neo4j_retries_and_failure_handling() -> None:
    # Two transient failures followed by success on attempt 3
    retrying_store = _FakeNeo4jStore(fail_times=2)
    repo = Neo4jGraphRepository(
        driver=retrying_store, config=GraphBuilderConfig(max_retries=3, retry_base_delay_seconds=0.0)
    )
    agent = GraphBuilderAgent(repository=repo)
    dec = DecisionGraphInput(
        id="dec-retry",
        workspace_id="ws-r",
        title="Retry test decision",
        summary="Testing retry recovery.",
        rationale=[],
        options_considered=[],
        decided_by=["Elena"],
        decided_at="2026-06-15",
        status="active",
        confidence=0.9,
        tags=[],
        evidence=[],
        dependencies=[],
    )
    res = agent.build_workspace_graph(
        workspace_id="ws-r", decisions=[dec], links=[], ensure_constraints=False
    )
    assert res.nodes_created == 2

    # Exhausting max_retries raises GraphBuilderPersistenceError cleanly
    failing_store = _FakeNeo4jStore(fail_times=5)
    repo_fail = Neo4jGraphRepository(
        driver=failing_store, config=GraphBuilderConfig(max_retries=2, retry_base_delay_seconds=0.0)
    )
    with pytest.raises(GraphBuilderPersistenceError, match="after 2 attempts"):
        GraphBuilderAgent(repository=repo_fail).build_workspace_graph(
            workspace_id="ws-r", decisions=[dec], links=[], ensure_constraints=False
        )


def test_graph_api_rbac_workspace_isolation_and_celery_task(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_store = _FakeNeo4jStore()
    monkeypatch.setattr("app.services.graph_builder_service.get_neo4j_driver", lambda: fake_store)

    tok_a = _login(client, "elena@acmecorp.com", "StrongAdminPassword!1")
    h_a = {"Authorization": f"Bearer {tok_a}"}
    ws_a_id = client.get("/auth/me", headers=h_a).json()["workspace_id"]

    # Seed Decision & DecisionLink rows directly for Workspace A
    raw = RawItem(
        workspace_id=ws_a_id,
        source="slack",
        source_id="slk-g-1",
        raw_text="SENSITIVE_SECRET_TEXT: Approved Stripe over Chargebee",
        content_hash="h1",
    )
    db_session.add(raw)
    db_session.flush()
    clean = CleanItem(
        workspace_id=ws_a_id,
        raw_item_id=raw.id,
        source="slack",
        source_id="slk-g-1",
        cleaned_text="Approved Stripe over Chargebee",
        source_content_hash="h1",
        clean_hash="ch1",
    )
    db_session.add(clean)
    db_session.flush()
    cls = ClassificationResult(
        workspace_id=ws_a_id,
        clean_item_id=clean.id,
        is_decision_relevant=True,
        relevance_score=0.9,
        classification_label="decision_with_rationale",
        reasoning="Decision with options",
        detected_signals={},
        clean_hash="ch1",
    )
    db_session.add(cls)
    db_session.flush()
    c1 = DecisionCandidate(
        workspace_id=ws_a_id,
        clean_item_id=clean.id,
        classification_result_id=cls.id,
        raw_item_id=raw.id,
        source="slack",
        source_id="slk-g-1",
        title="Adopt Stripe",
        summary="Selected Stripe",
        confidence=0.92,
        clean_hash="ch1",
    )
    db_session.add(c1)
    db_session.flush()

    dec_a1 = Decision(
        workspace_id=ws_a_id,
        title="Adopt Stripe Billing",
        summary="Selected Stripe Billing over Chargebee.",
        rationale=["Webhook support"],
        options_considered=[
            {"name": "Stripe Billing", "selected": True, "rejected_because": None},
            {"name": "Chargebee", "selected": False, "rejected_because": "Tax gap"},
        ],
        decided_by=["Elena Rostova", "Platform Team"],
        decided_at="2026-06-10",
        status="active",
        confidence=0.92,
        tags=["Stripe Billing", "Checkout Feature"],
        evidence=[{"source": "slack", "source_id": "slk-g-1", "claim": "title", "raw_start": 0, "raw_end": 20}],
        dependencies=[],
        history=[],
    )
    dec_a2 = Decision(
        workspace_id=ws_a_id,
        title="Deprecate Chargebee fallback",
        summary="Superseded Chargebee trial integration.",
        rationale=["Single provider focus"],
        options_considered=[],
        decided_by=["Elena Rostova"],
        decided_at="2026-06-15",
        status="superseded",
        confidence=0.88,
        tags=["Chargebee"],
        evidence=[],
        dependencies=[],
        history=[],
    )
    db_session.add_all([dec_a1, dec_a2])
    db_session.flush()
    db_session.add(
        DecisionLink(
            workspace_id=ws_a_id,
            source_candidate_id=c1.id,
            target_candidate_id=c1.id,
            source_decision_id=dec_a1.id,
            target_decision_id=dec_a2.id,
            relationship_type="supersedes",
            confidence=0.91,
            evidence=[],
            detection_reason="Stripe Billing replaced Chargebee trial",
            score_breakdown={},
            graph_payload={},
        )
    )
    db_session.commit()

    build_resp = client.post("/graph/build", headers=h_a)
    assert build_resp.status_code == 200, build_resp.text
    bbody = build_resp.json()
    assert bbody["decisions_processed"] == 2
    assert bbody["nodes_created"] > 0
    assert "SENSITIVE_SECRET_TEXT" not in str(fake_store.nodes)

    # Read endpoints return workspace A graph data
    nodes_resp = client.get("/graph/nodes", headers=h_a)
    assert nodes_resp.status_code == 200
    assert len(nodes_resp.json()) == bbody["nodes_upserted"]

    rels_resp = client.get("/graph/relationships?rel_type=SUPERSEDES", headers=h_a)
    assert rels_resp.status_code == 200
    assert len(rels_resp.json()) == 1

    sub_resp = client.get(f"/graph/decisions/{dec_a1.id}", headers=h_a)
    assert sub_resp.status_code == 200
    assert sub_resp.json()["decision"]["id"] == dec_a1.id

    stats_resp = client.get("/graph/stats", headers=h_a)
    assert stats_resp.status_code == 200
    assert stats_resp.json()["total_nodes"] == bbody["nodes_upserted"]

    # Editor & Viewer RBAC
    for name, email, role in [
        ("Priya Graph", "priya.grp@acmecorp.com", "Editor"),
        ("Devon Graph", "devon.grp@acmecorp.com", "Viewer"),
    ]:
        client.post(
            "/workspaces/members",
            headers=h_a,
            json={"name": name, "email": email, "password": "RolePassword!1", "role_name": role},
        )
        tok = _login(client, email, "RolePassword!1")
        h_role = {"Authorization": f"Bearer {tok}"}
        assert client.get("/graph/nodes", headers=h_role).status_code == 200
        assert client.get("/graph/relationships", headers=h_role).status_code == 200
        assert client.get("/graph/stats", headers=h_role).status_code == 200
        assert client.get(f"/graph/decisions/{dec_a1.id}", headers=h_role).status_code == 200
        assert client.post("/graph/build", headers=h_role).status_code == 403
        assert client.post("/graph/build/async", headers=h_role).status_code == 403

    # Workspace B isolation + Celery async & task execution
    ws_b, _ = bootstrap_workspace_and_admin(
        db_session,
        workspace_name="Graph WS B",
        admin_name="Admin B",
        admin_email="adminb.grp@wsb.com",
        admin_password="AdminBPassword!1",
    )
    tok_b = _login(client, "adminb.grp@wsb.com", "AdminBPassword!1")
    h_b = {"Authorization": f"Bearer {tok_b}"}

    assert client.get("/graph/nodes", headers=h_b).json() == []
    assert client.get("/graph/relationships", headers=h_b).json() == []
    assert client.get(f"/graph/decisions/{dec_a1.id}", headers=h_b).status_code == 404
    assert client.get("/graph/stats", headers=h_b).json()["total_nodes"] == 0

    db_session.add(
        Decision(
            workspace_id=ws_b.id,
            title="WS B Adopt Kafka",
            summary="Kafka for WS B",
            rationale=[],
            options_considered=[],
            decided_by=["Admin B"],
            decided_at="2026-06-15",
            status="active",
            confidence=0.9,
            tags=["Kafka"],
            evidence=[],
            dependencies=[],
            history=[],
        )
    )
    db_session.commit()

    monkeypatch.setattr(
        "app.routers.graph.build_workspace_graph_task.delay",
        lambda **kwargs: SimpleNamespace(id="grp-task-001"),
    )
    async_resp = client.post("/graph/build/async", headers=h_b)
    assert async_resp.status_code == 202
    assert async_resp.json()["task_id"] == "grp-task-001"

    class _Ctx:
        def __enter__(self) -> Session:
            return db_session

        def __exit__(self, *args: object) -> None:
            return None

    monkeypatch.setattr("app.tasks.graph.get_session_factory", lambda: (lambda: _Ctx()))
    task_out = build_workspace_graph_task.run(workspace_id=ws_b.id)
    assert task_out["decisions_processed"] == 1
    assert task_out["nodes_created"] > 0
    assert client.get("/graph/stats", headers=h_b).json()["total_nodes"] == task_out["nodes_created"]
