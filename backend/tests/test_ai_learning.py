import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.database import Base
from app.main import app
from app.services.ai_learning import (
    generate_error_signature,
    get_learning_memory_stats,
    get_or_learn_diagnosis,
    record_healing_feedback,
)

client = TestClient(app)

TEST_DB_URL = "sqlite:///:memory:"
engine = create_engine(TEST_DB_URL, connect_args={"check_same_thread": False})
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


@pytest.fixture(autouse=True)
def setup_test_db():
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)


def test_ai_learning_episodic_memory():
    db = TestingSessionLocal()
    try:
        # 1. Test error signature generation
        sig1 = generate_error_signature("CrashLoopBackOff", last_reason="137")
        assert sig1 == "SIG_OOM_EXIT_137_MEMORY_EXHAUSTED"

        sig2 = generate_error_signature("ImagePullBackOff")
        assert sig2 == "SIG_IMAGE_PULL_BACKOFF_REGISTRY_ERROR"

        # 2. Learn a new diagnosis
        diag1 = get_or_learn_diagnosis(
            db,
            pod_name="payment-svc-7b89f5d69-x92kl",
            namespace="production",
            status="OOMKilled",
            last_reason="137",
            org_id="org-default",
        )
        assert diag1["is_learned"] is False
        assert "cgroup" in diag1["root_cause"] or "RAM" in diag1["root_cause"] or "OOM" in diag1["root_cause"]
        assert "payment-svc" in diag1["kubectl_fix_cmd"]

        # 3. Retrieve existing learned diagnosis (should recognize it!)
        diag2 = get_or_learn_diagnosis(
            db,
            pod_name="payment-svc-7b89f5d69-z839p",
            namespace="production",
            status="OOMKilled",
            last_reason="137",
            org_id="org-default",
        )
        assert diag2["is_learned"] is True
        assert diag2["confidence_score"] >= 94

        # 4. Record reinforcement feedback
        record_healing_feedback(db, sig1, was_successful=True, org_id="org-default")
        stats = get_learning_memory_stats(db, org_id="org-default")
        assert stats["total_patterns_learned"] >= 1
        assert stats["overall_confidence"] >= 90
    finally:
        db.close()


def test_copilot_learning_stats_api_endpoint():
    res = client.get("/api/v1/copilot/learning-stats")
    assert res.status_code == 200
    data = res.json()
    assert "status" in data
    assert "total_patterns_learned" in data
    assert "overall_confidence" in data
