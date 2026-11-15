import uuid

import jwt
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.core.security import (
    ALGORITHM,
    SECRET_KEY,
    create_access_token,
    create_refresh_token,
    create_stream_token,
    get_password_hash,
)
from app.db.database import SessionLocal
from app.db.models import UserDB
from app.main import app


@pytest.fixture(autouse=True)
def clear_auth_overrides():
    prev = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    try:
        yield
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(prev)


def _create_test_user(role: str = "admin") -> tuple[str, str]:
    email = f"p1-{uuid.uuid4().hex[:10]}@zelqora.dev"
    password = "StrongPassword123!"
    user_id = f"usr-{uuid.uuid4().hex[:12]}"
    db = SessionLocal()
    try:
        user = UserDB(
            id=user_id,
            email=email,
            hashed_password=get_password_hash(password),
            role=role,
            is_active=True,
        )
        db.add(user)
        db.commit()
    finally:
        db.close()
    return user_id, email


def test_rest_endpoint_rejects_query_string_token():
    user_id, email = _create_test_user(role="admin")
    access_token = create_access_token({"sub": user_id, "email": email, "role": "admin"})

    with TestClient(app) as client:
        # Query-string ?token= must be rejected on REST endpoints
        res = client.get(f"/api/v1/auth/me?token={access_token}")
        assert res.status_code == 401

        # Authorization: Bearer header must succeed
        res_ok = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {access_token}"})
        assert res_ok.status_code == 200
        assert res_ok.json()["email"] == email


def test_stream_token_endpoint_and_sse_scope():
    user_id, email = _create_test_user(role="viewer")
    access_token = create_access_token({"sub": user_id, "email": email, "role": "viewer"})

    with TestClient(app) as client:
        # Mint short-lived stream token
        st_res = client.post(
            "/api/v1/auth/stream-token",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        assert st_res.status_code == 200
        st_data = st_res.json()
        assert st_data["expires_in"] <= 300
        stream_token = st_data["stream_token"]

        decoded = jwt.decode(stream_token, SECRET_KEY, algorithms=[ALGORITHM])
        assert decoded["token_type"] == "stream"
        assert decoded["jti"]

        # Access token in ?token= must be rejected on SSE
        sse_reject = client.get(f"/api/v1/stream/events?max_events=1&token={access_token}")
        assert sse_reject.status_code == 401

        # Scoped stream token in ?token= must succeed on SSE
        sse_ok = client.get(f"/api/v1/stream/events?max_events=1&token={stream_token}")
        assert sse_ok.status_code == 200


def test_websocket_rejects_access_token_query_param_and_accepts_stream_token(monkeypatch):
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("TESTING", raising=False)
    user_id, email = _create_test_user(role="admin")
    access_token = create_access_token({"sub": user_id, "email": email, "role": "admin"})
    stream_token = create_stream_token({"sub": user_id, "email": email, "role": "admin"})

    with TestClient(app) as client:
        # Access token in query param must be rejected with 1008
        rejected = False
        try:
            with client.websocket_connect(f"/api/v1/terminal/ws?token={access_token}") as ws:
                msg = ws.receive_text()
                assert "Access Denied" in msg
                ws.receive_text()
        except WebSocketDisconnect as exc:
            rejected = exc.code == 1008
        assert rejected

        # Short-lived stream token in query param must connect
        with client.websocket_connect(f"/api/v1/terminal/ws?token={stream_token}") as ws:
            ws.send_text("help\r")


def test_refresh_token_rotation_and_reuse_rejection():
    user_id, email = _create_test_user(role="admin")
    refresh_token = create_refresh_token({"sub": user_id, "email": email, "role": "admin"})

    with TestClient(app) as client:
        r1 = client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_token})
        assert r1.status_code == 200
        data1 = r1.json()
        assert data1["access_token"]
        assert data1["refresh_token"]
        assert data1["refresh_token"] != refresh_token

        # Reusing the rotated refresh token must fail
        r2 = client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_token})
        assert r2.status_code == 401

        # New refresh token works
        r3 = client.post("/api/v1/auth/refresh", json={"refresh_token": data1["refresh_token"]})
        assert r3.status_code == 200


def test_logout_revokes_access_and_refresh_tokens():
    user_id, email = _create_test_user(role="admin")
    access_token = create_access_token({"sub": user_id, "email": email, "role": "admin"})
    refresh_token = create_refresh_token({"sub": user_id, "email": email, "role": "admin"})

    with TestClient(app) as client:
        # Before logout, /me succeeds
        assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {access_token}"}).status_code == 200

        # Logout revokes both tokens
        logout_res = client.post(
            "/api/v1/auth/logout",
            headers={"Authorization": f"Bearer {access_token}"},
            json={"refresh_token": refresh_token},
        )
        assert logout_res.status_code == 200

        # Subsequent calls with either token must return 401
        assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {access_token}"}).status_code == 401
        assert client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_token}).status_code == 401


def test_logout_revokes_refresh_token_even_without_valid_access_token():
    user_id, email = _create_test_user(role="admin")
    refresh_token = create_refresh_token({"sub": user_id, "email": email, "role": "admin"})

    with TestClient(app) as client:
        # Unauthenticated logout with no valid access or refresh token returns 401
        assert client.post("/api/v1/auth/logout", json={}).status_code == 401

        # Logout with only a valid refresh_token (e.g., expired access token) succeeds and revokes it
        res = client.post("/api/v1/auth/logout", json={"refresh_token": refresh_token})
        assert res.status_code == 200
        assert client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_token}).status_code == 401
