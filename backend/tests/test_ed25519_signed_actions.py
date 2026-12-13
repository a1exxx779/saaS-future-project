"""Ed25519-signed fixes (carried over from #48): the server signs with a key outside the database, and agents run
only fixes that carry a valid, unexpired, unused signature for their own cluster (part A). Part B removed the older
HMAC signature, keyed on the cluster token's hash that the database holds: agents now run nothing without Ed25519."""

import base64
import hashlib
import hmac
import os
import time
from unittest.mock import patch

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from app.agent import push_agent
from app.agent.push_agent import (
    NO_PUBLIC_KEY,
    REPLAYED_ACTION,
    ed25519_action_message,
    ed25519_verify,
    execute_and_verify_remediation,
    load_action_public_keys,
    verify_action_ed25519,
)
from app.core import action_signing
from app.core.action_signing import (
    ActionSigningConfigError,
    action_message,
    check_action_signing_config,
    ed25519_signature_fields,
    generate_key_pair,
    key_id_for,
    signature_ttl_seconds,
    signing_public_key,
)
from app.db.database import SessionLocal
from app.db.models import ClusterDB, ClusterTokenDB, RemediationActionDB
from app.main import app
from tests.agent_fakes import FakeCluster
from tests.test_arch_and_audit_completion import _cleanup_cluster

TOKEN = "tok_ed25519_secret_123456"
TOKEN_HASH = hashlib.sha256(TOKEN.encode()).hexdigest()
ED_L = 2**252 + 27742317777372353535851937790883648493


def _raw_public(key: Ed25519PrivateKey) -> bytes:
    return key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


@pytest.fixture
def server_key(monkeypatch):
    """A fresh server key pair; the private key in the environment as the server reads it."""
    private_text, public_text = generate_key_pair()
    monkeypatch.setenv("ACTION_SIGNING_PRIVATE_KEY", private_text)
    monkeypatch.delenv("ACTION_SIGNATURE_TTL_SECONDS", raising=False)
    return public_text


@pytest.fixture(autouse=True)
def _fresh_replay_memory():
    push_agent._SEEN_ACTIONS.clear()
    yield
    push_agent._SEEN_ACTIONS.clear()


def _signed_action(**overrides) -> dict:
    action = {
        "action_id": "act-ed-1",
        "cluster_id": "cluster-ed",
        "action_type": "restart",
        "pod_name": "checkout-1",
        "namespace": "default",
        "target_memory_limit": None,
        **overrides,
    }
    action.update(ed25519_signature_fields(action, TOKEN_HASH))
    return action


# --- The agent's built-in Ed25519 check ----------------------------------------------------------------------------

# RFC 8032, section 7.1, TEST 1 to 3: (secret key, public key, message, signature).
RFC8032_VECTORS = [
    (
        "9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60",
        "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a",
        "",
        "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b",
    ),
    (
        "4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb",
        "3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c",
        "72",
        "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00",
    ),
    (
        "c5aa8df43f9f837bedb7442f31dcb7b166d38535076f094b85ce3a2e0b4458f7",
        "fc51cd8e6218a1a38da47ed00230f0580816ed13ba3303ac5deb911548908025",
        "af82",
        "6291d657deec24024827e69c3abe01a30ce548a284743a445e3680d7db5ac3ac18ff9b538d16f290ae67f760984dc6594a7c15e9716ed28dc027beceea1ec40a",
    ),
]


@pytest.mark.parametrize("secret, public, message, signature", RFC8032_VECTORS)
def test_rfc8032_vectors_verify(secret, public, message, signature):
    key = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(secret))
    # The vectors are right: OpenSSL derives the same public key and signature from the secret.
    assert _raw_public(key).hex() == public
    assert key.sign(bytes.fromhex(message)).hex() == signature
    assert ed25519_verify(bytes.fromhex(public), bytes.fromhex(message), bytes.fromhex(signature)) is True
    assert ed25519_verify(bytes.fromhex(public), bytes.fromhex(message) + b"x", bytes.fromhex(signature)) is False


def test_matches_openssl_on_random_keys_and_tampering():
    for i in range(40):
        key = Ed25519PrivateKey.generate()
        public = _raw_public(key)
        message = os.urandom(i * 7)
        signature = key.sign(message)
        assert ed25519_verify(public, message, signature) is True
        flipped = bytearray(signature)
        flipped[i % 64] ^= 1 << (i % 8)
        assert ed25519_verify(public, message, bytes(flipped)) is False
        assert ed25519_verify(public, message + b"!", signature) is False
        assert ed25519_verify(_raw_public(Ed25519PrivateKey.generate()), message, signature) is False


def test_rejects_malleable_s_and_bad_encodings():
    key = Ed25519PrivateKey.generate()
    public = _raw_public(key)
    message = b"zelqora"
    signature = key.sign(message)
    # S + L verifies with the same arithmetic, so a lax checker would accept a second signature for the same message.
    s = int.from_bytes(signature[32:], "little")
    malleable = signature[:32] + (s + ED_L).to_bytes(32, "little")
    assert ed25519_verify(public, message, malleable) is False
    assert ed25519_verify(public, message, signature[:63]) is False
    assert ed25519_verify(public[:31], message, signature) is False
    # y >= p is not a canonical point encoding.
    assert ed25519_verify(b"\xff" * 31 + b"\x7f", message, signature) is False


def test_server_and_agent_build_the_same_message(server_key):
    action = _signed_action(target_memory_limit="512Mi")
    assert ed25519_action_message(action, TOKEN_HASH) == action_message(action, TOKEN_HASH)
    # Missing fields mean what the agent does without them, so dropping one can't redirect a signed fix.
    bare = {"action_id": "a", "expires_at": 1}
    message = ed25519_action_message(bare, TOKEN_HASH)
    assert message == action_message(bare, TOKEN_HASH)
    assert b'"namespace":"default"' in message and b'"action_type":"restart"' in message


# --- The server's signing key ---------------------------------------------------------------------------------------


def test_without_a_key_outside_development_nothing_is_signed(monkeypatch):
    monkeypatch.delenv("ACTION_SIGNING_PRIVATE_KEY", raising=False)
    monkeypatch.setenv("ENVIRONMENT", "production")
    with pytest.raises(ActionSigningConfigError):
        check_action_signing_config()
    with pytest.raises(ActionSigningConfigError):
        ed25519_signature_fields({"action_id": "a"}, TOKEN_HASH)


def test_without_a_key_development_signs_with_a_key_for_this_run(monkeypatch, caplog):
    monkeypatch.delenv("ACTION_SIGNING_PRIVATE_KEY", raising=False)
    monkeypatch.setenv("ENVIRONMENT", "development")
    action_signing._development_key.cache_clear()
    try:
        with caplog.at_level("WARNING", logger="action_signing"):
            public_text = signing_public_key()
        assert public_text in caplog.text  # said once, so a developer can give it to a local agent
        assert signing_public_key() == public_text  # the same key for the whole run
        keys = load_action_public_keys(public_text)
        assert verify_action_ed25519(_signed_action(), TOKEN, keys) is None
    finally:
        action_signing._development_key.cache_clear()


def test_signature_fields_and_expiry(server_key):
    fields = ed25519_signature_fields({"action_id": "a"}, TOKEN_HASH, now=1_000_000)
    assert fields["expires_at"] == 1_000_000 + 900
    assert fields["key_id"] == key_id_for(base64.b64decode(server_key))
    assert signing_public_key() == server_key
    assert len(base64.b64decode(fields["signature_ed25519"])) == 64


@pytest.mark.parametrize("raw, expected", [("30", 60), ("7200", 3600), ("120", 120), ("soon", 900)])
def test_ttl_is_clamped(monkeypatch, raw, expected):
    monkeypatch.setenv("ACTION_SIGNATURE_TTL_SECONDS", raw)
    assert signature_ttl_seconds() == expected


@pytest.mark.parametrize("bad", ["not base64!", base64.b64encode(b"short").decode()])
def test_malformed_key_stops_startup(monkeypatch, bad):
    monkeypatch.setenv("ACTION_SIGNING_PRIVATE_KEY", bad)
    with pytest.raises(ActionSigningConfigError):
        check_action_signing_config()


def test_a_valid_key_passes_the_startup_check(server_key, monkeypatch, caplog):
    monkeypatch.setenv("ENVIRONMENT", "production")
    with caplog.at_level("INFO", logger="action_signing"):
        check_action_signing_config()
    assert key_id_for(base64.b64decode(server_key)) in caplog.text


def test_generate_prints_a_working_pair(capsys):
    assert action_signing.main(["generate"]) == 0
    lines = capsys.readouterr().out.splitlines()
    private_text = lines[0].split("=", 1)[1]
    public_text = lines[-1]
    key = Ed25519PrivateKey.from_private_bytes(base64.b64decode(private_text))
    assert base64.b64encode(_raw_public(key)).decode() == public_text
    assert action_signing.main([]) == 2


def test_system_status_publishes_the_public_key(server_key):
    resp = TestClient(app).get("/api/v1/system/status")
    assert resp.status_code == 200
    assert resp.json()["action_signing_public_key"] == server_key


# --- The agent's decision -------------------------------------------------------------------------------------------


def test_agent_accepts_a_valid_fix_once(server_key):
    keys = load_action_public_keys(server_key)
    action = _signed_action()
    assert verify_action_ed25519(action, TOKEN, keys) is None
    assert verify_action_ed25519(action, TOKEN, keys) == REPLAYED_ACTION


@pytest.mark.parametrize(
    "change",
    [
        {"pod_name": "evil-pod"},
        {"namespace": "kube-system"},
        {"action_type": "rollback"},
        {"target_memory_limit": "64Gi"},
        {"cluster_id": "another-cluster"},
        {"expires_at": 9_999_999_999},
    ],
)
def test_agent_refuses_a_changed_field(server_key, change):
    keys = load_action_public_keys(server_key)
    assert verify_action_ed25519({**_signed_action(), **change}, TOKEN, keys) == "the Ed25519 signature does not match the fix"


def test_agent_refuses_a_fix_for_another_cluster(server_key):
    """Signed for one cluster's token, it is refused by an agent with any other token."""
    keys = load_action_public_keys(server_key)
    assert verify_action_ed25519(_signed_action(), "tok_of_another_cluster", keys) == "the Ed25519 signature does not match the fix"


def test_agent_refuses_unknown_key_missing_signature_and_expiry(server_key):
    keys = load_action_public_keys(server_key)
    other_keys = load_action_public_keys(generate_key_pair()[1])
    action = _signed_action()
    assert "key this agent trusts" in verify_action_ed25519(action, TOKEN, other_keys)
    unsigned = {k: v for k, v in action.items() if k != "signature_ed25519"}
    assert verify_action_ed25519(unsigned, TOKEN, keys) == "the fix has no valid Ed25519 signature"
    assert verify_action_ed25519(action, "", keys) == "the agent has no cluster token"
    late = action["expires_at"] + push_agent.ED25519_CLOCK_SKEW_SECONDS + 1
    assert verify_action_ed25519(action, TOKEN, keys, now=late) == "the fix's signature has expired"
    # Within the allowed clock skew it still counts.
    assert verify_action_ed25519(action, TOKEN, keys, now=late - 1) is None


def test_agent_accepts_several_keys_for_rotation(server_key):
    keys = load_action_public_keys(f"{generate_key_pair()[1]}, {server_key}")
    assert len(keys) == 2
    assert verify_action_ed25519(_signed_action(), TOKEN, keys) is None


@pytest.mark.parametrize("bad", ["not base64!", base64.b64encode(b"\x01" * 31).decode(), base64.b64encode(b"\xff" * 31 + b"\x7f").decode()])
def test_agent_rejects_a_malformed_public_key(bad):
    with pytest.raises(ValueError):
        load_action_public_keys(bad)
    assert load_action_public_keys("") == {}


def test_agent_with_a_malformed_key_does_not_start(monkeypatch):
    monkeypatch.setenv("ACTION_SIGNING_PUBLIC_KEYS", "typo")
    monkeypatch.setattr("sys.argv", ["agent.py", "--url", "https://zelqora.example", "--token", TOKEN])
    with pytest.raises(SystemExit) as exc:
        push_agent.main()
    assert exc.value.code == 1


def _old_hmac(task: dict) -> str:
    """The signature agents before 1.7.0 accepted, keyed on the token hash the server's database holds."""
    msg = ":".join(
        str(task.get(k) or d)
        for k, d in (("action_id", ""), ("action_type", "restart"), ("namespace", "default"), ("pod_name", ""), ("target_memory_limit", ""))
    )
    return hmac.new(TOKEN_HASH.encode(), msg.encode(), hashlib.sha256).hexdigest()


def test_execute_requires_ed25519_and_refuses_the_old_hmac(server_key, monkeypatch):
    monkeypatch.setenv("ACTION_SIGNING_PUBLIC_KEYS", server_key)
    action = _signed_action()
    # A valid HMAC is what anyone with a copy of the database can make: it no longer runs a fix.
    hmac_only = {k: v for k, v in action.items() if k not in ("signature_ed25519", "key_id", "expires_at")}
    hmac_only["signature"] = _old_hmac(hmac_only)
    with patch("app.agent.push_agent.subprocess.run") as kubectl, patch("app.agent.push_agent._post_remediation_ack") as ack:
        refused = execute_and_verify_remediation(hmac_only, cluster_name="c", target_push_url="https://x", token=TOKEN)
    assert refused["status"] == "FAILED" and "Security Guard" in refused["stderr"]
    assert not kubectl.called
    assert ack.called

    cluster = FakeCluster()
    cluster.workload("checkout", ns="default", pod_name="checkout-1")
    with patch("app.agent.push_agent.subprocess.run", cluster), patch("app.agent.push_agent._post_remediation_ack"):
        ok = execute_and_verify_remediation(action, cluster_name="c", target_push_url=None, token=TOKEN)
    assert ok["status"] == "COMPLETED"
    assert cluster.ran("rollout restart deployment/checkout -n default")

    # A replayed copy is refused and reports nothing, so it can't overwrite the real fix's result.
    with patch("app.agent.push_agent.subprocess.run") as kubectl, patch("app.agent.push_agent._post_remediation_ack") as ack:
        replayed = execute_and_verify_remediation(action, cluster_name="c", target_push_url="https://x", token=TOKEN)
    assert replayed["status"] == "FAILED" and REPLAYED_ACTION in replayed["stderr"]
    assert not kubectl.called
    assert not ack.called


def test_agent_without_a_public_key_runs_no_fixes(server_key, monkeypatch):
    monkeypatch.delenv("ACTION_SIGNING_PUBLIC_KEYS", raising=False)
    task = _signed_action()
    task["signature"] = _old_hmac(task)
    with patch("app.agent.push_agent.subprocess.run") as kubectl, patch("app.agent.push_agent._post_remediation_ack") as ack:
        refused = execute_and_verify_remediation(task, cluster_name="c", target_push_url="https://x", token=TOKEN)
    assert refused["status"] == "FAILED" and NO_PUBLIC_KEY in refused["stderr"]
    assert not kubectl.called
    assert ack.called  # the user sees why the fix didn't run


def test_agent_without_a_public_key_starts_and_says_it_runs_no_fixes(monkeypatch, caplog):
    monkeypatch.delenv("ACTION_SIGNING_PUBLIC_KEYS", raising=False)
    monkeypatch.setattr("sys.argv", ["agent.py", "--url", "https://zelqora.example", "--token", TOKEN])
    monkeypatch.setattr(push_agent, "collect_cluster_telemetry", lambda name: (_ for _ in ()).throw(KeyboardInterrupt()))
    with caplog.at_level("WARNING"):
        push_agent.main()
    assert "runs no fixes" in caplog.text


# --- End to end: dispatched by the server, checked by the agent ----------------------------------------------------


def test_dispatched_fix_carries_only_the_ed25519_signature(server_key):
    client = TestClient(app)
    db = SessionLocal()
    c_id = "cluster-ed25519-test"
    try:
        _cleanup_cluster(db, c_id)
        db.add(ClusterDB(id=c_id, name="ed-cluster", org_id="org-default"))
        db.add(ClusterTokenDB(cluster_id=c_id, token_hash=TOKEN_HASH, token_prefix=TOKEN[:8], is_revoked=False))
        db.add(
            RemediationActionDB(
                id="act-ed25519-1",
                cluster_id=c_id,
                org_id="org-default",
                action_type="restart",
                pod_name="checkout-1",
                namespace="default",
                status="PENDING",
            )
        )
        db.commit()
        before = int(time.time())
        resp = client.post(
            "/api/v1/telemetry/push",
            headers={"X-Zelqora-Agent-Token": TOKEN},
            json={
                "cluster_id": c_id,
                "cluster_name": "ed-cluster",
                "agent_version": "1.6.0",
                "overall_status": "Healthy",
                "total_nodes": 1,
                "ready_nodes": 1,
                "total_pods": 1,
                "problematic_pods_count": 0,
                "issues": [],
            },
        )
        assert resp.status_code == 200
        (task,) = resp.json()["pending_actions"]
        assert "signature" not in task  # no HMAC: a copy of the database can't make one the agent accepts
        assert before + 900 <= task["expires_at"] <= int(time.time()) + 900
        assert verify_action_ed25519(task, TOKEN, load_action_public_keys(server_key)) is None
    finally:
        _cleanup_cluster(db, c_id)
        db.close()
