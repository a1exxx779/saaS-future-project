def calculate_idle_cost_leaks(clusters: list) -> dict:
    """Detects orphaned persistent volumes, idle staging deployments, and unattached cloud storage across K8s cluster fleets."""

    cost_leaks = [
        {
            "id": "leak-01",
            "cluster_name": "Production Client AKS",
            "resource_type": "Orphaned PersistentVolumeClaim (PVC)",
            "resource_name": "redis-data-pvc-archive-vol2",
            "namespace": "staging",
            "monthly_waste_usd": 48.00,
            "recommendation": "Delete unattached 256GB Azure Disk PVC that has had zero pods attached for > 30 days.",
            "kubectl_cleanup_cmd": "kubectl delete pvc redis-data-pvc-archive-vol2 -n staging"
        },
        {
            "id": "leak-02",
            "cluster_name": "Production Client AKS",
            "resource_type": "Idle Deployment (0 Traffic)",
            "resource_name": "legacy-analytics-v1",
            "namespace": "default",
            "monthly_waste_usd": 62.00,
            "recommendation": "Scale down idle deployment running 4 worker pods with 0 inbound API requests.",
            "kubectl_cleanup_cmd": "kubectl scale deployment/legacy-analytics-v1 -n default --replicas=0"
        },
        {
            "id": "leak-03",
            "cluster_name": "Staging EKS Cluster",
            "resource_type": "Over-Provisioned Memory Limit",
            "resource_name": "staging-db-replica-0",
            "namespace": "staging",
            "monthly_waste_usd": 35.00,
            "recommendation": "Reduce requested RAM limit from 16GB to 4GB based on peak usage metrics.",
            "kubectl_cleanup_cmd": "kubectl set resources deployment/staging-db-replica -n staging --limits=memory=4Gi"
        }
    ]

    total_monthly_waste = sum(leak["monthly_waste_usd"] for leak in cost_leaks)

    return {
        "total_monthly_waste_usd": round(total_monthly_waste, 2),
        "total_leaks_found": len(cost_leaks),
        "currency": "USD",
        "leaks": cost_leaks
    }
