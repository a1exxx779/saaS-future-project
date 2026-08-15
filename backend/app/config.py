import os


class Settings:
    PROJECT_NAME: str = "ZELQORA — Kubernetes Fleet Intelligence"
    API_V1_STR: str = "/api/v1"
    PORT: int = int(os.getenv("PORT", "8000"))
    MOCK_K8S_MODE: bool = os.getenv("MOCK_K8S_MODE", "true").lower() == "true"
    KUBECONFIG_PATH: str = os.getenv("KUBECONFIG", os.path.expanduser("~/.kube/config"))
    DATABASE_URL: str = os.getenv("DATABASE_URL", "sqlite:///./k8s_pulse.db")
    REDIS_URL: str | None = os.getenv("REDIS_URL", None)
    CORS_ORIGINS: list[str] = ["*"]


settings = Settings()

