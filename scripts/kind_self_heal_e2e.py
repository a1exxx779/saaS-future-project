#!/usr/bin/env python3
"""Self-heal against real broken workloads in a KinD cluster (roadmap items 23, 24, 19 and 20, v5 items 26 and 27).

For each workload this checks the whole path a user sees: the agent reports the error, the server proposes the fix
that matches it, the agent applies that fix to the right object, and the reported outcome is what really happened.

Run after the backend and the agent are up (see the live-kind-k8s-e2e job in .github/workflows/ci.yml):

    python scripts/kind_self_heal_e2e.py --api http://127.0.0.1:8000/api/v1 --jwt "$JWT" --cluster-id "$CLUSTER_ID"

CI creates the broken workloads first, as soon as the cluster is up, so their errors develop while the backend and
the agent start; it then runs the checks with --phase verify:

    python scripts/kind_self_heal_e2e.py --phase deploy
    python scripts/kind_self_heal_e2e.py --phase verify --api ... --jwt ... --cluster-id ...
"""

from __future__ import annotations

import argparse
import base64
import json
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

NS = "selfheal"
TERMINAL = {"COMPLETED", "UNVERIFIED", "FAILED", "REJECTED", "REGRESSED"}

OOM_APP = f"""
apiVersion: apps/v1
kind: Deployment
metadata: {{name: oom-app, namespace: {NS}}}
spec:
  replicas: 1
  selector: {{matchLabels: {{app: oom-app}}}}
  template:
    metadata: {{labels: {{app: oom-app}}}}
    spec:
      containers:
        - name: app
          image: python:3.12-alpine
          # Holds 160 MiB: killed under the 48Mi limit, fine once the agent raises it to 304Mi (48Mi + 256Mi).
          command: ["python", "-c", "x = bytearray(160 * 1024 * 1024); import time; time.sleep(10**6)"]
          resources: {{limits: {{memory: 48Mi}}, requests: {{memory: 32Mi}}}}
        - name: sidecar
          image: busybox:1.36
          command: ["sleep", "1000000"]
          resources: {{limits: {{memory: 16Mi}}}}
"""

CRASHER = f"""
apiVersion: apps/v1
kind: Deployment
metadata: {{name: crasher, namespace: {NS}}}
spec:
  replicas: 1
  selector: {{matchLabels: {{app: crasher}}}}
  template:
    metadata: {{labels: {{app: crasher}}}}
    spec:
      containers:
        - name: app
          image: busybox:1.36
          command: ["sh", "-c", "echo 'config error: DATABASE_URL is not set'; exit 1"]
"""

# Crashes 30s after starting: a restart looks fine while the agent checks it (VERIFY_SETTLE_SECONDS, 15s by
# default), then the error comes back.
# Between crashes the pod runs and isn't reported; its growing back-off makes it show up more and more often.
SLOWFAIL = f"""
apiVersion: apps/v1
kind: Deployment
metadata: {{name: slowfail, namespace: {NS}}}
spec:
  replicas: 1
  selector: {{matchLabels: {{app: slowfail}}}}
  template:
    metadata: {{labels: {{app: slowfail}}}}
    spec:
      containers:
        - name: app
          image: busybox:1.36
          command: ["sh", "-c", "sleep 30; echo 'lost connection to the queue'; exit 1"]
"""

# A StatefulSet that only replaces pods when they are deleted: changing its template alone fixes nothing.
OOM_STS = f"""
apiVersion: apps/v1
kind: StatefulSet
metadata: {{name: oom-sts, namespace: {NS}}}
spec:
  serviceName: oom-sts
  replicas: 1
  updateStrategy: {{type: OnDelete}}
  selector: {{matchLabels: {{app: oom-sts}}}}
  template:
    metadata: {{labels: {{app: oom-sts}}}}
    spec:
      containers:
        - name: app
          image: python:3.12-alpine
          command: ["python", "-c", "x = bytearray(160 * 1024 * 1024); import time; time.sleep(10**6)"]
          resources: {{limits: {{memory: 48Mi}}, requests: {{memory: 32Mi}}}}
"""

LONELY = f"""
apiVersion: v1
kind: Pod
metadata: {{name: lonely, namespace: {NS}, labels: {{app: lonely}}}}
spec:
  restartPolicy: Always
  containers:
    - name: lonely
      image: busybox:1.36
      command: ["sh", "-c", "exit 1"]
"""


# Becomes ready after 30 s: slow, but not broken (the agent in CI reports an app that isn't ready after 45 s).
SLOW_START = f"""
apiVersion: apps/v1
kind: Deployment
metadata: {{name: slow-start, namespace: {NS}}}
spec:
  replicas: 1
  selector: {{matchLabels: {{app: slow-start}}}}
  template:
    metadata: {{labels: {{app: slow-start}}}}
    spec:
      containers:
        - name: app
          image: busybox:1.36
          command: ["sh", "-c", "sleep 30; touch /tmp/ready; sleep 1000000"]
          readinessProbe: {{exec: {{command: ["cat", "/tmp/ready"]}}, periodSeconds: 2}}
"""

# Ends with exit code 137, as if killed, and Kubernetes doesn't say that it ran out of memory: more memory is no fix for it.
KILLED = f"""
apiVersion: apps/v1
kind: Deployment
metadata: {{name: killed-app, namespace: {NS}}}
spec:
  replicas: 1
  selector: {{matchLabels: {{app: killed-app}}}}
  template:
    metadata: {{labels: {{app: killed-app}}}}
    spec:
      containers:
        - name: app
          image: busybox:1.36
          command: ["sh", "-c", "sleep 2; echo 'stopped from outside'; exit 137"]
          resources: {{limits: {{memory: 32Mi}}}}
"""

# Its init container waits for a service that doesn't exist (the agent in CI reports one that runs for more than a minute).
WAITING_INIT = f"""
apiVersion: apps/v1
kind: Deployment
metadata: {{name: init-waits, namespace: {NS}}}
spec:
  replicas: 1
  selector: {{matchLabels: {{app: init-waits}}}}
  template:
    metadata: {{labels: {{app: init-waits}}}}
    spec:
      initContainers:
        - name: wait-for-db
          image: busybox:1.36
          command: ["sh", "-c", "while true; do echo 'waiting for orders-db'; sleep 2; done"]
      containers:
        - name: app
          image: nginx:alpine
"""

# Growth item 1, part A. svc-app runs fine, and its Services look for a label and a port it doesn't have. Nothing ever
# confirms the pod of svc-gate (its readiness gate), though its container is ready.
GATE = "zelqora.test/confirmed"


def web_app(name: str, copies: int = 1, gate: str = "") -> str:
    pod = {"containers": [{"name": "web", "image": "nginx:alpine", "ports": [{"name": "http", "containerPort": 80}]}]}
    if gate:
        pod["readinessGates"] = [{"conditionType": gate}]
    template = {"metadata": {"labels": {"app": name}}, "spec": pod}
    return json.dumps({"apiVersion": "apps/v1", "kind": "Deployment", "metadata": {"name": name, "namespace": NS},
                       "spec": {"replicas": copies, "selector": {"matchLabels": {"app": name}}, "template": template}})


def service(name: str, app: str, port: str | int = 80) -> str:
    return json.dumps({"apiVersion": "v1", "kind": "Service", "metadata": {"name": name, "namespace": NS},
                       "spec": {"selector": {"app": app}, "ports": [{"port": 80, "targetPort": port}]}})


SERVICES = (
    web_app("svc-app"), web_app("svc-gate", gate=GATE), web_app("svc-zero", copies=0),
    service("svc-app", "svc-typo"), service("svc-port", "svc-app", "web"), service("svc-gate", "svc-gate"),
    service("svc-good", "svc-app", "http"), service("svc-zero", "svc-zero"), service("svc-crasher", "crasher"),
)


# Growth item 1, part B. No controller runs for them: what they point to is checked, not whether the addresses answer.
def ingress(name: str, svc: str, port: int = 80) -> str:
    backend = {"service": {"name": svc, "port": {"number": port}}}
    return json.dumps({"apiVersion": "networking.k8s.io/v1", "kind": "Ingress", "metadata": {"name": name, "namespace": NS},
                       "spec": {"rules": [{"host": f"{name}.example.com", "http": {"paths": [{"path": "/", "pathType": "Prefix", "backend": backend}]}}]}})


def gateway_route(kind: str, name: str, svc: str, port: int = 80) -> str:
    return json.dumps({"apiVersion": "gateway.networking.k8s.io/v1", "kind": kind, "metadata": {"name": name, "namespace": NS},
                       "spec": {"parentRefs": [{"name": "main"}], "hostnames": [f"{name}.example.com"],
                                "rules": [{"backendRefs": [{"name": svc, "port": port}]}]}})


ROUTES = (
    ingress("way-typo", "svc-god"), ingress("way-port", "svc-good", 81), ingress("way-good", "svc-good"),
    ingress("way-nopods", "svc-app"), ingress("way-crash", "svc-crasher"), ingress("way-zero", "svc-zero"),
    gateway_route("HTTPRoute", "way-http", "svc-none"), gateway_route("HTTPRoute", "way-http-good", "svc-good"),
    gateway_route("GRPCRoute", "way-grpc", "svc-good", 81),
)


# Growth item 1, part C. A web server on the node shows real certificates: days left of 90, by host name. Any other name gets
# the one for other.example.com. Nothing of cert-manager runs: the checks write what it would say.
SHOWN = {"cert-soon": 10, "cert-past": -1, "cert-gate": 5, "cert-fine": 60}
CERT_FRONT = json.dumps({
    "apiVersion": "apps/v1", "kind": "Deployment", "metadata": {"name": "cert-front", "namespace": NS},
    "spec": {"replicas": 1, "strategy": {"type": "Recreate"}, "selector": {"matchLabels": {"app": "cert-front"}}, "template": {
        "metadata": {"labels": {"app": "cert-front"}},
        "spec": {"terminationGracePeriodSeconds": 1, "volumes": [{"name": "front", "secret": {"secretName": "cert-front"}}], "containers": [{
            "name": "nginx", "image": "nginx:alpine", "ports": [{"containerPort": 443, "hostPort": 443}],
            "volumeMounts": [{"name": "front", "mountPath": "/etc/nginx/conf.d"}],
            "readinessProbe": {"tcpSocket": {"port": 443}, "periodSeconds": 1},
        }]},
    }},
})


def made_certificate(host: str, days_left: int) -> bytes:
    """A certificate for 90 days that nobody trusts, and its key (PEM)."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key, name = ec.generate_private_key(ec.SECP256R1()), x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, host)])
    ends = datetime.now(timezone.utc) + timedelta(days=days_left)
    made = x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(x509.random_serial_number())
    made = made.not_valid_before(ends - timedelta(days=90)).not_valid_after(ends).add_extension(x509.SubjectAlternativeName([x509.DNSName(host)]), critical=False)
    pem = serialization.Encoding.PEM
    return made.sign(key, hashes.SHA256()).public_bytes(pem) + key.private_bytes(pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())


def front_secret(shown: dict[str, int]) -> str:
    """What the web server shows, as its settings and certificates."""
    files, servers = {}, []
    for name, days_left in {"other": 60, **shown}.items():  # the first one answers for every other name
        files[f"{name}.pem"] = made_certificate(f"{name}.example.com", days_left)
        servers.append(f"server {{ listen 443 ssl; server_name {name}.example.com; ssl_certificate conf.d/{name}.pem; ssl_certificate_key conf.d/{name}.pem; }}")
    files["front.conf"] = "\n".join(servers).encode()
    return json.dumps({"apiVersion": "v1", "kind": "Secret", "metadata": {"name": "cert-front", "namespace": NS},
                       "data": {name: base64.b64encode(data).decode() for name, data in files.items()}})


def https_ingress(name: str, secret: str = "") -> str:
    found = json.loads(ingress(name, "svc-good"))
    found["spec"]["tls"] = [{"hosts": [f"{name}.example.com"], "secretName": secret or f"{name}-tls"}]
    return json.dumps(found)


CERT_GATEWAY = json.dumps({
    "apiVersion": "gateway.networking.k8s.io/v1", "kind": "Gateway", "metadata": {"name": "cert-gate", "namespace": NS},
    "spec": {"gatewayClassName": "none", "listeners": [{"name": "web", "protocol": "HTTPS", "port": 443, "hostname": "cert-gate.example.com",
                                                         "tls": {"certificateRefs": [{"name": "cert-gate-tls"}]}}]},
})


def managed_certificate(name: str) -> str:
    return json.dumps({"apiVersion": "cert-manager.io/v1", "kind": "Certificate", "metadata": {"name": name, "namespace": NS},
                       "spec": {"secretName": f"{name}-tls", "dnsNames": [f"{name}.example.com"], "issuerRef": {"name": "none"}}})


def cert_manager_says(name: str, days_left: int | None, failed: int = 0) -> None:
    """Writes what cert-manager would about a certificate for 90 days, which it renews with 30 days left."""
    def at(days: float) -> str:
        return (datetime.now(timezone.utc) + timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")

    ready = {"type": "Ready", "status": "True", "reason": "Ready", "message": "Certificate is up to date and has not expired", "lastTransitionTime": at(-1)}
    status: dict = {"conditions": [ready], "failedIssuanceAttempts": failed or None, "lastFailureTime": at(-0.1) if failed else None}
    if days_left is None:
        ready.update(status="False", reason="DoesNotExist", message="Issuing certificate as Secret does not exist")
    else:
        status.update(notBefore=at(days_left - 90), notAfter=at(days_left), renewalTime=at(days_left - 30))
    if failed:
        status["conditions"].append({"type": "Issuing", "status": "False", "reason": "Failed", "lastTransitionTime": at(-0.1),
                                     "message": "The certificate request has failed to complete and will be retried: the order is invalid"})
    kubectl("patch", "certificates.cert-manager.io", name, "-n", NS, "--subresource=status", "--type=merge", "-p", json.dumps({"status": status}))


def deploy_certificates(node: str) -> None:
    for manifest in (front_secret(SHOWN), CERT_FRONT, CERT_GATEWAY, *(https_ingress(n) for n in ("cert-soon", "cert-past", "cert-fine", "cert-stranger")),
                     https_ingress("cert-failed"), *(managed_certificate(n) for n in ("cert-failed", "cert-never", "cert-good"))):
        kubectl("apply", "-f", "-", stdin=manifest)
    cert_manager_says("cert-failed", 20, failed=3)
    cert_manager_says("cert-never", None)
    cert_manager_says("cert-good", 60)
    kubectl("rollout", "status", "deployment/cert-front", "-n", NS, "--timeout=120s")
    # What a controller would write: where the addresses are answered.
    ip = kubectl("get", "node", node, "-o", "jsonpath={.status.addresses[?(@.type=='InternalIP')].address}")
    for name in ("cert-soon", "cert-past", "cert-fine", "cert-stranger"):
        kubectl("patch", "ingress", name, "-n", NS, "--subresource=status", "--type=merge", "-p", json.dumps({"status": {"loadBalancer": {"ingress": [{"ip": ip}]}}}))
    kubectl("patch", "gateways.gateway.networking.k8s.io", "cert-gate", "-n", NS, "--subresource=status", "--type=merge", "-p",
            json.dumps({"status": {"addresses": [{"type": "IPAddress", "value": ip}]}}))


def job(name: str, script: str, retries: int, schedule: str = "", volume: str = "", restart: str = "Never", settings: str = "") -> str:
    """A Job, or with a `schedule` a CronJob, that runs `script`. `volume` is a directory of the node, mounted at /data;
    `settings` a ConfigMap that may be missing, as environment variables."""
    pod = {"restartPolicy": restart, "containers": [{"name": "work", "image": "busybox:1.36", "command": ["sh", "-c", script]}]}
    if volume:
        pod["volumes"] = [{"name": "data", "hostPath": {"path": volume, "type": "DirectoryOrCreate"}}]
        pod["containers"][0]["volumeMounts"] = [{"name": "data", "mountPath": "/data"}]
    if settings:
        pod["containers"][0]["envFrom"] = [{"configMapRef": {"name": settings, "optional": True}}]
    spec = {"backoffLimit": retries, "template": {"spec": pod}}
    meta = {"name": name, "namespace": NS}
    if schedule:
        return json.dumps({"apiVersion": "batch/v1", "kind": "CronJob", "metadata": meta, "spec": {"schedule": schedule, "jobTemplate": {"spec": spec}}})
    return json.dumps({"apiVersion": "batch/v1", "kind": "Job", "metadata": meta, "spec": spec})


JOBS = (
    # Fails until somebody creates the table, here a ConfigMap; run again after that, it works.
    job("broken-job", '[ -n "$TABLE" ] && echo migrated && exit 0; echo "migration failed: no such table: orders"; exit 3', retries=1, settings="orders-table"),
    # Fails once, then works: Kubernetes' own second attempt is the fix, so nobody should hear of it.
    job("retried-job", "[ -e /data/tried ] && exit 0; touch /data/tried; exit 1", retries=3, volume="/tmp/zq-retried-job"),
    # The same, but Kubernetes starts it again in the same pod.
    job("restarted-job", "[ -e /data/tried ] && exit 0; touch /data/tried; exit 1", retries=3, volume="/tmp/zq-restarted-job", restart="OnFailure"),
    job("broken-cron", "echo 'backup target is not reachable'; exit 1", retries=0, schedule="* * * * *"),
    # Its next run by itself is a year away. deploy() runs it once by hand.
    job("yearly-cron", "echo 'report server is not reachable'; exit 1", retries=0, schedule="0 0 1 1 *"),
)

# A real volume of 64 MiB: a disk of its own on the node (deploy() makes it), as kind's default storage doesn't report how
# full it is. The app fills 60 MiB of it. The storage class allows bigger volumes, but nothing in kind makes them bigger:
# grow_small_disk() does what a cloud's storage driver would.
SMALL_DISK = "/mnt/zq-small-disk"


def full_volume(node: str) -> str:
    return f"""
apiVersion: storage.k8s.io/v1
kind: StorageClass
metadata: {{name: zq-small-disk}}
provisioner: kubernetes.io/no-provisioner
volumeBindingMode: WaitForFirstConsumer
allowVolumeExpansion: true
---
apiVersion: v1
kind: PersistentVolume
metadata: {{name: zq-small-disk}}
spec:
  capacity: {{storage: 64Mi}}
  accessModes: [ReadWriteOnce]
  storageClassName: zq-small-disk
  local: {{path: {SMALL_DISK}}}
  nodeAffinity:
    required:
      nodeSelectorTerms:
        - matchExpressions: [{{key: kubernetes.io/hostname, operator: In, values: ["{node}"]}}]
---
apiVersion: v1
kind: PersistentVolumeClaim
metadata: {{name: full-data, namespace: {NS}}}
spec:
  accessModes: [ReadWriteOnce]
  storageClassName: zq-small-disk
  resources: {{requests: {{storage: 64Mi}}}}
---
apiVersion: apps/v1
kind: Deployment
metadata: {{name: disk-app, namespace: {NS}}}
spec:
  replicas: 1
  selector: {{matchLabels: {{app: disk-app}}}}
  template:
    metadata: {{labels: {{app: disk-app}}}}
    spec:
      containers:
        - name: app
          image: busybox:1.36
          command: ["sh", "-c", "dd if=/dev/zero of=/data/fill bs=1M count=60; sleep 1000000"]
          volumeMounts: [{{name: data, mountPath: /data}}]
      volumes: [{{name: data, persistentVolumeClaim: {{claimName: full-data}}}}]
"""


# New versions of apps that worked, none of which crashes: (what the server must call it, words its cause must have, patch).
NEVER_STARTS = {
    "unready": ("probe_failing", "Readiness probe failed", {"containers": [
        {"name": "nginx", "readinessProbe": {"httpGet": {"path": "/no-such-page", "port": 80}, "periodSeconds": 5}}]}),
    "nomount": ("config_missing", "secret 'not-created' doesn't exist", {
        "volumes": [{"name": "certs", "secret": {"secretName": "not-created"}}],
        "containers": [{"name": "nginx", "volumeMounts": [{"name": "certs", "mountPath": "/certs"}]}]}),
    "badcommand": ("cannot_start", "/no/such/program", {"containers": [{"name": "nginx", "command": ["/no/such/program"]}]}),
}


# Two apps that work until somebody makes them ask for more than any node has, and one that asked for that from the start.
BIG_DB = f"""
apiVersion: apps/v1
kind: StatefulSet
metadata: {{name: big-db, namespace: {NS}}}
spec:
  replicas: 2
  serviceName: big-db
  selector: {{matchLabels: {{app: big-db}}}}
  template:
    metadata: {{labels: {{app: big-db}}}}
    spec:
      containers:
        - name: db
          image: nginx:alpine
          resources: {{requests: {{memory: 64Mi}}}}
"""


def hungry(name: str, requests: str, ready_from: int = 0) -> str:
    """An app that works and asks for much more than it uses. With `ready_from`, it is ready only while it asks for that many
    thousandths of a CPU: one that can't do with less."""
    web = {"name": "web", "image": "nginx:alpine", "resources": {"requests": json.loads(requests)}}
    if ready_from:
        web["env"] = [{"name": "ASKS", "valueFrom": {"resourceFieldRef": {"containerName": "web", "resource": "requests.cpu", "divisor": "1m"}}}]
        web["readinessProbe"] = {"exec": {"command": ["sh", "-c", f'[ "$ASKS" -ge {ready_from} ]']}, "periodSeconds": 2}
    template = {"metadata": {"labels": {"app": name}}, "spec": {"containers": [web]}}
    return json.dumps({"apiVersion": "apps/v1", "kind": "Deployment", "metadata": {"name": name, "namespace": NS},
                       "spec": {"replicas": 1, "selector": {"matchLabels": {"app": name}}, "template": template}})


# Growth item 2: three apps that work and ask for more than they use. The last has an autoscaler that counts in percent of it.
HUNGRY = (
    hungry("idle-app", '{"cpu": "300m", "memory": "400Mi"}'),
    hungry("needs-it", '{"cpu": "300m"}', ready_from=300),
    hungry("autoscaled", '{"cpu": "300m"}'),
    json.dumps({"apiVersion": "autoscaling/v2", "kind": "HorizontalPodAutoscaler", "metadata": {"name": "autoscaled", "namespace": NS},
                "spec": {"scaleTargetRef": {"apiVersion": "apps/v1", "kind": "Deployment", "name": "autoscaled"}, "minReplicas": 1, "maxReplicas": 1,
                         "metrics": [{"type": "Resource", "resource": {"name": "cpu", "target": {"type": "Utilization", "averageUtilization": 50}}}]}}),
)
# name -> (workload, container, the request that is far too high, the one its working copies ask for)
TOO_HIGH = {
    "big-web-": ("deployment/big-web", "nginx", "cpu=500", "cpu=100m"),
    "big-db-": ("statefulset/big-db", "db", "memory=9000Gi", "memory=64Mi"),
}


def kubectl(*args: str, stdin: str | None = None, check: bool = True) -> str:
    res = subprocess.run(["kubectl", *args], input=stdin, capture_output=True, text=True, timeout=180, check=False)
    if check and res.returncode != 0:
        raise SystemExit(f"kubectl {' '.join(args)} failed: {res.stderr.strip()}")
    return res.stdout.strip()


class Api:
    def __init__(self, base: str, jwt: str, cluster_id: str):
        self.base, self.jwt, self.cluster_id = base.rstrip("/"), jwt, cluster_id

    def call(self, method: str, path: str, body: dict | None = None, **query: str) -> dict:
        url = f"{self.base}{path}"
        if query:
            url += "?" + urllib.parse.urlencode(query)
        headers = {"Authorization": f"Bearer {self.jwt}"}
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8") or "{}")

    def issues(self) -> list[dict]:
        return self.call("GET", f"/clusters/{self.cluster_id}").get("issues") or []

    def actions(self) -> dict[str, dict]:
        acts = self.call("GET", f"/clusters/{self.cluster_id}/remediation-status").get("actions") or []
        return {a["action_id"]: a for a in acts}


def deploy() -> None:
    kubectl("create", "namespace", NS)
    # A good revision first, then a tag that doesn't exist: the fix is to go back to the good one.
    kubectl("create", "deployment", "web", "--image=nginx:alpine", "-n", NS)
    kubectl("rollout", "status", "deployment/web", "-n", NS, "--timeout=120s")
    kubectl("set", "image", "deployment/web", "nginx=nginx:zq-does-not-exist", "-n", NS)
    # A healthy workload for the runbook check (item 20): no other fix touches it, so no loop guard is in the way.
    kubectl("create", "deployment", "rb-app", "--image=nginx:alpine", "-n", NS)
    for name in NEVER_STARTS:
        kubectl("create", "deployment", name, "--image=nginx:alpine", "-n", NS)
    # A kind node is a container of the same name.
    node = kubectl("get", "nodes", "-o", "jsonpath={.items[0].metadata.name}")
    subprocess.run(["docker", "exec", node, "sh", "-c", f"mkdir -p {SMALL_DISK} && mount -t tmpfs -o size=64m tmpfs {SMALL_DISK}"],
                   check=True, timeout=60)
    for manifest in (OOM_APP, CRASHER, SLOWFAIL, OOM_STS, LONELY, KILLED, WAITING_INIT, BIG_DB, *JOBS, *SERVICES, *ROUTES, *HUNGRY, full_volume(node)):
        kubectl("apply", "-f", "-", stdin=manifest)
    for name, cpu in (("big-web", "100m"), ("big-new", "500")):  # without copies until it asks for that: big-new must never run
        kubectl("create", "deployment", name, "--image=nginx:alpine", "--replicas=0", "-n", NS)
        kubectl("set", "resources", f"deployment/{name}", f"--requests=cpu={cpu}", "-n", NS)
        kubectl("scale", f"deployment/{name}", "--replicas=1", "-n", NS)
    kubectl("create", "job", "yearly-by-hand", "--from=cronjob/yearly-cron", "-n", NS)
    deploy_certificates(node)


def wait_for_plans(api: Api, expected: dict[str, str], timeout: int = 480) -> dict[str, dict]:
    """Waits until every workload (by pod-name prefix) is reported with the expected kind of plan."""
    deadline = time.time() + timeout
    found: dict[str, dict] = {}
    while time.time() < deadline:
        found = {}
        for issue in api.issues():
            if issue.get("namespace") != NS:
                continue
            for prefix, kind in expected.items():
                if issue.get("pod_name", "").startswith(prefix):
                    plan = issue.get("fix_plan") or {}
                    if plan.get("kind") == kind:
                        found[prefix] = issue
        print(f"plans so far: { {p: i['fix_plan']['kind'] for p, i in found.items()} }", flush=True)
        if len(found) == len(expected):
            return found
        time.sleep(5)
    print(json.dumps(api.issues(), indent=2, default=str))
    raise SystemExit(f"Not every workload got the expected plan: wanted {expected}, got { {p: i['fix_plan'].get('kind') for p, i in found.items()} }")


def heal(api: Api, issue: dict, action: str | None = None) -> str:
    """Asks for the issue's proposed fix, or for `action`."""
    action = action or issue["fix_plan"]["action"]
    res = api.call(
        "POST",
        f"/clusters/{api.cluster_id}/self-heal",
        pod_name=issue["pod_name"],
        namespace=NS,
        action=action,
    )
    print(f"self-heal {issue['pod_name']} ({action}): {res.get('verification_state')} {res.get('action_id')}", flush=True)
    if res.get("verification_state") != "QUEUED_FOR_AGENT" or not res.get("action_id"):
        raise SystemExit(f"Self-heal for {issue['pod_name']} was not queued: {res}")
    return res["action_id"]


# The server expires a waiting fix when the error it was for went away before the agent got it (item 26). A workload
# that fails on and off (slowfail) can be between failures right then; the product's answer is a new fix once the error
# is back, so that is what the test does too, a few times at most.
ERROR_WENT_AWAY = "the error it was for went away before it ran"
MAX_REQUEUES = 3


def requeue_if_error_went_away(api: Api, action_ids: dict[str, str], acts: dict, requeues: dict[str, int]) -> None:
    for name, aid in list(action_ids.items()):
        act = acts.get(aid) or {}
        if act.get("status") != "EXPIRED":
            continue
        if ERROR_WENT_AWAY not in (act.get("verification_details") or ""):
            raise SystemExit(f"The fix for {name} expired: {act.get('verification_details')}")
        if requeues.get(name, 0) >= MAX_REQUEUES:
            raise SystemExit(f"The fix for {name} expired {MAX_REQUEUES + 1} times: its error kept going away before it ran")
        issue = next(
            (i for i in api.issues() if i.get("namespace") == NS and i.get("pod_name", "").startswith(name)
             and (i.get("fix_plan") or {}).get("action")),
            None,
        )
        if issue is None:
            print(f"{name}: fix expired (error went away); waiting for the error to come back", flush=True)
            continue
        requeues[name] = requeues.get(name, 0) + 1
        print(f"{name}: fix expired (error went away); queuing a new one ({requeues[name]}/{MAX_REQUEUES})", flush=True)
        action_ids[name] = heal(api, issue)


def wait_for_outcomes(api: Api, action_ids: dict[str, str], timeout: int = 420) -> dict[str, dict]:
    """The agent's report for every fix. `action_ids` is updated when a fix has to be queued again."""
    deadline = time.time() + timeout
    requeues: dict[str, int] = {}
    while time.time() < deadline:
        acts = api.actions()
        requeue_if_error_went_away(api, action_ids, acts, requeues)
        # Only the agent's own report counts: the ack handler records what it saw as "[Before -> After: ...]".
        done = {
            name: acts[aid]
            for name, aid in action_ids.items()
            if acts.get(aid, {}).get("status") in TERMINAL and "[Before -> After" in (acts[aid].get("verification_details") or "")
        }
        print(f"outcomes so far: { {n: a['status'] for n, a in done.items()} }", flush=True)
        if len(done) == len(action_ids):
            return done
        time.sleep(5)
    raise SystemExit(f"Not every fix finished in {timeout}s: {api.actions()}")


def wait_for_status(api: Api, action_id: str, status: str, timeout: int) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        act = api.actions().get(action_id) or {}
        print(f"{action_id}: {act.get('status')}", flush=True)
        if act.get("status") == status:
            return act
        time.sleep(5)
    return api.actions().get(action_id) or {}


# Fixes checked with a dry run in approval mode: (workload, pod label, action). Together they send every kind of change
# a fix makes with --dry-run=server: the restart's patch, rollout undo, set resources and (OnDelete) delete pod.
DRY_RUN_CASES = (
    ("deployment/oom-app", "app=oom-app", "restart"),
    ("deployment/web", "app=web", "rollback"),
    ("statefulset/oom-sts", "app=oom-sts", "scale_memory"),
)


def check_dry_run(api: Api, expect) -> None:
    """Item 19: a fix waiting for approval is checked with a server-side dry run that changes nothing.

    Runs last: it switches the cluster to approval mode, which would hold the other fixes."""
    api.call("PUT", f"/clusters/{api.cluster_id}/policy", body={"mode": "approve", "max_actions_per_hour": 100})
    queued: dict[str, tuple[str, str, str]] = {}
    for workload, label, action in DRY_RUN_CASES:
        pod = kubectl("get", "pods", "-n", NS, "-l", label, "-o", "jsonpath={.items[0].metadata.name}")
        uid = kubectl("get", "pod", pod, "-n", NS, "-o", "jsonpath={.metadata.uid}")
        generation = kubectl("get", workload, "-n", NS, "-o", "jsonpath={.metadata.generation}")
        res = api.call("POST", f"/clusters/{api.cluster_id}/self-heal", pod_name=pod, namespace=NS, action=action)
        ok = res.get("status") == "PENDING_APPROVAL" and bool(res.get("action_id"))
        expect(ok, f"in approval mode a {action} of {workload} waits for approval (is {res.get('status')}: {res.get('message')})")
        if ok:
            queued[res["action_id"]] = (workload, generation, f"{pod}:{uid}")

    results: dict[str, dict] = {}
    deadline = time.time() + 120
    while queued and time.time() < deadline:
        listed = api.call("GET", "/remediations/approvals", status="PENDING_APPROVAL").get("approvals") or []
        for item in listed:
            dry = item.get("dry_run") or {}
            if item["action_id"] in queued and dry.get("state") in ("PASSED", "FAILED", "NO_ANSWER", "UNAVAILABLE"):
                results[item["action_id"]] = item
        print(f"dry runs answered: { {aid: r['dry_run']['state'] for aid, r in results.items()} }", flush=True)
        if len(results) == len(queued):
            break
        time.sleep(3)

    for action_id, (workload, generation, pod_and_uid) in queued.items():
        item = results.get(action_id) or {}
        dry = item.get("dry_run") or {}
        commands = dry.get("commands") or []
        expect(dry.get("state") == "PASSED",
               f"the dry run of the {item.get('action_type')} of {workload} passes (is {dry.get('state')}: {dry.get('details')} {dry.get('stderr')})")
        expect(bool(commands) and all(c.endswith("--dry-run=server") for c in commands),
               f"every change of the {workload} dry run was sent with --dry-run=server (sent {commands})")
        expect(not any(c.startswith("kubectl rollout restart") for c in commands),
               "a restart is dry-run as the patch kubectl makes (rollout restart has no --dry-run flag)")
        expect((item.get("preview") or {}).get("workload") == workload.split("/", 1)[1],
               f"the preview names {workload}")
        after = kubectl("get", workload, "-n", NS, "-o", "jsonpath={.metadata.generation}")
        expect(after == generation, f"the dry run changed nothing on {workload} (generation {generation} -> {after})")
        pod, uid = pod_and_uid.split(":", 1)
        now_uid = kubectl("get", "pod", pod, "-n", NS, "-o", "jsonpath={.metadata.uid}", check=False)
        expect(now_uid == uid, f"pod {pod} was not deleted or replaced by the dry run")
        if workload.startswith("statefulset/"):
            check_moved_on(api, expect, workload, action_id)
        else:
            api.call("POST", f"/remediations/{action_id}/reject")


def check_moved_on(api: Api, expect, workload: str, action_id: str) -> None:
    """v5 item 6: a fix waiting for approval expires when its StatefulSet gets another version, and only then."""
    kubectl("annotate", workload, "-n", NS, "zelqora.test/touched=1")  # not a new version: its pod template is the same
    time.sleep(15)  # several reports of the agent (it reports every 2 s here)
    act = api.actions().get(action_id) or {}
    expect(act.get("status") == "PENDING_APPROVAL", f"a change outside the pod template doesn't expire the fix (is {act.get('status')})")
    kubectl("set", "env", workload, "-n", NS, "ZQ_NEW_VERSION=1")
    act = wait_for_status(api, action_id, "EXPIRED", timeout=120)
    expect(act.get("status") == "EXPIRED" and "moved to another version" in (act.get("verification_details") or ""),
           f"the fix waiting on {workload} expires once it has a new version (is {act.get('status')}: {act.get('verification_details')})")


def crash_with(message: str) -> str:
    """A patch that makes the `api` Deployment's container print `message` and exit."""
    command = ["sh", "-c", f"echo '{message}'; exit 1"]
    return json.dumps({"spec": {"template": {"spec": {"containers": [{"name": "nginx", "command": command}]}}}})


def check_new_version_crashes(api: Api, expect) -> None:
    """A version without a readiness probe that crashes: Kubernetes calls its rollout finished, so no old copy is left.

    The fix is still to go back, past the revision a useless restart adds and past a second version that crashes too."""
    # The checks before this one used the hour's 6 fixes. Until now the cluster had no policy, which runs a person's
    # fix at once, as "auto" does; check_dry_run covers approvals.
    api.call("PUT", f"/clusters/{api.cluster_id}/policy", body={"mode": "auto", "max_actions_per_hour": 100})
    kubectl("create", "deployment", "api", "--image=nginx:alpine", "--replicas=2", "-n", NS)
    kubectl("rollout", "status", "deployment/api", "-n", NS, "--timeout=120s")
    good = kubectl("get", "deployment/api", "-n", NS, "-o", "jsonpath={.metadata.annotations.deployment\\.kubernetes\\.io/revision}")
    kubectl("patch", "deployment/api", "-n", NS, "-p", crash_with("Error: cannot reach the database"))
    issue = wait_for_plans(api, {"api-": "crash_after_rollout"}, timeout=120)["api-"]
    plan = issue["fix_plan"]
    updated = kubectl("get", "deployment/api", "-n", NS, "-o", "jsonpath={.status.updatedReplicas}")
    expect(plan["action"] == "rollback" and plan["rollback_to"] == good,
           f"a new version that crashes -> back to revision {good}, with {updated} of 2 copies updated (is {plan['action']} to {plan['rollback_to']})")

    act = wait_for_outcomes(api, {"api-": heal(api, issue, "restart")})["api-"]
    expect(act["status"] in ("FAILED", "UNVERIFIED"), f"a restart doesn't fix it (is {act['status']})")
    kubectl("patch", "deployment/api", "-n", NS, "-p", crash_with("Error: the hotfix is broken too"))
    kubectl("rollout", "status", "deployment/api", "-n", NS, "--timeout=120s", check=False)
    time.sleep(10)  # several reports of the agent (it reports every 2 s here)
    issue = wait_for_plans(api, {"api-": "crash_after_rollout"}, timeout=180)["api-"]
    expect(issue["fix_plan"]["rollback_to"] == good,
           f"after a restart and a second broken version the target is still revision {good} (is {issue['fix_plan']['rollback_to']})")

    act = wait_for_outcomes(api, {"api-": heal(api, issue)})["api-"]
    print(f"api-: {act['status']} :: {act['proposed_command']} :: {act['verification_details']}", flush=True)
    command = kubectl("get", "deployment/api", "-n", NS, "-o", "jsonpath={.spec.template.spec.containers[0].command}")
    ready = kubectl("get", "deployment/api", "-n", NS, "-o", "jsonpath={.status.readyReplicas}")
    expect(act["status"] == "COMPLETED", f"the rollback is verified (is {act['status']})")
    expect(f"--to-revision={good}" in (act["proposed_command"] or ""), f"the approved command names the revision (is {act['proposed_command']})")
    expect(command == "" and ready == "2", f"api runs the version that worked, 2 copies ready (command '{command}', ready {ready})")


def release_versions_that_never_start(api: Api) -> dict[str, str]:
    """Releases them, and a slow app, early: their errors develop while other checks run. Returns the revisions to go back to."""
    good = {}
    for name, (_kind, _words, pod_spec) in NEVER_STARTS.items():
        kubectl("rollout", "status", f"deployment/{name}", "-n", NS, "--timeout=120s")
        good[name] = kubectl("get", f"deployment/{name}", "-n", NS, "-o", "jsonpath={.metadata.annotations.deployment\\.kubernetes\\.io/revision}")
    time.sleep(10)  # several reports of the agent (it reports every 2 s here): ZELQORA has seen the good versions
    for name, (_kind, _words, pod_spec) in NEVER_STARTS.items():
        kubectl("patch", f"deployment/{name}", "-n", NS, "-p", json.dumps({"spec": {"template": {"spec": pod_spec}}}))
    kubectl("apply", "-f", "-", stdin=SLOW_START)
    for workload, container, too_high, _enough in TOO_HIGH.values():
        kubectl("rollout", "status", workload, "-n", NS, "--timeout=120s")
        kubectl("set", "resources", workload, "-n", NS, "-c", container, f"--requests={too_high}")
    return good


def check_versions_that_never_start(api: Api, expect, good: dict[str, str]) -> None:
    """v5 item 25: an app that never becomes ready, a pod stuck while starting and a container that can't be started are
    reported with their cause and rolled back to the version before; an app that only starts slowly is not reported."""
    issues = wait_for_plans(api, {f"{name}-": kind for name, (kind, _words, _spec) in NEVER_STARTS.items()}, timeout=240)
    for name, (_kind, words, _spec) in NEVER_STARTS.items():
        issue = issues[f"{name}-"]
        plan = issue["fix_plan"]
        print(f"{name}: {issue['status']} :: {plan['problem']} :: {plan['fix']}", flush=True)
        expect(words in plan["problem"], f"{name}: the cause is named (is {plan['problem']})")
        expect(plan["action"] == "rollback" and plan["rollback_to"] == good[name],
               f"{name}: the new version caused it -> back to revision {good[name]} (is {plan['action']} to {plan['rollback_to']})")
    outcomes = wait_for_outcomes(api, {prefix: heal(api, issue) for prefix, issue in issues.items()})
    for prefix, act in outcomes.items():
        expect(act["status"] == "COMPLETED", f"{prefix[:-1]}: the rollback is verified (is {act['status']}: {act['verification_details']})")

    ready = kubectl("get", "deployment/slow-start", "-n", NS, "-o", "jsonpath={.status.readyReplicas}")
    rows = api.call("GET", "/incidents", cluster_id=api.cluster_id, namespace=NS, limit="200")
    reported = [i["issue_type"] for i in rows if (i.get("pod_name") or "").startswith("slow-start-")]
    expect(ready == "1" and not reported, f"an app that only starts slowly is never reported (ready {ready}, incidents {reported})")


def wait_for_dry_runs(api: Api, action_ids, timeout: int = 120) -> dict[str, dict]:
    """The waiting fixes whose dry run was answered, by the name of their pod, job or volume."""
    checked: dict[str, dict] = {}
    deadline = time.time() + timeout
    while len(checked) < len(action_ids) and time.time() < deadline:
        time.sleep(3)
        for item in api.call("GET", "/remediations/approvals", status="PENDING_APPROVAL").get("approvals") or []:
            if item["action_id"] in action_ids and (item.get("dry_run") or {}).get("state") in ("PASSED", "FAILED", "NO_ANSWER", "UNAVAILABLE"):
                checked[item["pod_name"]] = item
    return checked


def check_requests_no_node_has(api: Api, expect) -> None:
    """v5 item 26: an app that asks for more than any node has gets the request its working copies need, measured by a real
    metrics-server, once somebody approved it. One that never ran is explained, and gets no number."""
    api.call("PUT", f"/clusters/{api.cluster_id}/policy",
             body={"mode": "approve", "max_actions_per_hour": 100, "allowed_actions": ["restart", "rollback", "lower_requests"]})
    issues: dict[str, dict] = {}
    deadline = time.time() + 300  # a pod is reported once it waited for 2 minutes
    while time.time() < deadline:
        issues = {p: i for i in api.issues() for p in (*TOO_HIGH, "big-new-") if i.get("namespace") == NS and i.get("pod_name", "").startswith(p)}
        print(f"requests so far: { {p: (i.get('requests') or {}).get('why') for p, i in issues.items()} }", flush=True)
        if "big-new-" in issues and all((issues.get(p) or {}).get("fix_plan", {}).get("action") for p in TOO_HIGH):
            break
        time.sleep(5)

    new = issues.get("big-new-") or {}
    plan = new.get("fix_plan") or {}
    expect("asks for 500 CPUs" in plan.get("problem", "") and plan.get("action") is None and "hasn't measured" in plan.get("fix", ""),
           f"an app that never ran is explained and gets no number (is {plan})")
    asked: dict[str, tuple[str, str]] = {}
    for prefix, (workload, container, _too_high, enough) in TOO_HIGH.items():
        issue = issues.get(prefix) or {}
        plan = issue.get("fix_plan") or {}
        print(f"{prefix[:-1]}: {plan.get('problem')} :: {plan.get('fix')} :: {plan.get('command')}", flush=True)
        ok = plan.get("action") == "lower_requests" and plan.get("target_size") == f"{container}:{enough}"
        expect(ok, f"{workload}: the request goes back to {enough} (is {plan.get('action')} {plan.get('target_size')}, {issue.get('requests')})")
        if ok:
            res = api.call("POST", f"/clusters/{api.cluster_id}/self-heal", pod_name=issue["pod_name"], namespace=NS, action="lower_requests")
            expect(res.get("status") == "PENDING_APPROVAL" and bool(res.get("action_id")), f"{workload}: it waits for approval (is {res.get('status')}: {res.get('message')})")
            asked[prefix] = (res.get("action_id") or "", issue["pod_name"])

    checked = wait_for_dry_runs(api, {action_id for action_id, _pod in asked.values()})
    for prefix, (action_id, pod) in asked.items():
        workload, container, too_high, enough = TOO_HIGH[prefix]
        resource = enough.split("=")[0]
        request = f"jsonpath={{.spec.template.spec.containers[?(@.name=='{container}')].resources.requests.{resource}}}"
        dry = (checked.get(pod) or {}).get("dry_run") or {}
        expect(dry.get("state") == "PASSED", f"{workload}: Kubernetes would accept the change (is {dry.get('state')}: {dry.get('details')} {dry.get('stderr')})")
        now = kubectl("get", workload, "-n", NS, "-o", request)
        expect(f"{resource}={now}" == too_high, f"{workload}: nothing changed before the approval (asks for {now})")
        api.call("POST", f"/remediations/{action_id}/approve")
        act = wait_for_status(api, action_id, "COMPLETED", timeout=240)
        print(f"{prefix[:-1]}: {act.get('status')} :: {act.get('verification_details')}", flush=True)
        now = kubectl("get", workload, "-n", NS, "-o", request)
        ready = kubectl("get", workload, "-n", NS, "-o", "jsonpath={.status.readyReplicas}/{.spec.replicas} {.status.updatedReplicas}")
        expect(act.get("status") == "COMPLETED" and f"{resource}={now}" == enough, f"{workload}: asks for {enough} once approved (is {act.get('status')}, {now})")
        expect(ready in ("1/1 1", "2/2 2"), f"{workload}: every copy runs the new version (ready {ready})")


def check_lower_from_costs(api: Api, expect) -> None:
    """Growth item 2: the Costs page names the apps that ask for much more than they use. Lowered from there it waits for
    approval, then really happens; an app that doesn't get ready with less goes back to what it asked for."""
    def report() -> tuple[dict[str, dict], str]:
        costs = api.call("GET", "/cost-radar")
        apps = {a["name"]: a for a in costs.get("apps") or [] if a["cluster_id"] == api.cluster_id and a["namespace"] == NS}
        return apps, " ".join(t for n in costs.get("apps_notes") or [] if n["cluster_id"] == api.cluster_id for t in n["texts"])

    def asks(name: str) -> dict:
        return json.loads(kubectl("get", f"deployment/{name}", "-n", NS, "-o", "jsonpath={.spec.template.spec.containers[0].resources.requests}"))

    apps, notes = {}, ""
    deadline = time.time() + 180
    while time.time() < deadline:
        apps, notes = report()
        print(f"apps that ask for too much so far: {sorted(apps)} :: {notes}", flush=True)
        if {"idle-app", "needs-it"} <= apps.keys() and "autoscaled" in notes:
            break
        time.sleep(5)
    idle = apps.get("idle-app") or {}
    expect(idle.get("asked") == {"cpu": 0.3, "memory": 400} and idle.get("lower_to") == {"cpu": 0.1, "memory": 128} and idle.get("measured_seconds", 0) >= 60
           and idle.get("monthly_saving_usd", 0) > 0, f"an app that asks for much more than it uses is named with what is enough (is {idle})")
    expect("autoscaled" not in apps and f"counts copies in percent of the request: {NS}/autoscaled" in notes, f"one whose autoscaler works with the request is left out, and that is said (is {notes})")
    if not {"idle-app", "needs-it"} <= apps.keys():
        return expect(False, f"both apps are named (are {sorted(apps)})")

    action_ids = {}
    for name in ("idle-app", "needs-it"):
        res = api.call("POST", "/cost-radar/lower-request", body={"cluster_id": api.cluster_id, "namespace": NS, "kind": "Deployment", "name": name, "container": "web"})
        expect(res.get("status") == "PENDING_APPROVAL", f"{name}: the lower request waits for approval (is {res})")
        action_ids[name] = res["action_id"]
    checked = {a["action_id"]: a for a in wait_for_dry_runs(api, set(action_ids.values())).values()}
    for name, action_id in action_ids.items():
        dry = (checked.get(action_id) or {}).get("dry_run") or {}
        expect(dry.get("state") == "PASSED", f"{name}: Kubernetes would accept the change (is {dry.get('state')}: {dry.get('details')})")
        expect(asks(name)["cpu"] == "300m", f"{name}: nothing changed before the approval (asks for {asks(name)})")
        api.call("POST", f"/remediations/{action_id}/approve")
    lowered = wait_for_status(api, action_ids["idle-app"], "COMPLETED", timeout=240)
    print(f"idle-app: {lowered.get('status')} :: {lowered.get('verification_details')}", flush=True)
    expect(lowered.get("status") == "COMPLETED" and asks("idle-app") == {"cpu": "100m", "memory": "128Mi"}, f"idle-app asks for less once approved (is {lowered.get('status')}, {asks('idle-app')})")
    undone = wait_for_status(api, action_ids["needs-it"], "FAILED", timeout=240)
    print(f"needs-it: {undone.get('status')} :: {undone.get('verification_details')}", flush=True)
    ready = kubectl("get", "deployment/needs-it", "-n", NS, "-o", "jsonpath={.status.readyReplicas}")
    expect(undone.get("status") == "FAILED" and undone.get("rolled_back") is True and asks("needs-it") == {"cpu": "300m"} and ready == "1",
           f"an app that isn't ready with less asks for what it did before, and works (is {undone.get('status')}, rolled back {undone.get('rolled_back')}, {asks('needs-it')}, ready {ready})")
    time.sleep(6)  # a few reports later
    apps, _notes = report()
    fix = (apps.get("needs-it") or {}).get("fix") or {}
    expect("idle-app" not in apps and fix.get("status") == "FAILED" and fix.get("rolled_back") is True, f"the page names only the other one still, with how it ended (is {sorted(apps)}, {fix})")


def check_failed_jobs_and_full_volume(api: Api, expect) -> None:
    """v5 item 27: a job Kubernetes gave up on, a CronJob whose runs fail and a volume that is almost full are reported with
    their cause, once each; a job whose second attempt works never is. Running it again and a bigger volume wait for approval
    and then really happen. Each incident closes when the problem is over."""
    def incidents(name: str) -> list[dict]:
        rows = api.call("GET", "/incidents", cluster_id=api.cluster_id, namespace=NS, limit="200")
        return [i for i in rows if (i.get("pod_name") or "").startswith(name)]

    issues = wait_for_plans(api, {"broken-job": "job_failed", "broken-cron": "job_failed", "yearly-cron": "job_failed", "full-data": "volume_full"}, timeout=180)
    for name, status, words, action in (
        ("broken-job", "JobFailed", "exit code 3", "rerun_job"), ("yearly-cron", "CronJobFailed", "exit code 1", "rerun_job"),
        ("broken-cron", "CronJobFailed", "exit code 1", None),  # it runs every minute anyway
        ("full-data", "VolumeAlmostFull", "% full", "grow_volume"),
    ):
        issue = issues[name]
        plan = issue["fix_plan"]
        print(f"{name}: {issue['status']} :: {plan['problem']} :: {plan['fix']} :: {plan['command']}", flush=True)
        expect(issue["pod_name"] == name and issue["status"] == status, f"{name} is reported by its own name (is {issue['pod_name']}, {issue['status']})")
        expect(words in issue["message"], f"{name}: the cause is named (is {issue['message']})")
        expect(plan["action"] == action, f"{name}: the fix offered is {action} (is {plan['action']})")
        expect(action is None or plan.get("needs_approval") is True, f"{name}: the plan says that it waits for approval")
    expect("no such table: orders" in (issues["broken-job"].get("log_tail") or ""), "the failed job's log is shown")
    expect("disk-app-" in issues["full-data"]["message"], "the pod that uses the full volume is named")
    percent = (issues["full-data"].get("volume") or {}).get("percent") or 0
    used = kubectl("exec", "-n", NS, "deployment/disk-app", "--", "df", "-P", "/data").split("%")[0].split()[-1]
    expect(abs(percent - int(used)) <= 1, f"the volume is as full as df says ({percent}% and {used}%)")

    worked = kubectl("get", "job/retried-job", "-n", NS, "-o", "jsonpath={.status.failed} {.status.succeeded}")
    expect(worked == "1 1" and not incidents("retried-job"), f"a job that works on its second attempt is never reported (attempts {worked})")
    worked = kubectl("get", "job/restarted-job", "-n", NS, "-o", "jsonpath={.status.succeeded}")
    expect(worked == "1" and not incidents("restarted-job"), f"nor is one whose pod Kubernetes restarted (succeeded {worked})")
    runs = kubectl("get", "events", "-n", NS, "--field-selector", "involvedObject.name=broken-cron,reason=SuccessfulCreate", "-o", "name").split()
    expect(len(runs) >= 2 and len(incidents("broken-cron")) == 1, f"a CronJob has one incident for all its {len(runs)} failed runs (has {len(incidents('broken-cron'))})")

    run_again_and_grow(api, expect, issues)
    kubectl("delete", "cronjob", "broken-cron", "-n", NS)
    deadline = time.time() + 120
    states: dict[str, list] = {}
    closed = ("broken-job", "full-data", "broken-cron")
    while time.time() < deadline:
        states = {name: [i["status"] for i in incidents(name)] for name in (*closed, "yearly-cron")}
        if all(states[name] == ["RESOLVED"] for name in closed):
            break
        time.sleep(5)
    expect(all(states[name] == ["RESOLVED"] for name in closed),
           f"the incidents close when the job worked, the volume has room again and the CronJob is deleted (are {states})")
    expect(states["yearly-cron"] == ["ACTIVE"], f"a run that failed again is still the same open incident (is {states['yearly-cron']})")
    plan = wait_for_plans(api, {"yearly-cron": "job_failed"}, timeout=60)["yearly-cron"]["fix_plan"]
    expect(plan.get("already_tried") is True and plan["fix"].startswith("It was run again and failed too."),
           f"and it says that running it again didn't help (says {plan['fix']})")


def check_services_without_pods(api: Api, expect) -> None:
    """Growth item 1, part A: each Service that leads to no ready pod is reported with the reason, and closes when it is put
    right. None of the others is: one that works, an app scaled to zero, a crashed app's, and the cluster's own."""
    issues = wait_for_plans(api, {name: "service_without_pods" for name in ("svc-app", "svc-port", "svc-gate")}, timeout=180)
    for name, reason, words in (
        ("svc-app", "labels", "app=svc-typo. The pods of Deployment svc-app have app=svc-app."),
        ("svc-port", "port", 'named "web", and its pods have no such port. They have http (80 TCP).'),
        ("svc-gate", "not_ready", GATE),
    ):
        issue = issues[name]
        print(f"{name}: {issue['message']} :: {issue['fix_plan']['fix']}", flush=True)
        expect((issue["pod_name"], issue["status"], (issue.get("service") or {}).get("reason")) == (name, "ServiceWithoutPods", reason)
               and words in issue["message"], f"{name}: the reason is named (is {issue.get('service')}: {issue['message']})")
        expect(issue["fix_plan"]["action"] is None, f"{name}: no fix is offered")

    named = None
    deadline = time.time() + 90
    while not named and time.time() < deadline:  # between two crashes its pod is ready for a moment
        named = next((i for i in api.issues() if i.get("pod_name", "").startswith("crasher-") and i.get("services")), None)
        time.sleep(0 if named else 2)
    expect(bool(named) and named["services"] == ["svc-crasher"] and "Service svc-crasher has no ready pod now" in named["fix_plan"]["problem"],
           f"the incident of a crashed app names its Service (is {(named or {}).get('services')})")
    for issue, address in ((named, "way-crash.example.com/"), (issues["svc-app"], "way-nopods.example.com/")):
        expect((issue or {}).get("addresses") == [address] and f"The address {address} leads there." in issue["fix_plan"]["problem"],
               f"and the address that leads there (is {(issue or {}).get('addresses')})")

    def found() -> dict[str, str]:
        rows = api.call("GET", "/incidents", cluster_id=api.cluster_id, limit="200")
        return {f"{i.get('namespace')}/{i.get('pod_name')}": i["status"] for i in rows if i.get("issue_type") == "ServiceWithoutPods"}

    bad = {f"{NS}/{name}" for name in ("svc-app", "svc-port", "svc-gate")}
    expect(set(found()) == bad, f"no other Service of the cluster ever got an incident (have {found()})")
    unread = [n for n in api.call("GET", f"/clusters/{api.cluster_id}").get("not_checked") or [] if "Service" in n]
    expect(not unread, f"every Service could be checked (says {unread})")

    kubectl("patch", "service", "svc-app", "-n", NS, "-p", json.dumps({"spec": {"selector": {"app": "svc-app"}}}))
    kubectl("patch", "service", "svc-port", "-n", NS, "-p", json.dumps({"spec": {"ports": [{"port": 80, "targetPort": "http"}]}}))
    gated = kubectl("get", "pods", "-n", NS, "-l", "app=svc-gate", "-o", "jsonpath={.items[0].metadata.name}")
    kubectl("patch", "pod", gated, "-n", NS, "--subresource=status", "-p", json.dumps({"status": {"conditions": [{"type": GATE, "status": "True"}]}}))
    deadline = time.time() + 60
    while set(found().values()) != {"RESOLVED"} and time.time() < deadline:
        time.sleep(3)
    expect(found() == dict.fromkeys(bad, "RESOLVED"), f"their incidents close once they lead to a ready pod (are {found()})")


def check_routes_without_service(api: Api, expect) -> None:
    """Growth item 1, part B: an Ingress or route to a missing Service or port is reported, and closes when it is put right. None
    of the others is: those that work, and those whose Service has no ready pod, which is the Service's or the app's incident."""
    wanted = {
        "way-typo": ("IngressWithoutService", "way-typo.example.com/ leads to Service svc-god, which doesn't exist. There is a Service svc-good."),
        "way-port": ("IngressWithoutService", "leads to port 81 of Service svc-good, which has no such port. It has 80."),
        "way-http": ("HTTPRouteWithoutService", "way-http.example.com/ leads to Service svc-none, which doesn't exist."),
        "way-grpc": ("GRPCRouteWithoutService", "leads to port 81 of Service svc-good, which has no such port. It has 80."),
    }
    issues = wait_for_plans(api, dict.fromkeys(wanted, "route_without_service"), timeout=120)
    for name, (status, words) in wanted.items():
        issue = issues[name]
        print(f"{name}: {issue['message']} :: {issue['fix_plan']['fix']}", flush=True)
        expect((issue["pod_name"], issue["status"]) == (name, status) and words in issue["message"],
               f"{name}: the reason is named (is {issue['status']}: {issue['message']})")
        expect(issue["fix_plan"]["action"] is None, f"{name}: no fix is offered")

    def found() -> dict[str, str]:
        rows = api.call("GET", "/incidents", cluster_id=api.cluster_id, limit="200")
        return {f"{i.get('namespace')}/{i.get('pod_name')}": i["status"] for i in rows if str(i.get("issue_type")).endswith("WithoutService")}

    bad = {f"{NS}/{name}" for name in wanted}
    expect(set(found()) == bad, f"no other Ingress or route ever got an incident (have {found()})")
    unread = [n for n in api.call("GET", f"/clusters/{api.cluster_id}").get("not_checked") or [] if "Ingress" in n or "Route" in n]
    expect(not unread, f"every Ingress and route could be checked (says {unread})")

    for right in (ingress("way-typo", "svc-good"), ingress("way-port", "svc-good"), gateway_route("HTTPRoute", "way-http", "svc-good"),
                  gateway_route("GRPCRoute", "way-grpc", "svc-good")):
        kubectl("apply", "-f", "-", stdin=right)
    deadline = time.time() + 60
    while set(found().values()) != {"RESOLVED"} and time.time() < deadline:
        time.sleep(3)
    expect(found() == dict.fromkeys(bad, "RESOLVED"), f"their incidents close once they lead to a Service (are {found()})")


def check_certificates(api: Api, expect) -> None:
    """Growth item 1, part C: a certificate that expires soon, has expired, or that cert-manager couldn't renew or issue is
    reported, and closes when it is replaced. Those that are fine never are, and what can't be known is said."""
    wanted = {
        "cert-soon": ("IngressCertificateExpires", "cert-soon.example.com shows a certificate that expires on "),
        "cert-past": ("IngressCertificateExpires", "cert-past.example.com shows a certificate that expired on "),
        "cert-gate": ("GatewayCertificateExpires", "cert-gate.example.com shows a certificate that expires on "),
        "cert-failed": ("CertificateNotRenewed", "cert-manager tried 3 times without success. cert-manager says: The certificate request has failed to complete and will be retried: the order is invalid."),
        "cert-never": ("CertificateNotRenewed", "cert-manager hasn't issued it yet. cert-manager says: Issuing certificate as Secret does not exist."),
    }
    issues = wait_for_plans(api, dict.fromkeys(wanted, "certificate_expires"), timeout=120)
    for name, (status, words) in wanted.items():
        issue = issues[name]
        print(f"{name}: {issue['message']} :: {issue['fix_plan']['fix']}", flush=True)
        expect((issue["pod_name"], issue["status"]) == (name, status) and words in issue["message"],
               f"{name}: the reason is named (is {issue['status']}: {issue['message']})")
        expect(issue["fix_plan"]["action"] is None, f"{name}: no fix is offered")
    expect(issues["cert-failed"].get("addresses") == ["cert-failed.example.com/"], "the Certificate names the address that uses it")

    def found() -> dict[str, str]:
        rows = api.call("GET", "/incidents", cluster_id=api.cluster_id, limit="200")
        return {f"{i.get('namespace')}/{i.get('pod_name')}": i["status"] for i in rows if "Certificate" in str(i.get("issue_type"))}

    bad = {f"{NS}/{name}" for name in wanted}
    expect(set(found()) == bad, f"no other certificate ever got an incident (have {found()})")
    unread = [n for n in api.call("GET", f"/clusters/{api.cluster_id}").get("not_checked") or [] if "ertificate" in n]
    expect(len(unread) == 1 and "(cert-stranger.example.com)" in unread[0], f"the address with a certificate for another name is named, and no other (says {unread})")

    kubectl("apply", "-f", "-", stdin=front_secret(dict.fromkeys(SHOWN, 90)))
    kubectl("rollout", "restart", "deployment/cert-front", "-n", NS)
    cert_manager_says("cert-failed", 90)
    cert_manager_says("cert-never", 90)
    deadline = time.time() + 120
    while set(found().values()) != {"RESOLVED"} and time.time() < deadline:
        time.sleep(3)
    expect(found() == dict.fromkeys(bad, "RESOLVED"), f"their incidents close once the certificates are replaced (are {found()})")


def jobs_now() -> set[str]:
    return set(kubectl("get", "jobs", "-n", NS, "-o", "jsonpath={.items[*].metadata.name}").split())


def grow_small_disk(size: str) -> None:
    """What a cloud's storage driver does when a claim asks for more: a bigger disk, and its new size on the volume and the claim."""
    node = kubectl("get", "nodes", "-o", "jsonpath={.items[0].metadata.name}")
    subprocess.run(["docker", "exec", node, "mount", "-o", f"remount,size={size[:-1].lower()}", SMALL_DISK], check=True, timeout=60)
    kubectl("patch", "pv", "zq-small-disk", "--type=merge", "-p", json.dumps({"spec": {"capacity": {"storage": size}}}))
    kubectl("patch", "pvc", "full-data", "-n", NS, "--subresource=status", "--type=merge",
            "-p", json.dumps({"status": {"capacity": {"storage": size}}}))


def run_again_and_grow(api: Api, expect, issues: dict[str, dict]) -> None:
    """The two fixes that can't be undone: nothing happens before somebody approves, then exactly one thing does."""
    # The rules saved by an earlier check don't name these two, so an admin has to allow them. Every other fix runs at once.
    api.call("PUT", f"/clusters/{api.cluster_id}/policy",
             body={"mode": "auto", "max_actions_per_hour": 100, "allowed_actions": ["restart", "rollback", "rerun_job", "grow_volume"]})
    asked: dict[str, str] = {}
    size = "jsonpath={.spec.resources.requests.storage}"
    for name in ("broken-job", "yearly-cron", "full-data"):
        action = issues[name]["fix_plan"]["action"]
        res = api.call("POST", f"/clusters/{api.cluster_id}/self-heal", pod_name=name, namespace=NS, action=action)
        ok = res.get("status") == "PENDING_APPROVAL" and bool(res.get("action_id"))
        expect(ok, f"{name}: {action} waits for approval, also when other fixes run without asking (is {res.get('status')}: {res.get('message')})")
        if not ok:
            return
        asked[name] = res["action_id"]

    checked = wait_for_dry_runs(api, set(asked.values()))
    for name in asked:
        dry = (checked.get(name) or {}).get("dry_run") or {}
        expect(dry.get("state") == "PASSED", f"{name}: Kubernetes would accept the change (is {dry.get('state')}: {dry.get('details')} {dry.get('stderr')})")
    reruns = {name for name in jobs_now() if "-rerun-" in name}
    asks_for = kubectl("get", "pvc", "full-data", "-n", NS, "-o", size)
    expect(not reruns and asks_for == "64Mi", f"nothing changed before the approval (jobs {reruns}, the volume asks for {asks_for})")

    kubectl("create", "configmap", "orders-table", "--from-literal=TABLE=orders", "-n", NS)  # the cause of broken-job is gone
    for action_id in asked.values():
        api.call("POST", f"/remediations/{action_id}/approve")
    deadline = time.time() + 60
    while asks_for == "64Mi" and time.time() < deadline:
        time.sleep(2)
        asks_for = kubectl("get", "pvc", "full-data", "-n", NS, "-o", size)
    expect(asks_for == "2Gi", f"once approved the volume asks for 2Gi (asks for {asks_for})")
    grow_small_disk("2Gi")

    for name, status, words in (("broken-job", "COMPLETED", "worked"), ("yearly-cron", "FAILED", "exit code 1"), ("full-data", "COMPLETED", "has 2Gi now")):
        act = wait_for_status(api, asked[name], status, timeout=240)
        print(f"{name}: {act.get('status')} :: {act.get('verification_details')}", flush=True)
        expect(act.get("status") == status and words in (act.get("verification_details") or ""),
               f"{name}: the result is what really happened (is {act.get('status')}: {act.get('verification_details')})")
    reruns = {name for name in jobs_now() if "-rerun-" in name}
    expect(sorted(name.rsplit("-", 1)[0] for name in reruns) == ["broken-job-rerun", "yearly-cron-rerun"], f"each was run again once (are {reruns})")
    log = kubectl("logs", "-n", NS, "job/" + next((n for n in reruns if n.startswith("broken-job")), "none"), check=False)
    expect("migrated" in log, f"the copy of the job did its work (said {log!r})")


def check_one_incident_per_crash_loop(api: Api, expect) -> None:
    """A crashing pod runs for a moment between two crashes. That isn't the end of its incident: `slowfail` runs for 30 s
    each time, so the agent has seen it running many times by now."""
    rows = api.call("GET", "/incidents", cluster_id=api.cluster_id, namespace=NS, limit="200")
    for app in ("slowfail-", "crasher-"):
        pods = [i["pod_name"] for i in rows if (i.get("pod_name") or "").startswith(app)]
        expect(bool(pods) and len(pods) == len(set(pods)), f"each crashing {app} pod has one incident (has {sorted(pods)})")


RUNBOOK_STEPS = [{"type": "scale_replicas", "replicas": 2}, {"type": "restart"}, {"type": "check_healthy"}]


def check_runbook(api: Api, expect) -> None:
    """Item 20: a runbook waiting for approval passes its dry run without changing anything, then runs for real once
    approved: the workload ends with 2 ready copies, restarted, and the run is verified."""
    api.call("PUT", f"/clusters/{api.cluster_id}/policy",
             body={"mode": "approve", "max_actions_per_hour": 100, "allowed_actions": ["restart", "scale_replicas"]})
    rb = api.call("POST", "/runbooks", body={"name": "Scale up and restart", "steps": RUNBOOK_STEPS})
    expect(rb.get("version") == 1, f"a runbook is saved (got {rb})")
    kubectl("rollout", "status", "deployment/rb-app", "-n", NS, "--timeout=120s")
    pod = kubectl("get", "pods", "-n", NS, "-l", "app=rb-app", "-o", "jsonpath={.items[0].metadata.name}")
    generation = kubectl("get", "deployment/rb-app", "-n", NS, "-o", "jsonpath={.metadata.generation}")
    run = api.call("POST", f"/runbooks/{rb['id']}/run", body={"cluster_id": api.cluster_id, "pod_name": pod, "namespace": NS})
    action_id = run.get("action_id")
    expect(run.get("status") == "PENDING_APPROVAL" and bool(action_id), f"the run waits for approval (is {run.get('status')})")
    if not action_id:
        return

    item: dict = {}
    deadline = time.time() + 120
    while time.time() < deadline:
        listed = api.call("GET", "/remediations/approvals", status="PENDING_APPROVAL").get("approvals") or []
        item = next((i for i in listed if i["action_id"] == action_id), {})
        if (item.get("dry_run") or {}).get("state") in ("PASSED", "FAILED", "NO_ANSWER", "UNAVAILABLE"):
            break
        time.sleep(3)
    dry = item.get("dry_run") or {}
    commands = dry.get("commands") or []
    expect(dry.get("state") == "PASSED", f"the runbook's dry run passes (is {dry.get('state')}: {dry.get('details')} {dry.get('stderr')})")
    expect(len(commands) == 2 and all(c.endswith("--dry-run=server") for c in commands),
           f"its scale and restart steps were dry-run, its health check wasn't (sent {commands})")
    steps = ((item.get("preview") or {}).get("runbook") or {}).get("step_texts") or []
    expect(len(steps) == 3, f"the approver sees the 3 steps (sees {steps})")
    after = kubectl("get", "deployment/rb-app", "-n", NS, "-o", "jsonpath={.metadata.generation}")
    expect(after == generation, f"the dry run changed nothing (generation {generation} -> {after})")

    api.call("POST", f"/remediations/{action_id}/approve")
    act = wait_for_status(api, action_id, "COMPLETED", timeout=300)
    print(f"runbook: {act.get('status')} :: {act.get('verification_details')}", flush=True)
    expect(act.get("status") == "COMPLETED", f"the approved runbook runs and is verified (is {act.get('status')})")
    replicas = kubectl("get", "deployment/rb-app", "-n", NS, "-o", "jsonpath={.spec.replicas}")
    ready = kubectl("get", "deployment/rb-app", "-n", NS, "-o", "jsonpath={.status.readyReplicas}")
    restarted = kubectl("get", "deployment/rb-app", "-n", NS, "-o",
                        "jsonpath={.spec.template.metadata.annotations.kubectl\\.kubernetes\\.io/restartedAt}")
    expect(replicas == "2" and ready == "2", f"the workload runs 2 ready copies (spec {replicas}, ready {ready})")
    expect(bool(restarted), "the workload was restarted by the runbook's second step")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", choices=("all", "deploy", "verify"), default="all",
                        help="deploy: only create the broken workloads; verify: check workloads created earlier")
    parser.add_argument("--api")
    parser.add_argument("--jwt")
    parser.add_argument("--cluster-id")
    args = parser.parse_args()
    if args.phase in ("all", "deploy"):
        deploy()
    if args.phase == "deploy":
        return 0
    if not (args.api and args.jwt and args.cluster_id):
        parser.error("--api, --jwt and --cluster-id are required to verify")
    api = Api(args.api, args.jwt, args.cluster_id)

    issues = wait_for_plans(
        api,
        {
            "oom-app-": "oom_killed", "web-": "image_not_found", "crasher-": "crash_loop", "lonely": "not_a_deployment",
            "slowfail-": "crash_loop", "oom-sts-": "oom_killed", "killed-app-": "crash_loop", "init-waits-": "stuck_starting",
        },
    )
    failures: list[str] = []

    def expect(ok: bool, what: str) -> None:
        print(("PASS " if ok else "FAIL ") + what, flush=True)
        if not ok:
            failures.append(what)

    # The cluster was added without saying where it runs, which means Azure AKS; its agent reads the nodes.
    provider = api.call("GET", f"/clusters/{api.cluster_id}").get("provider")
    expect(provider == "Docker Desktop / Kind", f"the agent reports where the cluster runs (is {provider})")

    lonely = issues["lonely"]["fix_plan"]
    expect(lonely["action"] is None, "a pod with no controller gets no automatic fix")
    expect(issues["oom-app-"]["fix_plan"]["action"] == "scale_memory", "out of memory -> raise the memory limit")
    killed = issues["killed-app-"]
    expect(killed["status"] != "OOMKilled" and killed["fix_plan"]["action"] is None and "was killed (exit code 137)" in killed["fix_plan"]["problem"],
           f"a killed app isn't called out of memory (is {killed['status']}: {killed['fix_plan']['problem']})")
    waits = issues["init-waits-"]
    expect((waits["status"], waits["container_name"], waits["fix_plan"]["action"]) == ("InitNotFinished", "wait-for-db", None)
           and "waiting for orders-db" in (waits.get("log_tail") or ""),
           f"an init container that never finishes is reported with its log (is {waits['status']}: {waits['fix_plan']['problem']})")
    expect(issues["web-"]["fix_plan"]["action"] == "rollback", "missing image after a rollout -> roll back")
    # What a pull request with this rollback needs: the image of each version, and that nothing else differs.
    reported = api.call("GET", f"/clusters/{api.cluster_id}").get("deployments") or []
    kept = next((d.get("versions") or [] for d in reported if (d.get("namespace"), d.get("name")) == (NS, "web")), [])
    expect([(v.get("images"), v.get("differs")) for v in kept] == [({"nginx": "nginx:zq-does-not-exist"}, []), ({"nginx": "nginx:alpine"}, [])],
           f"the agent reports the images of the versions Kubernetes keeps (is {kept})")
    expect(issues["crasher-"]["fix_plan"]["may_not_help"] is True, "a crash loop says a restart may not help")

    good_revisions = release_versions_that_never_start(api)
    action_ids = {name: heal(api, issues[name]) for name in ("oom-app-", "web-", "crasher-", "slowfail-", "oom-sts-")}
    outcomes = wait_for_outcomes(api, action_ids)
    for name, act in outcomes.items():
        print(f"{name}: {act['status']} rolled_back={act['rolled_back']} :: {act['verification_details']}", flush=True)

    oom = outcomes["oom-app-"]
    expect(oom["status"] == "COMPLETED", "memory fix is verified once the pod stops running out of memory")
    app_limit = kubectl("get", "deployment/oom-app", "-n", NS, "-o", "jsonpath={.spec.template.spec.containers[?(@.name=='app')].resources.limits.memory}")
    side_limit = kubectl("get", "deployment/oom-app", "-n", NS, "-o", "jsonpath={.spec.template.spec.containers[?(@.name=='sidecar')].resources.limits.memory}")
    expect(app_limit == "304Mi", f"the container that ran out goes from 48Mi to 304Mi (is {app_limit})")
    expect(side_limit == "16Mi", f"the sidecar's limit is unchanged (is {side_limit})")
    # Said before anybody approves it, from the limit and the largest node that the agent reports.
    said = {name: str(outcomes[name].get("proposed_command")) for name in ("oom-app-", "oom-sts-")}
    expect(said["oom-app-"].endswith(f"deployment/oom-app -n {NS} -c app --limits=memory=304Mi"), f"its command named the new limit (is {said['oom-app-']})")
    expect("statefulset/oom-sts" in said["oom-sts-"] and said["oom-sts-"].endswith("--limits=memory=304Mi"), f"so did the StatefulSet's (is {said['oom-sts-']})")

    web = outcomes["web-"]
    image = kubectl("get", "deployment/web", "-n", NS, "-o", "jsonpath={.spec.template.spec.containers[0].image}")
    expect(web["status"] == "COMPLETED", "rollback is verified once the previous version runs")
    expect(image == "nginx:alpine", f"the deployment is back on the good image (is {image})")

    crash = outcomes["crasher-"]
    expect(crash["status"] in ("FAILED", "UNVERIFIED"), f"a restart that can't fix a crash loop isn't reported as fixed (is {crash['status']})")

    sts = outcomes["oom-sts-"]
    sts_limit = kubectl("get", "statefulset/oom-sts", "-n", NS, "-o", "jsonpath={.spec.template.spec.containers[0].resources.limits.memory}")
    pod_limit = kubectl("get", "pod", "oom-sts-0", "-n", NS, "-o", "jsonpath={.spec.containers[0].resources.limits.memory}", check=False)
    expect(sts["status"] == "COMPLETED", f"an OnDelete StatefulSet's memory fix is verified (is {sts['status']})")
    expect(sts_limit == "304Mi" and pod_limit == "304Mi", f"its template and its replaced pod both have 304Mi (are {sts_limit}, {pod_limit})")

    after = None
    for _ in range(12):  # the pod isn't reported in the moment it runs between two crashes
        after = next((i["fix_plan"] for i in api.issues() if i.get("namespace") == NS and i.get("pod_name", "").startswith("crasher-")), after)
        if after and after["action"] is None:
            break
        time.sleep(5)
    expect(after is not None and after["action"] is None, f"a restart that just failed isn't suggested again (plan: {after})")

    # The restart looks fine while the agent checks it; the crash 30s later must turn it into REGRESSED.
    slow = outcomes["slowfail-"]
    expect(slow["status"] in ("COMPLETED", "REGRESSED"), f"a restart of a delayed crash first looks fixed (is {slow['status']})")
    slow = wait_for_status(api, action_ids["slowfail-"], "REGRESSED", timeout=300)
    expect(slow.get("status") == "REGRESSED", f"the error coming back marks the fix REGRESSED (is {slow.get('status')})")

    restarted = kubectl("get", "pod", "lonely", "-n", NS, "-o", "jsonpath={.metadata.name}", check=False)
    expect(restarted == "lonely", "the pod with no controller was left alone")

    check_one_incident_per_crash_loop(api, expect)
    check_new_version_crashes(api, expect)
    check_versions_that_never_start(api, expect, good_revisions)
    check_requests_no_node_has(api, expect)
    check_lower_from_costs(api, expect)
    check_failed_jobs_and_full_volume(api, expect)
    check_services_without_pods(api, expect)
    check_routes_without_service(api, expect)
    check_certificates(api, expect)
    check_dry_run(api, expect)
    check_runbook(api, expect)

    if failures:
        print(f"\n{len(failures)} check(s) failed", flush=True)
        kubectl("get", "pods", "-n", NS, "-o", "wide", check=False)
        return 1
    print("\nAll self-heal checks passed", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
