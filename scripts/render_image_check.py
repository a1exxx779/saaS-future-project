"""Starts the single-service image (deploy/render/Dockerfile) as render.yaml describes it, next to a real PostgreSQL.

    python3 scripts/render_image_check.py <image>

The first start is on an empty database; the second, on the same one, is held to the free plan's 512 MB of memory and
tenth of a processor, as when the service wakes up. Needs Docker and PyYAML. Used by CI.
"""

import base64
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import yaml

IMAGE = sys.argv[1]
NETWORK, DATABASE, APP = "zq-render", "zq-render-db", "zq-render-app"
BASE = "http://127.0.0.1:10000"
EMAIL = "owner@example.com"
START_LIMIT_SECONDS = 300


def docker(*args: str, check: bool = True) -> str:
    done = subprocess.run(["docker", *args], check=False, capture_output=True, text=True)
    if check and done.returncode:
        raise SystemExit(f"docker {args[0]} failed: {done.stderr}")
    return done.stdout + done.stderr


def call(path: str, token: str = "", body: dict | None = None, **headers: str):
    headers |= {"Authorization": f"Bearer {token}"} if token else {}
    data = json.dumps(body).encode() if body is not None else None
    if data:
        headers["Content-Type"] = "application/json"
    try:
        with urllib.request.urlopen(urllib.request.Request(BASE + path, data=data, headers=headers), timeout=30) as answer:
            return answer.status, answer.read().decode()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode()


def expect(what: str, ok: bool, detail: object = "") -> None:
    print(f"{'ok  ' if ok else 'FAIL'} {what}", flush=True)
    if not ok:
        raise SystemExit(f"{what}: {detail}\n{docker('logs', '--tail', '60', APP, check=False)}")


def settings() -> dict[str, str]:
    """The environment Render would give the service: render.yaml's values, and what Render fills in itself."""
    service = yaml.safe_load((Path(__file__).resolve().parents[1] / "render.yaml").read_text(encoding="utf-8"))["services"][0]
    env = {"PORT": "10000", "WEB_CONCURRENCY": "4", "RENDER": "true", "RENDER_EXTERNAL_URL": "https://zelqora.onrender.com"}
    for entry in service["envVars"]:
        if "fromDatabase" in entry:
            value = f"postgresql://zq:zq@{DATABASE}/zq"
        elif entry.get("generateValue"):
            value = base64.b64encode(os.urandom(32)).decode()
        else:
            value = entry.get("value", EMAIL)
        env[entry["key"]] = value
    return env


def start(env: dict[str, str], *limits: str) -> float:
    docker("rm", "-f", APP, check=False)
    began = time.time()
    flags = [f for name, value in env.items() for f in ("-e", f"{name}={value}")]
    docker("run", "-d", "--name", APP, "--network", NETWORK, "-p", "10000:10000", *limits, *flags, IMAGE)
    while time.time() - began < START_LIMIT_SECONDS:
        if docker("inspect", "-f", "{{.State.Running}}", APP).strip() != "true":
            expect("the service keeps running", False)
        try:
            if call("/healthz")[0] == 200:
                return time.time() - began
        except OSError:
            time.sleep(0.5)
    expect(f"the service answers within {START_LIMIT_SECONDS} s", False)
    return 0.0


def sign_in(password: str) -> str:
    # The visitor's own claim, the visitor, Cloudflare. Docker's gateway, a private address, stands for Render's proxy.
    status, body = call("/api/v1/auth/login", body={"email": EMAIL, "password": password},
                        **{"X-Forwarded-For": "6.6.6.6, 203.0.113.9, 172.68.10.4"})
    expect("the first admin signs in", status == 200, body)
    return json.loads(body)["access_token"]


def main() -> None:
    env = settings()
    docker("network", "create", NETWORK)
    docker("run", "-d", "--name", DATABASE, "--network", NETWORK, "-e", "POSTGRES_USER=zq", "-e", "POSTGRES_PASSWORD=zq",
           "-e", "POSTGRES_DB=zq", "postgres:16-alpine")
    for _ in range(60):
        # -h: over the network, which the server only accepts once its first setup is finished.
        if "accepting connections" in docker("exec", DATABASE, "pg_isready", "-h", "127.0.0.1", "-U", "zq", check=False):
            break
        time.sleep(1)

    print(f"first start, empty database: {start(env):.0f} s")
    status, body = call("/", Accept="text/html")
    expect("the website opens", status == 200 and '<div id="root">' in body, body[:300])
    expect("a page opens from its own address", call("/clusters", Accept="text/html") == (status, body))
    expect("an unknown API address answers JSON", call("/api/v1/nothing") == (404, '{"detail":"Not Found"}'))
    refused = call("/api/v1/auth/register", body={"email": "stranger@example.com", "password": "Correct-Horse-31!"})
    expect("nobody signs up without an invite", refused[0] == 403 and "by invitation only" in refused[1], refused)
    state = json.loads(call("/api/v1/system/status")[1])
    expect("the background work runs", state["poller"] == "running" and state["ready"], state)
    manifest = json.loads((Path(__file__).resolve().parents[1] / ".github/release-please-manifest.json").read_text())
    expect("it shows the released version", state["version"] == manifest["."], state)
    token = sign_in(env["FIRST_ADMIN_PASSWORD"])
    log = call("/api/v1/audit-logs", token)[1]
    expect("the audit log has the visitor's address, not a claimed one", "203.0.113.9" in log and "6.6.6.6" not in log, log[:800])

    seconds = start(env, "--memory", "512m", "--memory-swap", "512m", "--cpus", "0.1")
    print(f"start with the free plan's memory and processor: {seconds:.0f} s")
    sign_in(env["FIRST_ADMIN_PASSWORD"])
    print("memory:", docker("stats", "--no-stream", "--format", "{{.MemUsage}}", APP).strip())
    output = docker("logs", APP)
    expect("the password stays out of the log", env["FIRST_ADMIN_PASSWORD"] not in output)
    expect("it was not out of memory", docker("inspect", "-f", "{{.State.OOMKilled}}", APP).strip() == "false")


try:
    main()
finally:
    docker("rm", "-f", APP, DATABASE, check=False)
    docker("network", "rm", NETWORK, check=False)
