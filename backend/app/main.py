import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import router
from app.config import settings
from app.db.database import init_db
from app.services.poller import ClusterPollerService

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger("zelqora")

poller_service = ClusterPollerService()

@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Initializing ZELQORA database engine...")
    init_db()
    poller_service.start()
    yield
    poller_service.stop()

app = FastAPI(
    title=settings.PROJECT_NAME,
    description="ZELQORA — Lightweight Multi-Cluster Kubernetes Fleet Intelligence & Pod Crash Sentinel Engine",
    version="0.3.0",
    lifespan=lifespan
)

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
        "message": "Welcome to ZELQORA — Kubernetes Fleet Intelligence API v0.3.0",
        "docs": "/docs",
        "health": f"{settings.API_V1_STR}/health",
        "clusters": f"{settings.API_V1_STR}/clusters",
        "incidents": f"{settings.API_V1_STR}/incidents"
    }

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host="0.0.0.0", port=settings.PORT, reload=True)
