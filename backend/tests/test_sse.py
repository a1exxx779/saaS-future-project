from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_sse_event_stream_endpoint():
    with client.stream("GET", "/api/v1/stream/events?max_events=1") as response:
        assert response.status_code == 200
        assert "text/event-stream" in response.headers["content-type"]
        for line in response.iter_lines():
            if line.startswith("data:"):
                assert "CONNECTED" in line or "fleet_heartbeat" in line or "status" in line
                break
