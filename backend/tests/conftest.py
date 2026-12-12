from collections.abc import Generator
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from alembic import command
from app.core.rate_limit import reset_in_memory_rate_limits, set_rate_limit_namespace
from app.db.postgres import get_db
from app.main import create_app
from app.services.rbac import bootstrap_workspace_and_admin

BACKEND_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def db_session(tmp_path: Path) -> Generator[Session, None, None]:
    """Provision an isolated SQLite DB migrated via Alembic `upgrade head`."""
    db_file = tmp_path / "orgmind_test.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    alembic_cfg = Config(str(BACKEND_ROOT / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    alembic_cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(alembic_cfg, "head")

    engine = create_engine(db_url, connect_args={"check_same_thread": False})
    TestingSessionLocal = sessionmaker(
        bind=engine, autocommit=False, autoflush=False, expire_on_commit=False
    )
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture()
def client(db_session: Session) -> Generator[TestClient, None, None]:
    """Return a FastAPI TestClient wired to the Alembic-migrated test database."""
    set_rate_limit_namespace(f"test-{uuid4().hex[:10]}")
    reset_in_memory_rate_limits()
    bootstrap_workspace_and_admin(
        db_session,
        workspace_name="Acme Engineering",
        admin_name="Elena Rostova",
        admin_email="elena@acmecorp.com",
        admin_password="StrongAdminPassword!1",
        domain="acmecorp.com",
    )

    app = create_app()

    def _override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as test_client:
        yield test_client
