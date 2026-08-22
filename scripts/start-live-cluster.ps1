# ZELQORA Live Local Kubernetes Cluster Bootstrap Script (Windows PowerShell)
# Uses KinD (Kubernetes in Docker) or Minikube to spin up a live test cluster in seconds!

Write-Host "========================================================" -ForegroundColor Cyan
Write-Host "🚀 ZELQORA Live Kubernetes Local Test Cluster Starter" -ForegroundColor Cyan
Write-Host "========================================================" -ForegroundColor Cyan

# 1. Check if Docker is running
try {
    docker info | Out-Null
    Write-Host "✅ Docker engine is running." -ForegroundColor Green
} catch {
    Write-Host "❌ Docker is not running or not installed. Please start Docker Desktop first!" -ForegroundColor Red
    Exit 1
}

# 2. Check for kind or minikube
$hasKind = Get-Command kind -ErrorAction SilentlyContinue
$hasMinikube = Get-Command minikube -ErrorAction SilentlyContinue

if ($hasKind) {
    $existing = kind get clusters 2>$null
    if ($existing -contains "zelqora-dev-fleet") {
        Write-Host "✅ Cluster 'zelqora-dev-fleet' is already running! Reusing existing cluster..." -ForegroundColor Green
    } else {
        Write-Host "▶ Booting local CNCF Kubernetes cluster using KinD..." -ForegroundColor Yellow
        kind create cluster --name zelqora-dev-fleet
    }
} elseif ($hasMinikube) {
    Write-Host "▶ Booting/Reusing local CNCF Kubernetes cluster using Minikube..." -ForegroundColor Yellow
    minikube start --profile zelqora-dev-fleet
} else {
    Write-Host "⚠️ Neither KinD nor Minikube was found in your PATH." -ForegroundColor Yellow
    Write-Host "💡 To install KinD with 1 command, run: winget install Kubernetes.kind" -ForegroundColor Cyan
    Exit 1
}

# 3. Create realistic sample namespaces and workloads
Write-Host "▶ Creating production namespaces and microservices..." -ForegroundColor Yellow
kubectl create namespace production --dry-run=client -o yaml | kubectl apply -f -
kubectl create namespace finance --dry-run=client -o yaml | kubectl apply -f -

# Deploy healthy service
kubectl create deployment order-service --image=nginx:alpine -n production --replicas=2 --dry-run=client -o yaml | kubectl apply -f -

# Deploy CrashLoopBackOff workload
kubectl create deployment auth-api --image=busybox:latest -n finance --dry-run=client -o yaml -- /bin/sh -c "exit 1" | kubectl apply -f -

# Deploy OOMKilled workload
kubectl create deployment payment-processor --image=polarsignals/stress:latest -n finance --dry-run=client -o yaml -- --vm-bytes 150M -m 50M | kubectl apply -f -
kubectl set resources deployment payment-processor -n finance --limits=memory=30Mi --requests=memory=10Mi

Write-Host ""
Write-Host "========================================================" -ForegroundColor Green
Write-Host "🎉 Live Kubernetes Cluster Ready!" -ForegroundColor Green
Write-Host "========================================================" -ForegroundColor Green
Write-Host "To connect ZELQORA to this live cluster, run:" -ForegroundColor Cyan
Write-Host "python agent.py --cluster=`"Local KinD Fleet`" --url=http://127.0.0.1:8000/api/v1/telemetry/push" -ForegroundColor White
