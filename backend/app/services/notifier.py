import logging
import httpx
from datetime import datetime, timezone

logger = logging.getLogger("slack_notifier")

async def send_slack_alert(webhook_url: str, cluster_name: str, issue_type: str, severity: str, summary: str, details: list[str]):
    """Sends a rich formatted Slack alert payload via Webhook."""
    if not webhook_url:
        logger.warning("No webhook URL configured for cluster alert.")
        return False

    color = "#EF4444" if severity == "CRITICAL" else "#F59E0B"
    
    slack_payload = {
        "text": f"🚨 *K8s Pulse Alert*: {cluster_name} — {issue_type}",
        "attachments": [
            {
                "color": color,
                "title": f"[{severity}] {summary}",
                "fields": [
                    {"title": "Cluster", "value": cluster_name, "short": True},
                    {"title": "Issue Type", "value": issue_type, "short": True},
                    {"title": "Details", "value": "\n".join([f"• {d}" for d in details]), "short": False}
                ],
                "footer": "K8s Pulse Sentinel Engine",
                "ts": int(datetime.now(timezone.utc).timestamp())
            }
        ]
    }

    try:
        async with httpx.AsyncClient() as client:
            resp = await client.post(webhook_url, json=slack_payload, timeout=8.0)
            if resp.status_code == 200:
                logger.info(f"Successfully delivered Slack alert for {cluster_name}")
                return True
            else:
                logger.error(f"Slack webhook returned non-200 status: {resp.status_code}")
                return False
    except Exception as e:
        logger.error(f"Failed to dispatch Slack notification: {e}")
        return False
