import logging
from datetime import datetime, timezone

import httpx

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
    namespace: str | None = "default"
):
    if not webhook_url:
        return False

    if is_alert_in_cooldown(cluster_name, issue_type, pod_name):
        return True

    color = "#EF4444" if severity == "CRITICAL" else "#F59E0B"
    from app.services.ai_copilot import diagnose_pod_issue
    ai_diag = diagnose_pod_issue(
        pod_name=pod_name or "failing-pod-x",
        namespace=namespace or "default",
        status=issue_type,
        message="\n".join(details)
    )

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
                    {"title": "⚡ 1-Liner kubectl Fix", "value": f"`{ai_diag['kubectl_fix_cmd']}`", "short": False}
                ],
                "footer": "ZELQORA — Kubernetes Fleet Intelligence Engine",
                "ts": int(datetime.now(timezone.utc).timestamp())
            }
        ]
    }

    try:
        async with httpx.AsyncClient() as client:
            resp = await client.post(webhook_url, json=slack_payload, timeout=8.0)
            return resp.status_code == 200
    except Exception as e:
        logger.error(f"Failed to dispatch Slack notification: {e}")
        return False

async def send_msteams_alert(webhook_url: str, cluster_name: str, issue_type: str, severity: str, summary: str):
    if not webhook_url or is_alert_in_cooldown(cluster_name, issue_type):
        return False

    teams_payload = {
        "@type": "MessageCard",
        "@context": "http://schema.org/extensions",
        "themeColor": "EF4444" if severity == "CRITICAL" else "F59E0B",
        "summary": f"ZELQORA Alert: {cluster_name}",
        "sections": [{
            "activityTitle": f"🚨 ZELQORA: {cluster_name} ({issue_type})",
            "activitySubtitle": summary,
            "facts": [
                {"name": "Severity", "value": severity},
                {"name": "Cluster", "value": cluster_name},
                {"name": "Issue", "value": issue_type}
            ],
            "markdown": True
        }]
    }

    try:
        async with httpx.AsyncClient() as client:
            resp = await client.post(webhook_url, json=teams_payload, timeout=8.0)
            return resp.status_code == 200
    except Exception as e:
        logger.error(f"Failed to dispatch MS Teams notification: {e}")
        return False

async def send_discord_alert(webhook_url: str, cluster_name: str, issue_type: str, severity: str, summary: str):
    if not webhook_url or is_alert_in_cooldown(cluster_name, issue_type):
        return False

    color_int = 15674180 if severity == "CRITICAL" else 16097547
    discord_payload = {
        "content": f"🚨 **ZELQORA Sentinel Alert**: `{cluster_name}`",
        "embeds": [
            {
                "title": f"[{severity}] {issue_type} Detected",
                "description": summary,
                "color": color_int,
                "fields": [
                    {"name": "Cluster", "value": cluster_name, "inline": True},
                    {"name": "Issue", "value": issue_type, "inline": True}
                ],
                "footer": {"text": "ZELQORA Kubernetes Fleet Intelligence"}
            }
        ]
    }

    try:
        async with httpx.AsyncClient() as client:
            resp = await client.post(webhook_url, json=discord_payload, timeout=8.0)
            return resp.status_code == 200
    except Exception as e:
        logger.error(f"Failed to dispatch Discord notification: {e}")
        return False
