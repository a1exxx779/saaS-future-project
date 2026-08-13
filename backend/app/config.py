import os
from pydantic_settings import BaseSettings if os.getenv("USE_PYDANTIC_SETTINGS") else object

class Settings:
    PROJECT_NAME: str = "K8s Pulse Health Check Dashboard"
    API_V1_STR: str = "/api/v1"
    PORT: int = int(os.getenv("PORT", "8000"))
    MOCK_K8S_MODE: bool = os.getenv("MOCK_K8S_MODE", "true").lower() == "true"
    KUBECONFIG_PATH: str = os.getenv("KUBECONFIG", os.path.expanduser("~/.kube/config"))
    CORS_ORIGINS: list[str] = ["*"]

settings = Settings()
