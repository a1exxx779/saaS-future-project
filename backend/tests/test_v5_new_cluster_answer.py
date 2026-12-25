"""UI item 8, part 2: a cluster that was just added says whether it is a demo, in the answer and in the live event.

Without it, the browser showed made-up data as a real cluster's report until the list was loaded again.
"""

import uuid

import pytest
from fastapi.testclient import TestClient

from app.api import cluster_routes
from app.db.database import SessionLocal
from app.main import app
from tests.db_cleanup import purge_clusters

client = TestClient(app)


@pytest.mark.parametrize(("mode", "is_demo"), [("mock", True), ("agent-push", False)])
def test_a_new_cluster_says_whether_it_is_a_demo(monkeypatch, mode, is_demo):
    events = []
    monkeypatch.setattr(cluster_routes.broadcaster, "publish_nowait", events.append)
    monkeypatch.setattr(cluster_routes, "require_room_for_clusters", lambda *_: None)
    body = {"name": f"new-{uuid.uuid4().hex[:8]}", "is_mock": is_demo, "connection_mode": mode}
    answer = client.post("/api/v1/clusters", json=body)
    assert answer.status_code == 200, answer.text
    added = answer.json()
    try:
        [live] = [event["cluster_data"] for event in events if event["event"] == "CLUSTER_CREATED"]
        [listed] = [c for c in client.get("/api/v1/clusters?limit=500").json() if c["cluster_id"] == added["cluster_id"]]
        for shown in (added, live, listed):
            assert shown["is_mock"] is is_demo
        assert "agent_token" not in live
    finally:
        with SessionLocal() as db:
            purge_clusters(db, added["cluster_id"])
