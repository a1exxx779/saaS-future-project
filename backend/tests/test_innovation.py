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


def test_ai_copilot_crash_log_grounding():
    log_sample = """
    2026-09-06T14:22:01.120Z [INFO] Initializing server...
    2026-09-06T14:22:03.441Z [ERROR] panic: runtime error: invalid memory address or nil pointer dereference
    [signal SIGSEGV: code=0x1 addr=0x0 pc=0x83e201]
    """
    diag = diagnose_pod_issue(
        pod_name="auth-service-789a-xyz",
        namespace="default",
        status="CrashLoopBackOff",
        last_reason="Error",
        log_tail=log_sample,
        recent_events=["Back-off restarting failed container auth-service in pod auth-service-789a-xyz_default"],
    )
    assert "keeps crashing" in diag["root_cause"]
    assert "SIGSEGV" in diag["root_cause"]
    assert "kubectl" in diag["kubectl_fix_cmd"]
    assert "auth-service" in diag["kubectl_fix_cmd"]


def test_pod_issue_schema_ai_fields():
    from app.models.schemas import PodIssue
    issue = PodIssue(
        pod_name="worker-pod-1",
        namespace="prod",
        status="CrashLoopBackOff",
        log_tail="FATAL: database connection refused at 10.0.1.5:5432",
        recent_events=["Warning BackOff Back-off restarting failed container"],
        ai_provider="OpenAI (gpt-4o)",
        root_cause="Database unreachable",
        suggested_action="Verify database pod is running",
        kubectl_fix_cmd="kubectl rollout restart deployment/worker-pod -n prod",
        blast_radius=["Data Pipeline"],
        confidence_score=0.98,
    )
    assert issue.log_tail.startswith("FATAL:")
    assert issue.ai_provider == "OpenAI (gpt-4o)"
    assert issue.confidence_score == 0.98
    assert len(issue.blast_radius) == 1

