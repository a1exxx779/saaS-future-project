"""Replacing ZELQORA_ENC_KEY without losing what it protects (v5 roadmap item 13, part B).

The operator sets the new key, and the old one as ZELQORA_ENC_KEY_PREVIOUS. From then on every secret is read with either
key and written with the new one (app.core.crypto). A job of the worker encrypts the stored ones again; once none needs
the previous key, it can be removed. The state is always read from the database, so a restart, a restored backup or a
second worker can't make it wrong.

A secret neither key reads is left as it is: with the right key back in ZELQORA_ENC_KEY_PREVIOUS it is readable again.
"""

from __future__ import annotations

import logging
import re
from collections import Counter
from typing import Any

from sqlalchemy.orm import Session

from app.core.crypto import previous_keys, renew_secret
from app.db.models import (
    AlertDestinationDB,
    AuditExportDB,
    ClusterDB,
    GitRepositoryDB,
    IntegrationConfigDB,
    OrgSettingDB,
    SystemSettingDB,
    UserDB,
)

logger = logging.getLogger("zelqora.encryption_key")

# Every column that holds encrypted secrets, with what the operator knows them as. Settings are JSON with secrets in it.
PLACES = (
    (UserDB, "mfa_secret_enc", "two-step sign-in"),
    (UserDB, "mfa_pending_secret_enc", "two-step sign-in"),
    (ClusterDB, "kubeconfig_content", "kubeconfigs"),
    (AlertDestinationDB, "target_enc", "alert destinations"),
    (AlertDestinationDB, "signing_secret_enc", "alert destinations"),
    (IntegrationConfigDB, "signing_secret_enc", "incoming webhooks"),
    (AuditExportDB, "url_enc", "audit log exports"),
    (AuditExportDB, "secret_enc", "audit log exports"),
    (GitRepositoryDB, "token_enc", "Git repositories"),
    (OrgSettingDB, "value_json", "settings such as AI, Argo CD and single sign-on"),
    (SystemSettingDB, "value_json", "settings such as AI, Argo CD and single sign-on"),
)
# An encrypted secret in a text: every Fernet token starts with these letters, and has only characters JSON keeps as they are.
_SECRET = re.compile(r"enc:(?:v1:)?gAAAA[A-Za-z0-9_-]+={0,2}")


def _renew(text: str) -> tuple[str, Counter]:
    """The text with each secret as it should be stored, and how many there were of each state (see `renew_secret`)."""
    states: Counter = Counter()

    def renewed(match: re.Match) -> str:
        state, value = renew_secret(match[0])
        states[state] += 1
        return value

    return _SECRET.sub(renewed, text), states


def _stored_texts(db: Session):
    """(table, column, primary key, what it is, text) of every stored text with an encrypted secret."""
    for model, name, what in PLACES:
        table = model.__table__
        column, key = table.c[name], list(table.primary_key.columns)
        for *key_values, text in db.execute(table.select().with_only_columns(*key, column).where(column.like("%enc:%"))).all():
            yield table, column, dict(zip(key, key_values)), what, text


def key_status(db: Session) -> dict[str, Any]:
    """`waiting`: stored secrets that only the previous key reads. `unreadable`: the ones no key of this server reads."""
    states: Counter = Counter()
    unreadable: Counter = Counter()
    for _table, _column, _key, what, text in _stored_texts(db):
        found = _renew(text)[1]
        states.update(found)
        unreadable[what] += found["unreadable"]
    return {
        "replacing": bool(previous_keys()),
        "stored": states.total(),
        "waiting": states["renewed"],
        "unreadable": [{"what": what, "count": n} for what, n in unreadable.items() if n],
    }


def renew_stored_secrets(db: Session) -> dict[str, Any]:
    """Encrypts every stored secret that the previous key reads with the current one. Each is written only if it is still
    what was read, so a change somebody saves meanwhile is kept, and is looked at in the next pass."""
    renewed = 0
    for table, column, key, _what, text in list(_stored_texts(db)):
        new_text, states = _renew(text)
        if not states["renewed"]:
            continue
        values = {column.name: new_text}
        if "updated_at" in table.c:
            values["updated_at"] = table.c.updated_at  # nobody changed the setting
        same = [column == text, *(col == value for col, value in key.items())]
        if db.execute(table.update().where(*same).values(values)).rowcount:
            renewed += states["renewed"]
        db.commit()
    status = key_status(db)
    if renewed:
        logger.info("Encrypted %d stored secret(s) with the new ZELQORA_ENC_KEY", renewed)
        if not status["waiting"]:
            logger.info("Every stored secret uses the new ZELQORA_ENC_KEY: ZELQORA_ENC_KEY_PREVIOUS can be removed")
    for lost in status["unreadable"]:
        logger.warning("%d stored secret(s) can't be read with ZELQORA_ENC_KEY or ZELQORA_ENC_KEY_PREVIOUS: %s", lost["count"], lost["what"])
    return {"renewed": renewed, **status}
