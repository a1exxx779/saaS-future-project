# One image with the website and the backend, for a host that runs ZELQORA as a single service (render.yaml).
# Built from the repository root: docker build -f deploy/render/Dockerfile .
# The backend part follows backend/Dockerfile; keep the two in step.
FROM node:20-slim AS website

WORKDIR /app

COPY frontend/package.json frontend/package-lock.json frontend/.npmrc ./
RUN npm ci

COPY frontend/ ./
RUN npm run build

FROM python:3.11-slim

WORKDIR /app

# git is required for the connected Git repository (reading it, and pushing fixes as pull requests); ca-certificates for outbound TLS
RUN apt-get update \
    && apt-get install -y --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/*

RUN addgroup --system appuser && adduser --system --ingroup appuser appuser

COPY backend/requirements.txt .
RUN pip install --no-cache-dir --require-hashes -r requirements.txt

COPY backend/app/ ./app/
COPY backend/alembic.ini ./alembic.ini
COPY backend/alembic/ ./alembic/
# The version the app shows (app.main._resolve_app_version): nobody passes a build argument here.
COPY .github/release-please-manifest.json ./.github/release-please-manifest.json
COPY --from=website /app/dist ./website/

USER appuser

ENV PYTHONPATH=/app \
    PYTHONUNBUFFERED=1 \
    ENVIRONMENT=production \
    GIT_TERMINAL_PROMPT=0 \
    FRONTEND_DIST_DIR=/app/website \
    PORT=10000

EXPOSE 10000

HEALTHCHECK --interval=30s --timeout=5s --start-period=120s --retries=3 \
  CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ['PORT'] + '/healthz')" || exit 1

CMD ["python", "-m", "app.single_service"]
