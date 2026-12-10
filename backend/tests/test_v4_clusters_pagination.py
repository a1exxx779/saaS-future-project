"""Audit v4 item 10, part B: GET /clusters returns one page at a time.

- `limit` (default 100, at most 500) and `offset`, oldest cluster first; `X-Total-Count` gives the number of the
  org's clusters and `Link: <...>; rel="next"` the next page while there is one.
- Each page is cached on its own, and invalidating an org's list drops every page (in memory and in Redis).
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.api.auth import require_current_user
from app.core.cache import InMemoryCache, SharedResponseCache, clusters_list_key, response_cache
from app.db.database import SessionLocal
from app.db.models import ClusterDB, UserDB
from app.main import app
from tests.db_cleanup import ensure_orgs, purge_clusters
from tests.test_v4_shared_cache import shared_redis  # noqa: F401 (fixture)

client = TestClient(app)
START = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _new_org():
    """A new organization of its own (conftest signs every request in as one shared test user otherwise)."""
    org_id = f"org-pages-{uuid.uuid4().hex[:10]}"
    with SessionLocal() as db:
        ensure_orgs(db, org_id)
    return org_id


def _sign_in_as(org_id, role="viewer"):
    """Every request is now made by a `role` of `org_id` (a real user row: clusters keep their owner's id)."""
    user_id = f"usr-{org_id}-{role}"
    with SessionLocal() as db:
        if db.get(UserDB, user_id) is None:
            db.add(UserDB(id=user_id, email=f"{role}@{org_id}.example.com", hashed_password="x", role=role, org_id=org_id))
            db.commit()
    app.dependency_overrides[require_current_user] = lambda: UserDB(
        id=user_id, email=f"{role}@{org_id}.example.com", hashed_password="x", role=role, org_id=org_id,
    )


def _seed(org_id, count):
    """`count` agent clusters, created one second apart, inserted newest first (so insertion order isn't the answer)."""
    ids = [f"cluster-page-{uuid.uuid4().hex[:8]}-{i:03d}" for i in range(count)]
    with SessionLocal() as db:
        for i in reversed(range(count)):
            db.add(ClusterDB(
                id=ids[i], name=f"Cluster {i:03d}", org_id=org_id, provider="EKS", connection_mode="agent-push",
                kubeconfig_content="agent-push", is_mock=False, overall_status="Healthy",
                created_at=START + timedelta(seconds=i),
            ))
        db.commit()
    return ids


@pytest.fixture
def org():
    prev = dict(app.dependency_overrides)
    response_cache.clear()
    org_id = _new_org()
    _sign_in_as(org_id)
    seeded = []

    def seed(count, into=None):
        ids = _seed(into or org_id, count)
        seeded.extend(ids)
        return ids

    yield org_id, seed
    with SessionLocal() as db:
        purge_clusters(db, *seeded)
    response_cache.clear()
    app.dependency_overrides.clear()
    app.dependency_overrides.update(prev)


def _ids(res):
    return [c["cluster_id"] for c in res.json()]


# --------------------------------------------------------------------------- the API


def test_default_page_is_the_first_100_with_a_link_to_the_next(org):
    _, seed = org
    ids = seed(105)
    res = client.get("/api/v1/clusters")
    assert res.status_code == 200
    assert _ids(res) == ids[:100]  # oldest first
    assert res.headers["X-Total-Count"] == "105"
    assert res.headers["Link"] == '</api/v1/clusters?limit=100&offset=100>; rel="next"'

    nxt = client.get("/api/v1/clusters?limit=100&offset=100")
    assert _ids(nxt) == ids[100:]
    assert nxt.headers["X-Total-Count"] == "105"
    assert "Link" not in nxt.headers  # last page


def test_following_the_links_returns_every_cluster_once(org):
    _, seed = org
    ids = seed(7)
    url, seen = "/api/v1/clusters?limit=3", []
    while url:
        res = client.get(url)
        assert res.status_code == 200
        seen += _ids(res)
        link = res.headers.get("Link")
        url = link[1:link.index(">")] if link else None
    assert seen == ids


def test_a_page_past_the_end_is_empty(org):
    _, seed = org
    seed(2)
    res = client.get("/api/v1/clusters?offset=5")
    assert res.status_code == 200 and res.json() == []
    assert res.headers["X-Total-Count"] == "2"
    assert "Link" not in res.headers


@pytest.mark.parametrize("query", ["limit=0", "limit=501", "limit=-1", "offset=-1", "limit=abc"])
def test_out_of_range_parameters_are_rejected(org, query):
    assert client.get(f"/api/v1/clusters?{query}").status_code == 422


def test_limit_500_is_allowed(org):
    _, seed = org
    ids = seed(3)
    res = client.get("/api/v1/clusters?limit=500")
    assert res.status_code == 200 and _ids(res) == ids


def test_the_total_counts_only_the_callers_org(org):
    org_id, seed = org
    mine = seed(2)
    other_org = _new_org()
    theirs = seed(3, into=other_org)
    res = client.get("/api/v1/clusters")
    assert res.headers["X-Total-Count"] == "2" and _ids(res) == mine
    _sign_in_as(other_org)
    res = client.get("/api/v1/clusters")
    assert res.headers["X-Total-Count"] == "3" and _ids(res) == theirs


def test_a_cached_page_keeps_its_headers_and_a_new_cluster_drops_every_page(org):
    org_id, seed = org
    seed(3)
    first = client.get("/api/v1/clusters?limit=2")
    second = client.get("/api/v1/clusters?limit=2&offset=2")
    assert response_cache.get(clusters_list_key(org_id, "0:2")) is not None
    assert response_cache.get(clusters_list_key(org_id, "2:2")) is not None

    cached = client.get("/api/v1/clusters?limit=2")
    assert _ids(cached) == _ids(first)
    assert cached.headers["X-Total-Count"] == "3" and cached.headers["Link"] == first.headers["Link"]

    _sign_in_as(org_id, "operator")
    created = client.post(
        "/api/v1/clusters",
        json={"name": "New one", "connection_mode": "agent-push", "kubeconfig_content": "agent-push", "is_mock": False},
    )
    assert created.status_code == 200, created.text
    new_id = created.json()["cluster_id"]
    try:
        assert response_cache.get(clusters_list_key(org_id, "0:2")) is None
        assert response_cache.get(clusters_list_key(org_id, "2:2")) is None
        last = client.get("/api/v1/clusters?limit=2&offset=2")
        assert last.headers["X-Total-Count"] == "4"
        assert _ids(last) == _ids(second) + [new_id]
    finally:
        with SessionLocal() as db:
            purge_clusters(db, new_id)


# --------------------------------------------------------------------------- cache invalidation of every page


def _pages(cache):
    cache.set(clusters_list_key("org-a", "0:100"), {"total": 1, "items": []})
    cache.set(clusters_list_key("org-a", "100:100"), {"total": 1, "items": []})
    cache.set(clusters_list_key("org-ab", "0:100"), {"total": 1, "items": []})  # an org whose id starts the same


def test_memory_cache_drops_every_page_of_the_org_only():
    cache = InMemoryCache()
    _pages(cache)
    cache.invalidate_cluster("cluster-1", "org-a")
    assert cache.get(clusters_list_key("org-a", "0:100")) is None
    assert cache.get(clusters_list_key("org-a", "100:100")) is None
    assert cache.get(clusters_list_key("org-ab", "0:100")) is not None


def test_redis_cache_drops_every_page_of_the_org_only(shared_redis):  # noqa: F811
    cache = SharedResponseCache()
    _pages(cache)
    cache.invalidate_cluster("cluster-1", "org-a")
    assert cache.get(clusters_list_key("org-a", "0:100")) is None
    assert cache.get(clusters_list_key("org-a", "100:100")) is None
    assert cache.get(clusters_list_key("org-ab", "0:100")) is not None

    cache.invalidate_cluster("cluster-1", None)  # no org: every org's pages go
    assert cache.get(clusters_list_key("org-ab", "0:100")) is None
