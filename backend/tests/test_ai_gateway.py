from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_ai_gateway_settings_endpoints():
    # 1. Get default settings
    res = client.get("/api/v1/settings/ai-config")
    assert res.status_code == 200
    data = res.json()
    assert "enabled" in data
    assert "provider" in data
    assert "model_name" in data

    # 2. Update settings with an API key
    update_res = client.post(
        "/api/v1/settings/ai-config",
        json={
            "enabled": True,
            "provider": "openai",
            "base_url": "https://api.openai.com/v1",
            "api_key": "sk-test1234567890abcdef1234",
            "model_name": "gpt-4o",
        },
    )
    assert update_res.status_code == 200
    updated_data = update_res.json()
    assert updated_data["enabled"] is True
    assert updated_data["api_key_configured"] is True
    assert updated_data["masked_api_key"].startswith("sk-test")

    # 3. Test verification failure on dummy key (without crashing)
    verify_res = client.post(
        "/api/v1/settings/ai-config/verify",
        json={
            "api_key": "sk-dummy-key-for-test",
            "base_url": "https://api.openai.com/v1",
            "model_name": "gpt-4o",
        },
    )
    assert verify_res.status_code == 200
    verify_data = verify_res.json()
    assert "success" in verify_data
    assert "latency_ms" in verify_data


def test_copilot_conversational_chat_endpoint():
    chat_res = client.post(
        "/api/v1/copilot/chat",
        json={
            "messages": [
                {"role": "user", "content": "How many pods are crashing?"}
            ],
            "fleet_context": {
                "total_clusters": 2,
                "total_pods": 48,
                "crashing_pods": [
                    {"pod_name": "checkout-svc-x92", "namespace": "prod", "status": "CrashLoopBackOff"}
                ],
                "clusters_summary": "1 Healthy, 1 Warning",
            },
        },
    )
    assert chat_res.status_code == 200
    data = chat_res.json()
    assert data["role"] == "assistant"
    assert "checkout-svc-x92" in data["content"] or "problematic pod" in data["content"]
    assert "provider" in data

