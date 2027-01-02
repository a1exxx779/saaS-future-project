import os
from pathlib import Path

# Force isolated SQLite database for local Pytest runs unless TEST_DATABASE_URL (e.g. Postgres CI) is provided
TEST_DB_FILE = Path(__file__).parent.parent / "test_k8s_pulse_isolated.db"
os.environ["DATABASE_URL"] = os.getenv("TEST_DATABASE_URL") or f"sqlite:///{TEST_DB_FILE.as_posix()}"
# The agent waits for new pods to settle before checking them; tests don't need the real wait.
os.environ.setdefault("VERIFY_SETTLE_SECONDS", "0")
# Fixes are signed and checked with the tests' own key pair, whatever key the developer's machine has set.
from tests.action_keys import TEST_PRIVATE_KEY, TEST_PUBLIC_KEY  # noqa: E402

os.environ["ACTION_SIGNING_PRIVATE_KEY"] = TEST_PRIVATE_KEY
os.environ["ACTION_SIGNING_PUBLIC_KEYS"] = TEST_PUBLIC_KEY
os.environ.pop("ACTION_SIGNATURE_TTL_SECONDS", None)
# No test sends real email, whatever SMTP server the developer's .env names. Tests of email set their own.
os.environ["SMTP_HOST"] = ""

import pytest  # noqa: E402

from app.db.database import Base, engine  # noqa: E402

# Organizations the tests use by name. Every org_id is a foreign key to organizations, so a tenant must exist
# before rows can belong to it; a test that needs a fresh tenant creates its own (tests/db_cleanup.ensure_orgs).
TEST_ORG_IDS = (
    "org-default",
    "org-unknown",
    "org-alpha",
    "org-beta",
    "org-phase3",
    "org-fk",
    "org-rbac",
    "org-polish",
    "org-ws-cov",
    "org-other-tenant",
    "org-mig11",
)


def _create_test_organizations():
    from app.db.database import SessionLocal
    from tests.db_cleanup import ensure_orgs

    with SessionLocal() as db:
        ensure_orgs(db, *TEST_ORG_IDS)


@pytest.fixture(scope="session", autouse=True)
def isolated_test_database():
    """Initializes a clean isolated database for the entire test session and cleans up on exit."""
    import app.db.models  # noqa: F401  (registers every table on Base, even when a test file never imports them)

    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    _create_test_organizations()
    yield
    Base.metadata.drop_all(bind=engine)
    if TEST_DB_FILE.exists():
        try:
            TEST_DB_FILE.unlink(missing_ok=True)
        except Exception:
            pass


@pytest.fixture(scope="session", autouse=True)
def relaxed_rate_limits():
    """The suite fires thousands of requests from one client IP; lift the per-minute limits for the session.

    No ceiling a test could reach: on the PostgreSQL CI job the suite sends more than 5,000 API requests in some
    minutes, and a lower ceiling failed unrelated tests with 429 depending on how fast the runner was.
    Tests that exercise the real limits patch `app.main.RATE_LIMITS` back to `DEFAULT_RATE_LIMITS`.
    """
    from app import main

    saved = dict(main.RATE_LIMITS)
    main.RATE_LIMITS.update({bucket: 10**6 for bucket in main.RATE_LIMITS})
    yield
    main.RATE_LIMITS.clear()
    main.RATE_LIMITS.update(saved)


@pytest.fixture(autouse=True)
def fresh_agent_replay_memory():
    """Each test starts with an agent that has accepted no fix yet (tests reuse action ids such as "a1")."""
    from app.agent import push_agent

    push_agent._SEEN_ACTIONS.clear()
    yield
    push_agent._SEEN_ACTIONS.clear()


@pytest.fixture(autouse=True)
def fresh_agent_scans():
    """Each test starts with an agent that has scanned nothing yet: it keeps the jobs, volumes and usage of earlier scans."""
    from app.agent import push_agent

    push_agent._LAST_JOBS.update(jobs=None, cron={}, often=set(), suspended=set())
    push_agent._JOB_DETAILS.clear()
    push_agent._USED.clear()
    push_agent._APP_SETTINGS.update(at=None, apps=None, why="")
    push_agent._VOLUMES.update(usage={}, full=set(), classes={}, nodes={})


@pytest.fixture(autouse=True)
def fresh_redis_breaker():
    """Each test starts with Redis not skipped: a test that makes Redis fail must not change what the next one sees."""
    from app.core import redis_breaker

    redis_breaker.reset()
    yield
    redis_breaker.reset()


@pytest.fixture(autouse=True)
def no_trivy_operator(monkeypatch):
    """Telemetry tests see a cluster without Trivy Operator and never run a real kubectl for its reports; the
    tests of that reader import it directly. Each test starts with nothing cached."""
    from app.agent import push_agent

    monkeypatch.setattr(push_agent, "read_trivy_operator_resource", lambda plural: ([], "not_installed"))
    push_agent._TRIVY_OPERATOR_CACHE.update(at=None, data=None)
    yield
    push_agent._TRIVY_OPERATOR_CACHE.update(at=None, data=None)


@pytest.fixture
def admin_stream_token():
    """A real short-lived stream token for the default admin test user, as the browser sends to /stream/events."""
    from app.core.security import create_stream_token

    return create_stream_token({"sub": "usr-test-runner", "email": "test@zelqora.io", "org_id": "org-default", "role": "admin"})


@pytest.fixture(autouse=True)
def default_auth_override():
    """Provides a default authenticated test operator for functional tests while allowing security tests to clear overrides."""
    from app.api.auth import require_current_user, require_stream_user
    from app.db.database import SessionLocal
    from app.db.models import UserDB
    from app.main import app

    db = SessionLocal()
    try:
        test_user = db.query(UserDB).filter(UserDB.id == "usr-test-runner").first()
        if not test_user:
            test_user = UserDB(
                id="usr-test-runner",
                email="test@zelqora.io",
                hashed_password="test-hashed-password",
                full_name="Test Operator",
                org_id="org-default",
                role="admin",
            )
            db.add(test_user)
            db.commit()
            db.refresh(test_user)
        db.expunge(test_user)
    finally:
        db.close()

    app.dependency_overrides[require_current_user] = lambda: test_user
    app.dependency_overrides[require_stream_user] = lambda: test_user
    yield
    app.dependency_overrides.pop(require_current_user, None)
    app.dependency_overrides.pop(require_stream_user, None)
