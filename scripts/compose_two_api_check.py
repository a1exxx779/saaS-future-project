"""Checks that two API processes behind the same Redis and database behave as one (v4 item 9, part B).

Run by the CI compose smoke test against the compose `backend` service and a second API container:

    python scripts/compose_two_api_check.py http://127.0.0.1:8000 http://127.0.0.1:8001

1. A cluster view cached by API 1 is invalidated when API 2 creates or deletes the cluster: no stale reads.
2. Failed logins counted by API 1 lock the account on API 2 too.
"""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
import uuid


def call(base: str, method: str, path: str, body: dict | None = None, token: str | None = None) -> tuple[int, object]:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=15) as res:
            raw = res.read()
            return res.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as err:
        raw = err.read()
        try:
            return err.code, json.loads(raw)
        except ValueError:
            return err.code, raw.decode(errors="replace")


def expect(condition: bool, message: str) -> None:
    if not condition:
        print(f"::error::{message}")
        sys.exit(1)
    print(f"ok: {message}")


def main(api1: str, api2: str) -> None:
    email = f"two-api-{uuid.uuid4().hex[:10]}@example.com"
    password = "Two-Api-Check-" + uuid.uuid4().hex
    status, reg = call(api1, "POST", "/api/v1/auth/register", {"email": email, "password": password})
    expect(status == 200, f"registered a user on API 1 (HTTP {status})")
    token = reg["access_token"]

    # 1. The org's cluster list is cached by API 1, then API 2 adds a cluster.
    status, listing = call(api1, "GET", "/api/v1/clusters", token=token)
    expect(status == 200 and listing == [], "API 1 lists no clusters (and caches the empty list)")
    status, created = call(
        api2, "POST", "/api/v1/clusters",
        {"name": "Two API check", "connection_mode": "agent-push", "kubeconfig_content": "agent-push", "is_mock": False},
        token,
    )
    expect(status == 200, f"API 2 registered a cluster (HTTP {status})")
    cid = created["cluster_id"]
    status, listing = call(api1, "GET", "/api/v1/clusters", token=token)
    expect([c["cluster_id"] for c in listing] == [cid], "API 1 lists the cluster API 2 added, at once")

    # The cluster's detail is cached by API 1, then API 2 deletes the cluster.
    status, _ = call(api1, "GET", f"/api/v1/clusters/{cid}", token=token)
    expect(status == 200, "API 1 shows the cluster (and caches it)")
    status, _ = call(api2, "DELETE", f"/api/v1/clusters/{cid}", token=token)
    expect(status in (200, 204), f"API 2 deleted the cluster (HTTP {status})")
    status, _ = call(api1, "GET", f"/api/v1/clusters/{cid}", token=token)
    expect(status == 404, f"API 1 no longer shows the deleted cluster (HTTP {status})")

    # 2. Five failed logins on API 1 lock the account on API 2.
    for _ in range(5):
        status, _ = call(api1, "POST", "/api/v1/auth/login", {"email": email, "password": "wrong-password"})
        expect(status == 401, f"API 1 refused a wrong password (HTTP {status})")
    status, body = call(api2, "POST", "/api/v1/auth/login", {"email": email, "password": password})
    locked = status == 429 and "failed login attempts" in json.dumps(body)
    expect(locked, f"API 2 refuses even the right password while the account is locked (HTTP {status}: {body})")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: compose_two_api_check.py <api 1 base URL> <api 2 base URL>")
    main(sys.argv[1].rstrip("/"), sys.argv[2].rstrip("/"))
