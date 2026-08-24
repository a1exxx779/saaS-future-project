import os
from pathlib import Path

# Force isolated SQLite database for all Pytest test runs before DB engine initialization
TEST_DB_FILE = Path(__file__).parent.parent / "test_k8s_pulse_isolated.db"
os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB_FILE.as_posix()}"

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
