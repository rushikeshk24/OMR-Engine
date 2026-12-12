import io
from datetime import UTC, datetime, timedelta
from pathlib import Path

from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session, sessionmaker

from alembic import command
from app.core.security import hash_invite_token, hash_password
from app.models.governance import AuditLog
from app.models.workspace import Invitation, Membership, PersonIdentity, User, Workspace
from app.routers.members import get_email_sender
from app.services.email_sender import ConsoleEmailSender

BACKEND_ROOT = Path(__file__).resolve().parents[1]


def _login(client: TestClient, email: str, password: str) -> dict:
    resp = client.post("/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_signup_org_validation_and_success(client: TestClient, db_session: Session) -> None:
    bad_domain = client.post(
        "/auth/signup-org",
        json={
            "org_name": "Bad Org",
            "domain": "not a valid domain!",
            "admin_name": "Alice Founder",
            "admin_email": "alice@bad.example.com",
            "admin_password": "StrongPassword!1",
        },
    )
    assert bad_domain.status_code == 422

    dup_email = client.post(
        "/auth/signup-org",
        json={
            "org_name": "Duplicate Org",
            "domain": "dup.example.com",
            "admin_name": "Elena Clone",
            "admin_email": "elena@acmecorp.com",
            "admin_password": "StrongPassword!1",
        },
    )
    assert dup_email.status_code == 409

    ok = client.post(
        "/auth/signup-org",
        json={
            "org_name": "Globex Corp",
            "domain": "Globex.COM",
            "admin_name": "Alice Founder",
            "admin_email": "alice@globex.com",
            "admin_password": "StrongPassword!1",
        },
    )
    assert ok.status_code == 201, ok.text
    body = ok.json()
    assert body["workspace"]["name"] == "Globex Corp"
    assert body["workspace"]["domain"] == "globex.com"
    assert body["membership"]["role"] == "ADMIN"
    assert body["membership"]["status"] == "active"

    ws = db_session.get(Workspace, body["workspace"]["id"])
    assert ws is not None
    assert ws.created_by == body["user"]["id"]

    audit = db_session.scalar(
        select(AuditLog).where(
            AuditLog.workspace_id == ws.id,
            AuditLog.action == "org.signup",
        )
    )
    assert audit is not None
    assert audit.ip_address is not None

    me = client.get("/auth/me", headers={"Authorization": f"Bearer {body['access_token']}"})
    assert me.status_code == 200
    assert me.json()["workspace_id"] == ws.id


def test_invite_json_and_csv_accept_expiry_and_reuse(
    client: TestClient, db_session: Session
) -> None:
    fake_sender = ConsoleEmailSender()
    client.app.dependency_overrides[get_email_sender] = lambda: fake_sender  # type: ignore[attr-defined]
    try:
        admin_login = _login(client, "elena@acmecorp.com", "StrongAdminPassword!1")
        admin_headers = {"Authorization": f"Bearer {admin_login['access_token']}"}

        # 1. Invite single email list + duplicate active user skipped
        invite_resp = client.post(
            "/members/invite",
            headers=admin_headers,
            json={
                "invites": [
                    {"email": "bob.emp@acmecorp.com", "role": "EMPLOYEE"},
                    {"email": "elena@acmecorp.com", "role": "ADMIN"},
                ]
            },
        )
        assert invite_resp.status_code == 201, invite_resp.text
        data = invite_resp.json()
        assert data["invited_count"] == 1
        assert data["skipped_emails"] == ["elena@acmecorp.com"]
        assert "token" not in str(data)
        assert "token_hash" not in str(data)

        assert len(fake_sender.sent_messages) == 1
        sent = fake_sender.sent_messages[0]
        assert sent.to_email == "bob.emp@acmecorp.com"
        raw_token = sent.invite_url.rsplit("/", 1)[-1]

        inv_row = db_session.scalar(
            select(Invitation).where(Invitation.email == "bob.emp@acmecorp.com")
        )
        assert inv_row is not None
        assert inv_row.token_hash == hash_invite_token(raw_token)
        assert inv_row.token_hash != raw_token

        # 2. CSV bulk invite (password + SSO test cases)
        csv_body = "email,role\ncara.sso@acmecorp.com,EMPLOYEE\nexpired.user@acmecorp.com,EMPLOYEE\n"
        csv_resp = client.post(
            "/members/invite",
            headers=admin_headers,
            files={"file": ("team.csv", io.BytesIO(csv_body.encode("utf-8")), "text/csv")},
        )
        assert csv_resp.status_code == 201, csv_resp.text
        assert csv_resp.json()["invited_count"] == 2
        assert len(fake_sender.sent_messages) == 3

        sso_token = fake_sender.sent_messages[1].invite_url.rsplit("/", 1)[-1]
        exp_token = fake_sender.sent_messages[2].invite_url.rsplit("/", 1)[-1]

        # 3. Unknown token rejected
        assert (
            client.post(
                "/invitations/does-not-exist/accept",
                json={"name": "Nope", "password": "Password!123"},
            ).status_code
            == 404
        )

        # 4. Accept password invite -> active EMPLOYEE
        accept_ok = client.post(
            f"/invitations/{raw_token}/accept",
            json={"name": "Bob Employee", "password": "EmpPassword!1"},
        )
        assert accept_ok.status_code == 200, accept_ok.text
        accepted_data = accept_ok.json()
        assert accepted_data["membership"]["role"] == "EMPLOYEE"
        assert accepted_data["membership"]["status"] == "active"

        # 5. Reusing accepted token returns 409
        reuse_resp = client.post(
            f"/invitations/{raw_token}/accept",
            json={"name": "Bob Reuse", "password": "EmpPassword!2"},
        )
        assert reuse_resp.status_code == 409

        # 6. Accept SSO invite -> creates EMPLOYEE membership + PersonIdentity
        sso_accept = client.post(
            f"/invitations/{sso_token}/accept",
            json={
                "name": "Cara SSO",
                "sso_provider": "google",
                "sso_subject": "google-sub-999",
            },
        )
        assert sso_accept.status_code == 200, sso_accept.text
        sso_user_id = sso_accept.json()["user"]["id"]
        ident = db_session.scalar(
            select(PersonIdentity).where(PersonIdentity.person_id == sso_user_id)
        )
        assert ident is not None
        assert ident.provider == "google"
        assert ident.external_id == "google-sub-999"

        # 7. Expired token returns 410 Gone
        exp_row = db_session.scalar(
            select(Invitation).where(Invitation.email == "expired.user@acmecorp.com")
        )
        assert exp_row is not None
        exp_row.expires_at = datetime.now(UTC) - timedelta(days=1)
        db_session.commit()

        exp_resp = client.post(
            f"/invitations/{exp_token}/accept",
            json={"name": "Late User", "password": "LatePassword!1"},
        )
        assert exp_resp.status_code == 410

        # 8. GET /members shows all members & invitations cleanly scoped
        members_list = client.get("/members", headers=admin_headers)
        assert members_list.status_code == 200
        ml_json = members_list.json()
        assert len(ml_json["members"]) == 3
        assert len(ml_json["invitations"]) == 3
    finally:
        client.app.dependency_overrides.pop(get_email_sender, None)  # type: ignore[attr-defined]


def test_require_admin_guards_deactivation_last_admin_and_cross_workspace(
    client: TestClient, db_session: Session
) -> None:
    admin_login = _login(client, "elena@acmecorp.com", "StrongAdminPassword!1")
    admin_headers = {"Authorization": f"Bearer {admin_login['access_token']}"}
    admin_ws_id = admin_login["user"]["workspace_id"]

    # Create employee via legacy /workspaces/members (even legacy "Editor" maps to EMPLOYEE)
    emp_create = client.post(
        "/workspaces/members",
        headers=admin_headers,
        json={
            "name": "Evan Editor",
            "email": "evan@acmecorp.com",
            "password": "EvanPassword!1",
            "role_name": "Editor",
        },
    )
    assert emp_create.status_code == 201
    emp_user_id = emp_create.json()["id"]

    emp_login = _login(client, "evan@acmecorp.com", "EvanPassword!1")
    emp_headers = {"Authorization": f"Bearer {emp_login['access_token']}"}

    # Employee is blocked (403) across ALL admin-only write/management endpoints
    assert client.get("/members", headers=emp_headers).status_code == 403
    assert (
        client.post(
            "/members/invite",
            headers=emp_headers,
            json={"emails": ["x@acmecorp.com"]},
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/members/{emp_user_id}",
            headers=emp_headers,
            json={"role": "ADMIN"},
        ).status_code
        == 403
    )
    assert client.delete(f"/members/{emp_user_id}", headers=emp_headers).status_code == 403
    assert (
        client.patch(
            "/workspaces/me",
            headers=emp_headers,
            json={"retention_days": 30},
        ).status_code
        == 403
    )
    assert client.post("/sources/slack/connect", headers=emp_headers).status_code == 403
    assert (
        client.post("/ingestion/collect", headers=emp_headers, json={"items": []}).status_code
        == 403
    )
    assert client.post("/cleaning/run", headers=emp_headers).status_code == 403
    assert client.post("/classification/run", headers=emp_headers).status_code == 403
    assert client.post("/extraction/run", headers=emp_headers).status_code == 403
    assert client.post("/linking/run", headers=emp_headers).status_code == 403
    assert (
        client.patch(
            "/decisions/nonexistent",
            headers=emp_headers,
            json={"action": "approve"},
        ).status_code
        == 403
    )
    assert client.post("/graph/build", headers=emp_headers).status_code == 403
    assert client.post("/embedding/run", headers=emp_headers).status_code == 403
    assert client.delete("/embedding/sources/src1", headers=emp_headers).status_code == 403
    assert client.post("/pipeline/run", headers=emp_headers).status_code == 403

    # Employee retains permitted read access, while source endpoints are ADMIN-only
    assert client.get("/auth/me", headers=emp_headers).status_code == 200
    assert client.get("/decisions", headers=emp_headers).status_code == 200
    assert client.get("/sources", headers=emp_headers).status_code == 403

    # Last-ADMIN protection: Elena is sole ADMIN -> cannot be demoted, deactivated, or deleted
    elena_membership = db_session.scalar(
        select(Membership).where(
            Membership.workspace_id == admin_ws_id,
            Membership.user_id == admin_login["user"]["id"],
        )
    )
    assert elena_membership is not None
    assert (
        client.patch(
            f"/members/{elena_membership.id}",
            headers=admin_headers,
            json={"role": "EMPLOYEE"},
        ).status_code
        == 400
    )
    assert (
        client.patch(
            f"/members/{elena_membership.id}",
            headers=admin_headers,
            json={"action": "deactivate"},
        ).status_code
        == 400
    )
    assert client.delete(f"/members/{elena_membership.id}", headers=admin_headers).status_code == 400

    # Deactivating Evan immediately invalidates Evan's EXISTING JWT token (401)
    evan_membership = db_session.scalar(
        select(Membership).where(
            Membership.workspace_id == admin_ws_id,
            Membership.user_id == emp_user_id,
        )
    )
    assert evan_membership is not None
    deact = client.patch(
        f"/members/{evan_membership.id}",
        headers=admin_headers,
        json={"action": "deactivate"},
    )
    assert deact.status_code == 200
    assert deact.json()["status"] == "deactivated"

    # Existing token must immediately fail on every authenticated route
    assert client.get("/auth/me", headers=emp_headers).status_code == 401
    assert client.get("/decisions", headers=emp_headers).status_code == 401
    assert (
        client.post(
            "/auth/login",
            json={"email": "evan@acmecorp.com", "password": "EvanPassword!1"},
        ).status_code
        == 401
    )

    # Reactivating Evan restores login & access, while old pre-revocation token remains 401
    react = client.patch(
        f"/members/{evan_membership.id}",
        headers=admin_headers,
        json={"action": "reactivate"},
    )
    assert react.status_code == 200
    assert react.json()["status"] == "active"
    assert client.get("/auth/me", headers=emp_headers).status_code == 401
    new_evan = _login(client, "evan@acmecorp.com", "EvanPassword!1")
    assert (
        client.get(
            "/auth/me", headers={"Authorization": f"Bearer {new_evan['access_token']}"}
        ).status_code
        == 200
    )

    # Promote Evan to ADMIN, then remove Evan cleanly -> succeeds
    promote = client.patch(
        f"/members/{evan_membership.id}",
        headers=admin_headers,
        json={"role": "ADMIN"},
    )
    assert promote.status_code == 200
    assert promote.json()["role"] == "ADMIN"

    # Now create Org B via signup-org and confirm cross-workspace member mutation fails 404
    org_b = client.post(
        "/auth/signup-org",
        json={
            "org_name": "Org B",
            "domain": "orgb.example.com",
            "admin_name": "Bob B",
            "admin_email": "bob@orgb.example.com",
            "admin_password": "OrgBPassword!1",
        },
    ).json()
    org_b_headers = {"Authorization": f"Bearer {org_b['access_token']}"}
    assert (
        client.patch(
            f"/members/{evan_membership.id}",
            headers=org_b_headers,
            json={"role": "EMPLOYEE"},
        ).status_code
        == 404
    )
    assert client.delete(f"/members/{evan_membership.id}", headers=org_b_headers).status_code == 404

    # Admin deletes Evan in Workspace A
    removed = client.delete(f"/members/{evan_membership.id}", headers=admin_headers)
    assert removed.status_code == 200
    assert removed.json()["status"] == "removed"
    assert db_session.get(User, emp_user_id) is None

    # Verify all required audit actions were persisted
    actions = {
        a.action
        for a in db_session.scalars(
            select(AuditLog).where(AuditLog.workspace_id == admin_ws_id)
        ).all()
    }
    assert {
        "member.deactivated",
        "member.reactivated",
        "member.role_updated",
        "member.removed",
    }.issubset(actions)


def test_migration_0009_backfills_memberships_and_downgrades_cleanly(tmp_path: Path) -> None:
    db_file = tmp_path / "upgrade_copy.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    cfg = Config(str(BACKEND_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)

    # Upgrade only to 0008 first to simulate pre-existing v1 database
    command.upgrade(cfg, "0008_pipeline_orchestration")

    engine = create_engine(db_url, connect_args={"check_same_thread": False})
    now_iso = datetime.now(UTC).isoformat()
    pw_hash = hash_password("LegacyPass!1")
    with engine.begin() as conn:
        for role_id, rname in [("r-admin", "Admin"), ("r-editor", "Editor"), ("r-viewer", "Viewer")]:
            conn.execute(
                text(
                    "INSERT INTO roles (id, name, description, permissions) "
                    "VALUES (:id, :name, :desc, :perms)"
                ),
                {"id": role_id, "name": rname, "desc": rname, "perms": "[]"},
            )
        conn.execute(
            text(
                "INSERT INTO workspaces (id, name, domain, data_residency, retention_days, "
                "exclude_direct_messages, auto_redact_pii, mirror_source_permissions, created_at) "
                "VALUES (:id, :name, :domain, :res, :ret, 1, 1, 1, :created_at)"
            ),
            {
                "id": "ws-legacy",
                "name": "Legacy Workspace",
                "domain": "legacy.example.com",
                "res": "eu-central",
                "ret": 365,
                "created_at": now_iso,
            },
        )
        for uid, role_id, rname, email, active in [
            ("u-0", "r-admin", "Admin", "legacy.admin@legacy.example.com", 1),
            ("u-1", "r-editor", "Editor", "legacy.editor@legacy.example.com", 1),
            ("u-2", "r-viewer", "Viewer", "legacy.viewer@legacy.example.com", 0),
        ]:
            conn.execute(
                text(
                    "INSERT INTO users (id, workspace_id, role_id, name, email, hashed_password, is_active, created_at) "
                    "VALUES (:id, :ws, :rid, :name, :email, :pw, :active, :created_at)"
                ),
                {
                    "id": uid,
                    "ws": "ws-legacy",
                    "rid": role_id,
                    "name": f"Legacy {rname}",
                    "email": email,
                    "pw": pw_hash,
                    "active": active,
                    "created_at": now_iso,
                },
            )

    # Now upgrade copy to 0009 (head)
    command.upgrade(cfg, "head")

    SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    with SessionLocal() as session:
        rows = session.execute(
            text("SELECT user_id, role, status FROM memberships ORDER BY user_id")
        ).all()
        assert rows == [
            ("u-0", "ADMIN", "active"),
            ("u-1", "EMPLOYEE", "active"),
            ("u-2", "EMPLOYEE", "deactivated"),
        ]
        created_by = session.execute(text("SELECT created_by FROM workspaces")).scalar()
        assert created_by == "u-0"

    # Verify clean downgrade back to 0008 preserves v1 tables and users
    command.downgrade(cfg, "0008_pipeline_orchestration")
    with SessionLocal() as session:
        user_count = session.execute(text("SELECT COUNT(*) FROM users")).scalar()
        assert user_count == 3

    engine.dispose()


def test_audit_log_endpoint_admin_only_and_user_org_role_fields(
    client: TestClient, db_session: Session
) -> None:
    admin_login = _login(client, "elena@acmecorp.com", "StrongAdminPassword!1")
    assert admin_login["user"]["org_role"] == "ADMIN"
    assert admin_login["user"]["membership_status"] == "active"
    admin_h = {"Authorization": f"Bearer {admin_login['access_token']}"}

    me_admin = client.get("/auth/me", headers=admin_h)
    assert me_admin.status_code == 200
    assert me_admin.json()["org_role"] == "ADMIN"

    # Admin can fetch workspace audit log entries with actor details
    audit_resp = client.get("/audit-log?action=auth.login", headers=admin_h)
    assert audit_resp.status_code == 200
    rows = audit_resp.json()
    assert len(rows) >= 1
    assert rows[0]["actor_email"] == "elena@acmecorp.com"
    assert rows[0]["action"] == "auth.login"

    # Employee is strictly blocked from GET /audit-log -> 403
    sender = ConsoleEmailSender()
    app = client.app
    app.dependency_overrides[get_email_sender] = lambda: sender  # type: ignore[attr-defined]
    client.post(
        "/members/invite",
        headers=admin_h,
        json={"emails": ["maya.audit@acmecorp.com"], "role": "EMPLOYEE"},
    )
    tok = sender.sent_messages[-1].invite_url.rsplit("/", 1)[-1]
    acc = client.post(
        f"/invitations/{tok}/accept",
        json={"name": "Maya Audit", "password": "EmployeePassword!1"},
    )
    assert acc.status_code == 200
    emp_h = {"Authorization": f"Bearer {acc.json()['access_token']}"}
    assert client.get("/audit-log", headers=emp_h).status_code == 403

    me_emp = client.get("/auth/me", headers=emp_h)
    assert me_emp.status_code == 200
    assert me_emp.json()["org_role"] == "EMPLOYEE"

    # Workspace B Admin cannot see Workspace A logs
    ws_b_resp = client.post(
        "/auth/signup-org",
        json={
            "org_name": "Beta Org",
            "domain": "beta.io",
            "admin_name": "Beta Admin",
            "admin_email": "admin@beta.io",
            "admin_password": "BetaPassword!1",
        },
    )
    assert ws_b_resp.status_code == 201
    ws_b_h = {"Authorization": f"Bearer {ws_b_resp.json()['access_token']}"}
    b_logs = client.get("/audit-log", headers=ws_b_h).json()
    assert all(row["workspace_id"] == ws_b_resp.json()["workspace"]["id"] for row in b_logs)
    assert all(row["actor_email"] != "elena@acmecorp.com" for row in b_logs)
    app.dependency_overrides.pop(get_email_sender, None)  # type: ignore[attr-defined]
