"""Outbound alert routing per organization (roadmap item 5).

An alert (a new incident, or an agent that stopped reporting) goes to every enabled destination of the cluster's
organization that subscribes to its event, covers its cluster and accepts its severity. Destinations are Slack, Microsoft
Teams or Discord incoming webhooks, a generic JSON webhook signed with HMAC-SHA256, or email through the operator's SMTP
server. Targets are stored encrypted and only a masked hint leaves the server.

Callers collect alerts while they work and hand them to `schedule_alerts` after their transaction commits, so a slow or
failing destination never holds a database lock or delays an agent's push.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import re
import secrets
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Iterable, Optional
from urllib.parse import quote, urlparse

import httpx
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.core.crypto import decrypt_secret, encrypt_secret
from app.core.egress import safe_async_http_client, validate_outbound_url
from app.core.time_utils import format_utc_display, parse_utc_datetime, utc_now
from app.db.database import SessionLocal
from app.db.models import AlertDestinationDB
from app.services.incidents import NOT_PODS, split_message, what_fails
from app.services.mailer import is_email_address, send_email, smtp_settings
from app.services.notifier import issue_words, send_discord_alert, send_msteams_alert, send_slack_alert
from app.services.saml_service import public_address

logger = logging.getLogger("zelqora.alerting")

CHANNELS = ("slack", "teams", "discord", "webhook", "email")
EVENTS = ("incident", "agent_offline")
SEVERITY_RANK = {"INFO": 0, "WARNING": 1, "HIGH": 2, "CRITICAL": 3}
PERSONAS = ("devops_witty", "executive", "standard")
MAX_DESTINATIONS_PER_ORG = 25
MAX_EMAIL_RECIPIENTS = 10
COOLDOWN_SECONDS = 300
# Incoming-webhook hosts per channel: a URL for another service would get a payload it can't read.
_CHANNEL_HOSTS = {
    "slack": ("hooks.slack.com",),
    "teams": (".webhook.office.com", "outlook.office.com", ".logic.azure.com", ".powerplatform.com"),
    "discord": ("discord.com", "discordapp.com"),
}


@dataclass
class Alert:
    org_id: str
    cluster_id: str
    cluster_name: str
    event: str  # one of EVENTS
    severity: str  # one of SEVERITY_RANK
    issue_type: str
    summary: str
    details: list[str] = field(default_factory=list)
    pod_name: Optional[str] = None
    namespace: Optional[str] = None
    incident_id: Optional[str] = None
    # When the incident was detected, or a silent agent's last report.
    since: Optional[datetime] = None
    cause: Optional[str] = None
    message: Optional[str] = None  # what the cluster reported


def alert_link(alert: Alert, is_test: bool = False) -> tuple[str, Optional[str]]:
    """What the alert's link says and where it leads: the incident, the silent cluster, or the Alerts page for a test.
    No address without the server's public one. It carries only an ID, and opening it takes a sign-in as always."""
    if is_test:
        label, path = "Open ZELQORA", "/alerts"
    elif alert.incident_id:
        label, path = "Open the incident", f"/incidents?incident={quote(alert.incident_id, safe='')}"
    else:
        label, path = "Open the cluster", f"/clusters?cluster={quote(alert.cluster_id, safe='')}"
    base = public_address()
    return label, f"{base}{path}" if base else None


def _since_words(alert: Alert) -> Optional[tuple[str, str]]:
    shown = format_utc_display(alert.since)
    return ("Last report" if alert.event == "agent_offline" else "Detected", shown) if shown else None


def _why(alert: Alert) -> Optional[tuple[str, str]]:
    if alert.cause:
        return "Likely cause", alert.cause.replace("`", "")
    return ("Reported", alert.message) if alert.message else None


def alert_for_incident(inc: Any, restart_count: Optional[int] = None) -> Alert:
    """The alert for a newly opened incident (an IncidentDB row)."""
    message, cause = split_message(inc.message)
    details = [f"Namespace: {inc.namespace or 'default'}", f"Message: {inc.message or ''}"]
    if restart_count is not None and inc.issue_type not in NOT_PODS:
        details.append(f"Restarts: {restart_count}")
    return Alert(
        org_id=inc.org_id,
        cluster_id=inc.cluster_id,
        cluster_name=inc.cluster_name or inc.cluster_id,
        event="incident",
        severity=(inc.severity or "WARNING").upper(),
        issue_type=inc.issue_type,
        summary=f"{what_fails(inc.issue_type)} {inc.pod_name} in {inc.namespace or 'default'} is in state {inc.issue_type}",
        details=details,
        pod_name=inc.pod_name,
        namespace=inc.namespace,
        incident_id=inc.id,
        since=parse_utc_datetime(inc.created_at),
        cause=cause,
        message=message or None,
    )


def alert_for_agent_offline(cluster: Any, silent_seconds: int) -> Alert:
    return Alert(
        org_id=cluster.org_id,
        cluster_id=cluster.id,
        cluster_name=cluster.name,
        event="agent_offline",
        severity="CRITICAL",
        issue_type="AGENT_DISCONNECTED",
        summary=f"The agent for {cluster.name} has not reported for {silent_seconds} seconds; the cluster is offline.",
        details=["The cluster lost its outbound HTTPS connection to ZELQORA, or its nodes are down."],
        since=parse_utc_datetime(cluster.last_telemetry_pushed_at),
    )


# --- validation and masking ------------------------------------------------------------------------------------


def normalize_target(channel: str, target: str) -> str:
    """Validates a destination's target for its channel and returns the form to store. Raises ValueError."""
    if channel not in CHANNELS:
        raise ValueError(f"Unknown channel '{channel}'.")
    raw = (target or "").strip()
    if not raw:
        raise ValueError("A target is required.")
    if channel == "email":
        if smtp_settings() is None:
            raise ValueError("Email alerts need an SMTP server; the operator has not configured one (SMTP_HOST, SMTP_FROM).")
        recipients: list[str] = []
        for part in re.split(r"[,;\s]+", raw):
            addr = part.strip().lower()
            if not addr:
                continue
            if not is_email_address(addr):
                raise ValueError(f"'{part.strip()[:80]}' is not a valid email address.")
            if addr not in recipients:
                recipients.append(addr)
        if not recipients:
            raise ValueError("Give at least one email address.")
        if len(recipients) > MAX_EMAIL_RECIPIENTS:
            raise ValueError(f"At most {MAX_EMAIL_RECIPIENTS} recipients per destination.")
        return ", ".join(recipients)

    if len(raw) > 2048:
        raise ValueError("The webhook URL is too long.")
    url = validate_outbound_url(raw)  # http(s) only, no private or link-local addresses
    parsed = urlparse(url)
    if parsed.scheme != "https":
        raise ValueError("Webhook URLs must use https.")
    host = (parsed.hostname or "").lower()
    allowed = _CHANNEL_HOSTS.get(channel)
    if allowed and not any(host == h or (h.startswith(".") and host.endswith(h)) for h in allowed):
        raise ValueError(f"That is not a {channel.title()} incoming-webhook URL.")
    if channel == "discord" and not parsed.path.startswith("/api/webhooks/"):
        raise ValueError("That is not a Discord webhook URL.")
    return url


def target_hint(channel: str, target: str) -> str:
    """A masked target: enough to recognize it, not enough to use it."""
    if channel == "email":
        addrs = [a.strip() for a in target.split(",") if a.strip()]
        first = addrs[0] if addrs else ""
        local, _, domain = first.partition("@")
        masked = f"{local[:1]}***@{domain}" if domain else "***"
        return masked + (f" (+{len(addrs) - 1})" if len(addrs) > 1 else "")
    parsed = urlparse(target)
    tail = target.rstrip("/")[-4:]
    return f"{parsed.hostname or ''}/…{tail}"


def new_signing_secret() -> str:
    return "zq_whsec_" + secrets.token_urlsafe(32)


def decode_list(raw: Optional[str]) -> list[str]:
    try:
        value = json.loads(raw or "[]")
    except (TypeError, ValueError):
        return []
    return [str(v) for v in value] if isinstance(value, list) else []


def destination_view(row: AlertDestinationDB) -> dict[str, Any]:
    """The API shape of a destination. Never includes the target or the signing secret."""
    return {
        "id": row.id,
        "name": row.name,
        "channel": row.channel,
        "target_hint": row.target_hint,
        "min_severity": row.min_severity,
        "all_clusters": bool(row.all_clusters),
        "cluster_ids": decode_list(row.cluster_ids_json),
        "events": decode_list(row.events_json),
        "persona": row.persona,
        "enabled": bool(row.enabled),
        "signed": bool(row.signing_secret_enc),
        "created_by": row.created_by,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        "last_delivery_at": row.last_delivery_at.isoformat() if row.last_delivery_at else None,
        "last_delivery_ok": row.last_delivery_ok,
        "last_delivery_error": row.last_delivery_error,
    }


def remove_cluster_from_destinations(db: Session, org_id: str, cluster_ids: Iterable[str]) -> None:
    """A deleted cluster leaves every destination's list. A destination left with an empty list then matches no
    cluster; it does not widen to all of them."""
    gone = set(cluster_ids)
    if not gone:
        return
    for row in db.query(AlertDestinationDB).filter(AlertDestinationDB.org_id == org_id, AlertDestinationDB.all_clusters.is_(False)).all():
        current = decode_list(row.cluster_ids_json)
        kept = [c for c in current if c not in gone]
        if kept != current:
            row.cluster_ids_json = json.dumps(kept)


# --- routing ---------------------------------------------------------------------------------------------------

_cooldown: dict[str, float] = {}
_background: set[asyncio.Task] = set()


def _in_cooldown(alert: Alert) -> bool:
    """One alert per org, cluster, pod, event and issue every COOLDOWN_SECONDS, checked once before fan-out so every
    destination gets the alert or none does. Process-local: the poller runs on the leader only, and incidents are
    created once in the database, so replicas don't repeat each other's alerts."""
    now = time.monotonic()
    key = f"{alert.org_id}|{alert.cluster_id}|{alert.pod_name or '-'}|{alert.event}|{alert.issue_type}"
    last = _cooldown.get(key)
    if last is not None and now - last < COOLDOWN_SECONDS:
        return True
    if len(_cooldown) > 10_000:
        for k in [k for k, t in _cooldown.items() if now - t >= COOLDOWN_SECONDS]:
            del _cooldown[k]
    _cooldown[key] = now
    return False


def matches(row: AlertDestinationDB, alert: Alert) -> bool:
    if not row.enabled or row.org_id != alert.org_id:
        return False
    if alert.event not in decode_list(row.events_json):
        return False
    if SEVERITY_RANK.get(alert.severity, 1) < SEVERITY_RANK.get(row.min_severity, 1):
        return False
    return bool(row.all_clusters) or alert.cluster_id in decode_list(row.cluster_ids_json)


def _load_matching(alert: Alert) -> list[dict[str, Any]]:
    with SessionLocal() as db:
        rows = db.query(AlertDestinationDB).filter(AlertDestinationDB.org_id == alert.org_id, AlertDestinationDB.enabled.is_(True)).all()
        out = []
        for row in rows:
            if not matches(row, alert):
                continue
            target = decrypt_secret(row.target_enc)
            if not target:
                logger.warning("Alert destination %s has a target that can't be decrypted; skipped.", row.id)
                continue
            out.append(
                {
                    "id": row.id,
                    "channel": row.channel,
                    "target": target,
                    "persona": row.persona,
                    "signing_secret": decrypt_secret(row.signing_secret_enc) if row.signing_secret_enc else None,
                }
            )
        return out


def _record_results(results: list[tuple[str, bool, Optional[str]]]) -> None:
    if not results:
        return
    with SessionLocal() as db:
        now = utc_now()
        for dest_id, ok, error in results:
            row = db.get(AlertDestinationDB, dest_id)
            if row is None:
                continue
            row.last_delivery_at = now
            row.last_delivery_ok = ok
            row.last_delivery_error = None if ok else (error or "Delivery failed")[:300]
        db.commit()


async def deliver(dest: dict[str, Any], alert: Alert, *, is_test: bool = False) -> tuple[bool, Optional[str]]:
    """Sends one alert to one destination. Returns (delivered, error)."""
    channel, target = dest["channel"], dest["target"]
    try:
        if channel == "email":
            return await asyncio.to_thread(_send_email, target, alert, is_test)
        validate_outbound_url(target)  # again at send time: DNS may point somewhere else now
        if channel == "webhook":
            return await _send_signed_webhook(target, dest.get("signing_secret"), alert, is_test)
        common = dict(
            webhook_url=target, cluster_name=alert.cluster_name, issue_type=alert.issue_type, severity=alert.severity, summary=alert.summary,
            pod_name=alert.pod_name, namespace=alert.namespace, is_test=is_test,
            why=_why(alert), since=_since_words(alert), link=alert_link(alert, is_test),
        )
        if channel == "teams":
            ok = await send_msteams_alert(**common)
        elif channel == "discord":
            ok = await send_discord_alert(**common)
        else:
            ok = await send_slack_alert(**common, details=alert.details, persona=dest.get("persona") or "devops_witty")
        return (True, None) if ok else (False, f"{channel.title()} did not accept the message.")
    except ValueError as exc:
        return False, str(exc)[:300]
    except Exception as exc:  # a destination failing must never break routing to the others
        logger.warning("Alert delivery to destination %s failed: %s", dest.get("id"), exc)
        return False, f"{type(exc).__name__}: {str(exc)[:200]}"


def _webhook_body(alert: Alert, is_test: bool) -> dict[str, Any]:
    return {
        "event": "test" if is_test else alert.event,
        "org_id": alert.org_id,
        "cluster_id": alert.cluster_id,
        "cluster_name": alert.cluster_name,
        "severity": alert.severity,
        "issue_type": alert.issue_type,
        "summary": alert.summary,
        "details": alert.details,
        "pod_name": alert.pod_name,
        "namespace": alert.namespace,
        "incident_id": alert.incident_id,
        "since": alert.since.isoformat() if alert.since else None,
        "cause": alert.cause,
        "url": alert_link(alert, is_test)[1],
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


def sign_webhook_body(secret: str, timestamp: str, body: bytes) -> str:
    """X-Zelqora-Signature: hex HMAC-SHA256 over "<timestamp>.<body>", like Stripe and Slack sign theirs."""
    return "sha256=" + hmac.new(secret.encode("utf-8"), timestamp.encode("ascii") + b"." + body, hashlib.sha256).hexdigest()


async def _send_signed_webhook(url: str, secret: Optional[str], alert: Alert, is_test: bool) -> tuple[bool, Optional[str]]:
    body = json.dumps(_webhook_body(alert, is_test), separators=(",", ":")).encode("utf-8")
    ts = str(int(time.time()))
    headers = {"Content-Type": "application/json", "User-Agent": "ZELQORA-Alerts/1", "X-Zelqora-Timestamp": ts}
    if secret:
        headers["X-Zelqora-Signature"] = sign_webhook_body(secret, ts, body)
    async with safe_async_http_client(url, timeout=8.0, client_cls=httpx.AsyncClient) as client:
        resp = await client.post(url, content=body, headers=headers, timeout=8.0)
    if 200 <= resp.status_code < 300:
        return True, None
    return False, f"The webhook answered HTTP {resp.status_code}."


def _one_line(text: str, limit: int) -> str:
    return re.sub(r"[\r\n]+", " ", text or "").strip()[:limit]


def _send_email(recipients: str, alert: Alert, is_test: bool) -> tuple[bool, Optional[str]]:
    prefix = "[ZELQORA test]" if is_test else f"[ZELQORA {alert.severity}]"
    lines = [
        "This is a test alert from ZELQORA." if is_test else f"ZELQORA alert ({alert.event.replace('_', ' ')})",
        "",
        f"Cluster:  {alert.cluster_name}",
        f"Severity: {alert.severity}",
        f"Issue:    {issue_words(alert.issue_type)}",
    ]
    if alert.pod_name:
        lines.append(f"{what_fails(alert.issue_type) + ':':<9} {alert.namespace or 'default'}/{alert.pod_name}")
    since = _since_words(alert)
    if since:
        lines.append(f"{since[0]}: {since[1]}")
    lines += ["", alert.summary]
    if alert.cause:
        lines.append(f"Likely cause: {alert.cause.replace('`', '')}")
    lines += [split_message(detail)[0] for detail in alert.details]
    label, url = alert_link(alert, is_test)
    if url:
        lines += ["", f"{label} (you may have to sign in):", url]
    subject = _one_line(f"{prefix} {alert.cluster_name}: {alert.summary}", 200)
    return send_email(recipients, subject, "\n".join(lines))


async def route_alert(alert: Alert) -> int:
    """Delivers one alert to every matching destination of its organization. Returns how many accepted it. Never
    raises: alerting must not break the work that produced the alert."""
    try:
        if not alert.org_id or _in_cooldown(alert):
            return 0
        dests = await run_in_threadpool(_load_matching, alert)
        if not dests:
            return 0
        outcomes = await asyncio.gather(*(deliver(d, alert) for d in dests))
        results = [(d["id"], ok, err) for d, (ok, err) in zip(dests, outcomes)]
        await run_in_threadpool(_record_results, results)
        return sum(1 for _, ok, _ in results if ok)
    except Exception as exc:
        logger.warning("Alert routing failed for %s/%s: %s", alert.org_id, alert.cluster_id, exc)
        return 0


def schedule_alerts(alerts: Iterable[Alert]) -> None:
    """Routes alerts in the background. Call after the transaction that created them commits."""
    pending = list(alerts)
    if not pending:
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        logger.warning("No running event loop; %d alert(s) not sent.", len(pending))
        return
    for alert in pending:
        task = loop.create_task(route_alert(alert))
        _background.add(task)  # keep a reference until it finishes, or the task can be garbage-collected mid-send
        task.add_done_callback(_background.discard)


def encrypt_target(value: str) -> str:
    enc = encrypt_secret(value)
    if not enc:
        raise ValueError("The target could not be encrypted.")
    return enc
