"""Masks secrets in the text the server receives, before it is stored, shown, sent in an alert or given to an AI model.

The agent masks log lines, error messages, events and the output of a fix before they leave the cluster, but an older
agent masks fewer forms, and only log lines before 1.14.0. So the server masks them again, with the agent's own patterns: masking twice changes nothing.
"""

from __future__ import annotations

from typing import Any, Optional

from app.agent.push_agent import redact_sensitive_strings

# The parts of a pod issue that quote what a container or Kubernetes wrote.
_ISSUE_TEXTS = ("message", "last_reason", "log_tail", "also")


def mask_text(text: Optional[str]) -> Optional[str]:
    """`text` with its passwords, tokens and keys masked. None stays None."""
    return redact_sensitive_strings(text) if isinstance(text, str) else text


def mask_issue(issue: dict[str, Any]) -> None:
    """Masks a pod issue's message, last reason, log lines and events in place."""
    for key in _ISSUE_TEXTS:
        if key in issue:
            issue[key] = mask_text(issue[key])
    events = issue.get("recent_events")
    if isinstance(events, list):
        issue["recent_events"] = [mask_text(e) for e in events]
