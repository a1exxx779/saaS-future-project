import os
from pathlib import Path

# Force isolated SQLite database for local Pytest runs unless TEST_DATABASE_URL (e.g. Postgres CI) is provided
TEST_DB_FILE = Path(__file__).parent.parent / "test_k8s_pulse_isolated.db"
os.environ["DATABASE_URL"] = os.getenv("TEST_DATABASE_URL") or f"sqlite:///{TEST_DB_FILE.as_posix()}"

import pytest  # noqa: E402

from app.db.database import Base, engine  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def isolated_test_database():
    """Initializes a clean isolated database for the entire test session and cleans up on exit."""
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)
    if TEST_DB_FILE.exists():
        try:
            TEST_DB_FILE.unlink(missing_ok=True)
        except Exception:
            pass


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
