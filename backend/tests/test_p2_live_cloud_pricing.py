"""Tests for P2-7: Live AWS (SigV4), Azure Retail, GCP Cloud Billing, and OpenCost pricing lookups for Cost Radar."""

from __future__ import annotations

import json
import uuid
from contextlib import asynccontextmanager

from fastapi.testclient import TestClient

from app.core.security import create_access_token, get_password_hash
from app.db.audit_guard import purge_audit_logs_for_orgs
from app.db.database import SessionLocal
from app.db.models import ClusterDB, OrgSettingDB, UserDB
from app.main import app
from app.services.cloud_pricing_service import _LIVE_RATE_CACHE
from tests.db_cleanup import ensure_orgs


def _seed_user(org_id: str, role: str = "admin") -> tuple[UserDB, str]:
    db = SessionLocal()
    ensure_orgs(db, org_id)
    u_id = f"usr-{uuid.uuid4().hex[:8]}"
    email = f"{u_id}@finops.test"
    try:
        user = UserDB(
            id=u_id,
            email=email,
            hashed_password=get_password_hash("TestPass123!"),
            full_name=f"FinOps {role}",
            org_id=org_id,
            role=role,
            is_active=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        db.expunge(user)
    finally:
        db.close()
    tok = create_access_token({"sub": u_id, "email": email, "org_id": org_id, "role": role})
    return user, tok


def test_live_cloud_pricing_aws_sigv4_azure_gcp_caching_and_secret_hygiene(monkeypatch):
    org_id = f"org-cost-{uuid.uuid4().hex[:8]}"
    _, tok_admin = _seed_user(org_id, role="admin")
    _, tok_viewer = _seed_user(org_id, role="viewer")
    cls_id = f"cls-cost-{uuid.uuid4().hex[:8]}"

    http_call_counter = {"azure": 0, "aws": 0, "gcp": 0}

    class _FakeResp:
        def __init__(self, status_code: int, payload: dict):
            self.status_code = status_code
            self._payload = payload

        def json(self):
            return self._payload

    class _FakeAsyncClient:
        async def get(self, url: str, headers=None):
            if "prices.azure.com/api/retail/prices" in url:
                http_call_counter["azure"] += 1
                return _FakeResp(
                    200,
                    {
                        "Items": [
                            {"productName": "Virtual Machines Dsv5 Series Windows", "skuName": "D4s v5", "retailPrice": 0.376},
                            {"productName": "Virtual Machines Dsv5 Series", "skuName": "D4s v5 Spot", "retailPrice": 0.04},
                            {"productName": "Virtual Machines Dsv5 Series", "skuName": "D4s v5", "retailPrice": 0.192},
                        ]
                    },
                )
            if "cloudbilling.googleapis.com" in url:
                http_call_counter["gcp"] += 1
                # Ensure API key is sent in X-Goog-Api-Key header and NEVER leaked in the URL query string
                assert "gcp-secret-api-key-9999" not in url
                assert (headers or {}).get("X-Goog-Api-Key") == "gcp-secret-api-key-9999"
                return _FakeResp(
                    200,
                    {
                        "skus": [
                            {
                                "description": "N2 Instance Core running in Americas",
                                "category": {"usageType": "OnDemand"},
                                "serviceRegions": ["us-central1"],
                                "pricingInfo": [
                                    {"pricingExpression": {"tieredRates": [{"unitPrice": {"units": "0", "nanos": 31611000}}]}}
                                ],
                            },
                            {
                                "description": "N2 Instance Ram running in Americas",
                                "category": {"usageType": "OnDemand"},
                                "serviceRegions": ["us-central1"],
                                "pricingInfo": [
                                    {"pricingExpression": {"tieredRates": [{"unitPrice": {"units": "0", "nanos": 4237000}}]}}
                                ],
                            },
                        ]
                    },
                )
            return _FakeResp(404, {})

        async def post(self, url: str, content=None, headers=None):
            if "api.pricing.us-east-1.amazonaws.com" in url:
                http_call_counter["aws"] += 1
                auth = (headers or {}).get("Authorization", "")
                assert auth.startswith("AWS4-HMAC-SHA256 Credential=AKIAIOSFODNN7EXAMPLE/")
                assert (headers or {}).get("X-Amz-Target") == "AWSPriceListService.GetProducts"
                aws_product = {
                    "terms": {
                        "OnDemand": {
                            "TERM1": {
                                "priceDimensions": {
                                    "DIM1": {"pricePerUnit": {"USD": "0.1920"}}
                                }
                            }
                        }
                    }
                }
                return _FakeResp(200, {"PriceList": [json.dumps(aws_product)]})
            return _FakeResp(404, {})

    @asynccontextmanager
    async def _fake_pinned_client(url: str, **kwargs):
        yield _FakeAsyncClient()

    monkeypatch.setattr(
        "app.services.cloud_pricing_service.validate_outbound_url",
        lambda u, **kw: u if "169.254.169.254" not in u else (_ for _ in ()).throw(ValueError("blocked metadata IP")),
    )
    monkeypatch.setattr("app.services.cloud_pricing_service.safe_async_http_client", _fake_pinned_client)

    db = SessionLocal()
    prev = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    try:
        telemetry = {
            "namespaces": [
                {
                    "namespace": "analytics",
                    "cpu_request_cores": 8.0,
                    "cpu_usage_cores": 1.0,
                    "memory_request_mb": 16384.0,
                    "memory_usage_mb": 2048.0,
                }
            ]
        }
        db.add(
            ClusterDB(
                id=cls_id,
                org_id=org_id,
                name="aks-analytics-prod",
                provider="Azure AKS",
                raw_telemetry_json=json.dumps(telemetry),
            )
        )
        db.commit()

        with TestClient(app) as client:
            # 1. Default before enabling live pricing -> CLOUD_LIST_RATES, zero outbound HTTP calls
            r_default = client.get("/api/v1/cost-radar", headers={"Authorization": f"Bearer {tok_viewer}"})
            assert r_default.status_code == 200
            assert r_default.json()["pricing_source"] == "CLOUD_LIST_RATES"
            assert http_call_counter == {"azure": 0, "aws": 0, "gcp": 0}

            # 2. Viewer cannot access or update cloud pricing config
            assert client.get("/api/v1/cost-radar/pricing/config", headers={"Authorization": f"Bearer {tok_viewer}"}).status_code == 403

            # 3. SSRF guard blocks metadata IP on opencost_url
            bad = client.put(
                "/api/v1/cost-radar/pricing/config",
                headers={"Authorization": f"Bearer {tok_admin}"},
                json={"opencost_enabled": True, "opencost_url": "http://169.254.169.254"},
            )
            assert bad.status_code == 400

            # 4. Save live AWS + Azure + GCP config (secrets encrypted in DB & masked in response)
            save_res = client.put(
                "/api/v1/cost-radar/pricing/config",
                headers={"Authorization": f"Bearer {tok_admin}"},
                json={
                    "live_pricing_enabled": True,
                    "azure_live_enabled": True,
                    "azure_region": "eastus",
                    "aws_live_enabled": True,
                    "aws_region": "us-east-1",
                    "aws_access_key_id": "AKIAIOSFODNN7EXAMPLE",
                    "aws_secret_access_key": "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
                    "gcp_live_enabled": True,
                    "gcp_region": "us-central1",
                    "gcp_billing_api_key": "gcp-secret-api-key-9999",
                    "opencost_enabled": False,
                    "opencost_url": "https://opencost.acme.io",
                    "opencost_token": "oc-secret-token-1111",
                },
            )
            assert save_res.status_code == 200
            cfg_body = save_res.json()
            assert cfg_body["has_aws_secret_key"] is True
            assert "EXAMPLEKEY" not in cfg_body["masked_aws_secret_key"]
            assert "gcp-secret-api-key-9999" not in cfg_body["masked_gcp_billing_api_key"]

            raw_row = db.query(OrgSettingDB).filter(OrgSettingDB.org_id == org_id, OrgSettingDB.key == "cloud_pricing_config").first()
            assert raw_row is not None
            assert "EXAMPLEKEY" not in raw_row.value_json
            assert "gcp-secret-api-key-9999" not in raw_row.value_json

            # 5. Live Cost Radar lookup fetches Azure, AWS, and GCP rates & populates rate_catalog
            live_res = client.get("/api/v1/cost-radar", headers={"Authorization": f"Bearer {tok_viewer}"})
            assert live_res.status_code == 200
            live_body = live_res.json()
            assert live_body["pricing_source"] == "LIVE_CLOUD_PRICING_API"
            assert live_body["rate_catalog"]["aks"]["source"] == "LIVE_API"
            assert live_body["rate_catalog"]["aws"]["source"] == "LIVE_API"
            assert live_body["rate_catalog"]["gke"]["source"] == "LIVE_API"
            assert live_body["rate_catalog"]["aks"]["cpu_core_usd"] == 26.28
            assert live_body["rate_catalog"]["gke"]["cpu_core_usd"] == 23.08
            assert http_call_counter == {"azure": 1, "aws": 1, "gcp": 1}

            # 6. Second call hits the 6h TTL cache (zero extra HTTP calls)
            cached_res = client.get("/api/v1/cost-radar", headers={"Authorization": f"Bearer {tok_viewer}"})
            assert cached_res.status_code == 200
            assert http_call_counter == {"azure": 1, "aws": 1, "gcp": 1}

            # 7. Explicit POST /cost-radar/pricing/refresh bypasses cache and re-fetches
            ref_res = client.post("/api/v1/cost-radar/pricing/refresh", headers={"Authorization": f"Bearer {tok_admin}"})
            assert ref_res.status_code == 200
            assert http_call_counter == {"azure": 2, "aws": 2, "gcp": 2}

            # 8. Changing AWS Access Key ID or OpenCost netloc with masked secret clears stored secrets
            rot_res = client.put(
                "/api/v1/cost-radar/pricing/config",
                headers={"Authorization": f"Bearer {tok_admin}"},
                json={
                    "live_pricing_enabled": True,
                    "aws_access_key_id": "AKIA_DIFFERENT_KEY_ID",
                    "aws_secret_access_key": cfg_body["masked_aws_secret_key"],
                    "opencost_url": "https://other-opencost.evil.io",
                    "opencost_token": cfg_body["masked_opencost_token"],
                },
            )
            assert rot_res.status_code == 200
            assert rot_res.json()["has_aws_secret_key"] is False
            assert rot_res.json()["has_opencost_token"] is False
            # Partial PUT preserves previously enabled provider flags that were omitted from the request body
            assert rot_res.json()["aws_live_enabled"] is True
            assert rot_res.json()["gcp_live_enabled"] is True
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(prev)
        for k in [k for k in list(_LIVE_RATE_CACHE.keys()) if k[0] == org_id]:
            _LIVE_RATE_CACHE.pop(k, None)
        db.query(ClusterDB).filter(ClusterDB.id == cls_id).delete()
        db.query(OrgSettingDB).filter(OrgSettingDB.org_id == org_id).delete()
        purge_audit_logs_for_orgs(db, [org_id], reason="test cleanup")
        db.query(UserDB).filter(UserDB.org_id == org_id).delete()
        db.commit()
        db.close()
