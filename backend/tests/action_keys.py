"""The Ed25519 key pair every test uses to sign fixes, and a helper that signs a fix the way the server does.

conftest.py installs the pair as ACTION_SIGNING_PRIVATE_KEY (the server) and ACTION_SIGNING_PUBLIC_KEYS (the
agent) before the app is imported, replacing any key set on the developer's machine. The seed is fixed and public:
it signs nothing outside the tests.
"""

from __future__ import annotations

import base64
import hashlib

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

_SEED = hashlib.sha256(b"zelqora-tests-action-signing-key").digest()
TEST_PRIVATE_KEY = base64.b64encode(_SEED).decode("ascii")
TEST_PUBLIC_KEY = base64.b64encode(
    Ed25519PrivateKey.from_private_bytes(_SEED)
    .public_key()
    .public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
).decode("ascii")

# The cluster token agent tests run with, unless a test passes its own.
AGENT_TOKEN = "tok_agent_tests_123456"


def signed(task: dict, token: str = AGENT_TOKEN) -> dict:
    """`task` with the Ed25519 signature the server would send to the agent holding `token`."""
    from app.core.action_signing import ed25519_signature_fields

    token_hash = hashlib.sha256(token.strip().encode("utf-8")).hexdigest()
    return {**task, **ed25519_signature_fields(task, token_hash)}
