FROM python:3.11-slim

ARG APP_VERSION=1.13.0

WORKDIR /app

# git reads the repository that the GitOps drift page compares with; ca-certificates for outbound TLS
RUN apt-get update \
    && apt-get install -y --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/*

RUN addgroup --system appuser && adduser --system --ingroup appuser appuser

# Runtime dependencies only, from the hashed lock (see requirements.in); test and lint tools are not installed.
COPY requirements.txt .
RUN pip install --no-cache-dir --require-hashes -r requirements.txt

COPY app/ ./app/
COPY alembic.ini ./alembic.ini
COPY alembic/ ./alembic/
RUN chown -R appuser:appuser /app

USER appuser

EXPOSE 8000

# Production by default: the app then refuses to start without strong JWT_SECRET_KEY and ZELQORA_ENC_KEY
# values, and dev-only behaviour (open /metrics, create_all schema bootstrap) stays off.
# Set ENVIRONMENT=development explicitly for local experiments.
ENV PYTHONPATH=/app \
    APP_VERSION=${APP_VERSION} \
    ENVIRONMENT=production \
    GIT_TERMINAL_PROMPT=0

# One image, three commands (see app/core/process_role.py and docker-compose.yml):
#   default              the API; ZELQORA_ROLE=all (default) also runs the background work in this process
#   python -m app.worker the background worker (ZELQORA_ROLE=worker); health check: python -m app.worker --check-health
#   alembic upgrade head the migrations, run once before the API and workers start. Outside development they
#                        refuse to start on a database whose schema is not at the migrations' head.
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz')" || exit 1

CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips=\"${TRUSTED_PROXY_IPS:-127.0.0.1}\""]
