from app.services.ai_copilot import diagnose_pod_issue
from app.services.cost_radar import calculate_idle_cost_leaks


def test_ai_copilot_oomkilled_diagnosis():
    diag = diagnose_pod_issue(pod_name="payment-processor-7b89f5d69-x92kl", namespace="finance", status="OOMKilled", last_reason="Exit code 137")

    assert "RAM" in diag["root_cause"] or "memory" in diag["root_cause"].lower()
    assert "kubectl set resources" in diag["kubectl_fix_cmd"]
    assert "payment-processor" in diag["kubectl_fix_cmd"]


def test_cost_radar_calculation():
    # Empty fleet returns 0 waste
    empty_report = calculate_idle_cost_leaks([])
    assert empty_report["total_monthly_waste_usd"] == 0.0
    assert len(empty_report["leaks"]) == 0

    # Cluster with over-provisioned namespace calculates waste dynamically
    from app.models.schemas import ClusterOverview, NamespaceUsage
    c = ClusterOverview(
        cluster_id="c-01",
        name="Dynamic Cluster",
        provider="Kubernetes",
        overall_status="Healthy",
        total_nodes=1,
        ready_nodes=1,
        total_pods=5,
        problematic_pods_count=0,
        nodes=[],
        issues=[],
        namespaces=[NamespaceUsage(namespace="staging", pod_count=5, cpu_request_cores=4.0, cpu_usage_cores=0.5, memory_request_mb=4096, memory_usage_mb=512)],
        last_checked_at="2026-08-15 00:00:00 UTC"
    )
    report = calculate_idle_cost_leaks([c])
    assert report["total_monthly_waste_usd"] > 0
    assert len(report["leaks"]) > 0
    assert report["leaks"][0]["monthly_waste_usd"] > 0
