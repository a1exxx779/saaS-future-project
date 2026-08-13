import os
import time
import requests

SERVER_URL = os.getenv("SERVER_URL", "http://localhost:8000/api/v1/telemetry/push")
AGENT_TOKEN = os.getenv("AGENT_TOKEN", "zelqora-agent-secret-token-v1")
CLUSTER_ID = os.getenv("CLUSTER_ID", "agent-cluster-01")
CLUSTER_NAME = os.getenv("CLUSTER_NAME", "private-vnet-aks")

print(f"Starting ZELQORA Telemetry Agent for {CLUSTER_NAME} ({CLUSTER_ID})...")

while True:
    payload = {
        "cluster_id": CLUSTER_ID,
        "cluster_name": CLUSTER_NAME,
        "overall_status": "Healthy",
        "total_nodes": 3,
        "ready_nodes": 3,
        "problematic_pods_count": 0
    }
    
    headers = {
        "X-Zelqora-Agent-Token": AGENT_TOKEN,
        "Content-Type": "application/json"
    }
    
    try:
        resp = requests.post(SERVER_URL, json=payload, headers=headers, timeout=10)
        print(f"[{time.strftime('%X')}] Pushed telemetry to ZELQORA server: {resp.status_code} {resp.text}")
    except Exception as e:
        print(f"[{time.strftime('%X')}] Error pushing telemetry: {e}")
        
    time.sleep(30)
