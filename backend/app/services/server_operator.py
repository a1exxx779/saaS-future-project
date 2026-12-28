"""Who runs this server: the accounts named in OPERATOR_EMAILS (v5 item 24).

An organization's admin manages that organization; the operator may also invite somebody to start an organization of
their own (app.services.new_organizations). The right comes from the server's settings only, so nobody can take or give
it in the app. An identity provider is trusted for its own organization and not for this: single sign-on never signs in
one of these addresses, and neither it nor SCIM can make an account with one.
"""

from __future__ import annotations

import logging
import os
import re

from app.db.models import UserDB
from app.services.mailer import is_email_address

logger = logging.getLogger("zelqora.server_operator")

OPERATOR_SETTING = "OPERATOR_EMAILS"


def operator_emails() -> frozenset[str]:
    """The addresses in OPERATOR_EMAILS, separated by commas. None by default: then nobody has the right."""
    given = [part for part in re.split(r"[\s,;]+", os.getenv(OPERATOR_SETTING, "").strip().lower()) if part]
    unusable = [part for part in given if not is_email_address(part)]
    if unusable:
        logger.error("%s has %s that isn't an email address; it is ignored", OPERATOR_SETTING, len(unusable))
    return frozenset(given) - frozenset(unusable)


def is_operator_address(email: str | None) -> bool:
    return (email or "").strip().lower() in operator_emails()


def is_server_operator(user: UserDB) -> bool:
    """An admin whose address the server's settings name."""
    return (user.role or "").lower() == "admin" and user.is_active is not False and is_operator_address(user.email)
