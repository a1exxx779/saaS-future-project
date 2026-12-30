import logging
import re
from datetime import datetime, timezone

import httpx

from app.core.egress import safe_async_http_client
from app.services.incidents import look_command, what_fails

logger = logging.getLogger("multi_channel_notifier")

# Cooldown (one alert per org, cluster, pod and issue every 5 minutes) is applied once per alert by
# app.services.alerting before it fans out to destinations, not per send here.


_ISSUE_WORDS = {"AGENT_DISCONNECTED": "Agent stopped reporting", "TEST": "Test message"}


def issue_words(issue_type: str) -> str:
    """An alert's issue for people: Kubernetes' own name for a problem, words for ZELQORA's."""
    return _ISSUE_WORDS.get(issue_type, issue_type)


# Names, messages and causes come from customers' clusters (a cause can quote a log line). In a chat message they are text:
# without this, a pod could put its own link or a mention of the whole channel into an alert.


def _slack(text: str | None, limit: int = 1000) -> str:
    return _cut(text, limit).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _markdown(text: str | None, limit: int = 1000) -> str:
    """For Teams and Discord. Half the limit stays free for the backslashes. Inside a word (`API_URL`) `_` formats nothing."""
    return re.sub(r"([\\`*~|<>\[\]]|(?<![A-Za-z0-9])_|_(?![A-Za-z0-9]))", r"\\\1", _cut(text, limit // 2))


def _code(text: str | None) -> str:
    """Inside `code`: nothing there is formatted, except the backtick that would end it."""
    return _cut(text, 200).replace("`", "'")


def _cut(text: str | None, limit: int) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"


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
    why: tuple[str, str] | None = None,
    since: tuple[str, str] | None = None,
    link: tuple[str, str | None] | None = None,
):
    """`since` is a time and what happened then ("Detected", "…"), `why` what is
    known about the reason ("Likely cause", "…"); `link` is a label and its address, None without one."""
    if not webhook_url:
        return False

    color = "#EF4444" if severity == "CRITICAL" else "#F59E0B"
    issue, cluster = _slack(_code(issue_words(issue_type))), _slack(_code(cluster_name))
    if persona == "executive":
        headline = f"*ZELQORA*: cluster `{cluster}` needs attention. Severity: *{severity}*."
    elif persona != "devops_witty":
        headline = f"*ZELQORA ALERT*: `{cluster}` — {issue}"
    elif pod_name:
        headline = f"*ZELQORA*: {what_fails(issue_type).lower()} `{_slack(_code(pod_name))}` in `{cluster}` has a problem: `{issue}`."
    else:
        headline = f"*ZELQORA*: {_slack(summary)}"
    if is_test:
        headline = f"*ZELQORA*: {_slack(summary)}"
    label, url = link or ("", None)
    if url:
        headline += f"\n<{url}|{label}>"

    fields = [{"title": "Cluster", "value": cluster, "short": True}, {"title": "Issue", "value": issue, "short": True}]
    if pod_name:
        fields += [
            {"title": "Namespace", "value": _slack(namespace or "default"), "short": True},
            {"title": "To look yourself", "value": f"`{_slack(_code(look_command(issue_type, pod_name, namespace)))}`", "short": False},
        ]
    if since:
        fields.append({"title": since[0], "value": since[1], "short": True})
    attachment = {
        "color": color,
        "fallback": _slack(summary),
        "title": f"[{severity}] {_slack(summary)}",
        "fields": fields,
        "footer": "ZELQORA",
        "ts": int(datetime.now(timezone.utc).timestamp()),
    }
    if url:
        attachment["title_link"] = url
    if why:
        attachment["text"] = f"{why[0]}: {_slack(why[1])}"

    try:
        async with safe_async_http_client(webhook_url, timeout=8.0, client_cls=httpx.AsyncClient) as client:
            resp = await client.post(webhook_url, json={"text": headline, "attachments": [attachment]}, timeout=8.0)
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
    why: tuple[str, str] | None = None,
    since: tuple[str, str] | None = None,
    link: tuple[str, str | None] | None = None,
):
    if not webhook_url:
        return False
    facts = [
        {"name": "Severity", "value": severity},
        {"name": "Cluster", "value": _markdown(cluster_name)},
        {"name": "Issue", "value": _markdown(issue_words(issue_type))},
    ]
    if pod_name:
        facts.append({"name": what_fails(issue_type), "value": _markdown(pod_name)})
    if namespace:
        facts.append({"name": "Namespace", "value": _markdown(namespace)})
    if since:
        facts.append({"name": since[0], "value": since[1]})
    if why:
        facts.append({"name": why[0], "value": _markdown(why[1])})

    section = {
        "activityTitle": f"ZELQORA: {_markdown(cluster_name)} ({_markdown(issue_words(issue_type))})",
        "activitySubtitle": _markdown(summary),
        "facts": facts,
        "markdown": True,
    }
    label, url = link or ("", None)
    if url:
        # In the text, not as a card button: Teams' newer (Workflows) webhooks don't show the buttons of these cards.
        section["text"] = f"[{label}]({url})"
    teams_payload = {
        "@type": "MessageCard",
        "@context": "http://schema.org/extensions",
        "themeColor": "EF4444" if severity == "CRITICAL" else ("10B981" if severity == "INFO" else "F59E0B"),
        "summary": f"ZELQORA Alert: {_cut(cluster_name, 200)}",
        "sections": [section],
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
    pod_name: str | None = None,
    namespace: str | None = None,
    why: tuple[str, str] | None = None,
    since: tuple[str, str] | None = None,
    link: tuple[str, str | None] | None = None,
):
    if not webhook_url:
        return False
    color_int = 15674180 if severity == "CRITICAL" else (1095985 if severity == "INFO" else 16097547)
    fields = [
        {"name": "Cluster", "value": _markdown(cluster_name), "inline": True},
        {"name": "Issue", "value": _markdown(issue_words(issue_type)), "inline": True},
    ]
    if pod_name:
        fields += [
            {"name": what_fails(issue_type), "value": _markdown(pod_name), "inline": True},
            {"name": "Namespace", "value": _markdown(namespace or "default"), "inline": True},
        ]
    if since:
        fields.append({"name": since[0], "value": since[1], "inline": True})
    if why:
        fields.append({"name": why[0], "value": _markdown(why[1])})
    embed = {
        "title": f"[{severity}] {_cut(issue_words(issue_type), 200)}",
        "description": _markdown(summary, 2000),
        "color": color_int,
        "fields": fields,
        "footer": {"text": "ZELQORA"},
    }
    label, url = link or ("", None)
    if url:
        embed["url"] = url
        fields.append({"name": label, "value": url})
    discord_payload = {
        "content": f"**ZELQORA alert**: `{_code(cluster_name)}`",
        "embeds": [embed],
        "allowed_mentions": {"parse": []},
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
