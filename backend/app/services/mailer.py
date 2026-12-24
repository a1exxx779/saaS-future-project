"""Plain-text email through the operator's SMTP server: alerts, sign-up confirmations and invites use it."""

from __future__ import annotations

import logging
import os
import re
import smtplib
import ssl
from email.message import EmailMessage
from typing import Any, Optional

logger = logging.getLogger("zelqora.mailer")

SMTP_TIMEOUT_SECONDS = 10
_EMAIL_RE = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9-]+)+$")


def is_email_address(value: str) -> bool:
    """True for one plain address: no display name, spaces, quotes or line breaks."""
    return len(value) <= 254 and _EMAIL_RE.fullmatch(value) is not None


def smtp_settings() -> Optional[dict[str, Any]]:
    """The operator's SMTP server, or None when email isn't set up (SMTP_HOST and SMTP_FROM are required)."""
    host = os.getenv("SMTP_HOST", "").strip()
    sender = os.getenv("SMTP_FROM", "").strip()
    if not host or not sender:
        return None
    security = os.getenv("SMTP_SECURITY", "starttls").strip().lower()
    if security not in ("starttls", "ssl", "none"):
        security = "starttls"
    default_port = {"ssl": 465, "starttls": 587, "none": 25}[security]
    try:
        port = int(os.getenv("SMTP_PORT", "") or default_port)
    except ValueError:
        port = default_port
    return {
        "host": host,
        "port": port,
        "security": security,
        "username": os.getenv("SMTP_USERNAME", "").strip(),
        "password": os.getenv("SMTP_PASSWORD", ""),
        "sender": sender,
    }


def send_email(recipients: str, subject: str, body: str) -> tuple[bool, Optional[str]]:
    """Sends one message and returns whether the server took it, and if not, why. It waits for the server: call it from
    a thread, with no database transaction open."""
    cfg = smtp_settings()
    if cfg is None:
        return False, "The operator has not configured an SMTP server (SMTP_HOST, SMTP_FROM)."
    try:
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = cfg["sender"]
        msg["To"] = recipients
        msg.set_content(body)
        if cfg["security"] == "ssl":
            server: smtplib.SMTP = smtplib.SMTP_SSL(
                cfg["host"], cfg["port"], timeout=SMTP_TIMEOUT_SECONDS, context=ssl.create_default_context()
            )
        else:
            server = smtplib.SMTP(cfg["host"], cfg["port"], timeout=SMTP_TIMEOUT_SECONDS)
        with server:
            if cfg["security"] == "starttls":
                server.starttls(context=ssl.create_default_context())
            if cfg["username"]:
                server.login(cfg["username"], cfg["password"])
            server.send_message(msg)
        return True, None
    except (smtplib.SMTPException, OSError, ValueError) as exc:  # ValueError: a header the message can't hold
        logger.warning("Email delivery failed: %s", exc)
        return False, f"SMTP: {type(exc).__name__}: {str(exc)[:200]}"
