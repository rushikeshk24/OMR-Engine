"""Phase 11 ACL-aware retrieval tests: 6x5 matrix, prompt non-leakage, mixed redaction, bypass lint."""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path
from typing import Any

import pytest
from agents.citation_verifier import DeterministicTestSemanticVerifierProvider
from agents.embedder import (
    ChromaVectorRepository,
    CleanItemEmbedInput,
    DeterministicTestEmbeddingProvider,
    EmbedderAgent,
    EmbedderConfig,
)
from agents.graph_builder import Neo4jGraphRepository
from agents.impact_analysis import ImpactAnalysisConfig, ImpactAnalyzerAgent
from agents.retrieval.schemas import GraphDecisionEvidence, GraphDecisionRecord
from agents.retrieval.synthesizer import BaseAnswerProvider
from backend.security.acl import build_chroma_filter as shim_chroma_filter
from fastapi.testclient import TestClient
from neo4j.exceptions import ServiceUnavailable
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.decision import Decision, DecisionCandidate
from app.models.ingestion import ClassificationResult, CleanItem, RawItem
from app.models.workspace import Membership, PersonIdentity, Role, User, Workspace
from app.security.acl import (
    build_chroma_filter,
    build_cypher_acl_clause,
    can_view_evidence,
    resolve_user_acl,
)
from app.services.rbac import bootstrap_workspace_and_admin, hash_password


def _login(client: TestClient, email: str, password: str) -> dict[str, str]:
    resp = client.post("/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


class _MatrixChromaCollection:
    """In-memory Chroma collection that validates & enforces Phase 11 structured `$and`/`$or` ACL."""

    def __init__(self) -> None:
        self.rows: dict[str, dict[str, Any]] = {}
        self.recorded_wheres: list[dict[str, Any] | None] = []

    @classmethod
    def _matches(cls, meta: dict[str, Any], where: dict[str, Any] | None) -> bool:
        if not where:
            return True
        if "$and" in where:
            return all(cls._matches(meta, s) for s in where["$and"])
        if "$or" in where:
            assert len(where["$or"]) >= 2, "ChromaDB requires >= 2 branches in $or"
            return any(cls._matches(meta, s) for s in where["$or"])
        k, v = next(iter(where.items()))
        if isinstance(v, dict) and "$contains" in v:
            return isinstance(meta.get(k), list) and v["$contains"] in meta[k]
        return meta.get(k) == v

    def get(self, *, where=None, include=None):
        ids, metas = [], []
        for cid, rec in self.rows.items():
            if self._matches(rec["metadata"], where):
                ids.append(cid)
                metas.append(dict(rec["metadata"]))
        return {"ids": ids, "metadatas": metas}

    def upsert(self, *, ids, embeddings, documents, metadatas):
        for cid, emb, doc, meta in zip(ids, embeddings, documents, metadatas, strict=True):
            self.rows[cid] = {"embedding": emb, "document": doc, "metadata": dict(meta)}

    def delete(self, *, ids):
        for cid in ids:
            self.rows.pop(cid, None)

    def query(self, *, query_embeddings, n_results, where=None, include=None):
        del query_embeddings, include
        self.recorded_wheres.append(where)
        ids, docs, metas, dists = [], [], [], []
        for cid, rec in sorted(self.rows.items()):
            if self._matches(rec["metadata"], where):
                ids.append(cid)
                docs.append(rec["document"])
                metas.append(dict(rec["metadata"]))
                dists.append(0.05)
                if len(ids) >= n_results:
                    break
        return {"ids": [ids], "documents": [docs], "metadatas": [metas], "distances": [dists]}


class _MatrixNeo4jDriver:
    """ACL-aware Neo4j mock supporting GraphRetriever, GraphBuilder reads (/graph/*), and Impact."""

    def __init__(self) -> None:
        self.nodes: dict[str, dict[str, Any]] = {}
        self.edges: list[dict[str, Any]] = []
        self.decisions: dict[str, list[GraphDecisionRecord]] = {}
        self.fail_all = False
        self.recorded_params: list[dict[str, Any]] = []

    def add_node(self, node_id: str, labels: list[str], props: dict[str, Any]) -> None:
        self.nodes[node_id] = {"id": node_id, "labels": labels, "props": dict(props)}

    def add_edge(self, start_id: str, end_id: str, rel_type: str, props: dict[str, Any] | None = None) -> None:
        self.edges.append(
            {
                "type": rel_type,
                "start_id": start_id,
                "end_id": end_id,
                "props": dict(props or {}),
            }
        )

    def add_decision_record(self, workspace_id: str, dec: GraphDecisionRecord) -> None:
        self.decisions.setdefault(workspace_id, []).append(dec)

    @staticmethod
    def _node_acl_ok(props: dict[str, Any], params: dict[str, Any]) -> bool:
        if "acl_workspace_id" not in params:
            return True
        if props.get("workspace_id") != params["acl_workspace_id"]:
            return False
        vis = props.get("visibility") or "org"
        if vis == "org":
            return True
        pids = set(params.get("acl_person_ids") or [])
        gids = {str(g).lower() for g in (params.get("acl_group_ids") or [])}
        node_pids = {str(p) for p in (props.get("person_ids") or [])}
        node_gids = {str(g).lower() for g in (props.get("group_ids") or [])}
        return bool((node_pids & pids) or (node_gids & gids))

    def _decision_acl_ok(self, dec_id: str, params: dict[str, Any]) -> bool:
        if "acl_workspace_id" not in params:
            return True
        ws_id = params["acl_workspace_id"]
        sup_targets = [
            self.nodes[e["end_id"]]
            for e in self.edges
            if e["start_id"] == dec_id and e["type"] == "SUPPORTED_BY" and e["end_id"] in self.nodes
        ]
        if sup_targets:
            return any(self._node_acl_ok(n["props"], params) for n in sup_targets)
        for d in self.decisions.get(ws_id, []):
            if d.decision_id == dec_id and d.evidence_refs:
                return any(self._node_acl_ok(dict(ev.access_scope or {}), params) for ev in d.evidence_refs)
        return True

    def _generic_node_acl_ok(self, nd: dict[str, Any], params: dict[str, Any]) -> bool:
        if "acl_workspace_id" not in params:
            return True
        if nd["props"].get("workspace_id") != params["acl_workspace_id"]:
            return False
        lbls = set(nd["labels"])
        if lbls & {"Document", "Message"}:
            return self._node_acl_ok(nd["props"], params)
        if "Decision" in lbls:
            return self._decision_acl_ok(nd["id"], params)
        return True

    def session(self, **_kwargs):
        parent = self

        class _Res:
            def __init__(self, rows=None) -> None:
                self._rows = rows or []

            def single(self):
                return self._rows[0] if self._rows else None

            def __iter__(self):
                return iter(self._rows)

        class _Tx:
            def run(self, cypher: str, **params):
                parent.recorded_params.append(dict(params))
                ws_id = params["workspace_id"]
                ws_decs = parent.decisions.get(ws_id, [])

                # 1. GraphRetriever Step 1
                if "RETURN d.id AS id ORDER BY" in cypher or "RETURN DISTINCT d.id AS id ORDER BY" in cypher:
                    if "WHERE d.id IN $decision_ids" in cypher:
                        want = set(params.get("decision_ids") or [])
                        return _Res(
                            [
                                {"id": d.decision_id}
                                for d in ws_decs
                                if d.decision_id in want and parent._decision_acl_ok(d.decision_id, params)
                            ]
                        )
                    terms = params.get("terms") or []
                    out = []
                    for d in ws_decs:
                        if not parent._decision_acl_ok(d.decision_id, params):
                            continue
                        hay = " ".join([d.title, d.summary, *d.vendors, *d.features]).lower()
                        if not terms or any(t in hay for t in terms):
                            out.append({"id": d.decision_id})
                    return _Res(out)

                # 2. GraphRetriever Step 2
                if "WHERE d.id IN $matched_ids" in cypher and "collect(DISTINCT p.name)" in cypher:
                    mids = set(params.get("matched_ids") or [])
                    rows = []
                    for d in ws_decs:
                        if d.decision_id not in mids:
                            continue
                        vis_refs = [
                            ev.model_dump()
                            for ev in d.evidence_refs
                            if parent._node_acl_ok(dict(ev.access_scope or {}), params)
                        ]
                        rows.append(
                            {
                                "d": {
                                    "id": d.decision_id,
                                    "title": d.title,
                                    "summary": d.summary,
                                    "status": d.status,
                                    "confidence": d.confidence,
                                    "decided_at": d.decided_at,
                                },
                                "people": d.decided_by,
                                "teams": d.teams,
                                "about_entities": [{"labels": ["Vendor"], "name": v} for v in d.vendors],
                                "rejected_opts": d.rejected_options,
                                "evidence_refs": vis_refs,
                                "conflicts": d.conflicts,
                            }
                        )
                    return _Res(rows)

                # 3. Impact root
                if "RETURN root.id AS id" in cypher:
                    target = params["entity_id"]
                    t_low = target.lower()
                    for nid, nd in parent.nodes.items():
                        if not parent._generic_node_acl_ok(nd, params):
                            continue
                        p = nd["props"]
                        if (
                            nid == target
                            or str(p.get("name") or "").lower() == t_low
                            or str(p.get("title") or "").lower() == t_low
                            or str(p.get("source_id") or "").lower() == t_low
                        ):
                            return _Res([{"id": nid, "labels": nd["labels"], "props": nd["props"]}])
                    return _Res([])

                # 4. Impact paths
                if "MATCH p = (root" in cypher:
                    from collections import deque

                    root_id = params["root_id"]
                    m = re.search(r"\*1\.\.(\d+)", cypher)
                    max_d = int(m.group(1)) if m else 2
                    out_paths = []
                    q = deque([([parent.nodes[root_id]], [])])
                    while q:
                        cur_nodes, cur_rels = q.popleft()
                        if len(cur_rels) >= max_d:
                            continue
                        last_id = cur_nodes[-1]["id"]
                        visited = {n["id"] for n in cur_nodes}
                        for e in parent.edges:
                            nxt_id = (
                                e["end_id"]
                                if e["start_id"] == last_id
                                else (e["start_id"] if e["end_id"] == last_id else None)
                            )
                            if not nxt_id or nxt_id in visited:
                                continue
                            nxt_node = parent.nodes.get(nxt_id)
                            if not nxt_node or not parent._generic_node_acl_ok(nxt_node, params):
                                continue
                            nn = [*cur_nodes, nxt_node]
                            nr = [*cur_rels, e]
                            out_paths.append({"nodes": nn, "rels": nr})
                            q.append((nn, nr))
                    return _Res(out_paths)

                # 5. /graph/nodes
                if "RETURN n.id AS id, labels(n) AS labels" in cypher:
                    lbl_filter = cypher.split("MATCH (n:")[1].split(" ")[0] if "MATCH (n:" in cypher else None
                    q_txt = params.get("q", "")
                    matched = []
                    for nd in sorted(parent.nodes.values(), key=lambda x: x["id"]):
                        if not parent._generic_node_acl_ok(nd, params):
                            continue
                        if lbl_filter and lbl_filter not in nd["labels"]:
                            continue
                        hay = str(nd["props"].get("title") or nd["props"].get("name") or nd["id"]).lower()
                        if q_txt and q_txt not in hay:
                            continue
                        matched.append({"id": nd["id"], "labels": nd["labels"], "props": nd["props"]})
                    return _Res(matched[params.get("offset", 0) : params.get("offset", 0) + params.get("limit", 100)])

                # 6. /graph/relationships
                if "RETURN a.id AS source_id" in cypher:
                    dec_id = params.get("dec_id", "")
                    matched_e = []
                    for e in parent.edges:
                        na = parent.nodes.get(e["start_id"])
                        nb = parent.nodes.get(e["end_id"])
                        if not na or not nb:
                            continue
                        if not parent._generic_node_acl_ok(na, params) or not parent._generic_node_acl_ok(nb, params):
                            continue
                        if dec_id and e["start_id"] != dec_id and e["end_id"] != dec_id:
                            continue
                        matched_e.append(
                            {
                                "source_id": e["start_id"],
                                "source_labels": na["labels"],
                                "relationship_type": e["type"],
                                "target_id": e["end_id"],
                                "target_labels": nb["labels"],
                                "props": e["props"],
                            }
                        )
                    return _Res(matched_e)

                # 7. /graph/decisions/{id}
                if "MATCH (d:Decision {id: $decision_id" in cypher and "RETURN d.id AS id" in cypher:
                    did = params["decision_id"]
                    nd = parent.nodes.get(did)
                    if not nd or not parent._generic_node_acl_ok(nd, params):
                        return _Res([])
                    return _Res([{"id": nd["id"], "labels": nd["labels"], "props": nd["props"]}])

                if "RETURN startNode(r).id AS source_id" in cypher:
                    did = params["decision_id"]
                    recs = []
                    for e in parent.edges:
                        na = parent.nodes.get(e["start_id"])
                        nb = parent.nodes.get(e["end_id"])
                        if not na or not nb:
                            continue
                        if e["start_id"] == did:
                            nbr = nb
                        elif e["end_id"] == did:
                            nbr = na
                        else:
                            continue
                        if not parent._generic_node_acl_ok(nbr, params):
                            continue
                        recs.append(
                            {
                                "source_id": e["start_id"],
                                "source_labels": na["labels"],
                                "relationship_type": e["type"],
                                "target_id": e["end_id"],
                                "target_labels": nb["labels"],
                                "rprops": e["props"],
                                "neighbor_id": nbr["id"],
                                "neighbor_labels": nbr["labels"],
                                "nprops": nbr["props"],
                            }
                        )
                    return _Res(recs)

                # 8. /graph/stats
                if "RETURN lbl AS label, count(*) AS cnt" in cypher:
                    counts: dict[str, int] = {}
                    for nd in parent.nodes.values():
                        if parent._generic_node_acl_ok(nd, params):
                            for lbl in nd["labels"]:
                                counts[lbl] = counts.get(lbl, 0) + 1
                    return _Res([{"label": k, "cnt": v} for k, v in counts.items()])

                if "RETURN type(r) AS rel_type, count(r) AS cnt" in cypher:
                    rcounts: dict[str, int] = {}
                    for e in parent.edges:
                        na = parent.nodes.get(e["start_id"])
                        nb = parent.nodes.get(e["end_id"])
                        if na and nb and parent._generic_node_acl_ok(na, params) and parent._generic_node_acl_ok(nb, params):
                            rcounts[e["type"]] = rcounts.get(e["type"], 0) + 1
                    return _Res([{"rel_type": k, "cnt": v} for k, v in rcounts.items()])

                return _Res([])

        class _Sess:
            def __enter__(self):
                return self

            def __exit__(self, *args: object):
                return None

            def execute_read(self, fn):
                if parent.fail_all:
                    raise ServiceUnavailable("Neo4j outage")
                return fn(_Tx())

        return _Sess()


class _SpyAnswerProvider(BaseAnswerProvider):
    """Fake LLM that captures every prompt (`formatted_context`) sent to synthesis."""

    provider_name = "spy_fake"
    model_name = "spy-model"
    supports_token_streaming = False

    def __init__(self) -> None:
        self.captured_prompts: list[str] = []

    def synthesize_raw(self, *, query: str, intent: str, formatted_context: str) -> dict[str, Any]:
        del intent
        self.captured_prompts.append(f"QUERY:{query}\nCTX:{formatted_context}")
        # Cite the first excerpt found in context if present
        m = re.search(r"Excerpt \[\d+\] \(([^:]+):([^\s|]+)[^:]*:\n(.+)", formatted_context)
        if m:
            src_id = m.group(2).strip()
            quote = m.group(3).strip().splitlines()[0]
            cited = [{"claim": "Retrieved policy", "source_id": src_id, "quote": quote, "decision_id": None}]
            ans = f"Grounded answer from {src_id}: {quote}"
        else:
            cited = []
            ans = "Synthesized answer from graph decisions."
        return {
            "answer": ans,
            "confidence": 0.9,
            "key_findings": ["Grounded finding"],
            "supporting_decision_ids": re.findall(r"Decision \[([^\]]+)\]:", formatted_context),
            "cited_evidence": cited,
            "limitations": [],
            "insufficient_evidence": False,
        }


def _seed_acl_matrix_world(db: Session, client: TestClient) -> dict[str, Any]:
    """Create 5 matrix users + 6 typed sources + mixed decision + Neo4j + Chroma state."""
    ws_a = db.query(Workspace).filter(Workspace.domain == "acmecorp.com").first()
    assert ws_a is not None
    admin_part = db.query(User).filter(User.email == "elena@acmecorp.com").one()
    emp_role = db.query(Role).filter(Role.name == "Viewer").one()
    admin_role = db.query(Role).filter(Role.name == "Admin").one()

    # Non-participant Admin (proves Admin is NOT super-reader!)
    admin_nonpart = User(
        workspace_id=ws_a.id,
        role_id=admin_role.id,
        name="NonPart Admin",
        email="nonpart.admin@acmecorp.com",
        hashed_password=hash_password("StrongPass!1"),
        is_active=True,
    )
    emp_part = User(
        workspace_id=ws_a.id,
        role_id=emp_role.id,
        name="Part Employee",
        email="part.emp@acmecorp.com",
        hashed_password=hash_password("StrongPass!1"),
        is_active=True,
    )
    emp_nonpart = User(
        workspace_id=ws_a.id,
        role_id=emp_role.id,
        name="NonPart Employee",
        email="nonpart.emp@acmecorp.com",
        hashed_password=hash_password("StrongPass!1"),
        is_active=True,
    )
    db.add_all([admin_nonpart, emp_part, emp_nonpart])
    db.flush()

    db.add_all(
        [
            Membership(workspace_id=ws_a.id, user_id=admin_nonpart.id, role="ADMIN", status="active"),
            Membership(workspace_id=ws_a.id, user_id=emp_part.id, role="EMPLOYEE", status="active"),
            Membership(workspace_id=ws_a.id, user_id=emp_nonpart.id, role="EMPLOYEE", status="active"),
            PersonIdentity(
                workspace_id=ws_a.id,
                person_id=admin_part.id,
                provider="slack",
                external_id="U_ADMIN_P",
                email=admin_part.email,
                status="matched",
            ),
            PersonIdentity(
                workspace_id=ws_a.id,
                person_id=emp_part.id,
                provider="slack",
                external_id="U_EMP_P",
                email=emp_part.email,
                status="matched",
            ),
        ]
    )
    ws_a.settings = {
        **(ws_a.settings or {}),
        "user_groups": {
            admin_part.email.lower(): ["eng-leads"],
            emp_part.email.lower(): ["eng-leads"],
        },
    }

    # Other workspace B user
    ws_b, _ = bootstrap_workspace_and_admin(
        db,
        workspace_name="Other Org",
        admin_name="Bob Other",
        admin_email="bob@otherorg.com",
        admin_password="StrongPass!1",
        domain="otherorg.com",
    )

    p_acls = {
        "public_slack": {"visibility": "org", "person_ids": [], "group_ids": []},
        "private_slack": {"visibility": "restricted", "person_ids": [admin_part.id, emp_part.id], "group_ids": []},
        "email": {"visibility": "restricted", "person_ids": [admin_part.id, emp_part.id], "group_ids": []},
        "drive_shared": {"visibility": "restricted", "person_ids": [], "group_ids": ["eng-leads"]},
        "drive_private": {"visibility": "restricted", "person_ids": [admin_part.id, emp_part.id], "group_ids": []},
        "meet": {"visibility": "restricted", "person_ids": [admin_part.id, emp_part.id], "group_ids": []},
    }
    specs = [
        ("public_slack", "slack", "slk-pub-1", "Public Slack token QZ_PUB_SLACK adopts Postgres.", "Adopt Postgres Public"),
        ("private_slack", "slack", "slk-priv-1", "Private Slack token QZ_PRIV_SLACK switches cache.", "Switch Cache Private"),
        ("email", "gmail", "eml-priv-1", "Confidential email TOP_SECRET_ACQUISITION_TERMS agreed.", "Confidential Merger Terms"),
        ("drive_shared", "drive", "drv-grp-1", "Shared group doc QZ_DRV_GROUP approved Kubernetes.", "Approve Kubernetes Group"),
        ("drive_private", "drive", "drv-priv-1", "Private Drive token QZ_DRV_PRIVATE restricts payroll.", "Restrict Payroll Drive"),
        ("meet", "meet", "met-priv-1", "Private Meet token QZ_MEET_PRIV sets executive budget.", "Executive Budget Meet"),
    ]

    chroma = _MatrixChromaCollection()
    neo = _MatrixNeo4jDriver()
    emb = DeterministicTestEmbeddingProvider(dimensions=16)
    embedder = EmbedderAgent(
        provider=emb,
        repository=ChromaVectorRepository(collection=chroma),
        config=EmbedderConfig(embedding_dimensions=16),
    )

    raw_ids: dict[str, str] = {}
    clean_ids: dict[str, str] = {}
    dec_ids: dict[str, str] = {}
    cand_ids: dict[str, str] = {}

    neo.add_node("root-feat", ["Feature"], {"workspace_id": ws_a.id, "name": "Core Platform"})

    for key, src_type, src_id, text_body, title in specs:
        acl = p_acls[key]
        raw = RawItem(
            id=f"raw-{key}",
            workspace_id=ws_a.id,
            source=src_type,
            source_id=src_id,
            author="Alice",
            channel_or_subject=key,
            raw_text=text_body,
            content_hash=f"hash-{key}",
            acl_scope=acl,
            access_scope=[],
        )
        cln = CleanItem(
            id=f"cln-{key}",
            workspace_id=ws_a.id,
            raw_item_id=raw.id,
            source=src_type,
            source_id=src_id,
            author="Alice",
            channel_or_subject=key,
            cleaned_text=text_body,
            source_content_hash=f"hash-{key}",
            clean_hash=f"chash-{key}",
            offset_map=[{"kind": "verbatim", "clean_start": 0, "clean_end": len(text_body), "raw_start": 0, "raw_end": len(text_body)}],
            acl_scope=acl,
            access_scope=[],
        )
        cls_res = ClassificationResult(
            id=f"cls-{key}",
            workspace_id=ws_a.id,
            clean_item_id=cln.id,
            is_decision_relevant=True,
            relevance_score=0.9,
            classification_label="decision",
            reasoning="Decision evidence",
            clean_hash=f"chash-{key}",
        )
        cand = DecisionCandidate(
            id=f"cand-{key}",
            workspace_id=ws_a.id,
            clean_item_id=cln.id,
            classification_result_id=cls_res.id,
            raw_item_id=raw.id,
            source=src_type,
            source_id=src_id,
            clean_hash=f"chash-{key}",
            title=title,
            summary=text_body,
            rationale=["Rationale"],
            options_considered=[],
            decided_by=["Alice"],
            decision_status="active",
            confidence=0.9,
            acl_scope=acl,
            evidence=[
                {
                    "source": src_type,
                    "source_id": src_id,
                    "quote": text_body,
                    "raw_start": 0,
                    "raw_end": len(text_body),
                    "access_scope": acl,
                }
            ],
        )
        dec = Decision(
            id=f"dec-{key}",
            workspace_id=ws_a.id,
            title=title,
            summary=text_body,
            rationale=[f"Rationale for {key}"],
            options_considered=[],
            decided_by=["Alice"],
            decided_at="2026-07-01",
            status="active",
            confidence=0.92,
            tags=[key],
            evidence=[
                {
                    "source": src_type,
                    "source_id": src_id,
                    "quote": text_body,
                    "raw_start": 0,
                    "raw_end": len(text_body),
                    "access_scope": acl,
                }
            ],
            dependencies=[],
            history=[],
        )
        db.add_all([raw, cln, cls_res, cand, dec])
        raw_ids[key] = raw.id
        clean_ids[key] = cln.id
        cand_ids[key] = cand.id
        dec_ids[key] = dec.id

        embedder.embed_items(
            workspace_id=ws_a.id,
            items=[
                CleanItemEmbedInput(
                    id=cln.id,
                    workspace_id=ws_a.id,
                    raw_item_id=raw.id,
                    source=src_type,
                    source_id=src_id,
                    cleaned_text=text_body,
                    clean_hash=f"chash-{key}",
                    decision_ids=[dec.id],
                    acl_scope=acl,
                )
            ],
        )

        src_lbl = "Message" if src_type in {"slack", "gmail"} else "Document"
        src_node_id = f"srcnode-{key}"
        neo.add_node(
            src_node_id,
            [src_lbl],
            {
                "workspace_id": ws_a.id,
                "source": src_type,
                "source_id": src_id,
                **acl,
            },
        )
        neo.add_node(
            dec.id,
            ["Decision"],
            {"workspace_id": ws_a.id, "title": title, "summary": text_body, "status": "active"},
        )
        neo.add_edge(dec.id, src_node_id, "SUPPORTED_BY", {"claim": title})
        neo.add_edge(dec.id, "root-feat", "ABOUT")
        neo.add_decision_record(
            ws_a.id,
            GraphDecisionRecord(
                decision_id=dec.id,
                title=title,
                summary=text_body,
                status="active",
                confidence=0.92,
                decided_at="2026-07-01",
                evidence_refs=[
                    GraphDecisionEvidence(
                        source=src_type,
                        source_id=src_id,
                        raw_start=0,
                        raw_end=len(text_body),
                        access_scope=acl,
                    )
                ],
            ),
        )

    # Mixed decision (1 org evidence + 1 private drive evidence)
    dec_mixed = Decision(
        id="dec-mixed",
        workspace_id=ws_a.id,
        title="Mixed Visibility Decision",
        summary="Backed by public slack and private drive.",
        rationale=["Mixed evidence test"],
        options_considered=[],
        decided_by=["Alice"],
        decided_at="2026-07-02",
        status="active",
        confidence=0.9,
        tags=["mixed"],
        evidence=[
            {
                "source": "slack",
                "source_id": "slk-pub-1",
                "quote": specs[0][3],
                "raw_start": 0,
                "raw_end": len(specs[0][3]),
                "access_scope": p_acls["public_slack"],
            },
            {
                "source": "drive",
                "source_id": "drv-priv-1",
                "quote": specs[4][3],
                "raw_start": 0,
                "raw_end": len(specs[4][3]),
                "access_scope": p_acls["drive_private"],
            },
        ],
        dependencies=[],
        history=[],
    )
    db.add(dec_mixed)
    db.commit()

    headers_by_user = {
        "admin_participant": _login(client, "elena@acmecorp.com", "StrongAdminPassword!1"),
        "admin_non_participant": _login(client, "nonpart.admin@acmecorp.com", "StrongPass!1"),
        "employee_participant": _login(client, "part.emp@acmecorp.com", "StrongPass!1"),
        "employee_non_participant": _login(client, "nonpart.emp@acmecorp.com", "StrongPass!1"),
        "other_workspace": _login(client, "bob@otherorg.com", "StrongPass!1"),
    }
    return {
        "ws_a_id": ws_a.id,
        "ws_b_id": ws_b.id,
        "users": {
            "admin_participant": admin_part,
            "admin_non_participant": admin_nonpart,
            "employee_participant": emp_part,
            "employee_non_participant": emp_nonpart,
        },
        "headers": headers_by_user,
        "raw_ids": raw_ids,
        "clean_ids": clean_ids,
        "cand_ids": cand_ids,
        "dec_ids": dec_ids,
        "chroma": chroma,
        "neo": neo,
        "emb": emb,
        "specs": specs,
    }


def test_central_acl_module_and_chroma_filter_branches(db_session: Session) -> None:
    ws, admin = bootstrap_workspace_and_admin(
        db_session,
        workspace_name="ACL Helper WS",
        admin_name="Alice",
        admin_email="alice@acl.com",
        admin_password="StrongPassword!1",
        domain="acl.com",
    )
    ctx_plain = resolve_user_acl(db_session, admin)
    # Build Chroma filter validates >= 2 branches rule even when no groups exist (only person_ids adds branch)
    f_admin = build_chroma_filter(ctx_plain)
    assert f_admin == shim_chroma_filter(ctx_plain)
    assert f_admin["$and"][0] == {"workspace_id": ws.id}
    assert len(f_admin["$and"][1]["$or"]) == 2

    # When person_ids & group_ids are both empty, single visibility=org filter without invalid single-item $or
    from agents.acl import AclUserContext

    f_empty = build_chroma_filter(AclUserContext(user_id="", workspace_id=ws.id))
    assert f_empty == {"$and": [{"workspace_id": ws.id}, {"visibility": "org"}]}

    clause, params = build_cypher_acl_clause(ctx_plain, node_var="src")
    assert "coalesce(src.visibility, 'org') = 'org'" in clause
    assert params["acl_workspace_id"] == ws.id
    assert admin.id in params["acl_person_ids"]

    assert can_view_evidence(ctx_plain, {"visibility": "org", "person_ids": [], "group_ids": []})
    assert not can_view_evidence(
        ctx_plain, {"visibility": "restricted", "person_ids": ["other"], "group_ids": []}
    )


def test_phase11_acl_matrix_across_ask_decisions_graph_impact_and_inspector(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _seed_acl_matrix_world(db_session, client)
    spy_llm = _SpyAnswerProvider()

    monkeypatch.setattr(get_settings(), "query_router_provider", "rule_based")
    monkeypatch.setattr("app.services.ask_service.get_neo4j_driver", lambda: world["neo"])
    monkeypatch.setattr("app.services.ask_service.get_or_create_org_chunks_collection", lambda: world["chroma"])
    monkeypatch.setattr("app.services.ask_service.build_default_embedding_provider", lambda: world["emb"])
    monkeypatch.setattr("app.services.ask_service.build_default_answer_provider", lambda: spy_llm)
    monkeypatch.setattr(
        "app.services.ask_service.build_default_verifier_provider",
        lambda: DeterministicTestSemanticVerifierProvider(),
    )
    monkeypatch.setattr("app.services.graph_builder_service.get_neo4j_driver", lambda: world["neo"])
    monkeypatch.setattr("app.services.impact_service.get_neo4j_driver", lambda: world["neo"])

    data_types = ["public_slack", "private_slack", "email", "drive_shared", "drive_private", "meet"]
    expected_visible = {
        "admin_participant": set(data_types),
        "employee_participant": set(data_types),
        "admin_non_participant": {"public_slack"},
        "employee_non_participant": {"public_slack"},
        "other_workspace": set(),
    }

    for user_key, allowed_types in expected_visible.items():
        hdrs = world["headers"][user_key]

        # 1. /decisions (list + detail + mixed redaction)
        list_resp = client.get("/decisions?limit=100", headers=hdrs)
        assert list_resp.status_code == 200
        returned_dec_ids = {d["id"] for d in list_resp.json()}

        for dtype in data_types:
            did = world["dec_ids"][dtype]
            should_see = dtype in allowed_types
            assert (did in returned_dec_ids) is should_see, f"/decisions failed for {user_key} x {dtype}"

            det_resp = client.get(f"/decisions/{did}", headers=hdrs)
            if should_see:
                assert det_resp.status_code == 200
                assert "restricted" not in det_resp.json()["evidence"][0]
            else:
                assert det_resp.status_code == 404

        mixed_resp = client.get("/decisions/dec-mixed", headers=hdrs)
        if user_key == "other_workspace":
            assert mixed_resp.status_code == 404
        else:
            assert mixed_resp.status_code == 200
            evs = mixed_resp.json()["evidence"]
            assert evs[0]["source_id"] == "slk-pub-1"
            if "drive_private" in allowed_types:
                assert evs[1]["source_id"] == "drv-priv-1"
            else:
                assert evs[1] == {"restricted": True, "label": "Restricted source"}

        # 2. /graph/* (/graph/nodes, /graph/relationships, /graph/decisions/{id}, /graph/stats)
        gnodes = {n["id"] for n in client.get("/graph/nodes?limit=200", headers=hdrs).json()}
        gstats = client.get("/graph/stats", headers=hdrs).json()
        if user_key == "other_workspace":
            assert gstats["total_nodes"] == 0
        elif allowed_types == {"public_slack"}:
            assert gstats["total_nodes"] == 3  # root-feat + dec-public_slack + srcnode-public_slack
        else:
            assert gstats["total_nodes"] == 1 + len(data_types) * 2

        for dtype in data_types:
            did = world["dec_ids"][dtype]
            should_see = dtype in allowed_types
            assert (did in gnodes) is should_see
            sub = client.get(f"/graph/decisions/{did}", headers=hdrs)
            assert sub.status_code == (200 if should_see else 404)

        # 3. /impact (excluded items also excluded from counts and risk_score)
        imp = client.post("/impact", headers=hdrs, json={"entity_id": "root-feat", "depth": 2})
        if user_key == "other_workspace":
            assert imp.status_code == 404
        else:
            assert imp.status_code == 200
            imp_body = imp.json()
            imp_dec_ids = {d["id"] for d in imp_body["affected_decisions"]}
            imp_doc_ids = {d["id"] for d in imp_body["affected_documents"]}
            for dtype in data_types:
                assert (world["dec_ids"][dtype] in imp_dec_ids) is (dtype in allowed_types)
                assert (f"srcnode-{dtype}" in imp_doc_ids) is (dtype in allowed_types)
            expected_count = len(allowed_types) * 2  # Decision + Source per visible type
            assert imp_body["direct_impact_count"] + imp_body["indirect_impact_count"] == expected_count

        # 4. Source inspector & SQL list endpoints (/cleaning/clean-items, resolve-span, /ingestion/raw-items, /extraction/candidates)
        clean_list = {c["id"] for c in client.get("/cleaning/clean-items", headers=hdrs).json()}
        raw_list = {r["id"] for r in client.get("/ingestion/raw-items", headers=hdrs).json()}
        cand_list = {c["id"] for c in client.get("/extraction/candidates", headers=hdrs).json()}
        for dtype in data_types:
            should_see = dtype in allowed_types
            cid = world["clean_ids"][dtype]
            assert (cid in clean_list) is should_see
            assert (world["raw_ids"][dtype] in raw_list) is should_see
            assert (world["cand_ids"][dtype] in cand_list) is should_see

            span_resp = client.get(
                f"/cleaning/clean-items/{cid}/resolve-span?clean_start=0&clean_end=10",
                headers=hdrs,
            )
            if user_key == "other_workspace":
                assert span_resp.status_code == 404
            elif should_see:
                assert span_resp.status_code == 200
            else:
                assert span_resp.status_code == 403
                assert span_resp.json()["detail"] == "Restricted source"

        # 5. /ask & /ask/stream per data type + "No accessible information found."
        for dtype, _, src_id, text_body, title in world["specs"]:
            token_kw = next(w for w in text_body.split() if w.startswith(("QZ_", "TOP_SECRET")))
            ask_resp = client.post("/ask", headers=hdrs, json={"query": f"Find discussions about {token_kw} {title}?"})
            assert ask_resp.status_code == 200
            ask_body = ask_resp.json()
            if dtype in allowed_types:
                assert any(s["source_id"] == src_id for s in ask_body["sources"]) or any(
                    d["decision_id"] == world["dec_ids"][dtype] for d in ask_body["supporting_decisions"]
                )
            else:
                assert token_kw not in ask_body["verified_answer"]
                assert title not in ask_body["verified_answer"]
                assert all(s["source_id"] != src_id for s in ask_body["sources"])
                assert all(d["decision_id"] != world["dec_ids"][dtype] for d in ask_body["supporting_decisions"])


def test_phase11_restricted_text_never_reaches_llm_prompt_or_stream(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _seed_acl_matrix_world(db_session, client)
    spy_llm = _SpyAnswerProvider()

    monkeypatch.setattr(get_settings(), "query_router_provider", "rule_based")
    monkeypatch.setattr("app.services.ask_service.get_neo4j_driver", lambda: world["neo"])
    monkeypatch.setattr("app.services.ask_service.get_or_create_org_chunks_collection", lambda: world["chroma"])
    monkeypatch.setattr("app.services.ask_service.build_default_embedding_provider", lambda: world["emb"])
    monkeypatch.setattr("app.services.ask_service.build_default_answer_provider", lambda: spy_llm)
    monkeypatch.setattr(
        "app.services.ask_service.build_default_verifier_provider",
        lambda: DeterministicTestSemanticVerifierProvider(),
    )

    # 1. Even when public slack IS returned and reaches spy LLM, restricted email NEVER appears in prompt
    resp_mix = client.post(
        "/ask",
        headers=world["headers"]["admin_non_participant"],
        json={"query": "Find discussions about organizational decisions?"},
    )
    assert resp_mix.status_code == 200
    assert len(spy_llm.captured_prompts) == 1
    prompt_text = spy_llm.captured_prompts[0]
    assert "QZ_PUB_SLACK" in prompt_text
    for secret in ("TOP_SECRET_ACQUISITION_TERMS", "QZ_PRIV_SLACK", "QZ_DRV_GROUP", "QZ_DRV_PRIVATE", "QZ_MEET_PRIV"):
        assert secret not in prompt_text

    # 2. When NO accessible docs match caller's ACL (only restricted sources exist in store),
    #    /ask & /ask/stream return "No accessible information found." and NEVER call the LLM!
    world["chroma"].rows = {
        cid: rec
        for cid, rec in world["chroma"].rows.items()
        if rec["metadata"].get("source_id") != "slk-pub-1"
    }
    calls_before = len(spy_llm.captured_prompts)
    resp = client.post(
        "/ask",
        headers=world["headers"]["admin_non_participant"],
        json={
            "query": "Find Confidential Merger Terms",
            "decision_ids": [world["dec_ids"]["email"]],
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["insufficient_evidence"] is True
    assert body["verified_answer"] == "No accessible information found."
    assert "TOP_SECRET_ACQUISITION_TERMS" not in json.dumps(body)
    assert len(spy_llm.captured_prompts) == calls_before  # LLM was NOT even called!

    # Streaming endpoint returns same exact non-leaking response
    stream_resp = client.post(
        "/ask/stream",
        headers=world["headers"]["employee_non_participant"],
        json={
            "query": "Why did we decide Confidential Merger Terms?",
            "decision_ids": [world["dec_ids"]["email"]],
        },
    )
    assert stream_resp.status_code == 200
    assert "No accessible information found." in stream_resp.text
    assert "TOP_SECRET_ACQUISITION_TERMS" not in stream_resp.text
    assert len(spy_llm.captured_prompts) == calls_before

    # Also verify non-participant ImpactAnalyzerAgent alone enforces Cypher ACL params on root & paths
    res_agent = ImpactAnalyzerAgent(
        repository=Neo4jGraphRepository(driver=world["neo"]),
        config=ImpactAnalysisConfig(),
    ).analyze(
        workspace_id=world["ws_a_id"],
        entity_id="root-feat",
        user_acl=resolve_user_acl(db_session, world["users"]["admin_non_participant"]),
    )
    assert [d.id for d in res_agent.affected_decisions] == [world["dec_ids"]["public_slack"]]


def test_phase11_no_direct_chroma_or_neo4j_bypass_outside_retrieval_layer() -> None:
    """Static check ensuring no router/service/agent bypasses central ACL wrappers with raw queries."""
    repo_root = Path(__file__).resolve().parents[2]
    allowed_chroma_query_files = {
        Path("agents/embedder/embedder.py"),
    }
    allowed_neo4j_run_files = {
        Path("agents/graph_builder/neo4j_client.py"),
        Path("agents/retrieval/graph_retriever.py"),
        Path("agents/impact_analysis/impact_analyzer.py"),
        Path("backend/app/db/neo4j_client.py"),  # startup constraint init only
    }

    for base in ("backend/app", "agents"):
        for py_file in (repo_root / base).rglob("*.py"):
            rel = py_file.relative_to(repo_root)
            source = py_file.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=str(rel))

            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                    # Ban direct collection.query(...) outside ChromaVectorRepository
                    if node.func.attr == "query" and rel not in allowed_chroma_query_files:
                        # SQLAlchemy uses db.query ONLY in ORM v1, check attribute target isn't chroma/collection
                        target_name = ast.unparse(node.func.value).lower()
                        if "collection" in target_name or "chroma" in target_name:
                            raise AssertionError(f"Direct Chroma .query() bypass in {rel}:{node.lineno}")
                    # Ban direct tx.run / session.run on Neo4j outside repository/retriever/impact layer
                    if node.func.attr == "run" and rel not in allowed_neo4j_run_files:
                        target_name = ast.unparse(node.func.value).lower()
                        if target_name in {"tx", "session"} or "neo4j" in target_name:
                            raise AssertionError(f"Direct Neo4j .run() bypass in {rel}:{node.lineno}")

    # Assert allowed files explicitly reference central ACL helpers
    for must_use_acl, helper_name in [
        ("agents/embedder/embedder.py", "build_chroma_filter"),
        ("agents/retrieval/graph_retriever.py", "build_cypher_acl_clause"),
        ("agents/graph_builder/neo4j_client.py", "build_cypher_acl_clause"),
        ("agents/impact_analysis/impact_analyzer.py", "build_cypher_acl_clause"),
        ("backend/app/services/linker_service.py", "can_view_decision"),
        ("backend/app/routers/decisions.py", "redact_decision_evidence"),
        ("backend/app/services/cleaner_service.py", "sql_acl_predicate"),
    ]:
        text = (repo_root / must_use_acl).read_text(encoding="utf-8")
        assert helper_name in text, f"{must_use_acl} must use central helper {helper_name}"
