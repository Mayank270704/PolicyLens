import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


@pytest.fixture
def db_session():
    """An isolated, in-memory SQLite database per test -- never the real
    default backend/policylens_dev.db file, and never
    data/annotations/ -- so backend tests cannot collide with each other,
    with a developer's local dev database, or with the annotation
    subsystem's own files."""
    from backend.app.models.base import Base

    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    session_local = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    session = session_local()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture
def client(db_session, monkeypatch):
    """A FastAPI TestClient wired to the isolated db_session above via
    dependency override -- the app's own lifespan/init_db (which would
    touch the real default database file) is never triggered, since this
    fixture does not enter TestClient as a context manager.

    Runs in the explicit dev auth mode (POLICYLENS_AUTH_MODE=dev: a request
    without a token is an administrator), which is what every request was
    before accounts existed; these tests exercise functionality, not access
    control. Access control is tested with `app_client` below, which runs
    with authentication enforced, as scripts/run_app.py does."""
    monkeypatch.setenv("POLICYLENS_AUTH_MODE", "dev")
    from fastapi.testclient import TestClient

    from backend.app.database import get_db
    from backend.app.main import app

    def _override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    test_client = TestClient(app)
    try:
        yield test_client
    finally:
        app.dependency_overrides.clear()


@pytest.fixture
def app_client(db_session, monkeypatch):
    """TestClient with authentication ENFORCED (the application default) and a working analysis job
    runner bound to the isolated database. The runner's pipeline is replaced per test via
    `app_client.app.state.job_runner._analyze` when a test needs it."""
    monkeypatch.setenv("POLICYLENS_AUTH_MODE", "enforced")
    monkeypatch.setenv("POLICYLENS_SETUP_TOKEN", "test-setup-token-123")
    from fastapi.testclient import TestClient
    from sqlalchemy.orm import sessionmaker

    from backend.app.database import get_db
    from backend.app.main import app
    from backend.app.services import auth as auth_svc
    from backend.app.services import feedback as feedback_svc
    from backend.app.services.analysis_jobs import AnalysisJobRunner

    def _override_get_db():
        yield db_session

    factory = sessionmaker(bind=db_session.get_bind(), autocommit=False, autoflush=False)
    app.dependency_overrides[get_db] = _override_get_db
    app.state.job_runner = AnalysisJobRunner(factory)
    auth_svc.throttle._failures.clear()
    feedback_svc.rate_limiter._hits.clear()
    test_client = TestClient(app)
    try:
        yield test_client
    finally:
        app.state.job_runner.stop()
        del app.state.job_runner
        app.dependency_overrides.clear()
