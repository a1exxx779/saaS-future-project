"""ZELQORA watching itself: tells the people who run this server when it has a problem of its own (v5 item 9).

Every process checks what it can see: the worker (or the single process) the database, Redis, its own jobs and the age
of the last backup; a process that answers requests its own errors, and an API process whether a worker is there. A
problem seen at two checks in a row is emailed to OPERATOR_EMAILS, again every day while it lasts, and once more when it
is over. It is always logged. What has been told is kept in this process only: after a restart, a lasting problem is
told again, and several API or worker processes each tell what they see.

A server that is down can't tell anybody. For that, something outside has to open /readyz.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from collections import deque
from dataclasses import dataclass
from typing import Callable, Optional

from sqlalchemy import text
from starlette.concurrency import run_in_threadpool

from app.core.observability import background_span, metrics_registry
from app.core.process_role import runs_background_jobs
from app.core.secret_policy import is_dev_environment
from app.db.database import engine
from app.services.mailer import send_email, smtp_settings
from app.services.server_operator import OPERATOR_SETTING, operator_emails

logger = logging.getLogger("zelqora.server_watch")

CHECK_SECONDS = 300
HOUR = 3600
REMIND_SECONDS = 24 * HOUR
# A problem that comes and goes is told at most this often.
QUIET_SECONDS = HOUR
POLL_SILENCE_SECONDS = 600
BACKUP_MAX_AGE_SECONDS = 26 * HOUR
SERVER_ERRORS_PER_HOUR = 5
WORKER_KEY = "zelqora:worker-seen"

# Jobs that report their own failures (metrics_registry.inc_error): for how long one counts, which is until after the
# job's next run, and what it means.
_JOBS = {
    "poller_cluster": (CHECK_SECONDS + 60, "Checking the state of a cluster fails, so it may be out of date."),
    "snapshot_partitions": (1.5 * HOUR, "Preparing the storage for the clusters' history failed."),
    "metrics_purge": (9 * HOUR, "Removing old metrics failed. The database keeps growing until it works again."),
    "audit_anchor": (2 * HOUR, "Signing the state of the audit logs failed."),
    "audit_full_verify": (1.5 * HOUR, "Checking the audit logs failed."),
    "audit_chain_broken": (36 * HOUR, "An audit log is not intact: entries were changed or removed. The log line AUDIT_CHAIN_BROKEN names the organization."),
    "encryption_key": (HOUR, "Encrypting the stored secrets with the new ZELQORA_ENC_KEY failed."),
}


@dataclass(frozen=True)
class Problem:
    key: str
    text: str


@dataclass
class _Seen:
    problem: Problem
    since: float
    checks: int = 1
    told_at: Optional[float] = None


def _database_problem() -> Optional[Problem]:
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return None
    except Exception as exc:
        logger.warning("The server check could not reach the database: %s", type(exc).__name__)
        return Problem("database", "The database can't be reached. ZELQORA can't show or store anything until it can.")


def _redis():
    import redis

    return redis.Redis.from_url(os.environ["REDIS_URL"].strip(), socket_connect_timeout=2, socket_timeout=2)


def _redis_problem(role: str) -> Optional[Problem]:
    """The worker also leaves its sign of life in Redis here, and an API process looks for it."""
    if not os.getenv("REDIS_URL", "").strip():
        return None
    try:
        with _redis() as client:
            if role == "api":
                if client.exists(WORKER_KEY):
                    return None
                return Problem("worker", "The background worker isn't running: clusters aren't checked, and nothing new is analysed.")
            client.set(WORKER_KEY, "1", ex=3 * CHECK_SECONDS)
        return None
    except Exception as exc:
        logger.warning("The server check could not reach Redis: %s", type(exc).__name__)
        if role == "api":
            return None  # the worker tells it: one email for one problem
        return Problem("redis", "Redis can't be reached: live updates and the shared limits don't work, and clusters may not be checked.")


def _backup_problem() -> Optional[Problem]:
    """BACKUP_STATUS_FILE is touched after each backup (deploy/backup/backup.sh). Unset: backups are made elsewhere."""
    path = os.getenv("BACKUP_STATUS_FILE", "").strip()
    if not path:
        return None
    try:
        if time.time() - os.stat(path).st_mtime <= BACKUP_MAX_AGE_SECONDS:
            return None
    except OSError:
        pass  # no backup yet, which the next line says
    return Problem("backup", "There is no backup of the database from the last 26 hours. The log of the backup service says why.")


class ServerWatch:
    def __init__(self, role: str, clock: Callable[[], float] = time.monotonic) -> None:
        self.role = role
        self._clock = clock
        self._started = clock()
        self._seen: dict[str, _Seen] = {}
        self._last_told: dict[str, float] = {}
        self._errors: deque[tuple[float, dict[str, int]]] = deque([(clock(), metrics_registry.server_errors())])

    # --- what is wrong ------------------------------------------------------------------------------------------------

    def _job_problems(self) -> list[Problem]:
        found = []
        silent = metrics_registry.seconds_since_poll()
        silent = self._clock() - self._started if silent is None else silent
        if silent > POLL_SILENCE_SECONDS:
            found.append(Problem("poller", "The clusters haven't been checked for more than 10 minutes, so what ZELQORA shows may be out of date."))
        for component, (counts_for, what) in _JOBS.items():
            age = metrics_registry.seconds_since_error(component)
            if age is not None and age <= counts_for:
                found.append(Problem(f"job:{component}", what))
        return found

    def _error_problem(self) -> Optional[Problem]:
        """Requests that ended in an error of ZELQORA's own (HTTP 500) in the last hour."""
        now, total = self._clock(), metrics_registry.server_errors()
        while len(self._errors) > 1 and now - self._errors[0][0] > HOUR:
            self._errors.popleft()
        before = self._errors[0][1]
        self._errors.append((now, total))
        recent = {path: n - before.get(path, 0) for path, n in total.items() if n > before.get(path, 0)}
        if sum(recent.values()) < SERVER_ERRORS_PER_HOUR:
            return None
        most = sorted(recent, key=lambda path: (-recent[path], path))[:3]
        return Problem("errors", f"Requests fail with an error of ZELQORA's own. Most often: {', '.join(most)}. The server's log has the details.")

    def find_problems(self) -> list[Problem]:
        found: list[Optional[Problem]] = [_redis_problem(self.role)]
        if runs_background_jobs(self.role):
            found += [_database_problem(), _backup_problem(), *self._job_problems()]
        if self.role != "worker":
            found.append(self._error_problem())
        return [problem for problem in found if problem]

    # --- telling it ---------------------------------------------------------------------------------------------------

    def check(self) -> None:
        now, found = self._clock(), {p.key: p for p in self.find_problems()}
        over = [self._seen.pop(key) for key in list(self._seen) if key not in found]
        for key, problem in found.items():
            seen = self._seen.get(key)
            if seen is None:
                self._seen[key] = _Seen(problem, now)
            else:
                seen.problem, seen.checks = problem, seen.checks + 1
        due = [seen for seen in self._seen.values() if self._is_due(seen, now)]
        if due and tell("ZELQORA has a problem", [seen.problem.text for seen in due], "problem"):
            for seen in due:
                seen.told_at = self._last_told[seen.problem.key] = now
        solved = [seen.problem.text for seen in over if seen.told_at is not None]
        if solved:
            tell("Solved: ZELQORA works again", solved, "solved")

    def _is_due(self, seen: _Seen, now: float) -> bool:
        if seen.checks < 2:  # a restart or a short interruption is no news
            return False
        if seen.told_at is not None:
            return now - seen.told_at >= REMIND_SECONDS
        last = self._last_told.get(seen.problem.key)
        return last is None or now - last >= QUIET_SECONDS


def _where() -> str:
    return os.getenv("SAML_SP_BASE_URL", "").strip() or "this ZELQORA server"


def tell(subject: str, lines: list[str], kind: str) -> bool:
    """Logs it and emails the operators. False when it should be tried again: the mail server didn't take it."""
    for line in lines:
        (logger.info if kind == "solved" else logger.error)("SERVER_%s %s", kind.upper(), line)
    recipients = sorted(operator_emails())
    if not recipients or smtp_settings() is None:
        return True  # nobody to tell: the log has it
    intro = {
        "problem": f"{_where()} has a problem of its own:",
        "solved": f"This hasn't been seen on {_where()} any more:",
    }[kind]
    ending = "\nYou get this again every day while it lasts, and once when it is over.\n" if kind == "problem" else ""
    body = f"{intro}\n\n" + "\n".join(f"- {line}" for line in lines) + f"\n{ending}\nYou get this email because {OPERATOR_SETTING} has your address.\n"
    sent, _error = send_email(", ".join(recipients), subject, body)
    return sent


def alerts_status() -> dict:
    """Who is told about problems of this server, and whether it can send email at all."""
    return {"emails": sorted(operator_emails()), "can_send": smtp_settings() is not None}


def send_test() -> tuple[bool, Optional[str]]:
    return send_email(
        ", ".join(sorted(operator_emails())),
        "Test: ZELQORA can email you about problems",
        f"This is a test from {_where()}. Nothing is wrong.\n\n"
        "If ZELQORA has a problem of its own, such as a database it can't reach, you get an email like this one.\n",
    )


async def watch(role: str) -> None:
    """Checks every CHECK_SECONDS until it is cancelled."""
    status = alerts_status()
    if not is_dev_environment() and not (status["emails"] and status["can_send"]):
        logger.warning("Nobody is emailed about problems of this server: set %s, and SMTP_HOST and SMTP_FROM", OPERATOR_SETTING)
    watcher = ServerWatch(role)
    while True:
        try:
            with background_span("job server_watch"):
                await run_in_threadpool(watcher.check)
        except Exception as exc:
            logger.error("The server check itself failed: %s", exc)
        await asyncio.sleep(CHECK_SECONDS)
