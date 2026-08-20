"""Tests verifying Alembic database migrations and distributed multi-replica SSE Broadcaster."""

import asyncio
from unittest.mock import AsyncMock, patch

from app.api.telemetry_routes import EventBroadcaster


def test_event_broadcaster_in_memory_fallback():
    broadcaster = EventBroadcaster(redis_url=None)
    assert broadcaster.redis_url is None

    # Subscribe local client
    q = broadcaster.subscribe()
    assert q in broadcaster._listeners

    # Broadcast event locally
    event_payload = {"event": "TEST_BROADCAST", "status": "Healthy"}
    asyncio.run(broadcaster.broadcast(event_payload))

    # Read from local queue
    received = q.get_nowait()
    assert received["event"] == "TEST_BROADCAST"

    # Unsubscribe
    broadcaster.unsubscribe(q)
    assert q not in broadcaster._listeners


def test_event_broadcaster_distributed_redis_pubsub():
    async def _run_async_test():
        broadcaster = EventBroadcaster(redis_url="redis://localhost:6379/0")
        assert broadcaster.redis_url == "redis://localhost:6379/0"

        # Mock Redis client publish and pubsub listen
        with patch("redis.asyncio.from_url") as mock_from_url:
            mock_redis = AsyncMock()
            mock_pubsub = AsyncMock()

            # Mock pubsub.listen to yield an empty async generator
            async def mock_listen():
                if False:
                    yield {}

            mock_pubsub.listen = mock_listen
            mock_pubsub.subscribe = AsyncMock()
            mock_redis.pubsub = lambda: mock_pubsub
            mock_from_url.return_value = mock_redis

            event_payload = {"event": "MULTI_REPLICA_EVENT", "cluster": "prod-aks"}
            await broadcaster.broadcast(event_payload)

            assert mock_from_url.called
            assert mock_redis.publish.called

            # Test graceful shutdown
            await broadcaster.close()
            assert broadcaster._is_closing is True

    asyncio.run(_run_async_test())


def test_alembic_configuration_validity():
    import os

    from alembic.config import Config
    from alembic.script import ScriptDirectory

    alembic_ini_path = os.path.join(os.path.dirname(__file__), "..", "alembic.ini")
    assert os.path.exists(alembic_ini_path)

    cfg = Config(alembic_ini_path)
    script = ScriptDirectory.from_config(cfg)
    head_rev = script.get_current_head()
    assert head_rev in ["001_initial_schema", "002_cluster_tokens"]
