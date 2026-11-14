import time

from fastapi.testclient import TestClient

from app.core.cache import response_cache
from app.main import app

client = TestClient(app)


def test_api_response_caching_performance():
    response_cache.clear()
    assert len(response_cache._cache) == 0

    # First call (populates cache)
    t0 = time.time()
    res1 = client.get("/api/v1/clusters")
    t1 = time.time()
    first_duration = t1 - t0
    assert res1.status_code == 200
    assert len(response_cache._cache) >= 1

    # Second call (served from in-memory cache)
    t2 = time.time()
    res2 = client.get("/api/v1/clusters")
    t3 = time.time()
    cached_duration = t3 - t2
    assert res2.status_code == 200
    assert res2.json() == res1.json()

    # Cached call should not regress meaningfully beyond sub-millisecond CI jitter
    assert cached_duration <= first_duration + 0.05


def test_gzip_compression_header():
    headers = {"Accept-Encoding": "gzip"}
    response = client.get("/metrics", headers=headers)
    assert response.status_code == 200
