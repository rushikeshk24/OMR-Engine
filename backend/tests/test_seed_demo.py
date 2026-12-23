from pathlib import Path

from alembic.config import Config
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from alembic import command
from app.models.decision import Decision, ReviewQueueItem
from app.models.governance import AuditLog
from app.models.ingestion import Connection, RawItem, SyncState
from app.models.pipeline import PipelineRun
from app.models.workspace import Invitation, Membership, PersonIdentity, User
from app.security.acl import can_view_decision, resolve_user_acl
from scripts.seed_demo import DEMO_USERS, seed_demo

BACKEND_ROOT = Path(__file__).resolve().parents[1]


def test_seed_demo_from_clean_db_is_idempotent_and_differentiates_user_access(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "demo_clean.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    alembic_cfg = Config(str(BACKEND_ROOT / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    alembic_cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(alembic_cfg, "head")

    engine = create_engine(db_url, connect_args={"check_same_thread": False})
    SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)
    db = SessionLocal()
    try:
        first = seed_demo(db, sync_stores=False)
        assert first["ingested_new"] == 16
        assert first["duplicate_existing"] == 0
        assert len(first["users"]) == 4

        # Second run is strictly idempotent
        second = seed_demo(db, sync_stores=False)
        assert second["ingested_new"] == 0
        assert second["duplicate_existing"] == 16
        assert second["decisions_total"] == first["decisions_total"]

        ws_id = first["workspace_id"]
        memberships = list(db.scalars(select(Membership).where(Membership.workspace_id == ws_id)).all())
        assert len([m for m in memberships if m.role == "ADMIN"]) == 1
        assert len([m for m in memberships if m.role == "EMPLOYEE"]) == 3

        users = {
            spec["email"]: db.scalar(select(User).where(User.email == spec["email"]))
            for spec in DEMO_USERS
        }
        assert all(u is not None for u in users.values())

        decisions = list(db.scalars(select(Decision).where(Decision.workspace_id == ws_id)).all())
        raw_count = len(list(db.scalars(select(RawItem).where(RawItem.workspace_id == ws_id)).all()))
        assert raw_count == 16

        def _visible_titles(email: str) -> set[str]:
            user = users[email]
            assert user is not None
            acl = resolve_user_acl(db, user)
            return {
                d.title
                for d in decisions
                if can_view_decision(acl, d.evidence or [])
            }

        elena_titles = _visible_titles("elena@acmecorp.com")
        david_titles = _visible_titles("david@acmecorp.com")
        marcus_titles = _visible_titles("marcus@acmecorp.com")
        priya_titles = _visible_titles("priya@acmecorp.com")

        # Same workspace decisions produce different visible sets per employee
        assert any("Executive Bonus Pool" in t or "Vendor Z" in t for t in david_titles)
        assert not any("Executive Bonus Pool" in t or "Vendor Z" in t for t in priya_titles)
        assert not any("Executive Bonus Pool" in t or "Vendor Z" in t for t in marcus_titles)
        assert any("250ms circuit-breaker" in t for t in priya_titles)
        assert not any("250ms circuit-breaker" in t for t in david_titles)
        assert any("Fernet key rotation" in t for t in marcus_titles)
        assert not any("Fernet key rotation" in t for t in david_titles)
        assert len(elena_titles) > len(david_titles)

        # Workspace-owned connectors, scopes, SyncState, invites, external identities, PipelineRun & AuditLog
        conns = list(db.scalars(select(Connection).where(Connection.workspace_id == ws_id)).all())
        assert len(conns) == 4
        assert all(bool(c.scope) for c in conns)
        sync_states = list(
            db.scalars(
                select(SyncState).where(SyncState.connection_id.in_([c.id for c in conns]))
            ).all()
        )
        assert len(sync_states) == 4
        assert all(s.status == "completed" for s in sync_states)

        invites = list(db.scalars(select(Invitation).where(Invitation.workspace_id == ws_id)).all())
        assert {i.email for i in invites} == {
            "jordan.lee@acmecorp.com",
            "former.contractor@acmecorp.com",
        }

        ext_idents = list(
            db.scalars(
                select(PersonIdentity).where(
                    PersonIdentity.workspace_id == ws_id,
                    PersonIdentity.status == "external",
                )
            ).all()
        )
        assert len(ext_idents) == 2

        runs = list(db.scalars(select(PipelineRun).where(PipelineRun.workspace_id == ws_id)).all())
        assert len(runs) == 1
        assert runs[0].pipeline_status == "completed"

        audits = list(db.scalars(select(AuditLog).where(AuditLog.workspace_id == ws_id)).all())
        assert len(audits) >= 4

        rq_items = list(
            db.scalars(select(ReviewQueueItem).where(ReviewQueueItem.workspace_id == ws_id)).all()
        )
        assert len(rq_items) >= 1
    finally:
        db.close()
        engine.dispose()
