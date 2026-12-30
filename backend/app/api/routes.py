"""Aggregated API router combining domain routers for auth, clusters, telemetry, operations, and reporting."""

from fastapi import APIRouter, Depends

from app.api.alert_routes import router as alert_router
from app.api.audit_export_routes import router as audit_export_router
from app.api.auth import org_router, require_current_user
from app.api.auth import router as auth_router
from app.api.cluster_routes import public_router as cluster_public_router
from app.api.cluster_routes import router as cluster_router
from app.api.fleet_routes import router as fleet_router
from app.api.gitops_routes import router as gitops_router
from app.api.integration_routes import router as integration_router
from app.api.operator_routes import router as operator_router
from app.api.ops_routes import router as ops_router
from app.api.org_group_routes import router as org_group_router
from app.api.org_routes import router as org_data_router
from app.api.pricing_routes import router as pricing_router
from app.api.report_routes import router as report_router
from app.api.runbook_routes import router as runbook_router
from app.api.scim_routes import router as scim_router
from app.api.telemetry_routes import broadcaster
from app.api.telemetry_routes import router as telemetry_router
from app.api.terminal_routes import router as terminal_router
from app.api.terminal_routes import ws_router as terminal_ws_router

router = APIRouter()

# Public auth & healthcheck endpoints (/auth/*, /health)
router.include_router(auth_router, prefix="/auth", tags=["auth"])
router.include_router(org_router, prefix="/org", tags=["auth"], dependencies=[Depends(require_current_user)])
router.include_router(org_data_router, prefix="/org", tags=["auth"], dependencies=[Depends(require_current_user)])
router.include_router(org_group_router, prefix="/org", tags=["auth"], dependencies=[Depends(require_current_user)])
router.include_router(operator_router, prefix="/operator", tags=["auth"], dependencies=[Depends(require_current_user)])
router.include_router(cluster_public_router, tags=["health"])
# Called by identity providers: every route takes a SCIM token, not a user's session
router.include_router(scim_router, prefix="/scim/v2", tags=["auth"])

# Protected operational endpoints with deny-by-default Bearer JWT enforcement
router.include_router(cluster_router, tags=["clusters"], dependencies=[Depends(require_current_user)])
router.include_router(fleet_router, prefix="/fleet", tags=["clusters"], dependencies=[Depends(require_current_user)])
router.include_router(ops_router, tags=["operations"], dependencies=[Depends(require_current_user)])
router.include_router(runbook_router, tags=["operations"], dependencies=[Depends(require_current_user)])
router.include_router(gitops_router, tags=["operations"], dependencies=[Depends(require_current_user)])
router.include_router(pricing_router, tags=["operations"], dependencies=[Depends(require_current_user)])
router.include_router(integration_router, tags=["operations"])
router.include_router(report_router, tags=["reports"], dependencies=[Depends(require_current_user)])
router.include_router(alert_router, tags=["alerts"], dependencies=[Depends(require_current_user)])
router.include_router(audit_export_router, tags=["audit"], dependencies=[Depends(require_current_user)])
router.include_router(terminal_router, tags=["terminal"], dependencies=[Depends(require_current_user)])
router.include_router(terminal_ws_router, tags=["terminal"])

# Telemetry router: /stream/events is JWT-authenticated; /telemetry/push & /telemetry/remediation-ack are agent-token authenticated
router.include_router(telemetry_router, tags=["telemetry"])

# Compatibility export
__all__ = ["router", "broadcaster"]
