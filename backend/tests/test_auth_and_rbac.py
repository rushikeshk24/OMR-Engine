from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.governance import AuditLog


def _login(client: TestClient, email: str, password: str) -> dict:
    resp = client.post("/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_login_success_and_invalid_credentials(client: TestClient) -> None:
    bad = client.post(
        "/auth/login",
        json={"email": "elena@acmecorp.com", "password": "wrong"},
    )
    assert bad.status_code == 401

    data = _login(client, "elena@acmecorp.com", "StrongAdminPassword!1")
    assert data["token_type"] == "bearer"
    assert data["user"]["email"] == "elena@acmecorp.com"
    assert data["user"]["role"] == "Admin"
    assert data["user"]["workspace_name"] == "Acme Engineering"

    me = client.get(
        "/auth/me",
        headers={"Authorization": f"Bearer {data['access_token']}"},
    )
    assert me.status_code == 200
    assert me.json()["avatar_initials"] == "ER"


def test_unauthenticated_access_rejected(client: TestClient) -> None:
    assert client.get("/auth/me").status_code == 401
    assert client.get("/workspaces/me").status_code == 401
    assert client.get("/roles").status_code == 401


def test_workspace_rbac_and_audit_logging(client: TestClient, db_session: Session) -> None:
    admin_data = _login(client, "elena@acmecorp.com", "StrongAdminPassword!1")
    admin_headers = {"Authorization": f"Bearer {admin_data['access_token']}"}

    # Seeded roles available
    roles_resp = client.get("/roles", headers=admin_headers)
    assert roles_resp.status_code == 200
    assert {r["name"] for r in roles_resp.json()} == {"Admin", "Editor", "Viewer"}

    # Admin can update workspace privacy settings
    ws_patch = client.patch(
        "/workspaces/me",
        headers=admin_headers,
        json={"retention_days": 180, "auto_redact_pii": True},
    )
    assert ws_patch.status_code == 200
    assert ws_patch.json()["retention_days"] == 180

    # Admin can invite Viewer and Editor
    create_viewer = client.post(
        "/workspaces/members",
        headers=admin_headers,
        json={
            "name": "Devon Brooks",
            "email": "devon@acmecorp.com",
            "password": "ViewerPassword!1",
            "role_name": "Viewer",
        },
    )
    assert create_viewer.status_code == 201
    viewer_id = create_viewer.json()["id"]

    # Viewer can read workspace, but CANNOT mutate settings or add members
    viewer_data = _login(client, "devon@acmecorp.com", "ViewerPassword!1")
    viewer_headers = {"Authorization": f"Bearer {viewer_data['access_token']}"}
    assert client.get("/workspaces/me", headers=viewer_headers).status_code == 200
    assert (
        client.patch(
            "/workspaces/me",
            headers=viewer_headers,
            json={"retention_days": 90},
        ).status_code
        == 403
    )

    # Admin promotes Viewer to Editor
    role_patch = client.patch(
        f"/workspaces/members/{viewer_id}/role",
        headers=admin_headers,
        json={"role_name": "Editor"},
    )
    assert role_patch.status_code == 200
    assert role_patch.json()["role"] == "Editor"

    # Audit log recorded actions
    actions = {a.action for a in db_session.scalars(select(AuditLog)).all()}
    assert {"auth.login", "workspace.update", "workspace.member_added", "workspace.member_role_updated"}.issubset(
        actions
    )
