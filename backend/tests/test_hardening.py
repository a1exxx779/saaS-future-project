from app.db.database import engine
from app.services.alerting import _in_cooldown


def _cooldown_alert(cluster_id, issue, pod, org_id="org-default"):
    from app.services.alerting import Alert

    return Alert(org_id=org_id, cluster_id=cluster_id, cluster_name=cluster_id, event="incident", severity="CRITICAL",
                 issue_type=issue, summary="s", pod_name=pod)


def test_alert_cooldown_deduplication():
    cluster = "TestCluster"
    issue = "OOMKilled"
    pod = "test-pod-1"

    # First alert should pass through (returns False for in_cooldown)
    first_check = _in_cooldown(_cooldown_alert(cluster, issue, pod))
    assert first_check is False

    # Immediate second alert for same pod/issue should be suppressed (returns True for in_cooldown)
    second_check = _in_cooldown(_cooldown_alert(cluster, issue, pod))
    assert second_check is True


def test_database_connection_pool_settings():
    assert engine.pool is not None
    assert hasattr(engine.pool, "size")
