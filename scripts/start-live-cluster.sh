#!/usr/bin/env bash
# ZELQORA Live Local Kubernetes Cluster Bootstrap Script (Bash / Linux / macOS / WSL)
# Uses KinD (Kubernetes in Docker) or Minikube to spin up a live test cluster in seconds!

set -e

echo "========================================================"
echo "🚀 ZELQORA Live Kubernetes Local Test Cluster Starter"
echo "========================================================"

# 1. Check Docker
if ! docker info > /dev/null 2>&1; then
    echo "❌ Docker is not running. Please start Docker first!"
    exit 1
fi
echo "✅ Docker engine is running."

# 2. Boot Cluster via KinD or Minikube
if command -v kind > /dev/null 2>&1; then
    if kind get clusters 2>/dev/null | grep -q "^zelqora-dev-fleet$"; then
        echo "✅ Cluster 'zelqora-dev-fleet' is already running! Reusing existing cluster..."
    else
        echo "▶ Booting local CNCF Kubernetes cluster using KinD..."
        kind create cluster --name zelqora-dev-fleet
    fi
elif command -v minikube > /dev/null 2>&1; then
    echo "▶ Booting/Reusing local CNCF Kubernetes cluster using Minikube..."
    minikube start --profile zelqora-dev-fleet
else
    echo "⚠️ Neither KinD nor Minikube was found in PATH."
    echo "💡 To install KinD, visit: https://kind.sigs.k8s.io/docs/user/quick-start/#installation"
    exit 1
fi

# 3. Create realistic sample namespaces and workloads
echo "▶ Creating production namespaces and microservices..."
kubectl create namespace production --dry-run=client -o yaml | kubectl apply -f -
kubectl create namespace finance --dry-run=client -o yaml | kubectl apply -f -

# Deploy healthy service
kubectl create deployment order-service --image=nginx:alpine -n production --replicas=2 --dry-run=client -o yaml | kubectl apply -f -

# Deploy CrashLoopBackOff workload
kubectl create deployment auth-api --image=busybox:latest -n finance --dry-run=client -o yaml -- /bin/sh -c "exit 1" | kubectl apply -f -

# Deploy OOMKilled workload
kubectl create deployment payment-processor --image=polarsignals/stress:latest -n finance --dry-run=client -o yaml -- --vm-bytes 150M -m 50M | kubectl apply -f -
kubectl set resources deployment payment-processor -n finance --limits=memory=30Mi --requests=memory=10Mi

echo ""
echo "========================================================"
echo "🎉 Live Kubernetes Cluster Ready!"
echo "========================================================"
echo "To connect ZELQORA to this live cluster, run:"
echo "python agent.py --cluster=\"Local KinD Fleet\" --url=http://127.0.0.1:8000/api/v1/telemetry/push"
