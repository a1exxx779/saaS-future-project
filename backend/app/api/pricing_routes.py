"""Thin HTTP router for Cost Radar live Cloud Pricing API configuration and rate refresh."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.rbac import require_role
from app.db.database import get_db
from app.db.models import UserDB
from app.services.audit import get_client_ip
from app.services.cheaper_requests import propose_lower_request
from app.services.cloud_pricing_service import (
    get_org_cloud_pricing_config_masked,
    get_org_cost_radar_report_service,
    save_org_cloud_pricing_config,
)
from app.services.remediation_service import fire_and_forget_broadcast

router = APIRouter()


class LowerRequest(BaseModel):
    """Which app. How much it should ask for is never taken from the browser: the cluster's last report says it."""

    cluster_id: str = Field(max_length=128)
    namespace: str = Field(max_length=253)
    kind: str = Field(max_length=32)
    name: str = Field(max_length=253)
    container: str = Field(max_length=63)


class CloudPricingConfigUpdate(BaseModel):
    live_pricing_enabled: Optional[bool] = None
    azure_live_enabled: Optional[bool] = None
    azure_region: Optional[str] = None
    aws_live_enabled: Optional[bool] = None
    aws_region: Optional[str] = None
    aws_access_key_id: Optional[str] = None
    aws_secret_access_key: Optional[str] = None
    gcp_live_enabled: Optional[bool] = None
    gcp_region: Optional[str] = None
    gcp_billing_api_key: Optional[str] = None
    opencost_enabled: Optional[bool] = None
    opencost_url: Optional[str] = None
    opencost_token: Optional[str] = None


@router.get("/cost-radar/pricing/config")
def get_cloud_pricing_config(
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("admin")),
):
    """Returns tenant-scoped live cloud pricing API settings with secrets masked (admin only)."""
    return get_org_cloud_pricing_config_masked(db, user.org_id)


@router.put("/cost-radar/pricing/config")
def update_cloud_pricing_config(
    body: CloudPricingConfigUpdate,
    request: Request,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("admin")),
):
    """Updates tenant-scoped live cloud pricing API settings (admin only)."""
    return save_org_cloud_pricing_config(
        db,
        org_id=user.org_id,
        payload=body.model_dump(exclude_none=True),
        actor=user,
        client_ip=get_client_ip(request),
    )


@router.post("/cost-radar/pricing/refresh")
async def refresh_live_cloud_pricing(
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("operator", every_cluster=True)),  # the report is about every cluster they see
):
    """Forces an immediate live cloud pricing refresh and returns the updated Cost Radar report."""
    return await get_org_cost_radar_report_service(db, user, force_refresh=True)


@router.post("/cost-radar/lower-request")
def propose_lower_request_route(
    body: LowerRequest,
    request: Request,
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("operator")),
):
    """Proposes a lower request for an app on the Costs page. It waits on the Approvals page; nothing changes before that."""
    return propose_lower_request(
        db, user=user, **body.model_dump(), client_ip=get_client_ip(request), broadcast_fn=fire_and_forget_broadcast
    )
