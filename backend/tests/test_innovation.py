from app.services.ai_copilot import diagnose_pod_issue
from app.services.cost_radar import calculate_idle_cost_leaks


def test_ai_copilot_oomkilled_diagnosis():
    diag = diagnose_pod_issue(
        pod_name="payment-processor-7b89f5d69-x92kl",
        namespace="finance",
        status="OOMKilled",
        last_reason="Exit code 137"
    )

    assert "RAM" in diag["root_cause"] or "memory" in diag["root_cause"].lower()
    assert "kubectl set resources" in diag["kubectl_fix_cmd"]
    assert "payment-processor" in diag["kubectl_fix_cmd"]

def test_cost_radar_calculation():
    report = calculate_idle_cost_leaks([])
    assert report["total_monthly_waste_usd"] > 0
    assert len(report["leaks"]) > 0
    assert report["leaks"][0]["monthly_waste_usd"] > 0
