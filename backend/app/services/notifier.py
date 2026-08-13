import logging
from datetime import datetime, timezone

import httpx

from app.services.ai_copilot import diagnose_pod_issue

logger = logging.getLogger("slack_notifier")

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
    """Sends a rich formatted Slack alert payload via Webhook using selectable personas (devops_witty, executive, standard)."""
    if not webhook_url:
        logger.warning("No webhook URL configured for cluster alert.")
        return False

    color = "#EF4444" if severity == "CRITICAL" else "#F59E0B"

    # Generate AI Diagnosis
    ai_diag = diagnose_pod_issue(
        pod_name=pod_name or "failing-pod-x",
        namespace=namespace or "default",
        status=issue_type,
        message="\n".join(details)
    )

    # Apply Persona Headline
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
            if resp.status_code == 200:
                logger.info(f"Successfully delivered Slack alert ({persona}) for {cluster_name}")
                return True
            else:
                logger.error(f"Slack webhook returned status: {resp.status_code}")
                return False
    except Exception as e:
        logger.error(f"Failed to dispatch Slack notification: {e}")
        return False
