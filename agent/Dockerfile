# Built from the repository root (`docker build -f agent/Dockerfile .`): the agent's only source is
# backend/app/agent/push_agent.py, which the server also imports and serves as agent.py. Dockerfile.dockerignore
# next to this file limits the build context to the two files the image needs.
FROM python:3.11-slim

ARG KUBECTL_VERSION=v1.37.2

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates \
    && curl -fsSL "https://dl.k8s.io/release/${KUBECTL_VERSION}/bin/linux/amd64/kubectl" -o /usr/local/bin/kubectl \
    && curl -fsSL "https://dl.k8s.io/release/${KUBECTL_VERSION}/bin/linux/amd64/kubectl.sha256" -o /tmp/kubectl.sha256 \
    && echo "$(cat /tmp/kubectl.sha256)  /usr/local/bin/kubectl" | sha256sum -c - \
    && chmod +x /usr/local/bin/kubectl \
    && rm -f /tmp/kubectl.sha256 \
    && apt-get purge -y curl && apt-get autoremove -y && rm -rf /var/lib/apt/lists/*

RUN addgroup --system appuser && adduser --system --ingroup appuser appuser

COPY agent/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/app/agent/push_agent.py main.py
RUN chown -R appuser:appuser /app

USER appuser

CMD ["python", "main.py"]
