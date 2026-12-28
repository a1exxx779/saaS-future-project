"""Ed25519 signatures on the fixes the server sends to agents.

The server signs each dispatched fix with a private key it reads from ACTION_SIGNING_PRIVATE_KEY, never from the
database, and agents run a fix only with a valid signature from the matching public key (the chart's
actionSigningPublicKey). So a copy of the database is not enough to make an agent change a cluster.

Outside development the server refuses to start without the key. In development, without one, it signs with a key
made at startup and lost at exit: agents then need its public key from /api/v1/system/status after each restart.

The signed message is built the same way in the agent (push_agent.ed25519_action_message). It covers every field the
agent acts on, the hash of the cluster's token (so a fix signed for one cluster is refused by every other), an expiry
and the key id. Change both together.

A dry run (v4 item 19) is signed the same way under its own prefix, `zelqora-dry-run-v1`. An agent checks a fix
against the fix prefix and a dry run against the dry-run prefix, so a dry run's signature can never make any agent
(old ones included) change a cluster, and a fix's signature can't be used to ask for a dry run.

A runbook (v4 item 20) is signed under `zelqora-runbook-v1`, and its dry run under `zelqora-runbook-dry-run-v1`; both
messages also cover every step, so a step can't be added, removed, reordered or changed after signing. Agents before
1.11.0 check every task against the fix prefix and so refuse a runbook.

Generate a key pair with `python -m app.core.action_signing generate`.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import logging
import os
import sys
import time
from functools import lru_cache
from typing import Any, Optional

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.core.secret_policy import is_dev_environment

logger = logging.getLogger("action_signing")

PRIVATE_KEY_ENV = "ACTION_SIGNING_PRIVATE_KEY"
TTL_ENV = "ACTION_SIGNATURE_TTL_SECONDS"
DEFAULT_TTL_SECONDS = 900
MESSAGE_PREFIX = b"zelqora-action-v1\n"
DRY_RUN_MESSAGE_PREFIX = b"zelqora-dry-run-v1\n"
RUNBOOK_MESSAGE_PREFIX = b"zelqora-runbook-v1\n"
RUNBOOK_DRY_RUN_MESSAGE_PREFIX = b"zelqora-runbook-dry-run-v1\n"
_RUNBOOK_PREFIXES = (RUNBOOK_MESSAGE_PREFIX, RUNBOOK_DRY_RUN_MESSAGE_PREFIX)


class ActionSigningConfigError(RuntimeError):
    """ACTION_SIGNING_PRIVATE_KEY is set but is not a base64 Ed25519 private key."""


def public_key_text(public_raw: bytes) -> str:
    return base64.b64encode(public_raw).decode("ascii")


def key_id_for(public_raw: bytes) -> str:
    """A short id for a public key, sent with each signature so an agent with several keys knows which to use."""
    return hashlib.sha256(public_raw).hexdigest()[:16]


@lru_cache(maxsize=4)
def _load_key(raw_value: str) -> tuple[Ed25519PrivateKey, bytes]:
    try:
        seed = base64.b64decode(raw_value.strip(), validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ActionSigningConfigError(f"{PRIVATE_KEY_ENV} is not valid base64") from exc
    if len(seed) != 32:
        raise ActionSigningConfigError(f"{PRIVATE_KEY_ENV} must be 32 bytes (base64), got {len(seed)}")
    key = Ed25519PrivateKey.from_private_bytes(seed)
    public_raw = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return key, public_raw


@lru_cache(maxsize=1)
def _development_key() -> tuple[Ed25519PrivateKey, bytes]:
    key = Ed25519PrivateKey.generate()
    public_raw = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    logger.warning(
        "%s is not set: fixes are signed with a key made for this run only (public key %s). Agents need that key "
        "again after every restart; set %s to keep one.",
        PRIVATE_KEY_ENV,
        public_key_text(public_raw),
        PRIVATE_KEY_ENV,
    )
    return key, public_raw


def _signing_key() -> tuple[Ed25519PrivateKey, bytes]:
    raw_value = os.getenv(PRIVATE_KEY_ENV, "").strip()
    if raw_value:
        return _load_key(raw_value)
    if is_dev_environment():
        return _development_key()
    raise ActionSigningConfigError(
        f"{PRIVATE_KEY_ENV} is not set. Fixes can't be sent to agents without it outside development; generate one "
        "with `python -m app.core.action_signing generate`."
    )


def signing_public_key() -> str:
    """The base64 public key agents check fixes with."""
    return public_key_text(_signing_key()[1])


def signature_ttl_seconds() -> int:
    """How long a signed fix stays valid (ACTION_SIGNATURE_TTL_SECONDS, 60 to 3600, default 900)."""
    try:
        value = int(os.getenv(TTL_ENV, str(DEFAULT_TTL_SECONDS)))
    except ValueError:
        return DEFAULT_TTL_SECONDS
    return min(max(value, 60), 3600)


def check_action_signing_config() -> None:
    """At startup: refuses a malformed key, and a missing one outside development."""
    logger.info("Fixes sent to agents are signed with Ed25519 key %s.", key_id_for(_signing_key()[1]))


def action_message(action: dict[str, Any], token_hash: str, prefix: bytes = MESSAGE_PREFIX) -> bytes:
    """The exact bytes signed for one fix (or, with DRY_RUN_MESSAGE_PREFIX, one dry run of it; with a runbook prefix,
    a runbook, steps included). Defaults match what the agent uses when a field is missing."""
    body = {
        "action_id": str(action.get("action_id") or ""),
        "action_type": str(action.get("action_type") or "restart"),
        "cluster_id": str(action.get("cluster_id") or ""),
        "expires_at": int(action["expires_at"]),
        "key_id": str(action.get("key_id") or ""),
        "namespace": str(action.get("namespace") or "default"),
        "pod_name": str(action.get("pod_name") or ""),
        "target_memory_limit": str(action.get("target_memory_limit") or ""),
        "token_hash": token_hash,
    }
    # Only when set, so agents before 1.16.0 still accept every other fix.
    if action.get("rollback_to"):
        body["rollback_to"] = str(action["rollback_to"])
    if action.get("target_size"):  # agents from 1.20.0
        body["target_size"] = str(action["target_size"])
    if prefix in _RUNBOOK_PREFIXES:
        body["steps"] = list(action.get("runbook_steps") or [])
    return prefix + json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def ed25519_signature_fields(
    action: dict[str, Any], token_hash: str, now: Optional[float] = None, *, dry_run: bool = False
) -> dict[str, Any]:
    """The fields to add to a dispatched fix (or, with `dry_run`, a dry run): expires_at, key_id, signature_ed25519.

    A runbook (action_type "runbook") is signed under the runbook prefixes, its steps included."""
    key, public_raw = _signing_key()
    fields = {
        "expires_at": int(now if now is not None else time.time()) + signature_ttl_seconds(),
        "key_id": key_id_for(public_raw),
    }
    if action.get("action_type") == "runbook":
        prefix = RUNBOOK_DRY_RUN_MESSAGE_PREFIX if dry_run else RUNBOOK_MESSAGE_PREFIX
    else:
        prefix = DRY_RUN_MESSAGE_PREFIX if dry_run else MESSAGE_PREFIX
    signature = key.sign(action_message({**action, **fields}, token_hash, prefix))
    return {**fields, "signature_ed25519": base64.b64encode(signature).decode("ascii")}


def generate_key_pair() -> tuple[str, str]:
    """A new (private, public) pair, both base64 of the raw 32-byte keys."""
    key = Ed25519PrivateKey.generate()
    private_raw = key.private_bytes(
        serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption()
    )
    public_raw = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return base64.b64encode(private_raw).decode("ascii"), public_key_text(public_raw)


def main(argv: list[str]) -> int:
    if argv != ["generate"]:
        print("usage: python -m app.core.action_signing generate", file=sys.stderr)
        return 2
    private_text, public_text = generate_key_pair()
    print(f"{PRIVATE_KEY_ENV}={private_text}")
    print(f"# Public key for agents (chart value actionSigningPublicKey), key id {key_id_for(base64.b64decode(public_text))}:")
    print(public_text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
