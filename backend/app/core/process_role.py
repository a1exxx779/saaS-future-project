"""Which part of ZELQORA this process runs: the API, the background worker, or both (ZELQORA_ROLE).

- ``all`` (default): one process serves the API and runs the background work, as a single container does.
- ``api``: serves HTTP only. Telemetry analysis jobs go to the Redis queue for a worker; events published by the
  worker reach this process's live-event (SSE) clients through Redis pub/sub.
- ``worker`` (``python -m app.worker``): no HTTP. Polls clusters, purges old metrics, exports audit anchors and
  runs the analysis jobs. Several workers can run: the leader locks let one poll at a time, and each queued job is
  taken by one worker.

``api`` and ``worker`` share their work through Redis, so both need ``REDIS_URL``.
"""

from __future__ import annotations

import os

ROLES = ("all", "api", "worker")


class ProcessRoleError(RuntimeError):
    """The process is configured to run a role it can't run."""


def process_role() -> str:
    """The configured role; an unknown value is an error rather than a silent default."""
    role = (os.getenv("ZELQORA_ROLE") or "all").strip().lower()
    if role not in ROLES:
        raise ProcessRoleError(f"ZELQORA_ROLE must be one of {', '.join(ROLES)}, not {role!r}")
    return role


def runs_background_jobs(role: str) -> bool:
    """Whether this role polls clusters, runs scheduled jobs and takes analysis jobs from the shared queue."""
    return role in ("all", "worker")


def check_role_config(role: str) -> None:
    """Raises when a split role is configured without the Redis it needs to share work with the other role."""
    if role in ("api", "worker") and not (os.getenv("REDIS_URL") or "").strip():
        raise ProcessRoleError(
            f"ZELQORA_ROLE={role} needs REDIS_URL: the API and the worker share analysis jobs and live events "
            "through Redis. Set REDIS_URL, or run a single process with ZELQORA_ROLE=all."
        )
