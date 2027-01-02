#!/usr/bin/env python3
"""The agent in a KinD cluster that reaches ZELQORA only through a proxy with a password (v5 roadmap item 14).

Run after the agent's image was loaded into the cluster (see the live-kind-k8s-e2e job in .github/workflows/ci.yml):

    python scripts/kind_agent_proxy_e2e.py --cluster zelqora-live-fleet --image zelqora-agent:ci

This script is the proxy. ZELQORA's address (zelqora.invalid) exists nowhere, so a report can only arrive through it. A
report with the cluster's nodes also shows that kubectl went straight to the API server: it would ask the proxy for a
tunnel (CONNECT), which is refused here and counted.
"""

from __future__ import annotations

import argparse
import base64
import json
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

NS = "zq-proxy"
PORT = 3128
USER, PASSWORD = "agent", "p@ss:word"
REPORT_URL = "http://zelqora.invalid/api/v1/telemetry/push"
EXPECTED_LOGIN = "Basic " + base64.b64encode(f"{USER}:{PASSWORD}".encode()).decode()

reports: list[dict] = []
problems: list[str] = []


class Proxy(BaseHTTPRequestHandler):
    def _answer(self, code: int, body: bytes = b"{}") -> None:
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_CONNECT(self) -> None:
        problems.append(f"a tunnel to {self.path} was asked for")
        self._answer(403)

    def do_POST(self) -> None:
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if self.headers.get("Proxy-Authorization") != EXPECTED_LOGIN:
            problems.append("a request came without the proxy's user name and password")
            self._answer(407)
        elif self.path != REPORT_URL:
            problems.append(f"a request to {self.path}")
            self._answer(502)
        else:
            reports.append(json.loads(body))
            self._answer(200)

    def log_message(self, *_args) -> None:
        """Quiet: what matters is printed at the end."""


def run(*args: str, stdin: str | None = None) -> str:
    res = subprocess.run(args, check=False, input=stdin, capture_output=True, text=True, timeout=180)
    if res.returncode != 0:
        raise SystemExit(f"::error::{' '.join(args[:4])} failed: {res.stderr.strip()}")
    return res.stdout


def host_address(cluster: str) -> str:
    """The address under which the cluster's node reaches this machine."""
    route = run("docker", "exec", f"{cluster}-control-plane", "ip", "-4", "route", "show", "default")
    return route.split()[2]  # default via <address> dev eth0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cluster", required=True)
    parser.add_argument("--image", required=True)
    args = parser.parse_args()
    repository, tag = args.image.rsplit(":", 1)
    threading.Thread(target=ThreadingHTTPServer(("0.0.0.0", PORT), Proxy).serve_forever, daemon=True).start()

    run("kubectl", "create", "namespace", NS)
    for name, key, value in (
        ("zelqora-agent-token", "cluster-token", "zq_live_ci_test"),
        ("zelqora-agent-proxy", "proxy-url", f"http://{USER}:p%40ss%3Aword@{host_address(args.cluster)}:{PORT}"),
    ):
        run("kubectl", "-n", NS, "create", "secret", "generic", name, f"--from-file={key}=/dev/stdin", stdin=value)
    run(
        "helm", "install", "zelqora-agent", "charts/zelqora-agent", "-n", NS, "--set", "saasUrl=http://zelqora.invalid",
        "--set", "clusterTokenSecretName=zelqora-agent-token", "--set", "proxyUrlSecretName=zelqora-agent-proxy",
        "--set", f"image.repository={repository}", "--set", f"image.tag={tag}", "--set", "image.pullPolicy=Never",
        "--set-string", "pollInterval=2",
    )
    deadline = time.monotonic() + 120
    while not reports and time.monotonic() < deadline:
        time.sleep(1)
    time.sleep(3)  # a second report, or a request that shouldn't have come
    log = run("kubectl", "-n", NS, "logs", "deployment/zelqora-agent", "--tail=40")
    run("helm", "uninstall", "zelqora-agent", "-n", NS, "--wait")
    run("kubectl", "delete", "namespace", NS, "--wait=false")

    if not reports:
        problems.append("no report arrived through the proxy")
    elif not reports[0].get("total_nodes") or not reports[0].get("total_pods"):
        problems.append("the report has no nodes or no pods: the agent couldn't read the cluster")
    # The agent runs with the chart's read permissions here, in a cluster without the Gateway API and cert-manager.
    elif unread := [n for n in reports[0].get("not_checked") or [] if "Service" in n or "ertificate" in n]:
        problems.append(f"the agent couldn't check the Services, Ingresses and certificates: {unread}")
    if PASSWORD in log or "p%40ss" in log:
        problems.append("the agent's log shows the proxy's password")
    for problem in problems:
        print(f"::error::{problem}")
    if problems:
        print(log)
        return 1
    print(f"PASS {len(reports)} report(s) came through the proxy; the first has {reports[0]['total_nodes']} node(s) and {reports[0]['total_pods']} pods")
    return 0


if __name__ == "__main__":
    sys.exit(main())
