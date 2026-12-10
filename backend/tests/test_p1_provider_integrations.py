import hashlib
import hmac
import json
import time
import uuid
from urllib.parse import urlencode

import pytest
from fastapi.testclient import TestClient

from app.core.security import create_access_token, get_password_hash
from app.db.database import SessionLocal
from app.db.models import ClusterDB, RemediationActionDB, UserDB
from app.main import app
from tests.db_cleanup import ensure_orgs


@pytest.fixture(autouse=True)
def clear_auth_overrides():
    prev = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    try:
        yield
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(prev)


def _seed_org_admin(org_id: str, role: str = "admin") -> str:
    user_id = f"usr-{uuid.uuid4().hex[:10]}"
    email = f"intg-{uuid.uuid4().hex[:8]}@zelqora.dev"
    db = SessionLocal()
    ensure_orgs(db, org_id)
    try:
        db.add(
            UserDB(
                id=user_id,
                email=email,
                hashed_password=get_password_hash("StrongPass123!"),
                org_id=org_id,
                role=role,
            )
        )
        db.commit()
    finally:
        db.close()
    return create_access_token({"sub": user_id, "email": email, "org_id": org_id, "role": role})


def _slack_sig(secret: str, ts: str, body: bytes) -> str:
    base = f"v0:{ts}:".encode("utf-8") + body
    return "v0=" + hmac.new(secret.encode("utf-8"), base, hashlib.sha256).hexdigest()


def test_integration_config_rbac_and_lifecycle():
    org_id = f"org-{uuid.uuid4().hex[:8]}"
    admin_tok = _seed_org_admin(org_id, role="admin")
    op_tok = _seed_org_admin(org_id, role="operator")

    with TestClient(app) as client:
        # Operator cannot create integration configs
        res_forbidden = client.post(
            "/api/v1/integrations/configs",
            headers={"Authorization": f"Bearer {op_tok}"},
            json={"provider": "slack", "name": "Ops Slack", "signing_secret": "sec-123"},
        )
        assert res_forbidden.status_code == 403

        # Admin creates config
        res_create = client.post(
            "/api/v1/integrations/configs",
            headers={"Authorization": f"Bearer {admin_tok}"},
            json={"provider": "slack", "name": "Ops Slack", "signing_secret": "sec-123"},
        )
        assert res_create.status_code == 200
        cfg = res_create.json()
        assert cfg["webhook_token"].startswith("zq_int_")
        assert cfg["has_signing_secret"] is True

        # List masks secret and token
        res_list = client.get("/api/v1/integrations/configs", headers={"Authorization": f"Bearer {admin_tok}"})
        assert res_list.status_code == 200
        listed = [c for c in res_list.json()["configs"] if c["id"] == cfg["id"]]
        assert listed and "webhook_token" not in listed[0] and "signing_secret" not in listed[0]

        # Revoke config
        res_del = client.delete(
            f"/api/v1/integrations/configs/{cfg['id']}",
            headers={"Authorization": f"Bearer {admin_tok}"},
        )
        assert res_del.status_code == 200
        assert res_del.json()["is_active"] is False


def test_slack_form_urlencoded_and_slash_command_with_hmac_signature():
    org_id = f"org-{uuid.uuid4().hex[:8]}"
    admin_tok = _seed_org_admin(org_id, role="admin")
    slack_secret = "slack_signing_secret_test_abc"

    db = SessionLocal()
    c_id = f"cls-{uuid.uuid4().hex[:8]}"
    act1_id = f"rem-{uuid.uuid4().hex[:8]}"
    act2_id = f"rem-{uuid.uuid4().hex[:8]}"
    try:
        db.add(ClusterDB(id=c_id, name="slack-prod", org_id=org_id, connection_mode="agent-push"))
        db.add(
            RemediationActionDB(
                id=act1_id,
                cluster_id=c_id,
                org_id=org_id,
                pod_name="api-pod-1",
                namespace="prod",
                action_type="ROLLING_RESTART",
                status="PENDING_APPROVAL",
            )
        )
        db.add(
            RemediationActionDB(
                id=act2_id,
                cluster_id=c_id,
                org_id=org_id,
                pod_name="api-pod-2",
                namespace="prod",
                action_type="ROLLING_RESTART",
                status="PENDING_APPROVAL",
            )
        )
        db.commit()
    finally:
        db.close()

    with TestClient(app) as client:
        # Unauthenticated webhook must fail with 401
        assert client.post("/api/v1/integrations/slack/actions", json={"action_id": act1_id, "decision": "approve"}).status_code == 401

        cfg = client.post(
            "/api/v1/integrations/configs",
            headers={"Authorization": f"Bearer {admin_tok}"},
            json={"provider": "slack", "name": "Prod Slack App", "signing_secret": slack_secret},
        ).json()
        intg_tok = cfg["webhook_token"]

        # 1. Native Slack form-urlencoded interactive payload
        slack_payload = json.dumps(
            {
                "type": "block_actions",
                "user": {"username": "oncall.jane"},
                "actions": [{"value": f"approve:{act1_id}"}],
            }
        )
        raw_form = urlencode({"payload": slack_payload}).encode("utf-8")
        ts = str(int(time.time()))

        # Bad signature rejected
        bad_res = client.post(
            "/api/v1/integrations/slack/actions",
            content=raw_form,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "X-Zelqora-Integration-Token": intg_tok,
                "X-Slack-Request-Timestamp": ts,
                "X-Slack-Signature": "v0=deadbeef",
            },
        )
        assert bad_res.status_code == 401

        # Stale timestamp (>300s) rejected
        stale_ts = str(int(time.time()) - 600)
        stale_res = client.post(
            "/api/v1/integrations/slack/actions",
            content=raw_form,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "X-Zelqora-Integration-Token": intg_tok,
                "X-Slack-Request-Timestamp": stale_ts,
                "X-Slack-Signature": _slack_sig(slack_secret, stale_ts, raw_form),
            },
        )
        assert stale_res.status_code == 401

        # Valid signed form request succeeds
        ok_res = client.post(
            "/api/v1/integrations/slack/actions",
            content=raw_form,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "X-Zelqora-Integration-Token": intg_tok,
                "X-Slack-Request-Timestamp": ts,
                "X-Slack-Signature": _slack_sig(slack_secret, ts, raw_form),
            },
        )
        assert ok_res.status_code == 200, ok_res.text
        assert ok_res.json()["next_status"] == "PENDING"
        assert "oncall.jane" in ok_res.json()["approved_by"]

        # 2. Native Slack slash command (/zelqora reject <act2_id>)
        cmd_form = urlencode({"command": "/zelqora", "text": f"reject {act2_id}", "user_name": "sre.bob"}).encode("utf-8")
        cmd_res = client.post(
            "/api/v1/integrations/slack/commands",
            content=cmd_form,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "X-Zelqora-Integration-Token": intg_tok,
                "X-Slack-Request-Timestamp": ts,
                "X-Slack-Signature": _slack_sig(slack_secret, ts, cmd_form),
            },
        )
        assert cmd_res.status_code == 200
        assert cmd_res.json()["response_type"] == "in_channel"
        assert cmd_res.json()["next_status"] == "REJECTED"


def test_pagerduty_and_opsgenie_webhook_signatures_and_revocation():
    org_id = f"org-{uuid.uuid4().hex[:8]}"
    admin_tok = _seed_org_admin(org_id, role="admin")
    c_id = f"cls-{uuid.uuid4().hex[:8]}"
    db = SessionLocal()
    try:
        db.add(ClusterDB(id=c_id, name="pd-og-cluster", org_id=org_id))
        db.commit()
    finally:
        db.close()

    with TestClient(app) as client:
        pd_cfg = client.post(
            "/api/v1/integrations/configs",
            headers={"Authorization": f"Bearer {admin_tok}"},
            json={"provider": "pagerduty", "name": "PD Prod", "signing_secret": "pd_secret_xyz"},
        ).json()
        og_cfg = client.post(
            "/api/v1/integrations/configs",
            headers={"Authorization": f"Bearer {admin_tok}"},
            json={"provider": "opsgenie", "name": "OG Prod", "signing_secret": "og_secret_xyz"},
        ).json()

        pd_body = json.dumps(
            {
                "event_action": "trigger",
                "cluster_id": c_id,
                "payload": {"summary": "PD alert", "severity": "critical", "custom_details": {"pod": "pd-pod-1"}},
            }
        ).encode("utf-8")
        pd_sig = "v1=" + hmac.new(b"pd_secret_xyz", pd_body, hashlib.sha256).hexdigest()

        # Bad PD signature -> 401
        assert (
            client.post(
                "/api/v1/integrations/pagerduty/webhook",
                content=pd_body,
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {pd_cfg['webhook_token']}",
                    "X-PagerDuty-Signature": "v1=bad",
                },
            ).status_code
            == 401
        )

        # Valid PD signature -> 200
        pd_ok = client.post(
            "/api/v1/integrations/pagerduty/webhook",
            content=pd_body,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {pd_cfg['webhook_token']}",
                "X-PagerDuty-Signature": pd_sig,
            },
        )
        assert pd_ok.status_code == 200, pd_ok.text
        assert len(pd_ok.json()["created_incidents"]) == 1

        og_body = json.dumps(
            {
                "action": "Create",
                "cluster_id": c_id,
                "alert": {"message": "OG alert", "priority": "P1", "details": {"pod": "og-pod-1"}},
            }
        ).encode("utf-8")
        og_sig = hmac.new(b"og_secret_xyz", og_body, hashlib.sha256).hexdigest()

        og_ok = client.post(
            "/api/v1/integrations/opsgenie/webhook",
            content=og_body,
            headers={
                "Content-Type": "application/json",
                "X-Zelqora-Integration-Token": og_cfg["webhook_token"],
                "X-Opsgenie-Signature": og_sig,
            },
        )
        assert og_ok.status_code == 200
        assert len(og_ok.json()["created_incidents"]) == 1

        # Revoking PD token blocks further calls
        client.delete(
            f"/api/v1/integrations/configs/{pd_cfg['id']}",
            headers={"Authorization": f"Bearer {admin_tok}"},
        )
        assert (
            client.post(
                "/api/v1/integrations/pagerduty/webhook",
                content=pd_body,
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {pd_cfg['webhook_token']}",
                    "X-PagerDuty-Signature": pd_sig,
                },
            ).status_code
            == 401
        )


def test_slack_query_integration_id_without_custom_headers_and_422_validation():
    org_id = f"org-{uuid.uuid4().hex[:8]}"
    admin_tok = _seed_org_admin(org_id, role="admin")
    slack_secret = "slack_secret_query_id_only"
    c_id = f"cls-{uuid.uuid4().hex[:8]}"
    act_id = f"rem-{uuid.uuid4().hex[:8]}"

    db = SessionLocal()
    try:
        db.add(ClusterDB(id=c_id, name="slack-qid", org_id=org_id, connection_mode="agent-push"))
        db.add(
            RemediationActionDB(
                id=act_id,
                cluster_id=c_id,
                org_id=org_id,
                pod_name="web-1",
                namespace="default",
                action_type="ROLLING_RESTART",
                status="PENDING_APPROVAL",
            )
        )
        db.commit()
    finally:
        db.close()

    with TestClient(app) as client:
        cfg = client.post(
            "/api/v1/integrations/configs",
            headers={"Authorization": f"Bearer {admin_tok}"},
            json={"provider": "slack", "name": "Slack Native URL", "signing_secret": slack_secret},
        ).json()

        # Real Slack slash command using ?integration_id=<id> and NO custom headers
        ts = str(int(time.time()))
        cmd_form = urlencode({"command": "/zelqora", "text": f"approve {act_id}", "user_name": "native.slack"}).encode("utf-8")
        res = client.post(
            f"/api/v1/integrations/slack/commands?integration_id={cfg['id']}",
            content=cmd_form,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "X-Slack-Request-Timestamp": ts,
                "X-Slack-Signature": _slack_sig(slack_secret, ts, cmd_form),
            },
        )
        assert res.status_code == 200
        assert res.json()["next_status"] == "PENDING"

        # Malformed JSON body missing required fields returns 422 instead of 500
        bad_json = json.dumps({"decision": "approve"}).encode("utf-8")
        res_422 = client.post(
            f"/api/v1/integrations/slack/actions?integration_id={cfg['id']}",
            content=bad_json,
            headers={
                "Content-Type": "application/json",
                "X-Slack-Request-Timestamp": ts,
                "X-Slack-Signature": _slack_sig(slack_secret, ts, bad_json),
            },
        )
        assert res_422.status_code == 422
