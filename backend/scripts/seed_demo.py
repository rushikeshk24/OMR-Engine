"""OrgMind v2 idempotent demo seed CLI.

Creates 1 organization (`Acme Corp`, `acmecorp.com`), 1 ADMIN (`elena@acmecorp.com`),
3 EMPLOYEE users (`marcus@acmecorp.com`, `priya@acmecorp.com`, `david@acmecorp.com`)
with distinct group/channel ACLs, plus mixed public and private organizational records
processed through Collector -> Cleaner -> Classifier -> Extractor -> Linker (and synced
to Neo4j & ChromaDB when available).

Usage (from `backend/`):
    python scripts/seed_demo.py
    python scripts/seed_demo.py --skip-external-stores
"""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import structlog

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
for p in (str(BACKEND_ROOT), str(REPO_ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

from agents.embedder import BaseEmbeddingProvider  # noqa: E402
from agents.extractor import DeterministicTestExtractorProvider  # noqa: E402
from data.synthetic_generator import generate_synthetic_items  # noqa: E402
from sqlalchemy import create_engine, select  # noqa: E402
from sqlalchemy.orm import Session, sessionmaker  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.models.decision import Decision  # noqa: E402
from app.models.ingestion import Connection  # noqa: E402
from app.models.workspace import Membership, PersonIdentity, Role, User, Workspace  # noqa: E402
from app.schemas.ingestion import RawItemIngest  # noqa: E402
from app.services.classifier_service import ClassifierService  # noqa: E402
from app.services.cleaner_service import CleanerService  # noqa: E402
from app.services.collector import CollectorService  # noqa: E402
from app.services.embedder_service import EmbedderService  # noqa: E402
from app.services.extractor_service import ExtractorService  # noqa: E402
from app.services.graph_builder_service import GraphBuilderService  # noqa: E402
from app.services.linker_service import LinkerService  # noqa: E402
from app.services.rbac import bootstrap_workspace_and_admin, hash_password, seed_roles  # noqa: E402

logger = structlog.get_logger(__name__)

DEMO_USERS: list[dict[str, Any]] = [
    {
        "name": "Elena Rostova",
        "email": "elena@acmecorp.com",
        "password": "DemoAdmin!2026",
        "org_role": "ADMIN",
        "legacy_role": "Admin",
        "slack_id": "U_ELENA",
        "groups": ["sec-ops@acmecorp.com", "exec-leadership@acmecorp.com"],
    },
    {
        "name": "Marcus Vance",
        "email": "marcus@acmecorp.com",
        "password": "DemoMarcus!2026",
        "org_role": "EMPLOYEE",
        "legacy_role": "Viewer",
        "slack_id": "U_MARCUS",
        "groups": ["eng-leads@acmecorp.com"],
    },
    {
        "name": "Priya Nair",
        "email": "priya@acmecorp.com",
        "password": "DemoPriya!2026",
        "org_role": "EMPLOYEE",
        "legacy_role": "Viewer",
        "slack_id": "U_PRIYA",
        "groups": ["eng-checkout@acmecorp.com"],
    },
    {
        "name": "David Chen",
        "email": "david@acmecorp.com",
        "password": "DemoDavid!2026",
        "org_role": "EMPLOYEE",
        "legacy_role": "Viewer",
        "slack_id": "U_DAVID",
        "groups": ["finance@acmecorp.com"],
    },
]


def _ensure_demo_user(
    db: Session,
    *,
    workspace: Workspace,
    spec: dict[str, Any],
    roles: dict[str, Role],
) -> User:
    email = spec["email"].lower()
    user = db.scalar(select(User).where(User.email == email))
    if user is None:
        user = User(
            workspace_id=workspace.id,
            role_id=roles[spec["legacy_role"]].id,
            name=spec["name"],
            email=email,
            hashed_password=hash_password(spec["password"]),
            is_active=True,
        )
        db.add(user)
        db.flush()

    membership = db.scalar(
        select(Membership).where(
            Membership.workspace_id == workspace.id,
            Membership.user_id == user.id,
        )
    )
    if membership is None:
        db.add(
            Membership(
                workspace_id=workspace.id,
                user_id=user.id,
                role=spec["org_role"],
                status="active",
                token_version=1,
            )
        )
    else:
        membership.role = spec["org_role"]
        membership.status = "active"

    for provider, ext_id in (("slack", spec["slack_id"]), ("google", email), ("meet", email)):
        ident = db.scalar(
            select(PersonIdentity).where(
                PersonIdentity.workspace_id == workspace.id,
                PersonIdentity.provider == provider,
                PersonIdentity.external_id == ext_id,
            )
        )
        if ident is None:
            db.add(
                PersonIdentity(
                    workspace_id=workspace.id,
                    person_id=user.id,
                    provider=provider,
                    external_id=ext_id,
                    email=email,
                    display_name=spec["name"],
                    status="matched",
                )
            )
    db.flush()
    return user


def _build_demo_items(users_by_email: dict[str, User]) -> list[dict[str, Any]]:
    """Combine public organizational decisions with role/team-restricted items."""
    public_items = generate_synthetic_items(count=12, seed=42, include_restricted=False)

    # Extra restricted items crafted so each employee sees distinct private decisions
    restricted_items: list[dict[str, Any]] = [
        {
            "source": "slack",
            "source_id": "demo_priv_exec_comp",
            "author": "Elena Rostova",
            "channel_or_subject": "#exec-compensation",
            "url": "https://acmecorp.slack.com/archives/C04EXEC/p1774001000000100",
            "access_scope": ["channel_id:C04EXEC", f"user:{users_by_email['elena@acmecorp.com'].id}", f"user:{users_by_email['david@acmecorp.com'].id}"],
            "acl_scope": {
                "visibility": "restricted",
                "person_ids": [
                    users_by_email["elena@acmecorp.com"].id,
                    users_by_email["david@acmecorp.com"].id,
                ],
                "group_ids": [],
            },
            "source_timestamp": "2026-03-30T10:00:00Z",
            "raw_text": (
                "Decision: Q3 Executive Bonus Pool Cap set at 1.25x discretionary multiplier "
                "(rejected 1.5x multiplier) to preserve engineering hiring budget."
            ),
            "source_metadata": {
                "channel_id": "C04EXEC",
                "channel": "#exec-compensation",
                "is_private": True,
                "channel_members": ["U_ELENA", "U_DAVID"],
                "member_emails": {
                    "U_ELENA": "elena@acmecorp.com",
                    "U_DAVID": "david@acmecorp.com",
                },
                "demo_seed": True,
            },
        },
        {
            "source": "gmail",
            "source_id": "demo_priv_vendorz_ma",
            "author": "Elena Rostova <elena@acmecorp.com>",
            "channel_or_subject": "Confidential: Vendor Z Acquisition Counter-Offer",
            "url": "https://mail.google.com/mail/u/0/#inbox/demo_priv_vendorz_ma",
            "access_scope": ["email:elena@acmecorp.com", "email:david@acmecorp.com"],
            "acl_scope": {
                "visibility": "restricted",
                "person_ids": [
                    users_by_email["elena@acmecorp.com"].id,
                    users_by_email["david@acmecorp.com"].id,
                ],
                "group_ids": [],
            },
            "source_timestamp": "2026-03-31T15:20:00Z",
            "raw_text": (
                "Decision: Finance & Executive approved a capped $4.2M earn-out counter-offer for Vendor Z "
                "and rejected an all-cash $5.5M buyout to protect Q4 cash runway."
            ),
            "source_metadata": {
                "from_email": "elena@acmecorp.com",
                "to_emails": ["david@acmecorp.com"],
                "participants": ["elena@acmecorp.com", "david@acmecorp.com"],
                "labels": ["Confidential"],
                "demo_seed": True,
            },
        },
        {
            "source": "drive",
            "source_id": "demo_priv_checkout_incident",
            "author": "Priya Nair",
            "channel_or_subject": "Restricted: Checkout Payment Gateway Failover Postmortem",
            "url": "https://drive.google.com/file/d/demo_priv_checkout_incident/view",
            "access_scope": ["group:eng-checkout@acmecorp.com", "email:elena@acmecorp.com"],
            "acl_scope": {
                "visibility": "restricted",
                "person_ids": [
                    users_by_email["elena@acmecorp.com"].id,
                    users_by_email["priya@acmecorp.com"].id,
                ],
                "group_ids": ["eng-checkout@acmecorp.com"],
            },
            "source_timestamp": "2026-04-02T11:30:00Z",
            "raw_text": (
                "Decision: Checkout Service will enforce a 250ms circuit-breaker timeout on Vendor X EU nodes "
                "with automatic Celery dead-letter replay instead of blocking synchronous checkout requests."
            ),
            "source_metadata": {
                "permissions": [
                    {"type": "user", "emailAddress": "elena@acmecorp.com", "id": "elena@acmecorp.com"},
                    {"type": "group", "emailAddress": "eng-checkout@acmecorp.com", "id": "eng-checkout@acmecorp.com"},
                ],
                "demo_seed": True,
            },
        },
        {
            "source": "meet",
            "source_id": "demo_priv_eng_leads_security",
            "author": "Marcus Vance",
            "channel_or_subject": "Private Eng Leads Sync — Key Rotation & Sandbox Policy",
            "url": "https://meet.acmecorp.com/recordings/demo_priv_eng_leads",
            "access_scope": ["email:elena@acmecorp.com", "email:marcus@acmecorp.com"],
            "acl_scope": {
                "visibility": "restricted",
                "person_ids": [
                    users_by_email["elena@acmecorp.com"].id,
                    users_by_email["marcus@acmecorp.com"].id,
                ],
                "group_ids": ["eng-leads@acmecorp.com"],
            },
            "source_timestamp": "2026-04-04T14:00:00Z",
            "raw_text": (
                "Decision: Engineering Leads mandated 90-day Fernet key rotation across staging workers "
                "and blocked outbound SSRF metadata routes from connector runtimes."
            ),
            "source_metadata": {
                "organizer": "elena@acmecorp.com",
                "attendees": ["elena@acmecorp.com", "marcus@acmecorp.com"],
                "demo_seed": True,
            },
        },
    ]

    return [*public_items, *restricted_items]


def seed_demo(
    db: Session,
    *,
    sync_stores: bool = True,
    chroma_collection: Any | None = None,
    neo4j_driver: Any | None = None,
    embedding_provider: BaseEmbeddingProvider | None = None,
) -> dict[str, Any]:
    """Idempotently seed 1 org, 1 admin, 3 employees, connectors, and mixed public/private memory."""
    roles = seed_roles(db)
    ws, admin = bootstrap_workspace_and_admin(
        db,
        workspace_name="Acme Corp",
        admin_name=DEMO_USERS[0]["name"],
        admin_email=DEMO_USERS[0]["email"],
        admin_password=DEMO_USERS[0]["password"],
        domain="acmecorp.com",
    )
    ws.retention_days = 365
    ws.auto_redact_pii = True
    ws.settings = {
        **(ws.settings or {}),
        "user_groups": {u["email"].lower(): list(u["groups"]) for u in DEMO_USERS},
    }

    users_by_email: dict[str, User] = {admin.email.lower(): admin}
    for spec in DEMO_USERS:
        u = _ensure_demo_user(db, workspace=ws, spec=spec, roles=roles)
        users_by_email[u.email.lower()] = u
    db.commit()

    # Ensure workspace-owned connectors exist cleanly (without raw tokens)
    for src_type, name, scope_summary in (
        ("slack", "Slack", "Slack org scope (#vendor-eval, #arch-rfc, #checkout-platform)"),
        ("gmail", "Gmail", "Google scope (4 users, labels: finance-vendor, gtm-pricing)"),
        ("drive", "Google Drive", "Google scope (4 users, folder: engineering-rfcs)"),
        ("meet", "Google Meet", "Workspace Meet transcripts (auto-attendee ACL)"),
    ):
        conn = db.scalar(
            select(Connection).where(Connection.workspace_id == ws.id, Connection.type == src_type)
        )
        if conn is None:
            db.add(
                Connection(
                    workspace_id=ws.id,
                    type=src_type,
                    name=name,
                    owner_type="workspace",
                    connected_by=admin.id,
                    auth_mode="bot_token" if src_type == "slack" else "org_delegated",
                    status="connected",
                    scope_summary=scope_summary,
                    scope={},
                    last_sync=datetime.now(UTC),
                    last_sync_at=datetime.now(UTC),
                )
            )
    db.commit()

    # Ingest + process mixed public/private records idempotently
    raw_dicts = _build_demo_items(users_by_email)
    validated = [RawItemIngest.model_validate(item) for item in raw_dicts]
    ingest_res = CollectorService.ingest_batch(
        db, workspace_id=ws.id, items=validated, actor_user_id=admin.id
    )
    CleanerService.clean_workspace_batch(db, workspace_id=ws.id)
    ClassifierService.classify_workspace_batch(db, workspace_id=ws.id)
    ExtractorService.extract_workspace_batch(
        db,
        workspace_id=ws.id,
        provider=DeterministicTestExtractorProvider(),
    )
    LinkerService.link_workspace(db, workspace_id=ws.id)

    graph_synced = False
    chroma_synced = False
    if sync_stores:
        try:
            GraphBuilderService.build_workspace_graph(
                db, workspace_id=ws.id, neo4j_driver=neo4j_driver
            )
            graph_synced = True
        except Exception as exc:
            logger.warning("seed_demo_graph_skipped", error=str(exc))

        try:
            EmbedderService.embed_workspace(
                db,
                workspace_id=ws.id,
                provider=embedding_provider,
                collection=chroma_collection,
            )
            chroma_synced = True
        except Exception as exc:
            logger.warning("seed_demo_embedder_skipped", error=str(exc))

    decisions_count = len(
        list(db.scalars(select(Decision).where(Decision.workspace_id == ws.id)).all())
    )
    return {
        "workspace_id": ws.id,
        "workspace_name": ws.name,
        "users": [{"email": u["email"], "role": u["org_role"]} for u in DEMO_USERS],
        "ingested_new": ingest_res.ingested_count,
        "duplicate_existing": ingest_res.duplicate_count,
        "decisions_total": decisions_count,
        "graph_synced": graph_synced,
        "chroma_synced": chroma_synced,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed OrgMind v2 multi-user ACL demo workspace.")
    parser.add_argument(
        "--database-url",
        default=None,
        help="Optional SQLAlchemy database URL override (defaults to settings.database_url)",
    )
    parser.add_argument(
        "--skip-external-stores",
        action="store_true",
        help="Skip Neo4j Graph Builder and ChromaDB Embedder sync",
    )
    args = parser.parse_args()

    db_url = args.database_url or get_settings().database_url
    connect_args = {"check_same_thread": False} if db_url.startswith("sqlite") else {}
    engine = create_engine(db_url, connect_args=connect_args)
    SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)
    db = SessionLocal()
    try:
        summary = seed_demo(db, sync_stores=not args.skip_external_stores)
        print(
            f"Demo seed ready: workspace={summary['workspace_name']} ({summary['workspace_id']}) "
            f"users={len(summary['users'])} new_items={summary['ingested_new']} "
            f"decisions={summary['decisions_total']} graph_synced={summary['graph_synced']} "
            f"chroma_synced={summary['chroma_synced']}"
        )
    finally:
        db.close()
        engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
