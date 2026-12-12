from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from agents.embedder import DeterministicTestEmbeddingProvider
from agents.extractor import DeterministicTestExtractorProvider
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from alembic import command
from app.models.decision import Decision
from app.models.ingestion import CleanItem, RawItem
from app.schemas.ingestion import RawItemIngest
from app.services.classifier_service import ClassifierService
from app.services.cleaner_service import CleanerService
from app.services.collector import CollectorService
from app.services.embedder_service import EmbedderService
from app.services.extractor_service import ExtractorService
from app.services.graph_builder_service import GraphBuilderService
from app.services.identity_service import IdentityService
from app.services.linker_service import LinkerService
from app.services.rbac import bootstrap_workspace_and_admin

BACKEND_ROOT = Path(__file__).resolve().parents[1]


def _login(client: TestClient, email: str, password: str) -> dict:
    resp = client.post("/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()


class _FakeChromaCollection:
    def __init__(self) -> None:
        self.rows: dict[str, dict[str, Any]] = {}

    def get(self, where=None, include=None):
        matched_ids = []
        matched_metas = []
        for cid, entry in self.rows.items():
            if _match_where(entry["metadata"], where):
                matched_ids.append(cid)
                matched_metas.append(entry["metadata"])
        return {"ids": matched_ids, "metadatas": matched_metas}

    def upsert(self, *, ids, embeddings, documents, metadatas):
        for cid, emb, doc, meta in zip(ids, embeddings, documents, metadatas, strict=False):
            self.rows[cid] = {"embedding": emb, "document": doc, "metadata": dict(meta)}

    def delete(self, *, ids):
        for cid in ids:
            self.rows.pop(cid, None)


def _match_where(meta: dict[str, Any], where: dict[str, Any] | None) -> bool:
    if not where:
        return True
    if "$and" in where:
        return all(_match_where(meta, clause) for clause in where["$and"])
    for key, expected in where.items():
        if meta.get(key) != expected:
            return False
    return True


class _FakeNeo4jResult:
    def __init__(self, rows_count: int = 0) -> None:
        self._count = rows_count

    def consume(self):
        return type("Summary", (), {"counters": type("Cnt", (), {"nodes_created": self._count, "relationships_created": self._count})()})()


class _FakeNeo4jDriver:
    def __init__(self) -> None:
        self.nodes: dict[tuple[str, str], dict[str, Any]] = {}

    def session(self):
        driver = self

        class _Tx:
            def run(self, cypher: str, **params: Any):
                if "MERGE (n:" in cypher and "rows" in params:
                    label = cypher.split("MERGE (n:", 1)[1].split(" ", 1)[0]
                    for row in params["rows"]:
                        props = dict(row["props"])
                        props["workspace_id"] = params["workspace_id"]
                        driver.nodes[(label, row["id"])] = props
                    return _FakeNeo4jResult(len(params["rows"]))
                return _FakeNeo4jResult(0)

        class _Sess:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return None

            def execute_write(self, fn):
                return fn(_Tx())

        return _Sess()


def test_identity_matching_across_three_tools_unmatched_and_manual_link(
    client: TestClient, db_session: Session
) -> None:
    admin_login = _login(client, "elena@acmecorp.com", "StrongAdminPassword!1")
    admin_headers = {"Authorization": f"Bearer {admin_login['access_token']}"}
    ws_id = admin_login["user"]["workspace_id"]

    # Create employee Marcus in workspace
    marcus_resp = client.post(
        "/workspaces/members",
        headers=admin_headers,
        json={
            "name": "Marcus Vance",
            "email": "marcus@acmecorp.com",
            "password": "MarcusPassword!1",
            "role_name": "Viewer",
        },
    )
    assert marcus_resp.status_code == 201
    marcus_id = marcus_resp.json()["id"]
    marcus_headers = {
        "Authorization": f"Bearer {_login(client, 'marcus@acmecorp.com', 'MarcusPassword!1')['access_token']}"
    }

    # Employee cannot access /identities or /identities/link
    assert client.get("/identities", headers=marcus_headers).status_code == 403
    assert (
        client.post(
            "/identities/link",
            headers=marcus_headers,
            json={"identity_id": "x", "target_user_id": marcus_id},
        ).status_code
        == 403
    )

    # Match Marcus across 3 tools (Slack user id, Google subject id, Meet attendee email) via lowercase email
    slack_ident = IdentityService.resolve_identity(
        db_session,
        workspace_id=ws_id,
        provider="slack",
        external_id="U_MARCUS_99",
        email="Marcus@AcmeCorp.COM",
    )
    google_ident = IdentityService.resolve_identity(
        db_session,
        workspace_id=ws_id,
        provider="google",
        external_id="google-sub-marcus-1",
        email="marcus@acmecorp.com",
    )
    meet_ident = IdentityService.resolve_identity(
        db_session,
        workspace_id=ws_id,
        provider="meet",
        external_id="marcus@acmecorp.com",
        email="MARCUS@acmecorp.com",
    )
    assert slack_ident.person_id == marcus_id
    assert google_ident.person_id == marcus_id
    assert meet_ident.person_id == marcus_id
    assert all(i.status == "matched" for i in (slack_ident, google_ident, meet_ident))

    # Unmatched external identity becomes Person with status='external'
    ext_slack = IdentityService.resolve_identity(
        db_session,
        workspace_id=ws_id,
        provider="slack",
        external_id="U_UNMATCHED_01",
        display_name="Guest Speaker",
    )
    ext_contractor = IdentityService.resolve_identity(
        db_session,
        workspace_id=ws_id,
        provider="meet",
        external_id="advisor@external.io",
        email="advisor@external.io",
    )
    db_session.commit()
    assert ext_slack.status == "external"
    assert ext_contractor.status == "external"
    assert ext_slack.person_id != marcus_id

    listed = client.get("/identities", headers=admin_headers)
    assert listed.status_code == 200, listed.text
    lj = listed.json()
    assert len(lj["matched"]) >= 3
    assert {u["id"] for u in lj["unmatched"]} == {ext_slack.id, ext_contractor.id}

    # Manual link maps unmatched Slack ID to Marcus and preserves workspace isolation
    linked = client.post(
        "/identities/link",
        headers=admin_headers,
        json={"identity_id": ext_slack.id, "target_user_id": marcus_id},
    )
    assert linked.status_code == 200, linked.text
    assert linked.json()["person_id"] == marcus_id
    assert linked.json()["status"] == "matched"

    # Cross-workspace Admin gets 404 linking Workspace A identity
    _, other_admin = bootstrap_workspace_and_admin(
        db_session,
        workspace_name="Other Ident Org",
        admin_name="Other Admin",
        admin_email="admin@other-ident.example.com",
        admin_password="OtherPassword!1",
    )
    other_tok = _login(client, "admin@other-ident.example.com", "OtherPassword!1")["access_token"]
    assert (
        client.post(
            "/identities/link",
            headers={"Authorization": f"Bearer {other_tok}"},
            json={"identity_id": ext_contractor.id, "target_user_id": other_admin.id},
        ).status_code
        == 404
    )


def test_acl_capture_per_source_and_dedupe_union(
    client: TestClient, db_session: Session
) -> None:
    admin_login = _login(client, "elena@acmecorp.com", "StrongAdminPassword!1")
    admin_headers = {"Authorization": f"Bearer {admin_login['access_token']}"}
    ws_id = admin_login["user"]["workspace_id"]
    elena_id = admin_login["user"]["id"]

    # Create Bob and Carol as workspace members
    for name, email in [("Bob Member", "bob@acmecorp.com"), ("Carol Member", "carol@acmecorp.com")]:
        client.post(
            "/workspaces/members",
            headers=admin_headers,
            json={"name": name, "email": email, "password": "MemberPassword!1", "role_name": "Viewer"},
        )
    bob_id = _login(client, "bob@acmecorp.com", "MemberPassword!1")["user"]["id"]
    carol_id = _login(client, "carol@acmecorp.com", "MemberPassword!1")["user"]["id"]

    # 1. Slack public vs private channel ACL capture
    slack_items = [
        RawItemIngest(
            source="slack",
            source_id="C_PUB/100",
            raw_text="Public decision to adopt Ruff.",
            source_metadata={"is_private": False},
        ),
        RawItemIngest(
            source="slack",
            source_id="C_PRIV/200",
            raw_text="Private budget approval for Q4.",
            source_metadata={
                "is_private": True,
                "channel_members": ["U_ELENA", "U_BOB"],
                "member_emails": {"U_ELENA": "elena@acmecorp.com", "U_BOB": "bob@acmecorp.com"},
            },
        ),
        # 2. Drive domain-wide vs restricted permissions ACL capture
        RawItemIngest(
            source="drive",
            source_id="drv_org_1",
            raw_text="Company handbook org wide.",
            source_metadata={"permissions": [{"type": "domain", "domain": "acmecorp.com"}]},
        ),
        RawItemIngest(
            source="drive",
            source_id="drv_priv_2",
            raw_text="Security roadmap restricted to Elena and SecOps group.",
            source_metadata={
                "permissions": [
                    {"type": "user", "emailAddress": "elena@acmecorp.com", "id": "g-elena"},
                    {"type": "group", "emailAddress": "sec-ops@acmecorp.com", "id": "sec-ops"},
                ]
            },
        ),
        # 3. Meet transcript attendees + organizer
        RawItemIngest(
            source="meet",
            source_id="meet:conf-acl-1",
            raw_text="Elena: Confirming regional failover drill dates.",
            source_metadata={
                "organizer": "elena@acmecorp.com",
                "attendees": ["elena@acmecorp.com", "bob@acmecorp.com"],
            },
        ),
    ]
    res = CollectorService.ingest_batch(db_session, workspace_id=ws_id, items=slack_items)
    assert res.ingested_count == 5

    by_sid = {
        r.source_id: r
        for r in db_session.scalars(select(RawItem).where(RawItem.workspace_id == ws_id)).all()
    }
    assert by_sid["C_PUB/100"].acl_scope == {"visibility": "org", "person_ids": [], "group_ids": []}
    assert by_sid["C_PRIV/200"].acl_scope == {
        "visibility": "restricted",
        "person_ids": sorted([elena_id, bob_id]),
        "group_ids": [],
    }
    assert by_sid["drv_org_1"].acl_scope == {"visibility": "org", "person_ids": [], "group_ids": []}
    assert by_sid["drv_priv_2"].acl_scope == {
        "visibility": "restricted",
        "person_ids": [elena_id],
        "group_ids": ["sec-ops@acmecorp.com"],
    }
    assert by_sid["meet:conf-acl-1"].acl_scope == {
        "visibility": "restricted",
        "person_ids": sorted([elena_id, bob_id]),
        "group_ids": [],
    }

    # 4. Gmail deduplication UNION when same email content arrives via another mailbox
    mail_1 = RawItemIngest(
        source="gmail",
        source_id="msg-mailbox-elena",
        raw_text="Decision: Renew Stripe contract at 15% discount.",
        source_metadata={
            "from_email": "elena@acmecorp.com",
            "to_emails": ["bob@acmecorp.com"],
            "cc_emails": [],
        },
    )
    mail_2_duplicate_other_mailbox = RawItemIngest(
        source="gmail",
        source_id="msg-mailbox-carol",
        raw_text="Decision: Renew Stripe contract at 15% discount.",
        source_metadata={
            "from_email": "elena@acmecorp.com",
            "to_emails": ["carol@acmecorp.com"],
            "cc_emails": [],
        },
    )
    r1 = CollectorService.ingest_batch(db_session, workspace_id=ws_id, items=[mail_1])
    assert r1.ingested_count == 1
    r2 = CollectorService.ingest_batch(
        db_session, workspace_id=ws_id, items=[mail_2_duplicate_other_mailbox]
    )
    assert r2.ingested_count == 0
    assert r2.duplicate_count == 1
    assert r2.item_ids == r1.item_ids

    deduped_mail = db_session.get(RawItem, r1.item_ids[0])
    assert deduped_mail is not None
    assert deduped_mail.acl_scope == {
        "visibility": "restricted",
        "person_ids": sorted([elena_id, bob_id, carol_id]),
        "group_ids": [],
    }


def test_end_to_end_pipeline_restricted_email_propagation_to_decision_neo4j_chroma(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    admin_login = _login(client, "elena@acmecorp.com", "StrongAdminPassword!1")
    admin_headers = {"Authorization": f"Bearer {admin_login['access_token']}"}
    ws_id = admin_login["user"]["workspace_id"]
    elena_id = admin_login["user"]["id"]

    # Create Bob (authorized recipient) and Eve (excluded user)
    for name, email in [("Bob", "bob@acmecorp.com"), ("Eve", "eve@acmecorp.com")]:
        client.post(
            "/workspaces/members",
            headers=admin_headers,
            json={"name": name, "email": email, "password": "UserPassword!1", "role_name": "Viewer"},
        )
    bob_id = _login(client, "bob@acmecorp.com", "UserPassword!1")["user"]["id"]

    # Synthetic generator default keeps visibility=org; include_restricted=True creates restricted items
    from data.synthetic_generator import generate_synthetic_items

    org_only = generate_synthetic_items(count=4, seed=11, include_restricted=False)
    assert all(item["acl_scope"]["visibility"] == "org" for item in org_only)
    mixed = generate_synthetic_items(count=10, seed=11, include_restricted=True)
    assert any(item["acl_scope"]["visibility"] == "restricted" or item["source_metadata"].get("is_private") or item["source_metadata"].get("permissions") or item["source_metadata"].get("participants") for item in mixed)

    # Ingest a restricted decision email (only Elena + Bob; Eve excluded)
    restricted_email = RawItemIngest(
        source="gmail",
        source_id="gmail_restricted_e2e_1",
        author="Elena Rostova <elena@acmecorp.com>",
        channel_or_subject="Decision: Confidential M&A Billing Gateway Consolidation",
        url="https://mail.google.com/mail/u/0/#inbox/gmail_restricted_e2e_1",
        raw_text=(
            "We decided to consolidate Stripe Billing into eu-central because of EU data residency "
            "compliance and lower transaction fees. Legacy Vendor Y was rejected."
        ),
        source_timestamp=datetime(2026, 4, 2, 12, 0, tzinfo=UTC),
        source_metadata={
            "from_email": "elena@acmecorp.com",
            "to_emails": ["bob@acmecorp.com"],
            "cc_emails": [],
        },
    )
    ingest_res = CollectorService.ingest_batch(
        db_session, workspace_id=ws_id, items=[restricted_email]
    )
    assert ingest_res.ingested_count == 1
    raw_id = ingest_res.item_ids[0]

    # Collector -> Cleaner -> Classifier -> Extractor -> Linker -> GraphBuilder -> Embedder
    clean_res = CleanerService.clean_workspace_batch(
        db_session, workspace_id=ws_id, raw_item_ids=[raw_id]
    )
    assert clean_res.created_count == 1
    clean_row = db_session.scalar(select(CleanItem).where(CleanItem.raw_item_id == raw_id))
    assert clean_row is not None
    expected_acl = {
        "visibility": "restricted",
        "person_ids": sorted([elena_id, bob_id]),
        "group_ids": [],
    }
    assert clean_row.acl_scope == expected_acl

    class_res = ClassifierService.classify_workspace_batch(
        db_session, workspace_id=ws_id, clean_item_ids=[clean_row.id]
    )
    assert class_res.relevant_count == 1

    ext_payload = {
        "title": "Consolidate Stripe Billing in eu-central",
        "summary": "Selected Stripe Billing for EU residency and lower fees; rejected Vendor Y.",
        "rationale": ["EU data residency compliance", "Lower transaction fees"],
        "options_considered": [
            {"name": "Stripe Billing", "selected": True, "rejected_because": None},
            {"name": "Vendor Y", "selected": False, "rejected_because": "Residency gaps"},
        ],
        "decided_by": ["Elena Rostova"],
        "decided_at": "2026-04-02",
        "status": "active",
        "confidence": 0.92,
        "evidence": [
            {
                "claim": "Selected Stripe Billing in eu-central over Vendor Y",
                "quote": "We decided to consolidate Stripe Billing into eu-central",
            }
        ],
    }
    ext_provider = DeterministicTestExtractorProvider(responder=lambda **_: ext_payload)
    ext_res = ExtractorService.extract_workspace_batch(
        db_session,
        workspace_id=ws_id,
        clean_item_ids=[clean_row.id],
        provider=ext_provider,
    )
    assert ext_res.extracted_count == 1

    link_res = LinkerService.link_workspace(db_session, workspace_id=ws_id)
    assert link_res.decisions_created == 1
    decision = db_session.scalar(select(Decision).where(Decision.workspace_id == ws_id))
    assert decision is not None
    assert len(decision.evidence) == 1
    assert decision.evidence[0]["access_scope"] == expected_acl

    fake_neo4j = _FakeNeo4jDriver()
    GraphBuilderService.build_workspace_graph(
        db_session,
        workspace_id=ws_id,
        decision_ids=[decision.id],
        ensure_constraints=False,
        driver=fake_neo4j,  # type: ignore[arg-type]
    )
    msg_nodes = [
        props
        for (label, _), props in fake_neo4j.nodes.items()
        if label == "Message" and props.get("source_id") == "gmail_restricted_e2e_1"
    ]
    assert len(msg_nodes) == 1
    assert msg_nodes[0]["visibility"] == "restricted"
    assert msg_nodes[0]["person_ids"] == sorted([elena_id, bob_id])
    assert msg_nodes[0]["group_ids"] == []

    fake_chroma = _FakeChromaCollection()
    det_emb = DeterministicTestEmbeddingProvider(dimensions=16)
    monkeypatch.setattr("app.services.embedder_service.build_default_embedding_provider", lambda: det_emb)
    emb_res = EmbedderService.embed_workspace(
        db_session,
        workspace_id=ws_id,
        clean_item_ids=[clean_row.id],
        provider=det_emb,
        collection=fake_chroma,
    )
    assert emb_res.chunks_upserted == 1
    stored_meta = next(iter(fake_chroma.rows.values()))["metadata"]
    assert stored_meta["visibility"] == "restricted"
    assert stored_meta["person_ids"] == sorted([elena_id, bob_id])
    assert stored_meta["group_ids_json"] == "[]"
    assert stored_meta["access_restricted"] is True

    # Verify migration 0011 upgrade/downgrade and org backfill cleanly
    db_file = tmp_path / "mig_0011_copy.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    cfg = Config(str(BACKEND_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "0010_org_source_connections")
    eng = create_engine(db_url, connect_args={"check_same_thread": False})
    now_iso = datetime.now(UTC).isoformat()
    with eng.begin() as conn_sql:
        conn_sql.execute(
            text(
                "INSERT INTO workspaces (id, name, domain, data_residency, retention_days, "
                "exclude_direct_messages, auto_redact_pii, mirror_source_permissions, settings, created_at) "
                "VALUES ('ws-acl', 'ACL WS', 'acl.example.com', 'eu-central', 365, 1, 1, 1, '{}', :ts)"
            ),
            {"ts": now_iso},
        )
        conn_sql.execute(
            text(
                "INSERT INTO raw_items (id, workspace_id, source, source_id, raw_text, content_hash, "
                "access_scope, source_metadata, created_at) "
                "VALUES ('ri-1', 'ws-acl', 'slack', 'C1/1', 'hello', 'h1', '[\"workspace:public\"]', '{}', :ts)"
            ),
            {"ts": now_iso},
        )
    command.upgrade(cfg, "head")
    with eng.begin() as conn_sql:
        acl_val = conn_sql.execute(text("SELECT acl_scope FROM raw_items WHERE id = 'ri-1'")).scalar()
        assert "org" in str(acl_val)
    command.downgrade(cfg, "0010_org_source_connections")
    eng.dispose()
