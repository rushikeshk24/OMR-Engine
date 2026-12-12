from collections import deque
from typing import Any

import pytest
from agents.graph_builder import Neo4jGraphRepository
from agents.impact_analysis import (
    ImpactAnalysisConfig,
    ImpactAnalyzerAgent,
    ImpactTargetNotFoundError,
    categorize_risk,
)
from fastapi.testclient import TestClient
from neo4j.exceptions import ServiceUnavailable
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models.governance import AuditLog
from app.models.ingestion import CleanItem, RawItem
from app.models.workspace import Role, User
from app.services.rbac import bootstrap_workspace_and_admin


def _login(client: TestClient, email: str, password: str) -> str:
    resp = client.post("/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


class _ImpactNeo4jMock:
    """In-memory property-graph mock executing BFS path queries respecting workspace_id."""

    def __init__(self, *, fail_all: bool = False) -> None:
        self.fail_all = fail_all
        self.nodes: dict[str, dict[str, Any]] = {}
        self.edges: list[dict[str, Any]] = []

    def add_node(self, node_id: str, labels: list[str], props: dict[str, Any]) -> None:
        self.nodes[node_id] = {"id": node_id, "labels": labels, "props": {"id": node_id, **props}}

    def add_edge(
        self,
        start_id: str,
        end_id: str,
        rel_type: str,
        props: dict[str, Any] | None = None,
    ) -> None:
        self.edges.append(
            {"start_id": start_id, "end_id": end_id, "type": rel_type, "props": dict(props or {})}
        )

    def session(self):
        parent = self

        class _Res:
            def __init__(self, rows: list[dict[str, Any]]) -> None:
                self._rows = rows

            def single(self):
                return self._rows[0] if self._rows else None

            def __iter__(self):
                return iter(self._rows)

        class _Tx:
            def run(self, cypher: str, **params: Any):
                ws_id = params["workspace_id"]
                if "RETURN root.id AS id" in cypher:
                    target = params["entity_id"]
                    t_low = target.lower()
                    for nid, nd in parent.nodes.items():
                        p = nd["props"]
                        if p.get("workspace_id") != ws_id:
                            continue
                        if (
                            nid == target
                            or str(p.get("name") or "").lower() == t_low
                            or str(p.get("title") or "").lower() == t_low
                            or str(p.get("source_id") or "").lower() == t_low
                        ):
                            return _Res([{"id": nid, "labels": nd["labels"], "props": nd["props"]}])
                    return _Res([])

                if "MATCH p = (root" in cypher:
                    root_id = params["root_id"]
                    import re

                    m = re.search(r"\*1\.\.(\d+)", cypher)
                    max_d = int(m.group(1)) if m else 2
                    max_paths = int(params.get("max_paths") or 250)

                    out_paths: list[dict[str, Any]] = []
                    q: deque[tuple[list[dict[str, Any]], list[dict[str, Any]]]] = deque(
                        [([parent.nodes[root_id]], [])]
                    )
                    while q and len(out_paths) < max_paths:
                        cur_nodes, cur_rels = q.popleft()
                        if len(cur_rels) >= max_d:
                            continue
                        last_id = cur_nodes[-1]["id"]
                        visited_ids = {n["id"] for n in cur_nodes}
                        for e in parent.edges:
                            nxt_id = None
                            if e["start_id"] == last_id:
                                nxt_id = e["end_id"]
                            elif e["end_id"] == last_id:
                                nxt_id = e["start_id"]
                            if not nxt_id or nxt_id in visited_ids:
                                continue
                            nxt_node = parent.nodes.get(nxt_id)
                            if not nxt_node or nxt_node["props"].get("workspace_id") != ws_id:
                                continue
                            new_nodes = [*cur_nodes, nxt_node]
                            new_rels = [*cur_rels, e]
                            out_paths.append({"nodes": new_nodes, "rels": new_rels})
                            q.append((new_nodes, new_rels))
                    return _Res(out_paths)

                return _Res([])

        class _Sess:
            def __enter__(self):
                return self

            def __exit__(self, *args: object):
                return None

            def execute_read(self, fn):
                if parent.fail_all:
                    raise ServiceUnavailable("Simulated Neo4j outage")
                return fn(_Tx())

        return _Sess()


def _seed_rich_graph(neo: _ImpactNeo4jMock, ws_a: str = "ws-a", ws_b: str = "ws-b") -> None:
    # Workspace A: Checkout Redesign (Feature) <- ABOUT <- dec-1 (Adopt Stripe)
    #   <- DEPENDS_ON <- dec-2 (Billing Webhook Retry, status=disputed)
    #   <- SUPERSEDES <- dec-0 (Legacy Braintree)
    #   dec-1 <- CONFLICTS_WITH -> dec-3 (Evaluate Adyen)
    #   Person(Elena) -MADE-> dec-1, Person(Elena) -MEMBER_OF-> Team(Payments)
    #   dec-1 -SUPPORTED_BY-> Message(msg-1)
    #   dec-2 -ABOUT-> Project(Checkout Revamp)
    #   dec-2 -SUPPORTED_BY-> Document(doc-priv)
    neo.add_node("feat-checkout", ["Feature"], {"workspace_id": ws_a, "name": "Checkout Redesign"})
    neo.add_node(
        "dec-1",
        ["Decision"],
        {
            "workspace_id": ws_a,
            "title": "Adopt Stripe Billing",
            "summary": "Selected Stripe for checkout webhooks.",
            "status": "active",
            "confidence": 0.92,
        },
    )
    neo.add_node(
        "dec-2",
        ["Decision"],
        {
            "workspace_id": ws_a,
            "title": "Implement Webhook Idempotency Queue",
            "summary": "Depends on Stripe webhook events.",
            "status": "disputed",
            "confidence": 0.78,
        },
    )
    neo.add_node(
        "dec-3",
        ["Decision"],
        {
            "workspace_id": ws_a,
            "title": "Dual-Gateway Adyen Fallback",
            "summary": "Conflicting gateway proposal.",
            "status": "disputed",
            "confidence": 0.61,
        },
    )
    neo.add_node("proj-revamp", ["Project"], {"workspace_id": ws_a, "name": "Checkout Revamp Q4"})
    neo.add_node("person-elena", ["Person"], {"workspace_id": ws_a, "name": "Elena Rostova"})
    neo.add_node("team-pay", ["Team"], {"workspace_id": ws_a, "name": "Payments Team"})
    neo.add_node(
        "msg-1",
        ["Message"],
        {
            "workspace_id": ws_a,
            "source": "slack",
            "source_id": "slk-imp-1",
            "author": "Elena Rostova",
            "url": "https://slack/imp-1",
        },
    )
    neo.add_node(
        "doc-priv",
        ["Document"],
        {
            "workspace_id": ws_a,
            "source": "drive",
            "source_id": "drv-imp-secret",
            "author": "CFO",
            "url": "https://drive/secret",
        },
    )
    neo.add_node(
        "isolated-dec",
        ["Decision"],
        {"workspace_id": ws_a, "title": "Isolated Minor Note", "status": "active"},
    )

    neo.add_edge("dec-1", "feat-checkout", "ABOUT")
    neo.add_edge("dec-2", "dec-1", "DEPENDS_ON", {"reason": "webhook delivery"})
    neo.add_edge("dec-1", "dec-3", "CONFLICTS_WITH", {"detection_reason": "overlapping vendor"})
    neo.add_edge("person-elena", "dec-1", "MADE")
    neo.add_edge("person-elena", "team-pay", "MEMBER_OF")
    neo.add_edge(
        "dec-1",
        "msg-1",
        "SUPPORTED_BY",
        {"claim": "Stripe selected", "raw_start": 10, "raw_end": 42},
    )
    neo.add_edge("dec-2", "proj-revamp", "ABOUT")
    neo.add_edge("dec-2", "doc-priv", "SUPPORTED_BY", {"claim": "Pricing sheet"})

    # Workspace B node (isolated)
    neo.add_node(
        "dec-ws-b",
        ["Decision"],
        {"workspace_id": ws_b, "title": "Workspace B Secret Decision", "status": "active"},
    )


def test_impact_agent_direct_indirect_depth_paths_and_risk_scoring() -> None:
    neo = _ImpactNeo4jMock()
    _seed_rich_graph(neo)
    agent = ImpactAnalyzerAgent(repository=Neo4jGraphRepository(driver=neo))

    # 1. Depth = 1 from dec-1 captures direct hop-1 impacts only
    res_d1 = agent.analyze(workspace_id="ws-a", entity_id="dec-1", depth=1)
    assert res_d1.entity_id == "dec-1"
    assert res_d1.entity_name == "Adopt Stripe Billing"
    assert res_d1.depth == 1
    assert res_d1.indirect_impact_count == 0
    assert res_d1.direct_impact_count >= 4  # dec-2, dec-3, feat-checkout, person-elena, msg-1
    assert any(d.id == "dec-2" and d.relation == "depended_on_by" for d in res_d1.affected_decisions)
    assert any(d.id == "msg-1" for d in res_d1.affected_documents)
    assert any(r.source_id == "slk-imp-1" for r in res_d1.supporting_references)
    assert all(i.is_inferred is False for i in [*res_d1.affected_decisions, *res_d1.affected_documents])

    # 2. Depth = 2 also uncovers cascading multi-hop Team, Project, and Document (inferred)
    res_d2 = agent.analyze(workspace_id="ws-a", entity_id="Adopt Stripe Billing", depth=2)
    assert res_d2.entity_id == "dec-1"
    assert res_d2.indirect_impact_count >= 3
    assert any(t.id == "team-pay" and t.is_inferred is True for t in res_d2.affected_teams)
    assert any(p.id == "proj-revamp" and p.impact_type == "indirect" for p in res_d2.affected_projects)
    assert res_d2.risk_level == "High"
    assert res_d2.risk_score >= 70.0
    assert len(res_d2.risk_factors) == 6
    assert abs(sum(f.weight for f in res_d2.risk_factors) - 1.0) < 1e-6

    # 3. Entity lookup by Feature name works & traverses outward
    res_feat = agent.analyze(workspace_id="ws-a", entity_id="Checkout Redesign", depth=2)
    assert res_feat.entity_id == "feat-checkout"
    assert any(d.id == "dec-1" for d in res_feat.affected_decisions)

    # 4. Isolated node has Low risk and 0 affected items (never invents edges)
    res_iso = agent.analyze(workspace_id="ws-a", entity_id="isolated-dec", depth=2)
    assert res_iso.risk_level == "Low"
    assert res_iso.direct_impact_count == 0
    assert res_iso.indirect_impact_count == 0

    # 5. Threshold categorization consistency
    cfg = ImpactAnalysisConfig()
    assert categorize_risk(0.75, cfg) == "High"
    assert categorize_risk(0.50, cfg) == "Medium"
    assert categorize_risk(0.20, cfg) == "Low"

    # 6. Cross-workspace entity lookup raises ImpactTargetNotFoundError
    with pytest.raises(ImpactTargetNotFoundError):
        agent.analyze(workspace_id="ws-a", entity_id="dec-ws-b", depth=2)


def test_impact_api_rbac_acl_isolation_audit_and_neo4j_outage(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    tok_a = _login(client, "elena@acmecorp.com", "StrongAdminPassword!1")
    h_a = {"Authorization": f"Bearer {tok_a}"}
    ws_a_id = client.get("/auth/me", headers=h_a).json()["workspace_id"]

    ws_b, _ = bootstrap_workspace_and_admin(
        db_session,
        workspace_name="Impact WS B",
        admin_name="Impact Admin B",
        admin_email="impact.b@wsb.com",
        admin_password="AdminBPassword!1",
    )

    neo = _ImpactNeo4jMock()
    _seed_rich_graph(neo, ws_a=ws_a_id, ws_b=ws_b.id)

    # Mark drv-imp-secret as restricted CleanItem in Postgres
    raw_priv = RawItem(
        id="raw-imp-priv",
        workspace_id=ws_a_id,
        source="drive",
        source_id="drv-imp-secret",
        raw_text="Restricted CFO document.",
        content_hash="raw-imp-hpriv",
        access_scope=["channel:exec-only"],
    )
    cln_priv = CleanItem(
        id="cln-imp-priv",
        workspace_id=ws_a_id,
        raw_item_id=raw_priv.id,
        source="drive",
        source_id="drv-imp-secret",
        cleaned_text="Restricted CFO document.",
        source_content_hash="raw-imp-hpriv",
        clean_hash="cln-imp-hpriv",
        access_scope=["channel:exec-only"],
        offset_map=[],
    )
    db_session.add_all([raw_priv, cln_priv])
    db_session.commit()

    monkeypatch.setattr("app.services.impact_service.get_neo4j_driver", lambda: neo)

    # 1. Unauthenticated -> 401
    assert client.post("/impact", json={"entity_id": "dec-1", "depth": 2}).status_code == 401

    # 2. Admin is NOT a super-reader: non-participant Admin CANNOT see restricted drv-imp-secret
    resp_admin_non_part = client.post("/impact", headers=h_a, json={"entity_id": "dec-1", "depth": 2})
    assert resp_admin_non_part.status_code == 200, resp_admin_non_part.text
    body_non = resp_admin_non_part.json()
    assert body_non["entity_id"] == "dec-1"
    assert all(d["id"] != "doc-priv" for d in body_non["affected_documents"])
    assert all(r["source_id"] != "drv-imp-secret" for r in body_non["supporting_references"])

    # When Admin IS a participant in drv-imp-secret, full report includes restricted doc ref + High risk
    admin_id = client.get("/auth/me", headers=h_a).json()["id"]
    cln_priv.acl_scope = {"visibility": "restricted", "person_ids": [admin_id], "group_ids": []}
    db_session.commit()

    resp_admin = client.post("/impact", headers=h_a, json={"entity_id": "dec-1", "depth": 2})
    assert resp_admin.status_code == 200, resp_admin.text
    body_a = resp_admin.json()
    assert body_a["entity_id"] == "dec-1"
    assert body_a["risk_level"] == "High"
    assert any(d["id"] == "doc-priv" for d in body_a["affected_documents"])
    assert any(r["source_id"] == "drv-imp-secret" for r in body_a["supporting_references"])

    audits = list(
        db_session.scalars(
            select(AuditLog).where(
                AuditLog.workspace_id == ws_a_id,
                AuditLog.action == "impact.analyzed",
            )
        ).all()
    )
    assert len(audits) == 2
    assert audits[-1].details["risk_level"] == "High"

    # 3. Non-admin Viewer without exec-only grant CANNOT see restricted drv-imp-secret!
    client.post(
        "/workspaces/members",
        headers=h_a,
        json={
            "name": "Viewer Impact",
            "email": "viewer.imp@acmecorp.com",
            "password": "RolePassword!1",
            "role_name": "Viewer",
        },
    )
    tok_v = _login(client, "viewer.imp@acmecorp.com", "RolePassword!1")
    resp_v = client.post(
        "/impact",
        headers={"Authorization": f"Bearer {tok_v}"},
        json={"entity_id": "dec-1", "depth": 2},
    )
    assert resp_v.status_code == 200
    assert all(d["id"] != "doc-priv" for d in resp_v.json()["affected_documents"])
    assert all(r["source_id"] != "drv-imp-secret" for r in resp_v.json()["supporting_references"])

    # 4. Role lacking ask_and_inspect -> 403
    no_imp = Role(name="ImpactDenied", description="Denied", permissions=[])
    db_session.add(no_imp)
    db_session.flush()
    db_session.add(
        User(
            workspace_id=ws_a_id,
            role_id=no_imp.id,
            name="Blocked Impact",
            email="blocked.imp@acmecorp.com",
            hashed_password=hash_password("RolePassword!1"),
            is_active=True,
        )
    )
    db_session.commit()
    tok_blk = _login(client, "blocked.imp@acmecorp.com", "RolePassword!1")
    assert (
        client.post(
            "/impact",
            headers={"Authorization": f"Bearer {tok_blk}"},
            json={"entity_id": "dec-1", "depth": 2},
        ).status_code
        == 403
    )

    # 5. Workspace B isolation -> 404 when querying Workspace A decision
    tok_b = _login(client, "impact.b@wsb.com", "AdminBPassword!1")
    assert (
        client.post(
            "/impact",
            headers={"Authorization": f"Bearer {tok_b}"},
            json={"entity_id": "dec-1", "depth": 2},
        ).status_code
        == 404
    )

    # 6. Neo4j unavailable -> HTTP 503
    neo_down = _ImpactNeo4jMock(fail_all=True)
    monkeypatch.setattr("app.services.impact_service.get_neo4j_driver", lambda: neo_down)
    monkeypatch.setattr("agents.graph_builder.neo4j_client.time.sleep", lambda *_: None)
    assert client.post("/impact", headers=h_a, json={"entity_id": "dec-1", "depth": 2}).status_code == 503
