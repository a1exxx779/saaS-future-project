from app.db.database import engine
from app.services.notifier import is_alert_in_cooldown


def test_alert_cooldown_deduplication():
    cluster = "TestCluster"
    issue = "OOMKilled"
    pod = "test-pod-1"

    # First alert should pass through (returns False for in_cooldown)
    first_check = is_alert_in_cooldown(cluster, issue, pod)
    assert first_check is False

    # Immediate second alert for same pod/issue should be suppressed (returns True for in_cooldown)
    second_check = is_alert_in_cooldown(cluster, issue, pod)
    assert second_check is True


def test_database_connection_pool_settings():
    assert engine.pool is not None
    assert hasattr(engine.pool, "size")
