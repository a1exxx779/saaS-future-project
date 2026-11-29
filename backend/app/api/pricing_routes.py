"""Thin HTTP router for Cost Radar live Cloud Pricing API configuration and rate refresh."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.rbac import require_role
from app.db.database import get_db
from app.db.models import UserDB
from app.services.audit import get_client_ip
from app.services.cloud_pricing_service import (
    get_org_cloud_pricing_config_masked,
    get_org_cost_radar_report_service,
    save_org_cloud_pricing_config,
)

router = APIRouter()


class CloudPricingConfigUpdate(BaseModel):
    live_pricing_enabled: bool = False
    azure_live_enabled: bool = True
    azure_region: str = "eastus"
    aws_live_enabled: bool = False
    aws_region: str = "us-east-1"
    aws_access_key_id: str = ""
    aws_secret_access_key: Optional[str] = None
    gcp_live_enabled: bool = False
    gcp_region: str = "us-central1"
    gcp_billing_api_key: Optional[str] = None
    opencost_enabled: bool = False
    opencost_url: str = ""
    opencost_token: Optional[str] = None


@router.get("/cost-radar/pricing/config")
def get_cloud_pricing_config(
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("admin")),
):
    """Returns tenant-scoped live cloud pricing API settings with secrets masked (admin only)."""
    return get_org_cloud_pricing_config_masked(db, user.org_id or "org-default")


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
        org_id=user.org_id or "org-default",
        payload=body.model_dump(),
        actor=user,
        client_ip=get_client_ip(request),
    )


@router.post("/cost-radar/pricing/refresh")
async def refresh_live_cloud_pricing(
    db: Session = Depends(get_db),
    user: UserDB = Depends(require_role("operator")),
):
    """Forces an immediate live cloud pricing refresh and returns the updated Cost Radar report."""
    return await get_org_cost_radar_report_service(db, user, force_refresh=True)
