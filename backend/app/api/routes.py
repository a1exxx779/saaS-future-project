"""Aggregated API router combining domain routers for auth, clusters, telemetry, operations, and reporting."""

from fastapi import APIRouter

from app.api.auth import router as auth_router
from app.api.cluster_routes import router as cluster_router
from app.api.ops_routes import router as ops_router
from app.api.report_routes import router as report_router
from app.api.telemetry_routes import broadcaster
from app.api.telemetry_routes import router as telemetry_router
from app.api.terminal_routes import router as terminal_router

router = APIRouter()

# Include all modular sub-routers
router.include_router(auth_router, prefix="/auth", tags=["auth"])
router.include_router(cluster_router, tags=["clusters"])
router.include_router(telemetry_router, tags=["telemetry"])
router.include_router(ops_router, tags=["operations"])
router.include_router(report_router, tags=["reports"])
router.include_router(terminal_router, tags=["terminal"])

# Compatibility export
__all__ = ["router", "broadcaster"]
