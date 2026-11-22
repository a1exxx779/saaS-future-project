import logging
from datetime import datetime, timezone

import httpx

from app.core.egress import safe_async_http_client

logger = logging.getLogger("multi_channel_notifier")

# In-memory alert cooldown cache to prevent Slack alert storms
_alert_cooldown_cache: dict[str, float] = {}
COOLDOWN_WINDOW_SECONDS = 300  # 5 minutes


def is_alert_in_cooldown(cluster_name: str, issue_type: str, pod_name: str | None = None) -> bool:
    """Checks if an alert for the given cluster/pod issue is currently within its 5-minute cooldown window."""
    now = datetime.now(timezone.utc).timestamp()
    cache_key = f"{cluster_name}:{pod_name or 'generic'}:{issue_type}"

    last_sent = _alert_cooldown_cache.get(cache_key)
    if last_sent and (now - last_sent) < COOLDOWN_WINDOW_SECONDS:
        logger.info(f"Alert '{cache_key}' suppressed due to active 5-minute cooldown window.")
        return True

    _alert_cooldown_cache[cache_key] = now
    return False


async def send_slack_alert(
    webhook_url: str,
    cluster_name: str,
    issue_type: str,
    severity: str,
    summary: str,
    details: list[str],
    persona: str = "devops_witty",
    pod_name: str | None = None,
    namespace: str | None = "default",
    is_test: bool = False,
):
    if not webhook_url:
        return False

    if not is_test and is_alert_in_cooldown(cluster_name, issue_type, pod_name):
        return True

    color = "#EF4444" if severity == "CRITICAL" else "#F59E0B"
    from app.services.ai_copilot import diagnose_pod_issue

    ai_diag = diagnose_pod_issue(pod_name=pod_name or "failing-pod-x", namespace=namespace or "default", status=issue_type, message="\n".join(details))

    if persona == "devops_witty":
        headline = f"🚨 *ZELQORA SENTINEL*: Houston, we have an issue in `{cluster_name}`! Pod `{pod_name or 'service'}` went `{issue_type}`."
    elif persona == "executive":
        headline = f"📊 *ZELQORA EXECUTIVE SUMMARY*: Cluster `{cluster_name}` requires attention. Severity: *{severity}*."
    else:
        headline = f"🚨 *ZELQORA ALERT*: `{cluster_name}` — {issue_type}"

    slack_payload = {
        "text": headline,
        "attachments": [
            {
                "color": color,
                "title": f"[{severity}] {summary}",
                "fields": [
                    {"title": "Cluster", "value": cluster_name, "short": True},
                    {"title": "Issue Type", "value": issue_type, "short": True},
                    {"title": "🤖 AI Diagnosis", "value": ai_diag["root_cause"], "short": False},
                    {"title": "⚡ 1-Liner kubectl Fix", "value": f"`{ai_diag['kubectl_fix_cmd']}`", "short": False},
                ],
                "footer": "ZELQORA — Kubernetes Fleet Intelligence Engine",
                "ts": int(datetime.now(timezone.utc).timestamp()),
            }
        ],
    }

    try:
        async with safe_async_http_client(webhook_url, timeout=8.0, client_cls=httpx.AsyncClient) as client:
            resp = await client.post(webhook_url, json=slack_payload, timeout=8.0)
            return resp.status_code == 200
    except Exception as e:
        logger.error(f"Failed to dispatch Slack notification: {e}")
        return False


async def send_msteams_alert(
    webhook_url: str,
    cluster_name: str,
    issue_type: str,
    severity: str,
    summary: str,
    pod_name: str | None = None,
    namespace: str | None = None,
    is_test: bool = False,
):
    if not webhook_url:
        return False
    if not is_test and is_alert_in_cooldown(cluster_name, issue_type, pod_name):
        return False

    facts = [
        {"name": "Severity", "value": severity},
        {"name": "Cluster", "value": cluster_name},
        {"name": "Issue", "value": issue_type},
    ]
    if pod_name:
        facts.append({"name": "Workload Pod", "value": pod_name})
    if namespace:
        facts.append({"name": "Namespace", "value": namespace})

    teams_payload = {
        "@type": "MessageCard",
        "@context": "http://schema.org/extensions",
        "themeColor": "EF4444" if severity == "CRITICAL" else ("10B981" if severity == "INFO" else "F59E0B"),
        "summary": f"ZELQORA Alert: {cluster_name}",
        "sections": [
            {
                "activityTitle": f"🚨 ZELQORA Fleet Sentinel: {cluster_name} ({issue_type})",
                "activitySubtitle": summary,
                "facts": facts,
                "markdown": True,
            }
        ],
    }

    try:
        async with safe_async_http_client(webhook_url, timeout=8.0, client_cls=httpx.AsyncClient) as client:
            resp = await client.post(webhook_url, json=teams_payload, timeout=8.0)
            return resp.status_code in [200, 201, 202]
    except Exception as e:
        logger.error(f"Failed to dispatch MS Teams notification: {e}")
        return False


async def send_discord_alert(
    webhook_url: str,
    cluster_name: str,
    issue_type: str,
    severity: str,
    summary: str,
    is_test: bool = False,
):
    if not webhook_url:
        return False
    if not is_test and is_alert_in_cooldown(cluster_name, issue_type):
        return False

    color_int = 15674180 if severity == "CRITICAL" else (1095985 if severity == "INFO" else 16097547)
    discord_payload = {
        "content": f"🚨 **ZELQORA Sentinel Alert**: `{cluster_name}`",
        "embeds": [
            {
                "title": f"[{severity}] {issue_type} Detected",
                "description": summary,
                "color": color_int,
                "fields": [{"name": "Cluster", "value": cluster_name, "inline": True}, {"name": "Issue", "value": issue_type, "inline": True}],
                "footer": {"text": "ZELQORA Kubernetes Fleet Intelligence"},
            }
        ],
    }

    try:
        async with safe_async_http_client(webhook_url, timeout=8.0, client_cls=httpx.AsyncClient) as client:
            resp = await client.post(webhook_url, json=discord_payload, timeout=8.0)
            return resp.status_code in [200, 204]
    except Exception as e:
        logger.error(f"Failed to dispatch Discord notification: {e}")
        return False


def detect_webhook_type(url: str) -> str:
    """Auto-detects whether a webhook URL targets Microsoft Teams, Discord, PagerDuty, Opsgenie, or Slack."""
    if not url:
        return "slack"
    lower = url.lower()
    if any(k in lower for k in ["office.com", "logic.azure.com", "teams.microsoft.com", "msteams"]):
        return "teams"
    elif any(k in lower for k in ["discord.com", "discordapp.com"]):
        return "discord"
    elif "pagerduty.com" in lower:
        return "pagerduty"
    elif "opsgenie.com" in lower:
        return "opsgenie"
    return "slack"


async def send_pagerduty_alert(
    webhook_url: str,
    cluster_name: str,
    issue_type: str,
    severity: str,
    summary: str,
    pod_name: str | None = None,
    namespace: str | None = "default",
    is_test: bool = False,
) -> bool:
    if not webhook_url:
        return False
    if not is_test and is_alert_in_cooldown(cluster_name, issue_type, pod_name):
        return False
    pd_payload = {
        "event_action": "trigger",
        "payload": {
            "summary": f"[{cluster_name}] {issue_type}: {summary}",
            "severity": "critical" if severity == "CRITICAL" else "warning",
            "source": cluster_name,
            "component": pod_name or "cluster",
            "group": namespace or "default",
        },
    }
    try:
        async with safe_async_http_client(webhook_url, timeout=8.0, client_cls=httpx.AsyncClient) as client:
            resp = await client.post(webhook_url, json=pd_payload, timeout=8.0)
            return resp.status_code in [200, 201, 202]
    except Exception as e:
        logger.error(f"Failed to dispatch PagerDuty notification: {e}")
        return False


async def send_opsgenie_alert(
    webhook_url: str,
    cluster_name: str,
    issue_type: str,
    severity: str,
    summary: str,
    pod_name: str | None = None,
    namespace: str | None = "default",
    is_test: bool = False,
) -> bool:
    if not webhook_url:
        return False
    if not is_test and is_alert_in_cooldown(cluster_name, issue_type, pod_name):
        return False
    og_payload = {
        "message": f"[{cluster_name}] {issue_type} on {namespace}/{pod_name or 'cluster'}",
        "description": summary,
        "priority": "P1" if severity == "CRITICAL" else "P3",
        "tags": ["zelqora", cluster_name, issue_type],
    }
    try:
        async with safe_async_http_client(webhook_url, timeout=8.0, client_cls=httpx.AsyncClient) as client:
            resp = await client.post(webhook_url, json=og_payload, timeout=8.0)
            return resp.status_code in [200, 201, 202]
    except Exception as e:
        logger.error(f"Failed to dispatch Opsgenie notification: {e}")
        return False


async def dispatch_webhook_notification(
    webhook_url: str,
    cluster_name: str,
    issue_type: str,
    severity: str,
    summary: str,
    details: list[str] | None = None,
    persona: str = "devops_witty",
    pod_name: str | None = None,
    namespace: str | None = "default",
    is_test: bool = False,
) -> bool:
    """Unified dispatcher that dynamically shapes payloads for Microsoft Teams, Discord, or Slack."""
    if not webhook_url:
        return False

    try:
        from app.core.egress import validate_outbound_url

        validate_outbound_url(webhook_url, allow_local_ollama=False)
    except ValueError:
        return False

    wtype = detect_webhook_type(webhook_url)
    if wtype == "teams":
        return await send_msteams_alert(
            webhook_url=webhook_url,
            cluster_name=cluster_name,
            issue_type=issue_type,
            severity=severity,
            summary=summary,
            pod_name=pod_name,
            namespace=namespace,
            is_test=is_test,
        )
    elif wtype == "discord":
        return await send_discord_alert(
            webhook_url=webhook_url,
            cluster_name=cluster_name,
            issue_type=issue_type,
            severity=severity,
            summary=summary,
            is_test=is_test,
        )
    elif wtype == "pagerduty":
        return await send_pagerduty_alert(
            webhook_url=webhook_url,
            cluster_name=cluster_name,
            issue_type=issue_type,
            severity=severity,
            summary=summary,
            pod_name=pod_name,
            namespace=namespace,
            is_test=is_test,
        )
    elif wtype == "opsgenie":
        return await send_opsgenie_alert(
            webhook_url=webhook_url,
            cluster_name=cluster_name,
            issue_type=issue_type,
            severity=severity,
            summary=summary,
            pod_name=pod_name,
            namespace=namespace,
            is_test=is_test,
        )
    else:
        return await send_slack_alert(
            webhook_url=webhook_url,
            cluster_name=cluster_name,
            issue_type=issue_type,
            severity=severity,
            summary=summary,
            details=details or [],
            persona=persona,
            pod_name=pod_name,
            namespace=namespace,
            is_test=is_test,
        )
