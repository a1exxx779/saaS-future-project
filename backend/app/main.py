import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import router
from app.config import settings
from app.db.database import init_db
from app.services.poller import ClusterPollerService

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger("k8s_pulse")

poller_service = ClusterPollerService()

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Initialize DB tables
    logger.info("Initializing database tables...")
    init_db()
    # Start background poller
    poller_service.start()
    yield
    # Stop background poller on shutdown
    poller_service.stop()

app = FastAPI(
    title=settings.PROJECT_NAME,
    description="Lightweight Multi-Cluster Kubernetes Health Monitoring & Alerting Engine",
    version="0.2.0",
    lifespan=lifespan
)

# Enable CORS for local React development
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router, prefix=settings.API_V1_STR)

@app.get("/")
def root_redirect():
    return {
        "message": f"Welcome to {settings.PROJECT_NAME} API v0.2.0 (Database & Alerting Enabled)",
        "docs": "/docs",
        "health": f"{settings.API_V1_STR}/health",
        "clusters": f"{settings.API_V1_STR}/clusters",
        "incidents": f"{settings.API_V1_STR}/incidents"
    }

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host="0.0.0.0", port=settings.PORT, reload=True)
