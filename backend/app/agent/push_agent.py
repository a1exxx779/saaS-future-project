#!/usr/bin/env python3
"""
ZELQORA Outbound Kubernetes Push Agent (Zero-Dependency Engine)
Runs natively using pure Python standard library + kubectl CLI.
No pip install or external packages required!
"""

import argparse
import base64
import binascii
import difflib
import hashlib
import hmac
import http.client
import ipaddress
import json
import logging
import math
import os
import re
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

AGENT_VERSION = "1.29.0"

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("zelqora-agent")


# How long a scan waits for one `kubectl get ... -A` list (a large cluster's pods take a few seconds).
KUBECTL_LIST_TIMEOUT = 60
# How long a fix waits for kubectl to make one change.
KUBECTL_CHANGE_TIMEOUT = 15
# The exit status a change that kubectl didn't finish in time is reported with (as coreutils `timeout` does).
KUBECTL_TIMED_OUT = 124


# What an agent token starts with, and where to find one.
TOKEN_PREFIX = "zq_live_"
TOKEN_HELP = (
    " Get the cluster's current token in ZELQORA (open the cluster, then Agent and token: an admin replaces it, and the"
    " one before stops working) and start the agent with it."
)
# The most that is read of the reason the server gives for refusing a request.
_MAX_REASON_BYTES = 4096


class ClusterUnreadable(RuntimeError):
    """kubectl couldn't list what a scan reads (QA-025). Without the pods the scan is skipped: reported as a cluster
    without pods, it would tell the server every error is gone, closing every open incident and expiring every fix
    waiting for approval."""


def run_kubectl_json(cmd_args: list[str]):
    """`kubectl <cmd_args> -o json` as a dict with a list of items. Raises ClusterUnreadable when kubectl fails, doesn't
    answer within KUBECTL_LIST_TIMEOUT, or answers with something else."""
    what = "kubectl " + " ".join(cmd_args)
    try:
        res = subprocess.run(
            ["kubectl"] + cmd_args + ["-o", "json"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            check=True, timeout=KUBECTL_LIST_TIMEOUT,
        )
        data = json.loads(res.stdout)
        if not isinstance(data, dict) or not isinstance(data.get("items"), list):
            raise ValueError("the answer has no list of items")
        return data
    except FileNotFoundError:
        logger.error("`kubectl` binary not found in PATH.")
        sys.exit(1)
    except subprocess.CalledProcessError as e:
        # Before the error itself, kubectl writes a line (E0102 10:00:00 …) for each add-on of the cluster that doesn't answer.
        said = (e.stderr or "").strip()
        problem = (re.sub(r"(?m)^[EWI]\d{4} .*\n", "", said) or said)[:300] or f"exit status {e.returncode}"
    except subprocess.TimeoutExpired:
        problem = f"no answer within {KUBECTL_LIST_TIMEOUT} s"
    except ValueError as e:  # not JSON (a truncated answer), or not a list
        problem = f"unreadable answer ({e})"
    raise ClusterUnreadable(f"{what} failed: {problem}")


_MASK = "***REDACTED***"
# Names whose value is a secret, as the end of a longer name too (DB_PASSWORD, AWS_SECRET_ACCESS_KEY, clientSecret).
_SECRET_NAME = (
    r"(?:password|passwd|passphrase|pwd|secret|token|auth"
    r"|(?:api|access|secret|private|signing|encryption|account|shared)[-_]?key)"
)
# A quoted value up to its closing quote (or the end of the line, when it was cut), in quotes escaped inside other
# JSON too; or a bare word.
_SECRET_VALUE = (
    r"""(?P<value>\\+(?P<q>["'])[^\n]*?(?:\\{1,8}(?P=q)|$)|"(?:\\.|[^"\\\n])*(?:"|\\?$)|'(?:\\.|[^'\\\n])*(?:'|\\?$)|[^\s'"]+)"""
)


def _mask_value(match: "re.Match[str]") -> str:
    """Masks a named value and keeps its name and quotes, so a JSON line stays readable."""
    value = match.group("value")
    opening = re.match(r"""\\*["']""", value)
    quote = opening.group() if opening else ""
    closing = quote if quote and len(value) > len(quote) and value.endswith(quote) else ""
    return f"{match.group('name')}{quote}{_MASK}{closing}"


_SECRET_PATTERNS = [
    # A private key, from its first line to its last, or to the end of the text when the last line is missing.
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.DOTALL), _MASK),
    # scheme://user:password@host, and user:password@tcp(host) as Go's MySQL driver writes it.
    (re.compile(r"""(://[^\s:/@"']*:)[^\s/"']+@"""), rf"\1{_MASK}@"),
    (re.compile(r"""(:)[^\s:@"']+(@(?:tcp|unix)\()"""), rf"\1{_MASK}\2"),
    # HTTP credentials: the scheme stays, what follows goes.
    (re.compile(r"(?i)\b(Bearer)\s+[A-Za-z0-9\-._~+/]+=*"), rf"\1 {_MASK}"),
    (re.compile(r"""(?i)(authorization\\*["']?\s*[:=]\s*\\*["']?(?:basic|digest|token|apikey|negotiate|aws4-hmac-sha256)\s+)[^\n"'\\]+"""), rf"\1{_MASK}"),
    (re.compile(r"""(?i)\b((?:set-)?cookie\\*["']?:\s*\\*["']?)[^\n"'\\]+"""), rf"\1{_MASK}"),
    (re.compile(r"""([?&]sig=)[^\s&"']+"""), rf"\1{_MASK}"),
    # Tokens with a known form, whatever is written before them: JWT, AWS, GitHub, GitLab, Slack, Google, OpenAI-style
    # and Stripe keys.
    (
        re.compile(
            r"(?<![\w-])eyJ[\w-]{8,}\.eyJ[\w-]{8,}(?:\.[\w-]+)?|\b(?:AKIA|ASIA)[A-Z0-9]{16}\b|\bgh[oprsu]_\w{20,}"
            r"|\bgithub_pat_\w{20,}|\bglpat-[\w-]{16,}|\bxox[a-z]-[\w-]{10,}|\bAIza[\w-]{30,}|\b[sr]k[-_][\w-]{16,}"
        ),
        _MASK,
    ),
    # --password value
    (re.compile(rf"(?im)(?P<name>(?<![\w-])--?[\w-]*{_SECRET_NAME}[ \t]+)(?![-=:]){_SECRET_VALUE}"), _mask_value),
    # name=value, name: value, "name": "value", 'name' => 'value'. A quote before the colon must touch it, as in JSON:
    # Kubernetes writes `volume "db-secret" : secret "db-secret" not found`, where nothing is secret.
    (re.compile(rf"""(?im)(?P<name>{_SECRET_NAME}(?:\\*["'](?=:|\s*=>))?\s*(?::|=>|=)\s*){_SECRET_VALUE}"""), _mask_value),
]


def redact_sensitive_strings(text: str) -> str:
    """Masks passwords, tokens and keys in log lines, error messages and events: values named as one (also in JSON), HTTP credentials, passwords
    in URLs, private keys and tokens of a known form. Mask before cutting a text: half a secret isn't recognized."""
    if not text:
        return ""
    for pattern, replacement in _SECRET_PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def describe_push_error(exc: Exception) -> str:
    """Why the server didn't take a request, for the agent's log: its own reason, which `HTTP Error 403: Forbidden` hides."""
    if not isinstance(exc, urllib.error.HTTPError):
        return redact_sensitive_strings(str(exc))
    try:
        body = json.loads(exc.read(_MAX_REASON_BYTES).decode("utf-8", "replace"))
    except (OSError, ValueError, http.client.HTTPException):
        body = None  # a proxy's page, or nothing: the status has to do
    detail = body.get("detail") if isinstance(body, dict) else None
    if isinstance(detail, list) and detail and isinstance(detail[0], dict):  # a field the server doesn't accept
        detail = detail[0].get("msg")
    reason = " ".join(redact_sensitive_strings(detail).split())[:300] if isinstance(detail, str) else ""
    text = f"HTTP {exc.code}" + (f": {reason}" if reason else f" {exc.reason or ''}".rstrip())
    if exc.code in (401, 403) and "token" in reason.lower():
        text += TOKEN_HELP
    return text


def _mask_fields(entry: dict, fields: tuple[str, ...]) -> dict:
    """Masks those of `fields` that hold text, in place. Returns `entry`."""
    for field in fields:
        if isinstance(entry.get(field), str):
            entry[field] = redact_sensitive_strings(entry[field])
    return entry


def fetch_pod_logs(pod_name: str, namespace: str, container_name: str | None = None, lines: int = 35, previous: bool = True) -> str:
    """The last log lines of a container: of its previous run when it crashed (`previous`), else of the current one."""
    base_cmd = ["kubectl", "logs", pod_name, "-n", namespace, f"--tail={lines}"]
    if container_name:
        base_cmd += ["-c", container_name]

    # Try --previous first for crashed containers
    if previous:
        try:
            res = subprocess.run(base_cmd + ["--previous"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=3.5)
            if res.returncode == 0 and res.stdout.strip():
                return redact_sensitive_strings(res.stdout.strip())
        except Exception as exc:
            logger.debug("Agent helper command failed: %s", exc)

    # Fallback to live container stdout/stderr
    try:
        res = subprocess.run(base_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=3.5)
        if res.returncode == 0 and res.stdout.strip():
            return redact_sensitive_strings(res.stdout.strip())
    except Exception as exc:
        logger.debug("Agent helper command failed: %s", exc)
    return ""


def fetch_pod_events(pod_name: str, namespace: str, limit: int = 4) -> list[str]:
    """Fetches recent event messages for the failing pod."""
    try:
        res = subprocess.run(
            ["kubectl", "get", "events", "-n", namespace, f"--field-selector=involvedObject.name={pod_name}", "--sort-by=.metadata.creationTimestamp"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=3.5,
        )
        if res.returncode == 0 and res.stdout.strip():
            lines = [line.strip() for line in res.stdout.strip().split("\n") if line.strip() and not line.startswith("LAST SEEN")]
            return [redact_sensitive_strings(line) for line in lines[-limit:]]
    except Exception as exc:
        logger.debug("Agent helper command failed: %s", exc)
    return []


_STOPPED_BY_CHECK = re.compile(r"(?:liveness|startup) probe failed", re.IGNORECASE)


def crash_events(pod_name: str, namespace: str, cs: dict) -> list[str]:
    """The last events of a pod with a crashing container. For one that was killed (137) without running out of memory also
    the last health check that failed, when that isn't among them: it says who killed it."""
    term = (cs.get("state") or {}).get("terminated") or (cs.get("lastState") or {}).get("terminated") or {}
    if term.get("exitCode") != 137 or term.get("reason") == "OOMKilled":
        return fetch_pod_events(pod_name, namespace, limit=3)
    events = fetch_pod_events(pod_name, namespace, limit=20)
    last = events[-3:]
    if any(_STOPPED_BY_CHECK.search(e) for e in last):
        return last
    return [e for e in events[:-3] if _STOPPED_BY_CHECK.search(e)][-1:] + last


def parse_k8s_cpu_cores(val) -> float:
    """Parses Kubernetes CPU quantity string (e.g. '250m', '0.5', '2', '100000n') into float cores."""
    if val is None or val == "":
        return 0.0
    try:
        s = str(val).strip()
        if not s:
            return 0.0
        if s.endswith("n"):
            return float(s[:-1]) / 1_000_000_000.0
        if s.endswith("u"):
            return float(s[:-1]) / 1_000_000.0
        if s.endswith("m"):
            return float(s[:-1]) / 1000.0
        return float(s)
    except (ValueError, TypeError):
        return 0.0


def parse_k8s_memory_mb(val) -> float:
    """Parses Kubernetes memory quantity string (e.g. '128Mi', '2Gi', '512Ki', '134217728') into float MiB."""
    if val is None or val == "":
        return 0.0
    try:
        s = str(val).strip()
        if not s:
            return 0.0
        if s.endswith("Ki"):
            return float(s[:-2]) / 1024.0
        if s.endswith("Mi"):
            return float(s[:-2])
        if s.endswith("Gi"):
            return float(s[:-2]) * 1024.0
        if s.endswith("Ti"):
            return float(s[:-2]) * 1024.0 * 1024.0
        if s.endswith("K") or s.endswith("k"):
            return float(s[:-1]) / 1000.0
        if s.endswith("M"):
            return float(s[:-1]) * (1_000_000.0 / (1024.0 * 1024.0))
        if s.endswith("G"):
            return float(s[:-1]) * (1_000_000_000.0 / (1024.0 * 1024.0))
        if s.endswith("T"):
            return float(s[:-1]) * (1_000_000_000_000.0 / (1024.0 * 1024.0))
        return float(s) / (1024.0 * 1024.0)
    except (ValueError, TypeError):
        return 0.0


def fetch_pod_metrics() -> dict[tuple[str, str], dict[str, tuple[float, float]]]:
    """(namespace, pod) -> container -> the CPU (cores) and memory (MiB) it uses now, as metrics-server measured it."""
    metrics: dict[tuple[str, str], dict[str, tuple[float, float]]] = {}
    try:
        res = subprocess.run(
            ["kubectl", "top", "pods", "-A", "--containers", "--no-headers"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=3.5,
        )
        if res.returncode == 0 and res.stdout.strip():
            for line in res.stdout.strip().splitlines():
                parts = line.split()
                if len(parts) >= 5:
                    ns, pod_name, container, cpu_str, mem_str = parts[:5]
                    metrics.setdefault((ns, pod_name), {})[container] = (parse_k8s_cpu_cores(cpu_str), parse_k8s_memory_mb(mem_str))
    except Exception as exc:
        logger.debug("Agent helper command failed: %s", exc)
    return metrics


def list_claims() -> list[dict] | None:
    """The cluster's storage claims as Kubernetes describes them; None when they can't be listed."""
    try:
        res = subprocess.run(
            ["kubectl", "get", "pvc", "-A", "-o", "json"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=10,
        )
        items = json.loads(res.stdout).get("items") if res.returncode == 0 and res.stdout.strip() else None
        return [i for i in items if isinstance(i, dict) and (i.get("metadata") or {}).get("name")] if isinstance(items, list) else None
    except Exception as exc:
        logger.debug("PVC collection skipped: %s", exc)
        return None


def collect_pvc_claims(pods_list: list | None = None, claims: list[dict] | None = None) -> list[dict]:
    """Collects PersistentVolumeClaims and flags Pending, Lost, or unmounted/orphaned PVCs. Lists them unless given."""
    mounted_claims: set[tuple[str, str]] = set()
    for p in pods_list or []:
        if not isinstance(p, dict):
            continue
        p_ns = p.get("metadata", {}).get("namespace", "default")
        for vol in p.get("spec", {}).get("volumes", []) or []:
            pvc_ref = (vol or {}).get("persistentVolumeClaim") if isinstance(vol, dict) else None
            if isinstance(pvc_ref, dict) and pvc_ref.get("claimName"):
                mounted_claims.add((p_ns, str(pvc_ref["claimName"])))

    pvcs_out: list[dict] = []
    try:
        for item in (list_claims() if claims is None else claims) or []:
            meta = item.get("metadata") or {}
            spec = item.get("spec") or {}
            status = item.get("status") or {}
            pvc_name = str(meta.get("name") or "")
            if not pvc_name:
                continue
            pvc_ns = str(meta.get("namespace") or "default")
            phase = str(status.get("phase") or "Unknown")
            cap_str = (
                (status.get("capacity") or {}).get("storage")
                or ((spec.get("resources") or {}).get("requests") or {}).get("storage")
                or "10Gi"
            )
            cap_gb = round(parse_k8s_memory_mb(cap_str) / 1024.0, 2) or 10.0
            is_orphaned = (phase in ("Pending", "Lost", "Available")) or ((pvc_ns, pvc_name) not in mounted_claims)
            pvcs_out.append({
                "name": pvc_name,
                "namespace": pvc_ns,
                "phase": phase,
                "capacity_gb": cap_gb,
                "storage_class": str(spec.get("storageClassName") or "default"),
                "is_orphaned": is_orphaned,
            })
    except Exception as exc:
        logger.debug("PVC collection skipped: %s", exc)
        return []
    return pvcs_out


def _extract_pod_configmap_refs(spec: dict | None) -> list[str]:
    """Extracts sorted unique ConfigMap names mounted or injected into a PodSpec."""
    if not isinstance(spec, dict):
        return []
    refs: set[str] = set()
    for vol in spec.get("volumes") or []:
        if not isinstance(vol, dict):
            continue
        cm = vol.get("configMap")
        if isinstance(cm, dict) and cm.get("name"):
            refs.add(str(cm["name"]))
        proj = vol.get("projected")
        if isinstance(proj, dict):
            for src in proj.get("sources") or []:
                if isinstance(src, dict) and isinstance(src.get("configMap"), dict) and src["configMap"].get("name"):
                    refs.add(str(src["configMap"]["name"]))

    all_ctrs = list(spec.get("containers") or []) + list(spec.get("initContainers") or [])
    for ctr in all_ctrs:
        if not isinstance(ctr, dict):
            continue
        for ef in ctr.get("envFrom") or []:
            if isinstance(ef, dict) and isinstance(ef.get("configMapRef"), dict) and ef["configMapRef"].get("name"):
                refs.add(str(ef["configMapRef"]["name"]))
        for env_item in ctr.get("env") or []:
            if not isinstance(env_item, dict):
                continue
            vf = env_item.get("valueFrom")
            if isinstance(vf, dict) and isinstance(vf.get("configMapKeyRef"), dict) and vf["configMapKeyRef"].get("name"):
                refs.add(str(vf["configMapKeyRef"]["name"]))
    return sorted(refs)


def _compute_pod_template_hash(spec: dict | None, containers: list | None) -> str:
    """Computes an irreversible 12-char SHA-256 digest over PodSpec images, args, env keys/refs, and limits (never exporting plaintext env values)."""
    canonical_ctrs = []
    for c in containers or []:
        if not isinstance(c, dict):
            continue
        env_fingerprints = []
        for e in c.get("env") or []:
            if not isinstance(e, dict):
                continue
            e_name = str(e.get("name") or "")
            val_raw = str(e.get("value") or "")
            vf_raw = json.dumps(e.get("valueFrom") or {}, sort_keys=True)
            val_digest = hashlib.sha256(f"{val_raw}|{vf_raw}".encode("utf-8")).hexdigest()[:8]
            env_fingerprints.append(f"{e_name}:{val_digest}")
        canonical_ctrs.append({
            "name": c.get("name", ""),
            "image": c.get("image", ""),
            "command": c.get("command") or [],
            "args": c.get("args") or [],
            "env": sorted(env_fingerprints),
            "limits": ((c.get("resources") or {}).get("limits") or {}),
        })
    payload = {
        "containers": canonical_ctrs,
        "configmap_refs": _extract_pod_configmap_refs(spec),
        "service_account": (spec or {}).get("serviceAccountName", ""),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()[:12]


MAX_WORKLOAD_REVISIONS = 1000

# `kubectl rollout restart` has no --dry-run flag. It restarts a workload by setting this annotation on the pod
# template, so a dry run of a restart sends that same patch (it needs the same `patch` permission).
RESTARTED_AT_ANNOTATION = "kubectl.kubernetes.io/restartedAt"
REVISION_ANNOTATION = "deployment.kubernetes.io/revision"
# Failing Deployments whose kept versions are read in one scan (two kubectl calls each, only after a change).
MAX_VERSION_LOOKUPS = 10
_versions_read: dict[tuple[str, str], tuple[str, list[dict]]] = {}


def workload_version(template: dict | None) -> str:
    """Identifies what a pod template runs. A plain restart gives a Deployment a new revision with the same version."""
    template = template or {}
    meta = template.get("metadata") or {}
    body = {
        "labels": {k: v for k, v in (meta.get("labels") or {}).items() if k != "pod-template-hash"},
        "annotations": {k: v for k, v in (meta.get("annotations") or {}).items() if k != RESTARTED_AT_ANNOTATION},
        "spec": template.get("spec") or {},
    }
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode("utf-8")).hexdigest()[:12]


MAX_DIFFERENCES = 20


def template_images(template: dict) -> dict[str, str]:
    """The image of each container of a pod template, those that run before the app included."""
    spec = template.get("spec") or {}
    return {str(c.get("name")): str(c.get("image") or "") for key in ("containers", "initContainers") for c in spec.get(key) or []}


def template_differences(one: dict, other: dict) -> list[str]:
    """In what two pod templates differ besides their images: the names of the fields, never what they are set to, which
    can be a secret. For example ["container:app:env", "label:version", "pod:volumes"]."""
    found = set()
    for what, key in (("label", "labels"), ("annotation", "annotations")):
        a, b = ((t.get("metadata") or {}).get(key) or {} for t in (one, other))
        found |= {f"{what}:{k}" for k in {*a, *b} - {"pod-template-hash", RESTARTED_AT_ANNOTATION} if a.get(k) != b.get(k)}
    a, b = (t.get("spec") or {} for t in (one, other))
    lists = ("containers", "initContainers")
    found |= {f"pod:{k}" for k in {*a, *b}.difference(lists) if a.get(k) != b.get(k)}
    for key in lists:
        these, those = ({str(c.get("name")): c for c in spec.get(key) or []} for spec in (a, b))
        if list(these) != list(those):
            found.add(f"pod:{key}")
        for name in {*these} & {*those}:
            c, d = these[name], those[name]
            found |= {f"container:{name}:{k}" for k in {*c, *d} - {"image"} if c.get(k) != d.get(k)}
    # Labels and annotations last: however many there are, they never crowd out what changes how the app runs.
    return sorted(found, key=lambda name: (name.startswith(("label:", "annotation:")), name))[:MAX_DIFFERENCES]


def deployment_versions(workload: dict | None, ns: str) -> list[dict]:
    """The versions of a Deployment that Kubernetes keeps (its ReplicaSets), newest revision first: the revision to go
    back to, the version, the hash in the names of its pods, its images, and in what else it differs from the newest one.
    Empty when they can't be read."""
    selector = _selector(workload)
    name = str(((workload or {}).get("metadata") or {}).get("name") or "")
    listing = _kubectl_get(["replicasets", "-n", ns, "-l", selector]) if selector and name else None
    versions = []
    for rs in (listing or {}).get("items") or []:
        meta = rs.get("metadata") or {}
        revision = str((meta.get("annotations") or {}).get(REVISION_ANNOTATION) or "")
        template = (rs.get("spec") or {}).get("template")
        if _controller_of(rs) != ("Deployment", name) or not revision.isdigit() or not template:
            continue
        versions.append({
            "revision": revision,
            "version": workload_version(template),
            "pod_hash": str((meta.get("labels") or {}).get("pod-template-hash") or ""),
            "images": template_images(template),
            "template": template,
        })
    versions.sort(key=lambda v: int(v["revision"]), reverse=True)
    templates = [v.pop("template") for v in versions]  # never reported: it can hold secrets
    for version, template in zip(versions, templates):
        version["differs"] = template_differences(template, templates[0])
    return versions


def add_kept_versions(deployments: list[dict], issues: list[dict]) -> None:
    """Adds `versions` (see deployment_versions) to each Deployment with a failing pod, so the server can name the
    version to go back to. Read again only when the Deployment changed."""
    failing = {(i.get("namespace"), i.get("owner_name")) for i in issues if i.get("owner_kind") == "Deployment"}
    for key in [k for k in _versions_read if k not in failing]:
        del _versions_read[key]
    lookups = 0
    for dep in deployments:
        key = (dep["namespace"], dep["name"])
        if key not in failing:
            continue
        state = f"{dep['generation']}/{dep['revision']}"
        known = _versions_read.get(key)
        if known is None or known[0] != state:
            if lookups >= MAX_VERSION_LOOKUPS:
                continue
            lookups += 1
            versions = deployment_versions(_kubectl_get(["deployment", dep["name"], "-n", dep["namespace"]]), dep["namespace"])
            if not versions or versions[0]["revision"] != dep["revision"]:
                continue  # not readable, or read while it was changing: the next scan tries again
            known = _versions_read[key] = (state, versions)
        dep["versions"] = known[1]


def collect_deployment_revisions() -> list[dict]:
    """Collects Deployment rollout revisions and referenced ConfigMaps across all namespaces."""
    deployments_out: list[dict] = []
    try:
        res = subprocess.run(
            ["kubectl", "get", "deployments", "-A", "-o", "json"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=3.5,
        )
        if res.returncode != 0 or not res.stdout.strip():
            return []
        data = json.loads(res.stdout)
        for item in (data.get("items") or [])[:200]:
            if not isinstance(item, dict):
                continue
            meta = item.get("metadata") or {}
            spec = item.get("spec") or {}
            status = item.get("status") or {}
            name = str(meta.get("name") or "").strip()
            if not name:
                continue
            ns = str(meta.get("namespace") or "default")
            annotations = meta.get("annotations") or {}
            revision = str(
                annotations.get("deployment.kubernetes.io/revision")
                or meta.get("generation")
                or "1"
            )
            tmpl_spec = ((spec.get("template") or {}).get("spec") or {})
            ctrs = tmpl_spec.get("containers") or []
            dep_primary_img = (ctrs[0].get("image") or "").strip() if ctrs and isinstance(ctrs[0], dict) else ""
            deployments_out.append({
                "name": name,
                "namespace": ns,
                "revision": revision,
                "generation": int(meta.get("generation") or 1),
                "replicas": int(spec.get("replicas") or 0),
                "updated_replicas": int(status.get("updatedReplicas") or 0),
                "ready_replicas": int(status.get("readyReplicas") or 0),
                # Copies of earlier versions that still run: until they are gone, the ready ones may be theirs.
                "old_replicas": max(0, int(status.get("replicas") or 0) - int(status.get("updatedReplicas") or 0)),
                "strategy": str((spec.get("strategy") or {}).get("type") or "RollingUpdate"),
                "image": dep_primary_img,
                "configmap_refs": _extract_pod_configmap_refs(tmpl_spec),
                "pod_template_hash": _compute_pod_template_hash(tmpl_spec, ctrs),
                "version": workload_version(spec.get("template")),
            })
    except Exception as exc:
        logger.debug("Deployment revision collection skipped: %s", exc)
        return []
    return deployments_out


def collect_workload_revisions() -> list[dict]:
    """The current version of every StatefulSet and DaemonSet, so a fix waiting for approval isn't run on a later one,
    and their image and number of copies.

    A version changes with the pod template only: a StatefulSet's `updateRevision`, and for a DaemonSet the template
    generation Kubernetes keeps in an annotation. Scaling changes neither. Empty when they can't be read.
    """
    out: list[dict] = []
    try:
        res = subprocess.run(
            ["kubectl", "get", "statefulsets,daemonsets", "-A", "-o", "json"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=3.5,
        )
        if res.returncode != 0 or not res.stdout.strip():
            return []
        for item in json.loads(res.stdout).get("items") or []:
            meta = item.get("metadata") or {}
            kind, name = item.get("kind"), meta.get("name")
            if kind == "StatefulSet":
                revision = (item.get("status") or {}).get("updateRevision")
            elif kind == "DaemonSet":
                revision = (meta.get("annotations") or {}).get("deprecated.daemonset.template.generation") or meta.get("generation")
            else:
                continue
            if name and revision:
                containers = (((item.get("spec") or {}).get("template") or {}).get("spec") or {}).get("containers") or [{}]
                entry = {
                    "kind": kind,
                    "name": str(name),
                    "namespace": str(meta.get("namespace") or "default"),
                    "revision": str(revision),
                    # For the comparison with Git, as for a Deployment. A DaemonSet has no number of copies.
                    "image": str(containers[0].get("image") or ""),
                }
                if kind == "StatefulSet":
                    entry["replicas"] = int((item.get("spec") or {}).get("replicas") or 0)
                out.append(entry)
    except Exception as exc:
        logger.debug("StatefulSet and DaemonSet version collection skipped: %s", exc)
        return []
    return out[:MAX_WORKLOAD_REVISIONS]


def collect_configmap_hashes(referenced_cms: set[tuple[str, str]] | None = None) -> list[dict]:
    """Computes local SHA-256 content hashes for ConfigMaps without transmitting raw ConfigMap data values."""
    cms_out: list[dict] = []
    try:
        res = subprocess.run(
            ["kubectl", "get", "configmaps", "-A", "-o", "json"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=3.5,
        )
        if res.returncode != 0 or not res.stdout.strip():
            return []
        data = json.loads(res.stdout)
        referenced_items: list[dict] = []
        other_items: list[dict] = []
        for item in data.get("items") or []:
            if not isinstance(item, dict):
                continue
            meta = item.get("metadata") or {}
            name = str(meta.get("name") or "").strip()
            ns = str(meta.get("namespace") or "default")
            if not name:
                continue
            is_ref = bool(referenced_cms and (ns, name) in referenced_cms)
            if name == "kube-root-ca.crt" and not is_ref:
                continue
            (referenced_items if is_ref else other_items).append(item)

        for item in (referenced_items + other_items)[:200]:
            meta = item.get("metadata") or {}
            name = str(meta.get("name") or "").strip()
            ns = str(meta.get("namespace") or "default")
            cm_data = item.get("data") if isinstance(item.get("data"), dict) else {}
            bin_data = item.get("binaryData") if isinstance(item.get("binaryData"), dict) else {}
            digest = hashlib.sha256(
                json.dumps({"data": cm_data, "binaryData": bin_data}, sort_keys=True).encode("utf-8")
            ).hexdigest()[:12]
            cms_out.append({
                "name": name,
                "namespace": ns,
                "data_hash": digest,
                "key_count": len(cm_data) + len(bin_data),
                "resource_version": str(meta.get("resourceVersion") or ""),
            })
    except Exception as exc:
        logger.debug("ConfigMap hash collection skipped: %s", exc)
        return []
    return cms_out


def scan_images_with_trivy(workloads: list[dict]) -> list[dict]:
    """Optionally scans unique workload container images when ENABLE_TRIVY_SCAN=true and `trivy` is installed."""
    if os.getenv("ENABLE_TRIVY_SCAN", "false").lower() not in ("1", "true", "yes"):
        return []
    if not shutil.which("trivy"):
        return []

    findings: list[dict] = []
    seen_images: set[str] = set()
    for wl in workloads or []:
        if not isinstance(wl, dict):
            continue
        img = (wl.get("image") or "").strip()
        if not img or img in seen_images:
            continue
        seen_images.add(img)
        if len(seen_images) > 5:
            break
        try:
            res = subprocess.run(
                ["trivy", "image", "--quiet", "--severity", "HIGH,CRITICAL", "--format", "json", img],
                capture_output=True,
                text=True,
                timeout=10,
            )
            if res.returncode != 0 or not res.stdout.strip():
                continue
            report = json.loads(res.stdout)
            for result in report.get("Results", []) or []:
                for vuln in (result.get("Vulnerabilities") or [])[:3]:
                    sev = str(vuln.get("Severity") or "HIGH").upper()
                    cve_id = vuln.get("VulnerabilityID") or "CVE"
                    findings.append({
                        "pod_name": wl.get("pod_name", "workload"),
                        "namespace": wl.get("namespace", "default"),
                        "severity": sev if sev in ("CRITICAL", "HIGH") else "HIGH",
                        "check_id": "TRIVY_CVE",
                        "category": "Container Image CVE (Trivy)",
                        "title": f"{cve_id} in {img}",
                        "description": vuln.get("Title") or f"Vulnerability {cve_id} detected in container image {img}.",
                        "recommendation": f"Upgrade {vuln.get('PkgName', 'package')} to fixed version {vuln.get('FixedVersion', 'latest')}.",
                    })
        except Exception:
            continue
    return findings


STUCK_TERMINATING_SECONDS = 300
# A pod can wait briefly for a node while the cluster autoscaler adds one; only report it after this long.
PENDING_GRACE_SECONDS = 120
# Events for unschedulable pods are fetched one kubectl call per pod: cap them per scan (a batch job can leave
# hundreds of pods pending at once).
MAX_PENDING_EVENT_FETCHES = 20

# A pod with a node starts its containers within seconds, unless something it needs is missing. Kubernetes then says so
# in an event and keeps trying: reported after STUCK_STARTING_SECONDS. Without such an event it is usually still
# downloading a large image: reported only after SLOW_STARTING_SECONDS.
STUCK_STARTING_SECONDS = 120
SLOW_STARTING_SECONDS = 900
_STARTING_WAIT_REASONS = ("ContainerCreating", "PodInitializing")
_STARTING_FAILURES = ("FailedMount", "FailedAttachVolume", "FailedCreatePodSandBox")
# Events of these come after the volumes and the network are there: what failed before them is over.
_STARTING_PROGRESS = ("Pulling", "Pulled", "Created", "Started")
# A container that runs but fails its readiness check gets no traffic. An app needs time to start, so a new one is
# reported after UNREADY_AFTER_SECONDS (or more, if its own startup or readiness check allows more), and one that was
# ready before after LOST_READY_SECONDS.
UNREADY_AFTER_SECONDS = 300
_MIN_UNREADY_AFTER_SECONDS = 30
LOST_READY_SECONDS = 120
# An init container does its work before the app starts, and Kubernetes waits for it forever: one that waits for a
# database that never comes looks like one that moves data. Reported after this long, as it may be either.
INIT_AFTER_SECONDS = 900
# The container's process could not be started (for example a command that isn't in the image): the reason Kubernetes
# gives says what, "back-off restarting failed container" doesn't.
_START_ERRORS = ("StartError", "ContainerCannotRun")
# Pods whose log and events are read in one scan, beyond those that crash: two kubectl calls each.
MAX_UNREADY_DETAILS = 10

_EVENT_LINE = re.compile(r"\b(?:Normal|Warning)\s+(\S+)\s+\S+\s+(.*)$")


def unready_after_seconds() -> int:
    """UNREADY_AFTER_SECONDS from the environment (raise it where apps start slowly), else the 5 minute default."""
    raw = os.getenv("UNREADY_AFTER_SECONDS")
    if raw:
        try:
            return max(_MIN_UNREADY_AFTER_SECONDS, int(raw))
        except ValueError:
            logger.warning("Ignoring UNREADY_AFTER_SECONDS=%r: not a whole number of seconds.", raw)
    return UNREADY_AFTER_SECONDS


def _condition(pod: dict, kind: str) -> dict:
    conditions = (pod.get("status") or {}).get("conditions") or []
    return next((c for c in conditions if c.get("type") == kind), {})


def _age(ts: str | None) -> float | None:
    """Seconds since a Kubernetes time; None when there is none or it can't be read (_seconds_since says 0)."""
    try:
        return (datetime.now(timezone.utc) - datetime.fromisoformat(str(ts).replace("Z", "+00:00"))).total_seconds()
    except (TypeError, ValueError):
        return None


def start_error(cs: dict) -> str | None:
    """Why a container's process could not be started, in Kubernetes' words; None when that isn't its error."""
    for state in (cs.get("state") or {}, cs.get("lastState") or {}):
        term = state.get("terminated") or {}
        if term.get("reason") in _START_ERRORS and term.get("message"):
            return str(term["message"])
    return None


def starting_for(pod: dict) -> tuple[str, float] | None:
    """(container, seconds) for a pod that has a node but whose containers haven't been created yet; None for others.

    While an init container runs, the pod isn't waiting (see unfinished_init); the time counts from when the last one ended."""
    status = pod.get("status") or {}
    scheduled = _condition(pod, "PodScheduled")
    if status.get("phase") != "Pending" or scheduled.get("status") != "True":
        return None
    sidecars = _sidecars(pod)
    inits = [cs.get("state") or {} for cs in status.get("initContainerStatuses") or [] if cs.get("name") not in sidecars]
    if any(state.get("running") for state in inits):
        return None
    waiting = next(
        (cs for cs in (status.get("initContainerStatuses") or []) + (status.get("containerStatuses") or [])
         if ((cs.get("state") or {}).get("waiting") or {}).get("reason") in _STARTING_WAIT_REASONS),
        None,
    )
    ages = [_age(scheduled.get("lastTransitionTime"))]
    ages += [_age((state.get("terminated") or {}).get("finishedAt")) for state in inits if state.get("terminated")]
    known = [age for age in ages if age is not None]
    return (str(waiting.get("name") or "app"), min(known)) if waiting and known else None


def init_after_seconds() -> int:
    """INIT_AFTER_SECONDS from the environment (raise it where init containers do long work), else the 15 minute default."""
    return _whole_number_from_env("INIT_AFTER_SECONDS", INIT_AFTER_SECONDS, 60, 7 * 24 * 3600)


def unfinished_init(pod: dict) -> str | None:
    """The init container that still runs after init_after_seconds(), so the app can't start; None when there is none.

    Not for a job's pod: a job does its work once, and may well do a long part of it in an init container."""
    status = pod.get("status") or {}
    if status.get("phase") != "Pending" or _of_a_job(pod.get("metadata") or {}):
        return None
    sidecars = _sidecars(pod)
    for cs in status.get("initContainerStatuses") or []:
        running_for = _age(((cs.get("state") or {}).get("running") or {}).get("startedAt"))
        if str(cs.get("name")) not in sidecars and running_for is not None and running_for >= init_after_seconds():
            return str(cs.get("name"))
    return None


def starting_failure(events: list[str]) -> tuple[str, str] | None:
    """(reason, message) of what keeps a pod from starting, from its events, oldest first; None when nothing does."""
    failures: list[tuple[str, str]] = []
    for line in events:
        m = _EVENT_LINE.search(line)
        if not m:
            continue
        if m[1] in _STARTING_PROGRESS:
            failures = []
        elif m[1] in _STARTING_FAILURES:
            failures.append((m[1], m[2].strip()))
    if not failures:
        return None
    # "Unable to attach or mount volumes: ... timed out" only repeats that another one failed.
    named = [f for f in failures if re.search(r"not found|non-?existent", f[1])]
    own = [f for f in failures if not f[1].startswith("Unable to attach or mount")]
    return (named or own or failures)[-1]


def _probe_budget(probe: dict | None) -> int:
    """Seconds a check gives an app before it counts as failed."""
    probe = probe or {}
    return int(probe.get("initialDelaySeconds") or 0) + int(probe.get("failureThreshold") or 3) * int(probe.get("periodSeconds") or 10)


def unready_container(pod: dict) -> str | None:
    """The container that runs but has not been ready for too long, so its pod gets no traffic; None when there is none."""
    status = pod.get("status") or {}
    ready = _condition(pod, "Ready")
    if status.get("phase") != "Running" or ready.get("status") != "False":
        return None
    specs = {c.get("name"): c for c in (pod.get("spec") or {}).get("containers") or [] if isinstance(c, dict)}
    not_ready_for = _age(ready.get("lastTransitionTime"))
    for cs in status.get("containerStatuses") or []:
        running_for = _age(((cs.get("state") or {}).get("running") or {}).get("startedAt"))
        if cs.get("ready") is not False or running_for is None:
            continue
        spec = specs.get(cs.get("name")) or {}
        # Ready until some time after it started: it isn't slow, it stopped working.
        if not_ready_for is not None and not_ready_for < running_for - 1:
            if not_ready_for >= LOST_READY_SECONDS:
                return str(cs.get("name"))
            continue
        allowed = unready_after_seconds()
        if spec.get("startupProbe"):
            allowed = max(allowed, _probe_budget(spec["startupProbe"]) + _probe_budget(spec.get("readinessProbe")))
        elif spec.get("readinessProbe"):
            allowed = max(allowed, _probe_budget(spec["readinessProbe"]))
        if running_for >= allowed:
            return str(cs.get("name"))
    return None


def _pod_owner(metadata: dict) -> dict:
    """Kind and name of the controller that owns a pod (a Deployment's pods are reported as the Deployment's).

    A ReplicaSet belongs to a Deployment only when its pods carry Kubernetes' `pod-template-hash` label; Argo
    Rollouts (`rollouts-pod-template-hash`) and ReplicaSets created directly are reported as the ReplicaSet, which
    no fix here can act on. A pod with no controller reports an empty kind, so the server can tell it from an
    older agent that sent none.
    """
    labels = metadata.get("labels") or {}
    for ref in metadata.get("ownerReferences") or []:
        if ref.get("controller") and ref.get("kind"):
            kind, name = str(ref["kind"]), str(ref.get("name") or "")
            pod_hash = str(labels.get("pod-template-hash") or "")
            if kind == "ReplicaSet" and pod_hash and name.endswith(f"-{pod_hash}"):
                kind, name = "Deployment", name[: -len(pod_hash) - 1]
            return {"owner_kind": kind, "owner_name": name}
    return {"owner_kind": "", "owner_name": ""}


def _of_a_job(metadata: dict) -> bool:
    """Whether a pod belongs to a Kubernetes Job. Other programs have a kind of that name too (Volcano, for example)."""
    return any(
        ref.get("controller") and ref.get("kind") == "Job" and str(ref.get("apiVersion") or "batch/v1").startswith("batch/")
        for ref in metadata.get("ownerReferences") or []
    )


def _last_termination(cs: dict) -> str | None:
    """Why a container last stopped, e.g. 'OOMKilled (exit code 137)': a CrashLoopBackOff hides it otherwise."""
    term = (cs.get("lastState") or {}).get("terminated") or {}
    if not term.get("reason") and term.get("exitCode") is None:
        return None
    return f"{term.get('reason') or 'Terminated'} (exit code {term.get('exitCode')})"


def _seconds_since(ts: str | None) -> float:
    try:
        return (datetime.now(timezone.utc) - datetime.fromisoformat(str(ts).replace("Z", "+00:00"))).total_seconds()
    except (TypeError, ValueError):
        return 0.0


# A crashing container runs for a while each time Kubernetes starts it again, and looks healthy to a scan made right
# then. Its pod is reported as failing until the container has run this long.
STEADY_AFTER_SECONDS = 300
# The failing pods of the last scan: (namespace, pod) -> (pod uid, the issue reported for it).
_failing_pods: dict[tuple[str, str], tuple[str, dict]] = {}


def still_unsteady(pod: dict, reported: tuple[str, dict] | None) -> dict | None:
    """The issue to keep reporting for a pod that failed in the last scan and shows no error in this one; None when its
    error is over: the container didn't crash, has run for STEADY_AFTER_SECONDS since, or the pod is another one."""
    meta = pod.get("metadata") or {}
    if not reported or reported[0] != meta.get("uid") or meta.get("deletionTimestamp"):
        return None
    status = pod.get("status") or {}
    for cs in (status.get("containerStatuses") or []) + (status.get("initContainerStatuses") or []):
        if cs.get("name") != reported[1].get("container_name"):
            continue
        code = ((cs.get("lastState") or {}).get("terminated") or {}).get("exitCode")
        # An app stopped by its health check may end without an error; Kubernetes then calls it a crash loop too.
        crashed = code is not None and (code != 0 or reported[1].get("status") == "CrashLoopBackOff")
        started = ((cs.get("state") or {}).get("running") or {}).get("startedAt")
        if crashed and started and _seconds_since(started) < STEADY_AFTER_SECONDS:
            return {**reported[1], "running_again": True}
    return None


# --- Failed jobs (agent 1.19.0) ---------------------------------------------------------------------------------------
# Kubernetes tries a failing job again by itself (7 attempts, about 10 minutes, unless the job says otherwise). One failed
# attempt is no failure of the job; several are reported while it still tries, so nobody waits for it to give up.
JOB_ATTEMPTS_REPORTED = 3
# A failed job stays in the cluster until somebody deletes it: after this long it is history, not a problem. A CronJob's
# failed run is reported until a later run succeeds, however long that takes, unless somebody suspended the CronJob: then no
# later run comes.
FAILED_JOB_SECONDS = 7 * 24 * 3600
MAX_JOB_ISSUES = 100
# A pod counts as running for a moment after its container ended with an error. One that still does after this long has
# another container that goes on, so its job neither fails nor ends.
ATTEMPT_ENDED_SECONDS = 60
_CRASHED_WAITING = {"CrashLoopBackOff", "RunContainerError", "OOMKilled"}
# Jobs whose log and events are read in one scan: two kubectl calls each. Those of a job that gave up are read once.
MAX_JOB_DETAILS = 10
# What the last scan that could list them saw: a list that fails once must not look like every job works again.
_LAST_JOBS: dict = {"jobs": None, "cron": {}, "often": set(), "suspended": set()}
_JOB_DETAILS: dict[str, dict] = {}
# On a job the agent started because somebody approved running a failed one again (1.20.0): the first one's name.
RERUN_OF_ANNOTATION = "zelqora.dev/rerun-of"


def _slim_job(item: dict) -> dict:
    """What the agent uses of a Job; the rest is dropped, since a cluster can keep thousands."""
    meta, spec, status = item.get("metadata") or {}, item.get("spec") or {}, item.get("status") or {}
    notes, controller = meta.get("annotations") or {}, _controller_of(item)
    rerun_of = str(notes.get(RERUN_OF_ANNOTATION) or "")
    ended = {c.get("type"): c for c in status.get("conditions") or [] if c.get("status") == "True"}
    failed, complete = ended.get("Failed"), ended.get("Complete")
    template = ((spec.get("template") or {}).get("spec") or {}).get("containers") or []
    return {
        "name": str(meta.get("name") or ""),
        "namespace": str(meta.get("namespace") or "default"),
        "uid": str(meta.get("uid") or ""),
        "created": str(meta.get("creationTimestamp") or ""),
        "cron": next((str(ref.get("name")) for ref in meta.get("ownerReferences") or [] if ref.get("kind") == "CronJob"), ""),
        "rerun_of": rerun_of if re.fullmatch(r"[a-z0-9]([-a-z0-9.]{0,251}[a-z0-9])?", rerun_of) else "",
        "helm_hook": "helm.sh/hook" in notes,
        "argo_hook": "argocd.argoproj.io/hook" in notes,
        "controlled": bool(controller) and controller[0] != "CronJob",
        # It finds its pods by labels somebody chose, or another program than Kubernetes runs it: a copy could disturb it.
        "special": bool(spec.get("manualSelector")) or spec.get("managedBy") not in (None, "", "kubernetes.io/job-controller"),
        "deleted": bool(meta.get("deletionTimestamp")),
        "result": "failed" if failed else "complete" if complete else "",
        "ended": str((failed or {}).get("lastTransitionTime") or status.get("completionTime") or ""),
        "reason": str((failed or {}).get("reason") or ""),
        "message": str((failed or {}).get("message") or ""),
        "attempts": int(status.get("failed") or 0),
        "image": str((template[0] or {}).get("image") or "") if template else "",
        # Its attempts are restarts in one pod, which Kubernetes doesn't count in the job and deletes with it at the end.
        "same_pod": ((spec.get("template") or {}).get("spec") or {}).get("restartPolicy") == "OnFailure",
    }


def _sidecars(pod: dict) -> set[str]:
    """Init containers with restartPolicy Always: they run next to the app, and a restart of one is no attempt of a job."""
    return {str(c.get("name")) for c in (pod.get("spec") or {}).get("initContainers") or [] if c.get("restartPolicy") == "Always"}


def is_failed_attempt(container: dict) -> bool:
    """Whether a container of a job's pod failed in a way Kubernetes answers with another attempt or by failing the job."""
    state = container.get("state") or {}
    term = state.get("terminated") or {}
    if (state.get("waiting") or {}).get("reason") in _CRASHED_WAITING:
        return True
    ended = _age(term.get("finishedAt"))
    return term.get("exitCode") not in (0, None) and ended is not None and ended < ATTEMPT_ENDED_SECONDS


def with_restarts(jobs: list[dict], pods: list[dict]) -> list[dict]:
    """The jobs with the failed attempts that were restarts in the same pod."""
    failed: Counter = Counter()
    for pod in pods:
        meta, status = pod.get("metadata") or {}, pod.get("status") or {}
        owner = _pod_owner(meta)
        if owner["owner_kind"] != "Job" or status.get("phase") == "Failed":
            continue
        sidecars = _sidecars(pod)
        failed[(meta.get("namespace", "default"), owner["owner_name"])] += sum(
            int(cs.get("restartCount") or 0) + is_failed_attempt(cs)
            for cs in (status.get("initContainerStatuses") or []) + (status.get("containerStatuses") or [])
            if cs.get("name") not in sidecars
        )
    return [{**j, "attempts": j["attempts"] + failed[(j["namespace"], j["name"])]} if j["same_pod"] else j for j in jobs]


def read_jobs() -> tuple[list[dict] | None, dict[tuple[str, str], str], str]:
    """The cluster's jobs, when each CronJob last succeeded, and why jobs can't be checked ("" when they can).

    When kubectl fails, those of the last scan; None when the agent may not list them (a Helm release from before 1.19)."""
    try:
        jobs = [_slim_job(item) for item in run_kubectl_json(["get", "jobs", "-A"])["items"]]
        cron, often, suspended = {}, set(), set()
        for c in run_kubectl_json(["get", "cronjobs", "-A"])["items"]:
            key = (str((c.get("metadata") or {}).get("namespace") or "default"), str((c.get("metadata") or {}).get("name") or ""))
            cron[key] = str((c.get("status") or {}).get("lastSuccessfulTime") or "")
            if runs_every_hour(c.get("spec") or {}):
                often.add(key)
            if (c.get("spec") or {}).get("suspend"):
                suspended.add(key)
    except ClusterUnreadable as exc:
        if "forbidden" in str(exc).lower():
            _LAST_JOBS.update(jobs=None, cron={}, often=set(), suspended=set())
            return None, {}, (
                "Failed jobs: the agent isn't allowed to read jobs. Upgrade its Helm release to this version's chart, or let its "
                "service account list jobs and cronjobs."
            )
        logger.warning("%s. Jobs are reported as the last scan saw them.", exc)
    else:
        _LAST_JOBS.update(jobs=jobs, cron=cron, often=often, suspended=suspended)
    return _LAST_JOBS["jobs"], _LAST_JOBS["cron"], ""


def runs_every_hour(spec: dict) -> bool:
    """Whether a CronJob's schedule starts it at least once an hour, every day: it then needs nobody to run it again."""
    fields = str(spec.get("schedule") or "").split()
    return not spec.get("suspend") and (
        fields[-1:] == ["@hourly"] or (len(fields) >= 5 and fields[-4] in ("*", "*/1") and fields[-3:] == ["*", "*", "*"])
    )


def _still_trying(job: dict) -> bool:
    return not job["result"] and not job["deleted"] and job["attempts"] >= JOB_ATTEMPTS_REPORTED


def job_title(job: dict) -> str:
    """The name a job's problem is reported under: its CronJob's, or that of the job it runs again."""
    return job["cron"] or job["rerun_of"] or job["name"]


def rerun_state(job: dict, runs: list[dict], often: bool = False, same_name: bool = False, suspended: bool = False) -> str:
    """"ok" when the failed `job` can be run again, else why not. `runs` are all runs of the same job or CronJob."""
    if any(not j["result"] and not j["deleted"] and j["uid"] != job["uid"] for j in runs):
        return "running"
    for why, applies in (
        ("still_trying", not job["result"]), ("helm_hook", job["helm_hook"]), ("argo_hook", job["argo_hook"]),
        ("controlled", job["controlled"]), ("special", job["special"]), ("same_name", same_name), ("suspended", suspended), ("often", often),
    ):
        if applies:
            return why
    return "ok"


def failing_jobs(jobs: list[dict], cron: dict[tuple[str, str], str]) -> list[tuple[dict, int]]:
    """The jobs to report, each with how many runs in a row failed: the last run of a CronJob or of a job that was run
    again, if it failed, and other jobs that failed in the last FAILED_JOB_SECONDS or keep failing."""
    found: list[tuple[dict, int]] = []
    runs: dict[tuple[str, str], list[dict]] = {}
    alone: dict[tuple[str, str], list[dict]] = {}
    for job in jobs:
        if job["cron"]:
            runs.setdefault((job["namespace"], job["cron"]), []).append(job)
        elif not job["deleted"]:
            alone.setdefault((job["namespace"], job_title(job)), []).append(job)
    for own in alone.values():
        ended = sorted((j for j in own if j["result"]), key=lambda j: j["created"], reverse=True)
        failed = next((n for n, j in enumerate(ended) if j["result"] != "failed"), len(ended))
        if failed and _seconds_since(ended[0]["ended"]) < FAILED_JOB_SECONDS:
            found.append((ended[0], failed))
        elif not ended:
            found += [(j, 1) for j in own if _still_trying(j)][:1]
    for key, own in runs.items():
        ended = sorted((j for j in own if j["result"]), key=lambda j: j["created"], reverse=True)
        failed = next((n for n, j in enumerate(ended) if j["result"] != "failed"), len(ended))
        trying = next((j for j in sorted(own, key=lambda j: j["created"], reverse=True) if _still_trying(j)), None)
        # A CronJob can be told to keep no successful runs: only its own status then says that a later one worked.
        if failed and not cron.get(key, "") > ended[0]["ended"]:
            if key not in _LAST_JOBS["suspended"] or _seconds_since(ended[0]["ended"]) < FAILED_JOB_SECONDS:
                found.append((ended[0], failed))
        elif trying:
            found.append((trying, 1))
    return found


def _attempt_of(job: dict, pods: list[dict]) -> tuple[str, str, dict]:
    """(pod, container, how it ended) of the job's last failed attempt; empty when Kubernetes has deleted its pods."""
    for pod in sorted(pods, key=lambda p: str((p.get("metadata") or {}).get("creationTimestamp") or ""), reverse=True):
        status = pod.get("status") or {}
        for cs in (status.get("initContainerStatuses") or []) + (status.get("containerStatuses") or []):
            for state in (cs.get("state") or {}, cs.get("lastState") or {}):
                term = state.get("terminated") or {}
                if term.get("exitCode") not in (0, None):
                    return str((pod.get("metadata") or {}).get("name") or ""), str(cs.get("name") or ""), term
    return "", "", {}


def _job_message(job: dict, runs: int, term: dict) -> str:
    tried = "once" if job["attempts"] == 1 else f"{job['attempts']} times"
    if not job["result"]:
        what = f"It has failed {tried} so far, and Kubernetes is still trying again."
    elif job["reason"] == "BackoffLimitExceeded":
        what = f"Kubernetes tried it {tried} and gave up." if job["attempts"] and not job["same_pod"] else "Kubernetes tried it as often as the job allows and gave up."
    elif job["reason"] == "DeadlineExceeded":
        what = "It ran longer than its time limit, so Kubernetes stopped it."
    else:
        what = job["message"] or "Kubernetes gave up on it."
    if job["cron"] or job["rerun_of"]:
        what = (f"Its last {runs} runs failed, the last one is {job['name']}. " if runs > 1 else f"The run is {job['name']}. ") + what
    if not term:
        return what
    # A program that isn't in the image, for example: only Kubernetes' own message says so.
    said = f": {term['message']}" if term.get("reason") in _START_ERRORS and term.get("message") else ""
    return f"{what} The last attempt ended with {_exit_label(term)}{said}."


def collect_job_issues(jobs: list[dict], cron: dict[tuple[str, str], str], pods: list[dict]) -> list[dict]:
    """One issue for each failing job. A CronJob's is named after the CronJob: each of its runs is a new job."""
    found = sorted(failing_jobs(with_restarts(jobs, pods), cron), key=lambda f: f[0]["created"], reverse=True)[:MAX_JOB_ISSUES]
    wanted = {(job["namespace"], job["name"]): [] for job, _runs in found}
    for pod in pods:
        meta = pod.get("metadata") or {}
        owner = _pod_owner(meta)
        if owner["owner_kind"] == "Job":
            wanted.get((meta.get("namespace", "default"), owner["owner_name"]), []).append(pod)
    same: dict[tuple[str, str, bool], list[dict]] = {}
    for job in jobs:
        same.setdefault((job["namespace"], job_title(job), bool(job["cron"])), []).append(job)
    issues = []
    reads = 0
    for job, runs in found:
        name, ns, uid = job["name"], job["namespace"], job["uid"]
        details = known = _JOB_DETAILS.get(uid)
        if known is None or not known["final"]:
            pod_name, container, term = _attempt_of(job, wanted[(ns, name)])
            details = {"container": container, "term": term, "log": "", "events": [], "final": bool(job["result"])}
            if reads < MAX_JOB_DETAILS:
                reads += 1
                details["events"] = fetch_pod_events(name, ns, limit=4)
                if pod_name:
                    details["log"] = fetch_pod_logs(pod_name, ns, container or None, lines=35, previous=job["same_pod"])
                elif known:  # Kubernetes deleted its pod when it gave up: what the last scan saw of it
                    details.update({key: known[key] for key in ("container", "term", "log")})
                _JOB_DETAILS[uid] = details  # once the job has ended, none of it changes any more
            elif known:
                details = known
        term, title, scheduled = details["term"], job_title(job), bool(job["cron"])
        rerun = rerun_state(
            job, same[(ns, title, scheduled)], often=scheduled and (ns, title) in _LAST_JOBS["often"],
            same_name=(ns, title, True) in same if not scheduled else (ns, title, False) in same,
            suspended=scheduled and (ns, title) in _LAST_JOBS["suspended"],
        )
        issues.append({
            "pod_name": title,
            "namespace": ns,
            "status": "CronJobFailed" if job["cron"] else "JobFailed",
            "restart_count": 0,
            "container_name": details["container"] or None,
            "image": job["image"] or None,
            "message": _job_message(job, runs, term),
            "last_reason": _exit_label(term) if term else job["reason"] or None,
            "log_tail": details["log"] or None,
            "recent_events": details["events"] or None,
            "owner_kind": "CronJob" if job["cron"] else "Job",
            "owner_name": title,
            "job": {"name": name, "still_trying": not job["result"], "helm_hook": job["helm_hook"], "rerun": rerun},
        })
    reported = {job["uid"] for job, _runs in found}
    for uid in [u for u in _JOB_DETAILS if u not in reported]:
        del _JOB_DETAILS[uid]
    return issues


# --- Volumes that are almost full (agent 1.19.0) ----------------------------------------------------------------------
# Only the kubelet of the node that mounts a volume knows how full it is. In the cluster the agent asks it directly, with
# the permission `nodes/stats`, which reads usage figures and nothing else. The other way, through the API server, needs
# `nodes/proxy`: that also lets its holder run commands in every container of the node, so the chart doesn't ask for it.
VOLUME_FULL_PERCENT = 90
# A volume reported as almost full stays so until it is this much below the limit, or it would come and go.
_VOLUME_CLEAR_MARGIN = 5
# A kubelet measures its volumes once a minute.
DISK_USAGE_INTERVAL = 60
_KUBELET_PORT = 10250
_KUBELET_TIMEOUT = 5
_KUBELET_MAX_BYTES = 20 * 1024 * 1024
_KUBELETS_AT_ONCE = 4
# Nodes are asked in turns: a scan starts no new request after this long, and the next scan goes on. A node that doesn't
# answer (a firewall, for example) is left alone for a while. Otherwise a large cluster would report too late.
_KUBELETS_SECONDS = 5
_KUBELET_RETRY_SECONDS = 900
# A volume mounted just now has no figures yet.
_VOLUME_SETTLE_SECONDS = 300
_SERVICE_ACCOUNT = "/var/run/secrets/kubernetes.io/serviceaccount"
# usage: the last figures by (namespace, claim). One that can't be measured again keeps them, so a node that doesn't answer
# once doesn't close an incident. nodes: name -> (when it was asked, what went wrong).
_VOLUMES: dict = {"usage": {}, "full": set(), "classes": {}, "nodes": {}}


class KubeletUnreadable(RuntimeError):
    """A node's kubelet didn't give its figures. The text is one of: certificate, forbidden, unreachable."""


def _whole_number_from_env(name: str, default: int, low: int, high: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return min(high, max(low, int(raw)))
    except ValueError:
        logger.warning("Ignoring %s=%r: not a whole number.", name, raw)
        return default


def read_kubelet_stats(host: str, port: int = _KUBELET_PORT, account: str = _SERVICE_ACCOUNT) -> dict:
    """GET /stats/summary from a node's kubelet, with the agent's own service account.

    The token is only sent to a node whose certificate the cluster's CA signed. No proxy and no redirect is followed."""
    connection = None
    try:
        context = ssl.create_default_context(cafile=os.path.join(account, "ca.crt"))
        with open(os.path.join(account, "token"), encoding="utf-8") as f:
            token = f.read().strip()
        connection = http.client.HTTPSConnection(host, port, timeout=_KUBELET_TIMEOUT, context=context)
        connection.request("GET", "/stats/summary", headers={"Authorization": f"Bearer {token}", "Accept": "application/json"})
        answer = connection.getresponse()
        if answer.status in (401, 403):
            raise KubeletUnreadable("forbidden")
        body = answer.read(_KUBELET_MAX_BYTES + 1)
        if answer.status != 200 or len(body) > _KUBELET_MAX_BYTES:
            raise KubeletUnreadable("unreachable")
        data = json.loads(body)
    except ssl.SSLCertVerificationError as exc:
        logger.debug("The kubelet at %s has a certificate the cluster's CA didn't sign: %s", host, exc)
        raise KubeletUnreadable("certificate") from exc
    except (OSError, ValueError, http.client.HTTPException) as exc:
        logger.debug("The kubelet at %s didn't answer: %s", host, exc)
        raise KubeletUnreadable("unreachable") from exc
    finally:
        if connection is not None:
            connection.close()
    if not isinstance(data, dict):
        raise KubeletUnreadable("unreachable")
    return data


def _node_stats(node: dict) -> dict:
    """A node's figures: from its kubelet in the cluster; through the API server when the agent runs outside it, with the
    permissions of the kubeconfig of whoever started it."""
    name = str((node.get("metadata") or {}).get("name") or "")
    status = node.get("status") or {}
    if os.path.exists(os.path.join(_SERVICE_ACCOUNT, "token")):
        host = next((a.get("address") for a in status.get("addresses") or [] if a.get("type") == "InternalIP"), None)
        if not host:
            raise KubeletUnreadable("unreachable")
        port = ((status.get("daemonEndpoints") or {}).get("kubeletEndpoint") or {}).get("Port") or _KUBELET_PORT
        return read_kubelet_stats(str(host), int(port))
    data, why = _kubectl_raw_json(f"/api/v1/nodes/{urllib.parse.quote(name, safe='')}/proxy/stats/summary", timeout=_KUBELET_TIMEOUT)
    if data is None:
        raise KubeletUnreadable("forbidden" if why == "forbidden" else "unreachable")
    return data


def _used_percent(used, free) -> int | None:
    """As `df` counts: of what the app can use, without the blocks a filesystem keeps for root. Rounded down."""
    if isinstance(used, (int, float)) and isinstance(free, (int, float)) and used >= 0 and free >= 0 and used + free > 0:
        return int(used * 100 // (used + free))
    return None


def volume_figures(summary: dict) -> dict[tuple[str, str], dict]:
    """(namespace, claim) -> how full it is, for each storage claim in a kubelet's figures that has any."""
    out: dict[tuple[str, str], dict] = {}
    for pod in summary.get("pods") or []:
        for volume in (pod or {}).get("volume") or []:
            claim = volume.get("pvcRef") or {}
            space = _used_percent(volume.get("usedBytes"), volume.get("availableBytes"))
            if not claim.get("name") or space is None:
                continue
            files = _used_percent(volume.get("inodesUsed"), volume.get("inodesFree"))
            out[(str(claim.get("namespace") or "default"), str(claim["name"]))] = {
                "space": space, "files": files, "free": volume["availableBytes"],
                "size": volume.get("capacityBytes") or volume["usedBytes"] + volume["availableBytes"],
            }
    return out


def claims_in_use(pods: list[dict]) -> dict[tuple[str, str], list[dict]]:
    """(namespace, claim) -> the pods on a node that mount it."""
    out: dict[tuple[str, str], list[dict]] = {}
    for pod in pods:
        meta, spec = pod.get("metadata") or {}, pod.get("spec") or {}
        if not spec.get("nodeName") or (pod.get("status") or {}).get("phase") in ("Succeeded", "Failed"):
            continue
        for volume in spec.get("volumes") or []:
            claim = (volume.get("persistentVolumeClaim") or {}).get("claimName")
            if volume.get("ephemeral"):  # Kubernetes makes a claim for it, named after the pod
                claim = f"{meta.get('name')}-{volume.get('name')}"
            if claim:
                out.setdefault((str(meta.get("namespace") or "default"), str(claim)), []).append(pod)
    return out


def _node_name(obj: dict) -> str:
    return str((obj.get("spec") or {}).get("nodeName") or "")


def measure_volumes(nodes: list[dict], in_use: dict[tuple[str, str], list[dict]], now: float) -> None:
    """Asks the nodes that mount a volume and whose turn it is how full their volumes are."""
    interval = _whole_number_from_env("DISK_USAGE_INTERVAL", DISK_USAGE_INTERVAL, 5, 3600)
    asked: dict[str, tuple[float, str]] = _VOLUMES["nodes"]
    mounting = {_node_name(pod) for pods in in_use.values() for pod in pods}
    for gone in [name for name in asked if name not in mounting]:
        del asked[gone]
    known = {str((n.get("metadata") or {}).get("name")): n for n in nodes}
    due = []
    for name in mounting:
        at, problem = asked.get(name, (None, ""))
        if at is not None and now - at < (_KUBELET_RETRY_SECONDS if problem == "unreachable" else interval):
            continue
        node = known.get(name)
        if node is None or _condition(node, "Ready").get("status") != "True":
            asked[name] = (now - _KUBELET_RETRY_SECONDS, "unreachable")  # asked as soon as it is back
        else:
            due.append(name)
    due.sort(key=lambda name: asked.get(name, (0.0, ""))[0])
    stop_at = time.monotonic() + _KUBELETS_SECONDS

    def _ask(name: str) -> tuple[str, str, dict] | None:
        if time.monotonic() > stop_at:
            return None
        try:
            return name, "", volume_figures(_node_stats(known[name]))
        except KubeletUnreadable as exc:
            return name, str(exc), {}
        except (TypeError, ValueError, AttributeError, KeyError) as exc:
            logger.debug("The figures of node %s have another form than expected: %s", name, exc)
            return name, "unreachable", {}

    if due:
        with ThreadPoolExecutor(max_workers=_KUBELETS_AT_ONCE) as pool:
            for answer in pool.map(_ask, due):
                if answer:
                    name, problem, figures = answer
                    asked[name] = (now, problem)
                    _VOLUMES["usage"].update(figures)


def volumes_not_checked(in_use: dict[tuple[str, str], list[dict]]) -> list[str]:
    """Why ZELQORA can't tell how full some volumes are, for the person who looks at the cluster."""
    asked: dict[str, tuple[float, str]] = _VOLUMES["nodes"]
    problems = Counter(problem for _at, problem in asked.values() if problem)
    of = f"of {len(asked)} {'node' if len(asked) == 1 else 'nodes'}"
    out = []
    if problems["certificate"]:
        out.append(
            f"How full volumes are, on {problems['certificate']} {of}: the certificate of the node's kubelet can't be checked with the "
            "cluster's CA, so the agent doesn't send it its token. On a kubeadm cluster, turn on serverTLSBootstrap for the kubelets."
        )
    if problems["forbidden"]:
        out.append(
            f"How full volumes are, on {problems['forbidden']} {of}: the agent isn't allowed to read it. Upgrade its Helm release to this "
            "version's chart, or let its service account get nodes/stats."
        )
    if problems["unreachable"]:
        out.append(f"How full volumes are, on {problems['unreachable']} {of}: the node didn't answer the agent (port {_KUBELET_PORT}).")
    unknown = sorted(
        claim for claim, pods in in_use.items()
        if claim not in _VOLUMES["usage"]
        and all(asked.get(_node_name(p), (0, "not asked"))[1] == "" for p in pods)
        and any(_seconds_since((p.get("status") or {}).get("startTime")) > _VOLUME_SETTLE_SECONDS for p in pods)
    )
    if unknown:
        named = ", ".join(f"{ns}/{name}" for ns, name in unknown[:3]) + (", …" if len(unknown) > 3 else "")
        out.append(
            f"How full {len(unknown)} of {len(in_use)} {'volume is' if len(in_use) == 1 else 'volumes are'} ({named}): the storage doesn't "
            "report it. That is normal for hostPath, the default storage of kind and minikube."
        )
    return out


def _size(size: float) -> str:
    gib = size / 1024 ** 3
    return f"{gib:.1f}".removesuffix(".0") + " GiB" if gib >= 1 else f"{size / 1024 ** 2:.0f} MiB"


def _growable_classes() -> dict[str, bool]:
    """Storage class -> whether its volumes can be made bigger. The last answer when the classes can't be listed."""
    try:
        _VOLUMES["classes"] = {
            str((c.get("metadata") or {}).get("name")): c.get("allowVolumeExpansion") is True
            for c in run_kubectl_json(["get", "storageclasses"])["items"]
        }
    except ClusterUnreadable as exc:
        logger.warning("%s", exc)
    return _VOLUMES["classes"]


def collect_volume_issues(claims: list[dict] | None, nodes: list[dict], pods: list[dict], now: float | None = None) -> tuple[list[dict], list[str]]:
    """The storage claims whose volume is almost full, and what couldn't be checked. `claims` is None when they couldn't be listed."""
    in_use = claims_in_use(pods)
    measure_volumes(nodes, in_use, time.monotonic() if now is None else now)
    usage: dict[tuple[str, str], dict] = _VOLUMES["usage"]
    listed = {(str(c["metadata"].get("namespace") or "default"), str(c["metadata"].get("name"))): c for c in claims or []}
    for key in list(usage):
        # Deleted, or another claim of the same name. `uid` is only there for one that was almost full.
        if claims is not None and (key not in listed or usage[key].get("uid") not in (None, listed[key]["metadata"].get("uid"))):
            del usage[key]
    limit = _whole_number_from_env("VOLUME_FULL_PERCENT", VOLUME_FULL_PERCENT, 50, 99)
    full = {
        key for key, figures in usage.items()
        if max(figures["space"], figures["files"] or 0) >= limit - (_VOLUME_CLEAR_MARGIN if key in _VOLUMES["full"] else 0)
    }
    _VOLUMES["full"] = full
    classes = _growable_classes() if full else {}
    issues = []
    for key in sorted(full, key=lambda k: -max(usage[k]["space"], usage[k]["files"] or 0)):
        figures, claim = usage[key], listed.get(key) or {}
        spec = claim.get("spec") or {}
        if claim:
            figures["uid"] = claim["metadata"].get("uid")
        claimed = ((claim.get("status") or {}).get("capacity") or {}).get("storage") or ""
        claimed_mb = parse_k8s_memory_mb(claimed)
        # Many claims can share one disk (a local directory, NFS): the figures are then the disk's.
        shared = bool(claimed_mb) and figures["size"] / 1024 ** 2 > 1.5 * claimed_mb
        by_files = (figures["files"] or 0) > figures["space"]
        percent = figures["files"] if by_files else figures["space"]
        message = (
            f"It has used {percent}% of the number of files it can hold, and {figures['space']}% of its space." if by_files
            else f"It is {percent}% full: {_size(figures['free'])} of {_size(figures['size'])} left."
        )
        if shared:
            message += f" That is the disk behind it, which is larger than the claim ({claimed}) and may hold other data too."
        users = sorted({str((p.get("metadata") or {}).get("name")) for p in in_use.get(key, [])})
        if users:
            message += f" Used by {', '.join(users[:3])}{f' and {len(users) - 3} more' if len(users) > 3 else ''}."
        storage_class = str(spec.get("storageClassName") or "")
        wanted = str(((spec.get("resources") or {}).get("requests") or {}).get("storage") or "")
        issues.append({
            "pod_name": key[1],
            "namespace": key[0],
            "status": "VolumeAlmostFull",
            "restart_count": 0,
            "container_name": None,
            "message": message,
            "last_reason": f"{percent}% {'of its files' if by_files else 'full'}",
            "owner_kind": "PersistentVolumeClaim",
            "owner_name": key[1],
            "volume": {
                "percent": percent, "size": claimed or None, "storage_class": storage_class or None,
                "expandable": classes.get(storage_class), "shared": shared, "can_grow": True,
                # Somebody already asked for more, and the storage hasn't given it yet.
                "growing_to": wanted if claimed_mb and parse_k8s_memory_mb(wanted) > claimed_mb else None,
            },
        })
    return issues, volumes_not_checked(in_use)


# --- Requests that no node can satisfy (agent 1.21.0) -----------------------------------------------------------------
# A pod that asks for more CPU or memory than any node has waits forever. How much is enough, only the app's own use tells:
# the agent keeps the most that each container of a working copy used, as metrics-server measured it. In two windows, so
# that the last 24 to 48 hours count, and one busy day not forever.
USAGE_WINDOW_SECONDS = 24 * 3600
# An app that wasn't measured for longer than this (no metrics, no ready copy) wasn't measured in that time.
USAGE_GAP_SECONDS = 900
# The figures of a few seconds would say little.
USAGE_MEASURED_SECONDS = 300
# The fix asks for half as much again as the container ever used, and never for less than its working copies do. When those
# don't say (no request, or the same one that is too high now), at least this: millicores and MiB.
_USAGE_MARGIN = 1.5
_LEAST_REQUEST = (100, 128)
_REQUEST_STEP = (10, 16)
_RESOURCES = ("cpu", "memory")
_LOWERED_KINDS = {"deployment", "statefulset"}
# (namespace, kind, workload, container) -> since when it is measured, the last time and for how many seconds (also those of
# this window alone), the most it used in this window and in the one before, and what it asks for, in millicores and MiB.
_USED: dict[tuple[str, str, str, str], dict] = {}


def _asks_for(container: dict) -> tuple[float, float]:
    """The CPU (millicores) and memory (MiB) one container asks for. Without a request Kubernetes takes its limit."""
    res = container.get("resources") or {}
    requests, limits = res.get("requests") or {}, res.get("limits") or {}
    return (
        parse_k8s_cpu_cores(requests.get("cpu") or limits.get("cpu")) * 1000,
        parse_k8s_memory_mb(requests.get("memory") or limits.get("memory")),
    )


def pod_asks_for(spec: dict, container: str = "", instead: dict[int, float] | None = None) -> tuple[float, float]:
    """What a node must have free for a pod: its containers together, or its largest init container if that is more.
    With `instead`, as if `container` asked for that much (0: CPU, 1: memory)."""
    whole = (spec.get("resources") or {}).get("requests") or {}
    extra = spec.get("overhead") or {}
    out = []
    for r, (read, unit) in enumerate(((parse_k8s_cpu_cores, 1000), (parse_k8s_memory_mb, 1))):
        beside = most = 0.0  # sidecars started so far; the most any init container needs next to them
        for c in spec.get("initContainers") or []:
            if c.get("restartPolicy") == "Always":
                beside += _asks_for(c)[r]
            else:
                most = max(most, beside + _asks_for(c)[r])
        together = beside + sum(
            instead[r] if instead and r in instead and c.get("name") == container else _asks_for(c)[r]
            for c in spec.get("containers") or []
        )
        asked = read(whole[_RESOURCES[r]]) * unit if whole.get(_RESOURCES[r]) else max(together, most)
        out.append(asked + read(extra.get(_RESOURCES[r])) * unit)
    return out[0], out[1]


def _node_gives(node: dict) -> tuple[float, float]:
    gives = (node.get("status") or {}).get("allocatable") or {}
    return parse_k8s_cpu_cores(gives.get("cpu")) * 1000, parse_k8s_memory_mb(gives.get("memory"))


def _may_run_on(node: dict, spec: dict) -> bool:
    """Whether a node's labels and taints let the pod run there. Taints that are only set for a while (not ready, being
    drained, just added by the cloud) don't count against it. Affinity rules aren't looked at: the node then counts as a possible one."""
    labels = (node.get("metadata") or {}).get("labels") or {}
    if any(labels.get(k) != v for k, v in (spec.get("nodeSelector") or {}).items()):
        return False

    def _tolerated(taint: dict) -> bool:
        return any(
            t.get("effect") in (None, "", taint.get("effect"))
            and (t.get("key") == taint.get("key") if t.get("key") else t.get("operator") == "Exists")
            and (t.get("operator") == "Exists" or (t.get("value") or "") == (taint.get("value") or ""))
            for t in spec.get("tolerations") or []
        )

    return all(
        _tolerated(t) for t in (node.get("spec") or {}).get("taints") or []
        if t.get("effect") in ("NoSchedule", "NoExecute") and not str(t.get("key")).startswith(("node.kubernetes.io/", "node.cloudprovider.kubernetes.io/"))
    )


def _largest(nodes: list[dict], spec: dict) -> list[float]:
    """The most CPU, and the most memory, that a node this pod may run on can give."""
    possible = [_node_gives(n) for n in nodes if _may_run_on(n, spec)]
    return [max((g[r] for g in possible), default=0.0) for r in (0, 1)]


def _has_room(nodes: list[dict], pods: list[dict], spec: dict, wants: tuple[float, float]) -> bool:
    """Whether a node this pod may run on has that much free now."""
    free = {
        str((n.get("metadata") or {}).get("name")): list(_node_gives(n)) for n in nodes
        if _may_run_on(n, spec) and not (n.get("spec") or {}).get("unschedulable") and _condition(n, "Ready").get("status") == "True"
    }
    for pod in pods:
        left = free.get(_node_name(pod))
        if left and (pod.get("status") or {}).get("phase") not in ("Succeeded", "Failed"):
            for r, asked in enumerate(pod_asks_for(pod.get("spec") or {})):
                left[r] -= asked
    return any(left[0] >= wants[0] and left[1] >= wants[1] for left in free.values())


def remember_usage(pods: list[dict], usage: dict[tuple[str, str], dict[str, tuple[float, float]]], now: float) -> None:
    """Keeps the most that each container of the ready pods used. A copy that isn't ready says nothing about what it needs."""
    for pod in pods:
        meta = pod.get("metadata") or {}
        ns = str(meta.get("namespace") or "default")
        measured = usage.get((ns, str(meta.get("name"))))
        owner = _pod_owner(meta)
        kind = _WORKLOAD_KINDS.get(owner["owner_kind"])
        if not measured or kind not in _LOWERED_KINDS or not _pod_ready(pod):
            continue
        for container in (pod.get("spec") or {}).get("containers") or []:
            name = str(container.get("name"))
            if name not in measured:
                continue
            key = (ns, kind, owner["owner_name"], name)
            seen = _USED.get(key)
            if seen is None:
                seen = _USED[key] = {"since": now, "last": now, "window": now, "measured": 0.0, "in_window": 0.0, "most": (0.0, 0.0), "before": (0.0, 0.0)}
            elif 0 < now - seen["last"] <= USAGE_GAP_SECONDS:  # not once more for each copy
                seen["measured"] += now - seen["last"]
                seen["in_window"] += now - seen["last"]
            if now - seen["window"] >= USAGE_WINDOW_SECONDS:
                seen.update(since=seen["window"], window=now, measured=seen["in_window"], in_window=0.0, before=seen["most"], most=(0.0, 0.0))
            cores, mib = measured[name]
            seen.update(last=now, asks=_asks_for(container), most=(max(seen["most"][0], cores * 1000), max(seen["most"][1], mib)))
    for key in [k for k, seen in _USED.items() if now - seen["last"] > USAGE_WINDOW_SECONDS]:
        del _USED[key]


def most_used(seen: dict) -> tuple[float, float]:
    return max(seen["most"][0], seen["before"][0]), max(seen["most"][1], seen["before"][1])


def enough_for(seen: dict, r: int, asked: float) -> int:
    """The request to propose for a container that asks for `asked`, in millicores or MiB."""
    needs, working = most_used(seen)[r] * _USAGE_MARGIN, seen["asks"][r]
    if 0 < working < asked and needs <= working:
        return math.ceil(round(working, 6))  # what its working copies ask for has been enough
    by_use = math.ceil(round(needs / _REQUEST_STEP[r], 6)) * _REQUEST_STEP[r]
    return by_use if 0 < working < asked else max(by_use, _LEAST_REQUEST[r])


def too_high_request(pod: dict, nodes: list[dict], pods: list[dict], events: list[str] | None, measured: bool, now: float) -> dict | None:
    """Why a waiting pod can never run, when it asks for more CPU or memory than any node it may run on has; else None.

    `why` says whether a lower request can be proposed: "ok" (then `lower_to` has it), or what is in the way. `measured` is
    whether metrics-server gives any figures. CPU is in cores, memory in MiB."""
    spec, meta = pod.get("spec") or {}, pod.get("metadata") or {}
    asked, largest = pod_asks_for(spec), _largest(nodes, spec)
    over = [r for r in (0, 1) if 0 < largest[r] < asked[r]]
    if not over:
        return None

    def facts(why: str, **more) -> dict:
        def shown(values) -> dict:
            return {_RESOURCES[r]: round(values[r] / 1000, 3) if r == 0 else round(values[r]) for r in over}

        return {"why": why, "asked": shown(asked), "largest_node": shown(largest), **{k: shown(v) if k in ("used", "copies_ask", "lower_to") else v for k, v in more.items()}}

    owner = _pod_owner(meta)
    kind = _WORKLOAD_KINDS.get(owner["owner_kind"])
    if kind not in _LOWERED_KINDS:
        return facts("kind")
    if any("TriggeredScaleUp" in e or "Nominated" in e for e in events or []):
        return facts("scaling_up")  # the autoscaler is adding a node that is large enough
    if "vpaUpdates" in (meta.get("annotations") or {}):
        return facts("autoscaler")
    asks = {str(c.get("name")): _asks_for(c) for c in spec.get("containers") or []}
    most = {max(asks, key=lambda name: asks[name][r]) for r in over}
    container = next(iter(most), "")
    if len(most) != 1 or any(pod_asks_for(spec, container, dict.fromkeys(over, 0.0))[r] >= largest[r] for r in over):
        return facts("several")
    seen = _USED.get((str(meta.get("namespace") or "default"), kind, owner["owner_name"], container))
    if seen is None:
        return facts("unmeasured" if measured else "no_metrics", container=container)
    seconds = seen["measured"]
    if seconds < _whole_number_from_env("USAGE_MEASURED_SECONDS", USAGE_MEASURED_SECONDS, 10, 86400):
        return facts("measuring" if now - seen["last"] < 120 else "unmeasured", container=container)
    enough = {r: enough_for(seen, r, asks[container][r]) for r in over}
    more = {"container": container, "used": most_used(seen), "copies_ask": seen["asks"], "measured_seconds": int(seconds), "lower_to": enough}
    wants = pod_asks_for(spec, container, enough)
    if any(enough[r] >= asks[container][r] or wants[r] > largest[r] for r in over):
        return facts("needed", **more)
    return facts("ok" if _has_room(nodes, pods, spec, wants) else "no_room", **more)


_LOWER_TO = re.compile(r"([a-z0-9](?:[-a-z0-9]{0,61}[a-z0-9])?):(?:cpu=([1-9][0-9]{0,6})m)?,?(?:memory=([1-9][0-9]{0,7})Mi)?")


def _quantity(r: int, value: float) -> str:
    return f"{round(value)}m" if r == 0 else f"{round(value)}Mi"


def lower_requests_args(kind: str, name: str, ns: str, workload: dict | None, pod_obj: dict | None, wanted: str) -> tuple[list[str] | None, str]:
    """(kubectl arguments, what changes) to lower a container's requests to what was approved ("web:cpu=100m,memory=256Mi"),
    or (None, why not). Checked against the workload, its use and the nodes as they are now."""
    found = _LOWER_TO.fullmatch(wanted)
    enough = {r: int(v) for r, v in enumerate(found.groups()[1:]) if v} if found else {}
    if not enough:
        return None, "The fix names no request to lower. Nothing was changed."
    container = found.group(1)
    spec = (((workload or {}).get("spec") or {}).get("template") or {}).get("spec") or {}
    target = next((c for c in spec.get("containers") or [] if c.get("name") == container), None)
    if target is None:
        return None, f"Container '{container}' isn't in {kind}/{name} any more. Nothing was changed."
    # A namespace's defaults are only in the pod.
    in_pod = next((c for c in ((pod_obj or {}).get("spec") or {}).get("containers") or [] if c.get("name") == container), {})
    asked = [a or b for a, b in zip(_asks_for(target), _asks_for(in_pod))]
    seen = _USED.get((ns, kind, name, container))
    for r, value in enough.items():
        if asked[r] <= value:
            return None, f"Container '{container}' asks for {_quantity(r, asked[r])} of {_RESOURCES[r]} now, which isn't more than {_quantity(r, value)}. Nothing was changed."
        if seen and most_used(seen)[r] > value:
            return None, f"Container '{container}' used {_quantity(r, most_used(seen)[r])} of {_RESOURCES[r]} meanwhile, more than {_quantity(r, value)}. Nothing was changed."
    largest = _largest((_kubectl_get(["nodes"]) or {}).get("items") or [], spec)
    wants = pod_asks_for(spec, container, enough)
    if any(0 < largest[r] < wants[r] for r in enough):
        return None, "The pod would still ask for more than any node has. Nothing was changed."
    listed = ",".join(f"{_RESOURCES[r]}={_quantity(r, v)}" for r, v in enough.items())
    changes = " and ".join(f"{_RESOURCES[r]} from {_quantity(r, asked[r])} to {_quantity(r, v)}" for r, v in enough.items())
    return (
        ["set", "resources", f"{kind}/{name}", "-n", ns, "-c", container, f"--requests={listed}"],
        f"Requests of container '{container}' lowered: {changes}.",
    )


def must_replace_waiting_pod(action: str, kind: str, pod_obj: dict | None) -> bool:
    """Whether the fix has to delete the waiting pod: a StatefulSet doesn't replace one that never got ready, also not
    after its template changed. Nothing is lost, as this pod never ran."""
    return action == "lower_requests" and kind == "statefulset" and ((pod_obj or {}).get("status") or {}).get("phase") == "Pending"


# --- Apps that ask for much more than they use (agent 1.29.0) ---------------------------------------------------------
# What they don't use is paid for all the same. The Costs page names them with the request that would be enough. A day at
# least: a shorter measurement could have seen only the night. It still misses what an app does once a week, so how long it
# was measured is said with the number.
COST_MEASURED_SECONDS = 24 * 3600
MAX_CHEAPER_REQUESTS = 50
MAX_LEFT_OUT = 20
# Less than this, over all copies together, isn't worth replacing an app's pods: millicores and MiB.
_WORTH_LOWERING = (100, 128)
# The cluster's own apps: a provider's add-on manager would put their requests back.
_SYSTEM_NAMESPACES = frozenset({"kube-system", "kube-public", "kube-node-lease"})
APP_SETTINGS_RECHECK_SECONDS = 300
# When they were read, what stands in the way of a lower request by (namespace, kind, app), and why it isn't known.
_APP_SETTINGS: dict = {"at": None, "apps": None, "why": ""}


def _works_in_percent(autoscaler: dict) -> set[int]:
    """The requests (0: CPU, 1: memory) in percent of which a HorizontalPodAutoscaler counts the copies. With a lower request
    the same use is more percent, so it would start more copies."""
    metrics = (autoscaler.get("spec") or {}).get("metrics")
    if metrics is None:
        return {0, 1}  # its oldest form (autoscaling/v1), which says only a part
    found = set()
    for metric in metrics:
        of = metric.get("resource") or metric.get("containerResource") or {}
        if (of.get("target") or {}).get("type") == "Utilization" and of.get("name") in _RESOURCES:
            found.add(_RESOURCES.index(of["name"]))
    return found


def _read_app_settings() -> tuple[dict | None, str]:
    """For each Deployment and StatefulSet: (who or what would undo a lower request or keep it from arriving, or "", the
    requests an autoscaler works with). None and why when that can't be read."""
    try:
        autoscalers = run_kubectl_json(["get", "horizontalpodautoscalers.autoscaling", "-A"])["items"]
        workloads = run_kubectl_json(["get", "deployments,statefulsets", "-A"])["items"]
    except ClusterUnreadable as exc:
        logger.warning("%s. The Costs page can't name apps without it.", exc)
        return None, "not_allowed" if "forbidden" in str(exc).lower() else "unreadable"
    apps: dict[tuple[str, str, str], tuple[str, set[int]]] = {}
    for item in workloads:
        meta, spec = item.get("metadata") or {}, item.get("spec") or {}
        why = (
            "operator" if _controller_of(item)  # a database operator, for example, writes its StatefulSet's requests itself
            else "on_delete" if (spec.get("updateStrategy") or {}).get("type") == "OnDelete"
            else "paused" if spec.get("paused")
            else ""
        )
        apps[(str(meta.get("namespace") or "default"), str(item.get("kind")).lower(), str(meta.get("name")))] = (why, set())
    for item in autoscalers:
        of = (item.get("spec") or {}).get("scaleTargetRef") or {}
        key = (str((item.get("metadata") or {}).get("namespace") or "default"), str(of.get("kind")).lower(), str(of.get("name")))
        if key in apps:
            apps[key][1].update(_works_in_percent(item))
    return apps, ""


def _app_settings(wanted: set[tuple[str, str, str]], now: float) -> tuple[dict | None, str]:
    """Read again every few minutes, and for an app that is new."""
    known, at = _APP_SETTINGS["apps"], _APP_SETTINGS["at"]
    if at is None or now - at >= APP_SETTINGS_RECHECK_SECONDS or (known is not None and not wanted <= known.keys()):
        apps, why = _read_app_settings()
        _APP_SETTINGS.update(at=now, apps=apps, why=why)
    return _APP_SETTINGS["apps"], _APP_SETTINGS["why"]


def _steady(pods: list[dict]) -> bool:
    """Whether all copies work and are of one version."""
    return len({str(((p.get("metadata") or {}).get("labels") or {}).get("pod-template-hash")) for p in pods}) == 1 and all(
        _pod_ready(p) and not (p.get("metadata") or {}).get("deletionTimestamp") for p in pods
    )


def collect_cheaper_requests(pods: list[dict], measured: bool, now: float) -> dict:
    """The apps that ask for more than twice the most they ever used, and the request that would be enough. CPU in cores,
    memory in MiB. `why` is the reason when nothing can be said; `measuring` counts the apps that look like it but weren't
    measured for long enough; `left_out` has those whose request something else decides."""
    needs = _whole_number_from_env("COST_MEASURED_SECONDS", COST_MEASURED_SECONDS, 10, 86400)
    out = {
        "needs_seconds": needs, "longest_seconds": int(max((s["measured"] for s in _USED.values()), default=0)), "measuring": 0,
        "why": "" if _USED or measured else "no_metrics", "left_out": [], "apps": [],
    }
    copies: dict[tuple[str, str, str], list[dict]] = {}
    for pod in pods:
        meta = pod.get("metadata") or {}
        owner = _pod_owner(meta)
        kind = _WORKLOAD_KINDS.get(owner["owner_kind"])
        if kind in _LOWERED_KINDS and (pod.get("status") or {}).get("phase") not in ("Succeeded", "Failed"):
            copies.setdefault((str(meta.get("namespace") or "default"), kind, owner["owner_name"]), []).append(pod)

    def shown(values: dict[int, float]) -> dict:
        return {_RESOURCES[r]: round(v / 1000, 3) if r == 0 else round(v) for r, v in values.items()}

    def cheaper(seen: dict, app: list[dict], container: str, left: set[int]) -> tuple[dict, dict]:
        """What to ask for instead, and what that saves over all copies."""
        spec, most = app[0].get("spec") or {}, most_used(seen)
        lower = {r: enough_for(seen, r, seen["asks"][r]) for r in left if seen["asks"][r] > 2 * most[r]}
        now_asked, then = pod_asks_for(spec), pod_asks_for(spec, container, lower)
        saves = {r: (now_asked[r] - then[r]) * len(app) for r in lower}
        lower = {r: v for r, v in lower.items() if v < seen["asks"][r] and saves[r] >= _WORTH_LOWERING[r]}
        return lower, {r: saves[r] for r in lower}

    found, measuring = [], set()
    for (ns, kind, name, container), seen in _USED.items():
        app = copies.get((ns, kind, name))
        if ns in _SYSTEM_NAMESPACES or not app or now - seen["last"] > USAGE_GAP_SECONDS or not _steady(app):
            continue
        if not cheaper(seen, app, container, {0, 1})[0]:
            continue
        if seen["measured"] < needs:
            measuring.add((ns, kind, name))
        else:
            found.append(((ns, kind, name), container, seen, app))
    out["measuring"] = len(measuring)
    if not found:
        return out
    settings, out["why"] = _app_settings({key for key, *_rest in found}, now)
    if settings is None:
        return out
    left_out: dict[tuple[str, str, str], str] = {}
    for key, container, seen, app in found:
        if key not in settings:
            continue
        why, held = settings[key]
        if "vpaUpdates" in ((app[0].get("metadata") or {}).get("annotations") or {}):
            why = "vpa"
        lower, saves = ({}, {}) if why else cheaper(seen, app, container, {0, 1} - held)
        if not lower:
            left_out.setdefault(key, why or "autoscaler")
            continue
        ns, kind, name = key
        out["apps"].append({
            "namespace": ns, "kind": "Deployment" if kind == "deployment" else "StatefulSet", "name": name, "container": container,
            "pod_name": str((app[0].get("metadata") or {}).get("name")), "copies": len(app), "measured_seconds": int(seen["measured"]),
            "asked": shown({r: seen["asks"][r] for r in lower}), "used": shown({r: most_used(seen)[r] for r in lower}),
            "lower_to": shown(lower), "saves": shown(saves),
        })
    out["left_out"] = [{"namespace": ns, "name": name, "why": why} for (ns, _kind, name), why in sorted(left_out.items())][:MAX_LEFT_OUT]
    # A core costs about as much as 7 GiB.
    out["apps"].sort(key=lambda a: (-(a["saves"].get("cpu", 0) * 7 + a["saves"].get("memory", 0) / 1024), a["namespace"], a["name"], a["container"]))
    del out["apps"][MAX_CHEAPER_REQUESTS:]
    return out


_RBAC_PROFILES = ("readonly", "remediation", "remediation-namespaced")


def agent_permissions() -> dict | None:
    """What this agent may change, as its Helm chart set it (RBAC_PROFILE, REMEDIATION_NAMESPACES), or None.

    The server refuses fixes the profile doesn't allow instead of sending them to fail here. Run by hand, the agent
    doesn't know its kubeconfig's permissions and reports nothing.
    """
    profile = os.getenv("RBAC_PROFILE", "").strip()
    if profile not in _RBAC_PROFILES:
        return None
    namespaces = [n.strip() for n in os.getenv("REMEDIATION_NAMESPACES", "").split(",") if n.strip()]
    return {"profile": profile, "namespaces": namespaces[:500] if profile == "remediation-namespaced" else []}


def forbidden_note(namespace: str) -> str:
    """What to do when Kubernetes refused a fix because of the agent's RBAC permissions."""
    profile = os.getenv("RBAC_PROFILE", "").strip()
    if profile == "readonly":
        how = "upgrade the agent's Helm release with --set rbac.profile=remediation (or remediation-namespaced)"
    elif profile == "remediation-namespaced":
        how = f"add {namespace} to rbac.remediationNamespaces and upgrade the agent's Helm release"
    else:
        how = "grant its service account the verbs of the chart's remediation profile"
    return (
        f"Kubernetes refused the change: the agent isn't allowed to make it in namespace {namespace}"
        f"{f' (RBAC profile {profile})' if profile else ''}. To allow it, {how}."
    )


# Where a node runs, from the start of its `spec.providerID` (set by the cloud's node controller).
_CLOUD_OF_PROVIDER_ID = {
    "aws": "aws", "azure": "azure", "gce": "gcp", "digitalocean": "digitalocean", "hcloud": "hetzner", "linode": "linode",
    "openstack": "openstack", "vsphere": "vsphere", "kind": "kind",
}


def _node_cloud(node: dict) -> str | None:
    """Where one node runs: a managed service (eks, aks, gke), <cloud>-openshift, or the cloud alone; None if unknown."""
    provider_id = str((node.get("spec") or {}).get("providerID") or "")
    cloud = _CLOUD_OF_PROVIDER_ID.get(provider_id.split("://", 1)[0]) if "://" in provider_id else None
    if cloud not in ("aws", "azure", "gcp"):
        return cloud
    labels = (node.get("metadata") or {}).get("labels") or {}
    kubelet = str(((node.get("status") or {}).get("nodeInfo") or {}).get("kubeletVersion") or "")
    if any(label.startswith("node.openshift.io/") for label in labels):
        return f"{cloud}-openshift"
    if cloud == "aws" and ("-eks-" in kubelet or any(label.startswith("eks.amazonaws.com/") for label in labels)):
        return "eks"
    if cloud == "azure" and "kubernetes.azure.com/cluster" in labels:
        return "aks"
    if cloud == "gcp" and ("-gke." in kubelet or any(label.startswith("cloud.google.com/gke-") for label in labels)):
        return "gke"
    return cloud


def detect_cloud_provider(nodes: list[dict]) -> str | None:
    """Where most of the cluster's nodes run. None when the nodes don't say (bare metal, or nodes can't be listed):
    the server then keeps what was chosen when the cluster was added."""
    found = Counter(cloud for cloud in map(_node_cloud, nodes) if cloud)
    return found.most_common(1)[0][0] if found else None


# --- Services that lead to no ready pod (agent 1.26.0) ----------------------------------------------------------------
# A Service hands its callers on to the ready pods that have its labels. When there are none nobody gets an answer, and
# Kubernetes doesn't call that an error. Reported after this long, so an update or a new app doesn't count.
SERVICE_AFTER_SECONDS = 300
MAX_SERVICE_ISSUES = 100
# Namespaces whose apps are read in one scan, to see whether a Service without pods is meant to have some. In turns.
MAX_SERVICE_NAMESPACES = 10
# list: the Services of the last scan that could read them. all: the ports of every Service, also of those that choose no pods,
# by (namespace, name). since: uid -> when it was first without pods. apps: namespace -> (when they were read, its apps).
_SERVICES: dict = {"list": None, "all": None, "since": {}, "uids": set(), "apps": {}}


_SERVICE_CHECKS = "Services that lead to no ready pod, and Ingresses or routes that point to a missing Service"


def service_after_seconds() -> int:
    """SERVICE_AFTER_SECONDS from the environment, else the 5 minute default."""
    return _whole_number_from_env("SERVICE_AFTER_SECONDS", SERVICE_AFTER_SECONDS, 30, 24 * 3600)


def _labels(item: dict) -> dict[str, str]:
    return {str(k): str(v) for k, v in ((item.get("metadata") or {}).get("labels") or {}).items()}


def _slim_service(item: dict) -> dict | None:
    """What the agent uses of a Service; None for one that isn't meant to choose pods, or is being deleted."""
    meta, spec = item.get("metadata") or {}, item.get("spec") or {}
    selector = spec.get("selector")
    if spec.get("type") == "ExternalName" or not isinstance(selector, dict) or not selector or meta.get("deletionTimestamp"):
        return None
    return {
        "name": str(meta.get("name") or ""),
        "namespace": str(meta.get("namespace") or "default"),
        "uid": str(meta.get("uid") or ""),
        "created": str(meta.get("creationTimestamp") or ""),
        "selector": {str(k): str(v) for k, v in selector.items()},
        "headless": spec.get("clusterIP") == "None",
        "not_ready_too": bool(spec.get("publishNotReadyAddresses")),
        "managed": bool(meta.get("ownerReferences")),
        "ports": [
            {"port": p.get("port"), "target": p.get("targetPort") or p.get("port"), "protocol": str(p.get("protocol") or "TCP")}
            for p in spec.get("ports") or []
        ],
    }


def _ports_by_service(items: list[dict]) -> dict[tuple[str, str], dict]:
    """Every Service's ports, by (namespace, name): what an Ingress or a route can point to."""
    return {
        (str((i.get("metadata") or {}).get("namespace") or "default"), str((i.get("metadata") or {}).get("name") or "")): {
            "external": (i.get("spec") or {}).get("type") == "ExternalName",
            "ports": [
                {"port": p.get("port"), "name": str(p.get("name") or ""), "target": p.get("targetPort") or p.get("port")}
                for p in (i.get("spec") or {}).get("ports") or []
            ],
        }
        for i in items
    }


def read_services() -> tuple[list[dict] | None, str]:
    """The cluster's Services that choose pods, and why they can't be checked ("" when they can).

    When kubectl fails, those of the last scan; None when the agent may not list them (a Helm release from before 1.26)."""
    try:
        items = run_kubectl_json(["get", "services", "-A"])["items"]
        _SERVICES.update(list=[s for s in map(_slim_service, items) if s], all=_ports_by_service(items))
    except ClusterUnreadable as exc:
        if "forbidden" in str(exc).lower():
            _SERVICES.update(list=None, all=None, since={}, uids=set(), apps={})
            return None, (
                f"{_SERVICE_CHECKS}: the agent isn't allowed to read Services. Upgrade its Helm release to this "
                "version's chart, or let its service account list services."
            )
        logger.warning("%s. Services are checked as the last scan saw them.", exc)
        if _SERVICES["list"] is None:
            return None, f"{_SERVICE_CHECKS}: kubectl couldn't read the Services. The agent's log says why."
    return _SERVICES["list"], ""


def _slim_app(item: dict) -> dict | None:
    """An app that creates pods: their labels, how many it should have, and why Kubernetes can't create them. None for an
    old version of a Deployment."""
    kind, spec, status = item.get("kind"), item.get("spec") or {}, item.get("status") or {}
    if kind == "ReplicaSet" and (_controller_of(item) or ("", ""))[0] == "Deployment":
        return None
    copies = status.get("desiredNumberScheduled") if kind == "DaemonSet" else spec.get("replicas", 1)
    refused = next((c for c in status.get("conditions") or [] if c.get("type") == "ReplicaFailure" and c.get("status") == "True"), {})
    return {
        "kind": str(kind),
        "name": str((item.get("metadata") or {}).get("name") or ""),
        "labels": _labels(spec.get("template") or {}),
        "copies": int(copies or 0),
        "refused": str(refused.get("message") or ""),
    }


def _read_apps(namespaces: set[str]) -> dict[str, list[dict]]:
    """The apps of these namespaces. Those not read in this scan are as an earlier one saw them, or missing."""
    known: dict[str, tuple[float, list[dict]]] = _SERVICES["apps"]
    for ns in [n for n in known if n not in namespaces]:
        del known[ns]
    for ns in sorted(namespaces, key=lambda n: (known[n][0] if n in known else -1.0, n))[:MAX_SERVICE_NAMESPACES]:
        try:
            items = run_kubectl_json(["get", "deployments,statefulsets,daemonsets,replicasets", "-n", ns])["items"]
        except ClusterUnreadable as exc:
            logger.warning("%s. Services without pods are checked with what was known before.", exc)
            break
        known[ns] = (time.monotonic(), [a for a in map(_slim_app, items) if a])
    return {ns: apps for ns, (_at, apps) in known.items()}


def _has(labels: dict[str, str], selector: dict[str, str]) -> bool:
    return all(labels.get(k) == v for k, v in selector.items())


def _gets_traffic(pod: dict, service: dict) -> bool:
    return service["not_ready_too"] or ((pod.get("status") or {}).get("phase") == "Running" and _condition(pod, "Ready").get("status") == "True")


def _ports_of(pods: list[dict]) -> dict[tuple[str, str], int]:
    """(name, protocol) -> number of the ports these pods' containers list. A port without a name has its number as name."""
    found = {}
    for pod in pods:
        spec, sidecars = pod.get("spec") or {}, _sidecars(pod)
        for c in (spec.get("containers") or []) + [i for i in spec.get("initContainers") or [] if str(i.get("name")) in sidecars]:
            for p in c.get("ports") or []:
                number = p.get("containerPort")
                found[(str(p.get("name") or number), str(p.get("protocol") or "TCP"))] = number
    return found


def _set_while_running(selector: dict[str, str], pods: list[dict], apps: list[dict]) -> bool:
    """Whether the Service looks for a label that isn't in the app's definition but is set on its running pods, such as the
    replica of a database or one copy of a StatefulSet. No pod having it can be normal: a database with a single copy."""
    templates = {(a["kind"], a["name"]): a["labels"] for a in apps}
    for key in selector:
        others = {k: v for k, v in selector.items() if k != key}
        for pod in pods:
            labels = _labels(pod)
            if key not in labels or not _has(labels, others):
                continue
            owner = _pod_owner(pod.get("metadata") or {})
            template = templates.get((owner["owner_kind"], owner["owner_name"]))
            # Created by another program (an operator): which labels it gives its pods, and when, isn't known.
            if key not in template if template is not None else bool(others and owner["owner_kind"]):
                return True
    return False


def _in_words(labels: dict[str, str]) -> str:
    return ", ".join(f"{k}={v}" for k, v in labels.items())


def _no_pod(service: dict, apps: list[dict]) -> tuple[str, str, str, dict] | None:
    """(reason, in short, message, facts) for a Service whose labels no pod has; None when that is on purpose."""
    selector = service["selector"]
    meant = [a for a in apps if _has(a["labels"], selector)]
    short_of = next((a for a in meant if a["copies"]), None)
    if meant and not short_of:
        return None  # scaled to zero
    if short_of:
        what = f"{short_of['kind']} {short_of['name']} should run {short_of['copies']} {'pod' if short_of['copies'] == 1 else 'pods'}"
        why = f": {short_of['refused'].rstrip('.')}" if short_of["refused"] else ""
        facts = {"app": f"{short_of['kind'].lower()}/{short_of['name']}"}
        return "not_created", "its pods weren't created", f"{what}, but Kubernetes hasn't created any{why}.", facts
    message = f"No pod has the labels it looks for: {_in_words(selector)}."
    for app in apps:
        differ = [k for k, v in selector.items() if app["labels"].get(k) != v]
        # Named only when it is most likely the app that was meant: same name, or all labels but one.
        if app["copies"] and (app["name"] == service["name"] or (len(differ) == 1 and len(selector) > 1)):
            have = {k: app["labels"][k] for k in differ if k in app["labels"]}
            lack = [k for k in differ if k not in have]
            message += f" The pods of {app['kind']} {app['name']} have " + " and ".join(
                ([_in_words(have)] if have else []) + ([f"no label {', '.join(lack)}"] if lack else [])
            ) + "."
            break
    return "labels", "no pod has its labels", message, {}


def _not_confirmed(pods: list[dict]) -> tuple[list[str], float] | None:
    """(what is missing, seconds) for pods whose containers are all ready, while something outside has to confirm each pod
    first (a readiness gate, set by a load balancer's controller for example). None when a pod isn't ready for another reason."""
    gates: list[str] = []
    ages = []
    for pod in pods:
        wanted = [str(g.get("conditionType")) for g in (pod.get("spec") or {}).get("readinessGates") or []]
        missing = [g for g in wanted if _condition(pod, g).get("status") != "True"]
        if not missing or _condition(pod, "ContainersReady").get("status") != "True":
            return None
        gates += [g for g in missing if g not in gates]
        ages.append(_age(_condition(pod, "Ready").get("lastTransitionTime")) or 0.0)
    return gates, min(ages)


def _missing_ports(service: dict, dead: list[dict], ports: dict[tuple[str, str], int]) -> str:
    """Kubernetes looks up a port given by name in the pod's containers, and leaves the pod out when it isn't there."""
    sends = " and ".join(f"port {p['port']} to the {p['protocol']} port named \"{p['target']}\"" for p in dead)
    have = ", ".join(f"{name} ({number} {protocol})" if name != str(number) else f"{number} {protocol}" for (name, protocol), number in ports.items())
    message = f"It sends {sends}, and its pods have no such port. " + (f"They have {have}." if have else "They name no ports at all.")
    return message if len(dead) == len(service["ports"]) else f"{message} Its other ports aren't affected."


def collect_service_issues(
    services: list[dict], pods: list[dict], lost_nodes: set, failing: set[tuple[str, str]],
) -> tuple[list[dict], dict[tuple[str, str], list[str]], list[str]]:
    """One issue for each Service that leads to no ready pod; the Services that are down because of a pod in `failing`, by
    (namespace, pod); and the Services whose port can't be checked.

    A crashed app is one problem: its Service is named with its pod's issue and gets none of its own."""
    since, before, now = _SERVICES["since"], _SERVICES["uids"], time.time()
    by_label: dict[tuple[str, str, str], list[dict]] = {(s["namespace"], k, v): [] for s in services for k, v in s["selector"].items()}
    for pod in pods:
        ns = str((pod.get("metadata") or {}).get("namespace") or "default")
        for k, v in _labels(pod).items():
            if (ns, k, v) in by_label:
                by_label[(ns, k, v)].append(pod)

    found: list[tuple[dict, tuple[str, str, str, dict]]] = []
    without: list[dict] = []
    cut_off: dict[tuple[str, str], list[str]] = {}
    unsure: list[str] = []
    broken = set()

    def long_enough(service: dict) -> bool:
        uid = service["uid"]
        broken.add(uid)
        # One that no earlier scan saw (it is new, or the agent just started) has been like this since it was created, as far
        # as anybody knows. Otherwise each restart of the agent would close its incident and open it again.
        since.setdefault(uid, now if uid in before else now - _seconds_since(service["created"]))
        return now - since[uid] >= service_after_seconds()

    for service in services:
        ns, name, selector = service["namespace"], service["name"], service["selector"]
        matching = [p for p in min((by_label[(ns, k, v)] for k, v in selector.items()), key=len) if _has(_labels(p), selector)]
        if any(_of_a_job(p.get("metadata") or {}) or (p.get("status") or {}).get("phase") == "Succeeded" for p in matching):
            continue  # work that ends: no pod is left when it is done
        live = [
            p for p in matching
            if (p.get("status") or {}).get("phase") != "Failed" and not (p.get("metadata") or {}).get("deletionTimestamp")
        ]
        down = [key for p in matching if (key := (ns, str((p.get("metadata") or {}).get("name")))) in failing]
        ready = [p for p in live if _gets_traffic(p, service)]
        # Callers of a headless Service get the pods' addresses, not its ports.
        ports = {} if service["headless"] else _ports_of(ready or live)
        dead = [] if service["headless"] or not live else [
            p for p in service["ports"] if isinstance(p["target"], str) and (p["target"], p["protocol"]) not in ports
        ]
        if dead and (ready or not down):
            if long_enough(service):
                found.append((service, ("port", "its pods don't have its port", _missing_ports(service, dead, ports), {"ports": [p["port"] for p in dead]})))
        elif ready:
            if ports and service["ports"] and not any(isinstance(p["target"], str) or p["target"] in ports.values() for p in service["ports"]):
                unsure.append(f"{ns}/{name}")
        elif down:
            for key in down:
                cut_off.setdefault(key, []).append(name)
        elif live:
            waits = None if any((p.get("spec") or {}).get("nodeName") in lost_nodes for p in live) else _not_confirmed(live)
            if waits and waits[1] >= service_after_seconds():
                found.append((service, (
                    "not_ready", "its pods aren't ready",
                    f"Its pods run, but Kubernetes waits for something else to confirm them: {', '.join(waits[0])}.", {},
                )))
        elif matching or service["managed"] or (service["headless"] and ns == "kube-system"):
            # Its pods are being replaced; or an operator looks after it; or it is one of those that monitoring charts create
            # for a control plane that the cloud provider runs elsewhere.
            continue
        elif long_enough(service):
            without.append(service)

    apps = _read_apps({s["namespace"] for s in without})
    there: dict[str, list[dict]] = {ns: [] for ns in apps}
    for pod in pods if apps else []:
        ns = str((pod.get("metadata") or {}).get("namespace") or "default")
        if ns in there:
            there[ns].append(pod)
    for service in without:
        ns = service["namespace"]
        if ns not in apps:
            continue  # not read yet: the next scan
        why = None if _set_while_running(service["selector"], there[ns], apps[ns]) else _no_pod(service, apps[ns])
        if why:
            found.append((service, why))
        else:
            since[service["uid"]] = now  # on purpose: looked at again after the same time
    for uid in [u for u in since if u not in broken]:
        del since[uid]
    _SERVICES["uids"] = {s["uid"] for s in services}
    issues = [
        {
            "pod_name": service["name"],
            "namespace": service["namespace"],
            "status": "ServiceWithoutPods",
            "restart_count": 0,
            "message": message,
            "last_reason": short,
            "owner_kind": "Service",
            "owner_name": service["name"],
            "service": {"reason": reason, **facts},
        }
        for service, (reason, short, message, facts) in found[:MAX_SERVICE_ISSUES]
    ]
    return issues, cut_off, sorted(unsure)


def ports_not_checked(unsure: list[str]) -> list[str]:
    """Kubernetes accepts any port number, also one where nothing listens, and doesn't say so."""
    if not unsure:
        return []
    named = ", ".join(unsure[:3]) + (", …" if len(unsure) > 3 else "")
    one = len(unsure) == 1
    return [
        f"Whether {'a Service reaches its app' if one else f'{len(unsure)} Services reach their apps'} ({named}): {'it sends' if one else 'they send'} "
        "traffic to a port number that isn't among the ports the app's pods list. That can be right, and Kubernetes doesn't tell whether anything listens there."
    ]


# --- Ingresses and Gateway API routes that point to a missing Service or port (agent 1.27.0) --------------------------
# Kubernetes accepts both, and whoever opens the address gets an error. Reported after SERVICE_AFTER_SECONDS, like a Service
# without pods. A Service that is there but has no ready pod is one problem, its own or its app's (above): that one names the
# addresses that lead to it.
MAX_ROUTE_ISSUES = 100
MAX_ADDRESSES = 20
# The Gateway API is an add-on. In a cluster without it, the agent looks for it again after this long.
ROUTE_KIND_RETRY_SECONDS = 600
_ROUTE_KINDS = {
    "Ingress": "ingresses.networking.k8s.io",
    "HTTPRoute": "httproutes.gateway.networking.k8s.io",
    "GRPCRoute": "grpcroutes.gateway.networking.k8s.io",
}
# lists: kind -> its routes as last read. missing: kind -> when the cluster last said that it doesn't know it. since: uid ->
# when the route first pointed to something missing. uids: the routes of the last scan.
_ROUTES: dict = {"lists": {}, "missing": {}, "since": {}, "uids": set()}
# Annotations with which an Ingress controller answers by itself, so the Service named next to them may be a made-up one.
_REDIRECTS = frozenset({"permanent-redirect", "temporal-redirect", "redirect-to", "request-redirect"})
_SNIPPETS = frozenset({"server-snippet", "configuration-snippet"})


def _address(host: object, path: object, *, other: bool = False) -> str:
    """What somebody opens: shop.example.com/cart. A route without a host name answers for all of them."""
    clean = re.sub(r"[^!-~]", "", str(path or "/"))[:80]
    clean = clean if clean.startswith("/") else f"/{clean}"
    return f"{host}{clean}" if host else f"{clean} (any {'other ' if other else ''}host name)"


def _answers_by_itself(annotations: dict) -> bool:
    for key, value in annotations.items():
        name = str(key).rpartition("/")[2]
        if name in _REDIRECTS or (name in _SNIPPETS and re.search(r"\b(return|rewrite|proxy_pass)\b", str(value))):
            return True
    return False


def _ingress_backends(spec: dict) -> list[dict]:
    rules = spec.get("rules") or []
    asked = [
        (_address(rule.get("host"), path.get("path")), path.get("backend"))
        for rule in rules for path in (rule.get("http") or {}).get("paths") or []
    ]
    asked.append((_address("", "/", other=bool(rules)), spec.get("defaultBackend")))
    found = []
    for address, backend in asked:
        service = (backend or {}).get("service") or {}
        port = service.get("port") or {}
        # "use-annotation": an AWS load balancer's action; what is in the place of the Service is the action's name.
        if service.get("name") and port.get("name") != "use-annotation":
            found.append({"name": str(service["name"]), "port": port.get("number") or port.get("name"), "addresses": [address]})
    return found


def _gateway_backends(spec: dict) -> list[dict]:
    parents = spec.get("parentRefs") or []
    # A route of a service mesh is for the calls to a Service inside the cluster: nobody opens an address.
    inside = bool(parents) and all(p.get("kind") == "Service" for p in parents)
    found = []
    for rule in spec.get("rules") or []:
        # A weight of 0 gets no requests. Backends of another kind aren't Services (a cloud's own, for example).
        used = [b for b in rule.get("backendRefs") or [] if b.get("weight", 1) != 0]
        if any(f.get("type") == "RequestRedirect" for f in rule.get("filters") or []):
            continue
        paths = []
        for match in rule.get("matches") or [{}]:
            method = match.get("method")  # a name in an HTTPRoute, the called function in a GRPCRoute
            called = "/".join(filter(None, (method.get("service"), method.get("method")))) if isinstance(method, dict) else ""
            path = called or (match.get("path") or {}).get("value")
            if path not in paths:
                paths.append(path)
        addresses = [] if inside else [_address(host, path) for host in spec.get("hostnames") or [""] for path in paths]
        for backend in used:
            if (backend.get("group") or "") == "" and (backend.get("kind") or "Service") == "Service":
                found.append({
                    "name": str(backend.get("name") or ""), "namespace": backend.get("namespace"), "port": backend.get("port"),
                    "addresses": addresses, "shared": len(used) > 1,
                })
    return found


def _slim_route(kind: str, item: dict) -> dict | None:
    """What the agent uses of an Ingress or route; None for one that is being deleted."""
    meta, spec = item.get("metadata") or {}, item.get("spec") or {}
    if meta.get("deletionTimestamp"):
        return None
    ns = str(meta.get("namespace") or "default")
    if kind == "Ingress":
        backends = [] if _answers_by_itself(meta.get("annotations") or {}) else _ingress_backends(spec)
        answers = ((item.get("status") or {}).get("loadBalancer") or {}).get("ingress") or [{}]
        more = {
            "hosts": [str(r["host"]) for r in spec.get("rules") or [] if r.get("host")],
            "tls": [{"hosts": [str(h) for h in t.get("hosts") or []], "secret": str(t.get("secretName") or "")} for t in spec.get("tls") or []],
            "target": str(answers[0].get("ip") or answers[0].get("hostname") or ""),
        }
    else:
        backends = _gateway_backends(spec)
        more = {
            "hosts": [str(h) for h in spec.get("hostnames") or []],
            "parents": {(str(p.get("namespace") or ns), str(p.get("name") or "")) for p in spec.get("parentRefs") or [] if (p.get("kind") or "Gateway") == "Gateway"},
        }
    return {
        "kind": kind,
        "name": str(meta.get("name") or ""),
        "namespace": ns,
        "uid": str(meta.get("uid") or ""),
        "created": str(meta.get("creationTimestamp") or ""),
        "backends": [{**b, "namespace": str(b.get("namespace") or ns)} for b in backends],
        **more,
    }


def _read_kinds(state: dict, kinds: dict[str, str], slim: Callable[[str, dict], dict | None], about: str) -> list[str]:
    """Reads these kinds into `state`, and says in words which of them can't be read. A kind the cluster doesn't know is no
    problem. When kubectl fails, those of the last scan stay."""
    lists, missing = state["lists"], state["missing"]
    denied, failed = [], []
    for kind, resource in kinds.items():
        if kind in missing and time.monotonic() - missing[kind] < ROUTE_KIND_RETRY_SECONDS:
            continue
        try:
            lists[kind] = [r for r in (slim(kind, i) for i in run_kubectl_json(["get", resource, "-A"])["items"]) if r]
            missing.pop(kind, None)
        except ClusterUnreadable as exc:
            said = str(exc).lower()
            if "doesn't have a resource type" in said or "could not find the requested resource" in said:
                missing[kind] = time.monotonic()
                lists.pop(kind, None)
            elif "forbidden" in said:
                lists.pop(kind, None)
                denied.append(kind)
            else:
                logger.warning("%s. They are checked as the last scan saw them.", exc)
                if kind not in lists:
                    failed.append(kind)
    notes = []
    for kinds, why in (
        (denied, "the agent isn't allowed to read them. Upgrade its Helm release to this version's chart, or let its service account list them."),
        (failed, "kubectl couldn't read them. The agent's log says why."),
    ):
        if kinds:
            plural = [f"{k}{'es' if k == 'Ingress' else 's'}" for k in kinds]
            named = plural[0] if len(plural) == 1 else f"{', '.join(plural[:-1])} and {plural[-1]}"
            notes.append(f"{named} {about}: {why}")
    return notes


def read_routes() -> tuple[list[dict], list[str]]:
    """The cluster's Ingresses and Gateway API routes, and what of them can't be checked, in words."""
    notes = _read_kinds(_ROUTES, _ROUTE_KINDS, _slim_route, "that point to a missing Service")
    return [r for kind in _ROUTE_KINDS for r in _ROUTES["lists"].get(kind, [])], notes


def _ports_in_words(service: dict) -> str:
    ports = ", ".join(f"{p['port']} ({p['name']})" if p["name"] else str(p["port"]) for p in service["ports"])
    return f"It has {ports}." if ports else "It has no ports."


def _similar(route: dict, backend: dict, services: dict[tuple[str, str], dict]) -> str:
    """The Service that was probably meant: one of this name elsewhere, or one of almost this name here."""
    elsewhere = sorted(ns for ns, name in services if name == backend["name"])
    if elsewhere:
        why = "an Ingress only reaches those of its own namespace" if route["kind"] == "Ingress" else "the route has to name that namespace"
        return f" A Service of that name is in namespace {elsewhere[0]}, but {why}."
    close = difflib.get_close_matches(backend["name"], [name for ns, name in services if ns == backend["namespace"]], 1, 0.8)
    return f" There is a Service {close[0]}." if close else ""


def _dead_end(route: dict, backends: list[dict], why: str, services: dict[tuple[str, str], dict]) -> str:
    """One sentence for the `backends` of a route that are the same Service and port."""
    first = backends[0]
    addresses = list(dict.fromkeys(a for b in backends for a in b["addresses"]))
    named = ", ".join(addresses[:3]) + (f" and {len(addresses) - 3} more" if len(addresses) > 3 else "")
    where = f"Service {first['name']}" + (f" in namespace {first['namespace']}" if first["namespace"] != route["namespace"] else "")
    target = f"port {first['port']} of {where}, which has no such port" if why == "port" else f"{where}, which doesn't exist"
    if not addresses:
        text = f"It sends requests to {target}."
    elif all(b.get("shared") for b in backends):
        text = f"Part of the requests to {named} go to {target}."
    else:
        text = f"{named} {'leads' if len(addresses) == 1 else 'lead'} to {target}."
    return f"{text} {_ports_in_words(services[(first['namespace'], first['name'])])}" if why == "port" else text + _similar(route, first, services)


def collect_route_issues(
    routes: list[dict], services: dict[tuple[str, str], dict],
) -> tuple[list[dict], dict[tuple[str, str], list[tuple[int, str]]], list[str]]:
    """One issue for each route that points to a missing Service or port; (port, address) of what leads to each Service, by
    (namespace, Service); and the Ingresses whose port can't be judged."""
    since, before, now = _ROUTES["since"], _ROUTES["uids"], time.time()
    issues: list[dict] = []
    leads: dict[tuple[str, str], list[tuple[int, str]]] = {}
    unsure: list[str] = []
    broken = set()
    for route in routes:
        dead: dict[tuple, list[dict]] = {}
        fine = set()
        for backend in route["backends"]:
            key, port = (backend["namespace"], backend["name"]), backend["port"]
            service = services.get(key)
            why = ""
            if service is None:
                why = "service"
            elif not service["external"] and port is not None:
                used = [p["port"] for p in service["ports"] if port in (p["port"], p["name"])]
                leads.setdefault(key, []).extend((number, address) for number in used for address in backend["addresses"])
                if not used and route["kind"] == "Ingress" and any(str(p["target"]) == str(port) for p in service["ports"]):
                    unsure.append(f"{route['namespace']}/{route['name']}")
                elif not used:
                    why = "port"
            if not why:
                fine.update(backend["addresses"])
                continue
            dead.setdefault((why, *key, port if why == "port" else None), []).append(backend)
        if not dead:
            continue
        uid = route["uid"]
        broken.add(uid)
        # As for Services: one that no earlier scan saw has been like this since it was created, as far as anybody knows.
        since.setdefault(uid, now if uid in before else now - _seconds_since(route["created"]))
        if now - since[uid] < service_after_seconds() or len(issues) >= MAX_ROUTE_ISSUES:
            continue
        parts = [_dead_end(route, backends, why, services) for (why, *_rest), backends in dead.items()]
        message = " ".join(parts[:3]) + (f" {len(parts) - 3} more like this." if len(parts) > 3 else "")
        if fine - {a for backends in dead.values() for b in backends for a in b["addresses"]}:
            message += " The other addresses aren't affected."
        reason = next(iter(dead))[0]
        issues.append({
            "pod_name": route["name"],
            "namespace": route["namespace"],
            "status": f"{route['kind']}WithoutService",
            "restart_count": 0,
            "message": message,
            "last_reason": "its Service has no such port" if reason == "port" else "its Service doesn't exist",
            "owner_kind": route["kind"],
            "owner_name": route["name"],
            "route": {"reason": reason},
        })
    for uid in [u for u in since if u not in broken]:
        del since[uid]
    _ROUTES["uids"] = {r["uid"] for r in routes}
    return issues, leads, sorted(set(unsure))


def name_addresses(issue: dict, services: list[str], leads: dict[tuple[str, str], list[tuple[int, str]]]) -> None:
    """Adds the addresses that lead to these Services, which have no ready pod because of this issue."""
    dead = (issue.get("service") or {}).get("ports")  # only these ports of it lead nowhere
    found = [a for name in services for port, a in leads.get((issue["namespace"], name), []) if dead is None or port in dead]
    if found:
        issue["addresses"] = [redact_sensitive_strings(a) for a in dict.fromkeys(found)][:MAX_ADDRESSES]


def route_ports_not_checked(unsure: list[str]) -> list[str]:
    if not unsure:
        return []
    named = ", ".join(unsure[:3]) + (", …" if len(unsure) > 3 else "")
    one = len(unsure) == 1
    return [
        f"Whether {'an Ingress reaches its Service' if one else f'{len(unsure)} Ingresses reach their Services'} ({named}): {'it names' if one else 'they name'} "
        "the port the app listens on (targetPort) instead of the Service's own. ingress-nginx accepts that, other controllers may not."
    ]


# --- Certificates that expire (agent 1.28.0) ------------------------------------------------------------------------
# A certificate is in a Secret, which the agent never reads. Its dates come from cert-manager's own objects, or from the
# certificate that an address shows to everybody who opens it.
#
# Reported from this many days before the end, or from a quarter of its lifetime when that is less: short-lived ones are
# renewed with a third of it left, so then a renewal was missed.
CERTIFICATE_EXPIRES_DAYS = 21
# How long cert-manager may take to issue a certificate before that is reported.
CERTIFICATE_AFTER_SECONDS = 3600
MAX_CERTIFICATE_ISSUES = 100
# An address is opened once an hour, and one whose certificate is a problem, or that didn't answer, again after this long.
_OPEN_EVERY_SECONDS = 3600
CERTIFICATE_RECHECK_SECONDS = 300
# In one scan: how many, how many at once, and how long each may take.
_OPENED_PER_SCAN, _OPENED_AT_ONCE, _OPEN_TIMEOUT = 50, 10, 3
# An address that stops answering keeps the certificate it showed for this long; after that nothing is known of it.
_KEEP_SHOWN_SECONDS = 86400
_CERTIFICATE_KINDS = {"Certificate": "certificates.cert-manager.io", "Gateway": "gateways.gateway.networking.k8s.io"}
# lists, missing: as in _ROUTES. shown: (address, port, host name) -> when it was last opened (at), how that went, and the
# certificate it showed (seen: when).
_CERTIFICATES: dict = {"lists": {}, "missing": {}, "shown": {}}


def _timestamp(text: object) -> float | None:
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00")).timestamp() if text else None
    except ValueError:
        return None


def _day(at: float) -> str:
    when = datetime.fromtimestamp(at, timezone.utc)
    return f"{when.day} {when:%B %Y, %H:%M} UTC"


def _ends_soon(starts: float | None, ends: float, now: float) -> bool:
    days = _whole_number_from_env("CERTIFICATE_EXPIRES_DAYS", CERTIFICATE_EXPIRES_DAYS, 1, 365) * 86400
    return ends - now < (days if starts is None else min(days, (ends - starts) / 4))


def _slim_certificate(item: dict) -> dict | None:
    meta, spec, status = item.get("metadata") or {}, item.get("spec") or {}, item.get("status") or {}
    if meta.get("deletionTimestamp"):
        return None
    ready, issuing = _condition(item, "Ready"), _condition(item, "Issuing")
    # Why the last try failed, else what is missing. One that is ready only says that it is fine.
    said = issuing if issuing.get("status") == "False" and status.get("lastFailureTime") else {} if ready.get("status") == "True" else ready
    return {
        "name": str(meta.get("name") or ""),
        "namespace": str(meta.get("namespace") or "default"),
        "secret": str(spec.get("secretName") or ""),
        "ready": ready.get("status") == "True",
        "since": _timestamp(ready.get("lastTransitionTime") or meta.get("creationTimestamp")),
        "starts": _timestamp(status.get("notBefore")),
        "ends": _timestamp(status.get("notAfter")),
        "renewal": _timestamp(status.get("renewalTime")),
        "failed": int(status.get("failedIssuanceAttempts") or 0),
        "said": str(said.get("message") or "").strip()[:300],
    }


def _slim_gateway(item: dict) -> dict | None:
    meta, spec = item.get("metadata") or {}, item.get("spec") or {}
    if meta.get("deletionTimestamp"):
        return None
    ns = str(meta.get("namespace") or "default")
    listeners = []
    for listener in spec.get("listeners") or []:
        if listener.get("protocol") in ("HTTPS", "TLS"):
            secret = next((r for r in (listener.get("tls") or {}).get("certificateRefs") or [] if (r.get("kind") or "Secret") == "Secret"), {})
            listeners.append({
                "host": str(listener.get("hostname") or ""), "port": int(listener.get("port") or 443),
                "secret": (str(secret.get("namespace") or ns), str(secret["name"])) if secret.get("name") else None,
            })
    return {
        "kind": "Gateway", "name": str(meta.get("name") or ""), "namespace": ns, "listeners": listeners,
        "target": str(next((a.get("value") for a in (item.get("status") or {}).get("addresses") or [] if a.get("value")), "")),
    }


def _under(pattern: str, host: str) -> bool:
    """Whether *.example.com, or the name itself, stands for this host name. As in a certificate: for one label only."""
    return pattern.lower() == host.lower() or (pattern.startswith("*.") and host.lower().partition(".")[2] == pattern[2:].lower())


def _entrances(routes: list[dict], gateways: list[dict]) -> list[dict]:
    """Every host name that is opened with HTTPS: which Ingress or Gateway it belongs to, the Secret that has its certificate, and
    where the cluster answers for it. Without a `host` or a `target` the agent can't open it."""
    found: dict[tuple, dict] = {}

    def add(owner: dict, pattern: str, hosts: list[str], port: int, secret: tuple[str, str] | None) -> None:
        # *.example.com is opened as the names that its rules give, which can have certificates of their own.
        named = [pattern] if pattern and "*" not in pattern else [h for h in hosts if not pattern or _under(pattern, h)]
        for host in named or [pattern]:
            key = (owner["namespace"], owner["kind"], owner["name"], host, port)
            found.setdefault(key, {
                "namespace": owner["namespace"], "kind": owner["kind"], "name": owner["name"], "host": host, "port": port, "secret": secret,
                "target": owner["target"] if host else "",
            })

    for route in routes:
        for tls in route.get("tls") or []:
            secret = (route["namespace"], tls["secret"]) if tls["secret"] else None
            for pattern in tls["hosts"] or [""]:
                add(route, pattern, route["hosts"], 443, secret)
    for gateway in gateways:
        hosts = [h for r in routes if (gateway["namespace"], gateway["name"]) in r.get("parents", ()) for h in r["hosts"]]
        for listener in gateway["listeners"]:
            add(gateway, listener["host"], hosts, listener["port"], listener["secret"])
    return [found[key] for key in sorted(found)]


def _der(data: bytes, at: int) -> tuple[int, int, int]:
    """(tag, where its content starts, where it ends) of the DER value at `at`."""
    tag, length, start = data[at], data[at + 1], at + 2
    if length & 0x80:
        size = length & 0x7F
        if not 1 <= size <= 4:
            raise ValueError("unreadable length")
        length, start = int.from_bytes(data[start:start + size], "big"), start + size
    if start + length > len(data):
        raise ValueError("cut off")
    return tag, start, start + length


def _der_items(data: bytes, start: int, end: int) -> list[tuple[int, int, int]]:
    found = []
    while start < end:
        found.append(_der(data, start))
        start = found[-1][2]
    return found


def _der_time(data: bytes, item: tuple[int, int, int]) -> float:
    text = data[item[1]:item[2]].decode("ascii")
    if item[0] == 0x17:  # two digits for the year: 50 to 99 are 19xx
        text = ("19" if int(text[:2]) >= 50 else "20") + text
    return datetime.strptime(text, "%Y%m%d%H%M%SZ").replace(tzinfo=timezone.utc).timestamp()


_SUBJECT_ALT_NAME = bytes.fromhex("551d11")


def read_certificate(data: bytes) -> dict:
    """When a certificate (DER) starts and ends, and the host names it is for. Python's own reader gives these only for a
    certificate it trusts, which an expired or a company's own one isn't. Raises ValueError for anything else."""
    try:
        outer = _der(data, 0)
        fields = _der_items(data, *_der(data, outer[1])[1:])
        if fields[0][0] == 0xA0:  # the version, which the oldest certificates don't have
            fields = fields[1:]
        starts, ends = (_der_time(data, t) for t in _der_items(data, *fields[3][1:])[:2])
        names = []
        for tag, start, _end in fields:
            if tag != 0xA3:
                continue
            for _tag, first, last in _der_items(data, *_der(data, start)[1:]):
                parts = _der_items(data, first, last)
                if data[parts[0][1]:parts[0][2]] == _SUBJECT_ALT_NAME:
                    listed = _der(data, parts[-1][1])
                    names += [data[s:e].decode("ascii") for t, s, e in _der_items(data, *listed[1:]) if t == 0x82]
    except (IndexError, UnicodeDecodeError) as exc:
        raise ValueError(f"unreadable certificate: {exc}") from exc
    return {"starts": starts, "ends": ends, "names": names, "id": hashlib.sha256(data).hexdigest()}


def open_address(target: str, port: int, host: str) -> dict:
    """The certificate that `target` shows to somebody who asks for `host`. Nothing is sent over the connection, and the
    certificate isn't trusted: only read."""
    address = socket.getaddrinfo(target, port, type=socket.SOCK_STREAM)[0][4][:2]
    ip = ipaddress.ip_address(address[0].partition("%")[0])
    ip = getattr(ip, "ipv4_mapped", None) or ip
    if ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_multicast:
        raise OSError(f"{ip} isn't the address of an entrance")  # it would be the agent's own pod, or its node's cloud
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    with socket.create_connection(address, timeout=_OPEN_TIMEOUT) as plain, context.wrap_socket(plain, server_hostname=host.replace("*", "www")) as opened:
        return read_certificate(opened.getpeercert(binary_form=True) or b"")


def address_certificates_checked() -> bool:
    return os.getenv("CHECK_ADDRESS_CERTIFICATES", "true").strip().lower() not in ("false", "0", "no", "off")


def _open_due(entrances: list[dict]) -> dict[tuple, dict]:
    """Opens the addresses whose turn it is. What is known of all of them: one that fails once keeps its last certificate."""
    shown, now = _CERTIFICATES["shown"], time.monotonic()
    wanted = {(e["target"], e["port"], e["host"]) for e in entrances if e["target"]}
    for key in [k for k in shown if k not in wanted]:
        del shown[key]
    again = _whole_number_from_env("CERTIFICATE_RECHECK_SECONDS", CERTIFICATE_RECHECK_SECONDS, 5, 3600)
    due = [k for k in wanted if k not in shown or now - shown[k]["at"] >= (_OPEN_EVERY_SECONDS if shown[k]["went"] == "fine" else again)]
    due = sorted(due, key=lambda k: (shown[k]["at"] if k in shown else -1.0, k))[:_OPENED_PER_SCAN]

    def _open(key: tuple) -> tuple[dict | None, str]:
        try:
            return open_address(*key), ""
        except (OSError, ValueError) as exc:  # no answer, no TLS, or no certificate
            return None, str(exc)

    if due:
        with ThreadPoolExecutor(max_workers=_OPENED_AT_ONCE) as pool:
            for key, (certificate, error) in zip(due, pool.map(_open, due)):
                if error:
                    logger.info("Could not read the certificate of %s at %s:%s: %s", key[2], key[0], key[1], error)
                before = shown.get(key) or {"seen": now, "certificate": None}
                if not certificate and now - before["seen"] < _KEEP_SHOWN_SECONDS:
                    shown[key] = {**before, "at": now, "went": "failed"}
                else:
                    shown[key] = {"at": now, "seen": now, "went": "fine" if certificate else "failed", "certificate": certificate}
    return shown


def _certificate_problem(c: dict, now: float) -> tuple[str, str, str] | None:
    """(reason, in short, message) for a Certificate of cert-manager that isn't renewed or issued; None for one that is fine."""
    starts, ends, renewal = c["starts"], c["ends"], c["renewal"]
    found = None
    # A failed renewal is tried again after an hour, so it counts once it is a day late, or a tenth of a short lifetime.
    patience = min(86400.0, (ends - starts) / 10) if ends and starts else 86400.0
    if ends and ends <= now:
        found = "expired", f"expired on {_day(ends)}", f"It expired on {_day(ends)}."
    elif ends and renewal and now - renewal > patience:
        found = "not_renewed", f"expires on {_day(ends)}", f"cert-manager should have renewed it on {_day(renewal)}. It expires on {_day(ends)}."
    elif ends and not renewal and _ends_soon(starts, ends, now):
        found = "not_renewed", f"expires on {_day(ends)}", f"It expires on {_day(ends)}, and cert-manager plans no renewal."
    elif not c["ready"] and now - (c["since"] or now) >= _whole_number_from_env("CERTIFICATE_AFTER_SECONDS", CERTIFICATE_AFTER_SECONDS, 30, 7 * 86400):
        found = ("not_ready", "isn't ready", "It isn't ready.") if ends else ("not_issued", "never issued", "cert-manager hasn't issued it yet.")
    if not found:
        return None
    reason, short, message = found
    if c["failed"]:
        message += f" cert-manager tried {'once' if c['failed'] == 1 else str(c['failed']) + ' times'} without success."
    if c["said"]:
        message += f" cert-manager says: {c['said'].rstrip('.')}."
    return reason, short, message


def _certificate_issue(owner_kind: str, name: str, ns: str, status: str, found: tuple[str, str, str], hosts: list[str]) -> dict:
    return {
        "pod_name": name,
        "namespace": ns,
        "status": status,
        "restart_count": 0,
        "message": found[2],
        "last_reason": found[1],
        "owner_kind": owner_kind,
        "owner_name": name,
        "certificate": {"reason": found[0]},
        **({"addresses": [_address(h, "/") for h in dict.fromkeys(hosts)][:MAX_ADDRESSES]} if hosts else {}),
    }


def collect_certificate_issues(certificates: list[dict], entrances: list[dict]) -> tuple[list[dict], list[str]]:
    """One issue for each certificate that expired, will soon, or couldn't be renewed or issued; and the host names whose
    certificate isn't known.

    One that cert-manager looks after is reported as its Certificate, with the addresses that use it. Another one as the first
    Ingress or Gateway that shows it: many can have the same."""
    now = time.time()
    issues: list[dict] = []
    managed: dict[tuple[str, str], tuple[dict, bool]] = {}  # by Secret: the Certificate, and whether it has an issue
    for c in certificates:
        problem = _certificate_problem(c, now)
        secret = (c["namespace"], c["secret"])
        managed[secret] = (c, bool(problem))
        if problem:
            issues.append(_certificate_issue("Certificate", c["name"], c["namespace"], "CertificateNotRenewed", problem, [e["host"] for e in entrances if e["host"] and e["secret"] == secret]))

    others = [e for e in entrances if not managed.get(e["secret"], (None, False))[1]]
    shown = _open_due(others) if address_certificates_checked() else {}
    unknown: list[str] = []
    ending: dict[str, list[tuple[dict, dict, dict | None]]] = {}
    for entrance in others:
        key = (entrance["target"], entrance["port"], entrance["host"])
        known, c = shown.get(key) or {}, managed.get(entrance["secret"], (None, False))[0]
        certificate = known.get("certificate")
        if not certificate or not any(_under(name, entrance["host"]) for name in certificate["names"]):
            # cert-manager's dates say enough about its own. Those whose turn comes with a later scan aren't unknown yet.
            if c is None and (known or not entrance["target"] or not address_certificates_checked()):
                unknown.append(entrance["host"] or f"{entrance['kind']} {entrance['namespace']}/{entrance['name']}")
            continue
        # cert-manager renews at a time of its own, so only one that it has replaced already is a problem of the address.
        if c is not None and not (c["ends"] and c["ends"] > certificate["ends"] + 60):
            continue
        if _ends_soon(certificate["starts"], certificate["ends"], now):
            if known["went"] == "fine":
                known["went"] = "problem"  # opened again sooner, to see that it was replaced
            ending.setdefault(certificate["id"], []).append((entrance, certificate, c))
    for found in ending.values():
        entrance, certificate, c = found[0]
        hosts = list(dict.fromkeys(e["host"] for e, _certificate, _c in found))
        named = ", ".join(hosts[:3]) + (f" and {len(hosts) - 3} more" if len(hosts) > 3 else "")
        when = f"{'expired' if certificate['ends'] <= now else 'expires'} on {_day(certificate['ends'])}"
        message = f"{named} {'shows' if len(hosts) == 1 else 'show'} a certificate that {when}."
        if c is not None:
            message += f" cert-manager has a newer one in Secret {c['secret']}, but it isn't used yet."
        elif entrance["secret"]:
            message += f" Its Secret is {entrance['secret'][1]}" + (f" in namespace {entrance['secret'][0]}" if entrance["secret"][0] != entrance["namespace"] else "") + "."
        reason = "not_used" if c is not None else "expired" if certificate["ends"] <= now else "expires"
        issues.append(_certificate_issue(entrance["kind"], entrance["name"], entrance["namespace"], f"{entrance['kind']}CertificateExpires", (reason, when, message), []))
    return issues[:MAX_CERTIFICATE_ISSUES], sorted(set(unknown))


def certificates_not_checked(unknown: list[str]) -> list[str]:
    if not unknown:
        return []
    one, named = len(unknown) == 1, ", ".join(unknown[:3]) + (", …" if len(unknown) > 3 else "")
    what = f"When the {'certificate of an address expires' if one else f'certificates of {len(unknown)} addresses expire'} ({named})"
    if not address_certificates_checked():
        return [f"{what}: this agent is set not to open addresses, and cert-manager doesn't look after {'it' if one else 'them'}."]
    return [f"{what}: the agent doesn't know where to open {'it' if one else 'them'}, got no answer from where it runs, or got a certificate for another name."]


def collect_cluster_telemetry(cluster_name: str):
    try:
        nodes_data = run_kubectl_json(["get", "nodes"])
    except ClusterUnreadable as exc:  # an agent run by hand may not be allowed to list nodes
        logger.error("%s", exc)
        nodes_data = {"items": []}
    # Every incident, and every fix waiting for approval, depends on this list: without it nothing is reported.
    pods_data = run_kubectl_json(["get", "pods", "-A"])
    pod_metrics = fetch_pod_metrics()
    # Usage is what metrics-server measured. Without it (nothing measured) usage is reported as unknown, never
    # estimated from requests.
    usage_measured = bool(pod_metrics)

    nodes_list = nodes_data.get("items", [])
    largest_node_mb = largest_node_memory_mb(nodes_list)
    pods_list = pods_data.get("items", [])
    scanned_at = time.monotonic()
    remember_usage(pods_list, pod_metrics, scanned_at)

    nodes = []
    ready_nodes = 0
    lost_nodes = set()  # their pods all stop being ready: that is the node's problem, not each app's
    for n in nodes_list:
        status_obj = n.get("status", {})
        conds = {c.get("type"): c.get("status") for c in status_obj.get("conditions", [])}
        is_ready = conds.get("Ready") == "True"
        metadata = n.get("metadata", {})
        if is_ready:
            ready_nodes += 1
        else:
            lost_nodes.add(metadata.get("name"))

        labels = metadata.get("labels", {})
        role = "control-plane" if ("node-role.kubernetes.io/control-plane" in labels or "node-role.kubernetes.io/master" in labels) else "worker"
        node_info = status_obj.get("nodeInfo", {})
        capacity = status_obj.get("capacity", {})

        nodes.append({
            "name": metadata.get("name", "node"),
            "status": "Ready" if is_ready else "NotReady",
            "role": role,
            "kubelet_version": node_info.get("kubeletVersion", "v1.29.0"),
            "cpu_capacity": str(capacity.get("cpu", "4")),
            "memory_capacity": str(capacity.get("memory", "16Gi")),
            "container_runtime": node_info.get("containerRuntimeVersion", "containerd"),
            "created_at": metadata.get("creationTimestamp")
        })

    issues = []
    pending_event_fetches = 0
    unready_details = 0
    workloads = []
    security_findings = []
    seen_pods: set[tuple[str, str]] = set()
    failing: dict[tuple[str, str], tuple[str, dict]] = {}
    ns_counts = {}
    ns_cpu_req = {}
    ns_mem_req = {}
    ns_cpu_use = {}
    ns_mem_use = {}
    ns_without_requests = {}
    deployments = collect_deployment_revisions()
    dep_rev_map = {
        (d["namespace"], d["name"]): d["revision"]
        for d in deployments
        if d.get("name") and d.get("revision")
    }
    referenced_cms: set[tuple[str, str]] = {
        (d["namespace"], cm)
        for d in deployments
        for cm in (d.get("configmap_refs") or [])
    }
    jobs, cron_successes, jobs_not_checked = read_jobs()

    for p in pods_list:
        metadata = p.get("metadata", {})
        ns = metadata.get("namespace", "default")
        pod_name = metadata.get("name", "unknown-pod")
        ns_counts[ns] = ns_counts.get(ns, 0) + 1
        owner = _pod_owner(metadata)

        spec = p.get("spec", {}) or {}
        containers = spec.get("containers", []) or []
        pod_cpu_req = 0.0
        pod_mem_req = 0.0
        for c in containers:
            res_obj = (c.get("resources") or {}) if isinstance(c, dict) else {}
            reqs = res_obj.get("requests") or {}
            lims = res_obj.get("limits") or {}
            pod_cpu_req += parse_k8s_cpu_cores(reqs.get("cpu") or lims.get("cpu"))
            pod_mem_req += parse_k8s_memory_mb(reqs.get("memory") or lims.get("memory"))

        # A pod without a request is counted as such, not given an invented one.
        if pod_cpu_req <= 0.0 or pod_mem_req <= 0.0:
            ns_without_requests[ns] = ns_without_requests.get(ns, 0) + 1

        status = p.get("status", {})
        phase = status.get("phase", "Running")

        # None: not measured (a pod metrics-server hasn't listed yet, or no metrics-server).
        used = pod_metrics.get((ns, pod_name))
        pod_cpu_use, pod_mem_use = map(sum, zip(*used.values())) if used else (None, None)

        ns_cpu_req[ns] = ns_cpu_req.get(ns, 0.0) + pod_cpu_req
        ns_mem_req[ns] = ns_mem_req.get(ns, 0.0) + pod_mem_req
        if pod_cpu_use is not None:
            ns_cpu_use[ns] = ns_cpu_use.get(ns, 0.0) + pod_cpu_use
            ns_mem_use[ns] = ns_mem_use.get(ns, 0.0) + pod_mem_use

        # Skip successfully completed batch jobs or pods
        if phase in ["Succeeded", "Completed"]:
            continue
        # A failed attempt of a job: what counts is whether the job fails (collect_job_issues). Its other attempts may
        # work, and the pods of those that didn't stay in the cluster also when the job then succeeds. The jobs are read after
        # the pods: one that isn't among them was just deleted (a CronJob keeps only its last runs), and its pods go with it.
        of_checked_job = jobs is not None and _of_a_job(metadata)
        if phase == "Failed" and of_checked_job:
            continue

        # Every pod is checked; the cap below keeps the most severe findings.
        security_findings.extend(
            _extract_pod_security_findings(pod_name, ns, spec, containers + (spec.get("initContainers") or []))
        )

        # Combine standard containerStatuses and initContainerStatuses
        all_containers = status.get("containerStatuses", []) + status.get("initContainerStatuses", [])
        container_images = {
            c.get("name", "app"): (c.get("image") or "").strip()
            for c in (spec.get("initContainers") or []) + containers
            if isinstance(c, dict)
        }
        primary_image = (containers[0].get("image") or "").strip() if containers and isinstance(containers[0], dict) else ""
        pod_cm_refs = _extract_pod_configmap_refs(spec)
        for cm_n in pod_cm_refs:
            referenced_cms.add((ns, cm_n))
        pod_tmpl_hash = _compute_pod_template_hash(spec, containers)
        # By its real owner: a StatefulSet's pod db-0 isn't on the revision of an unrelated Deployment named db.
        pod_dep_rev = dep_rev_map.get((ns, owner["owner_name"])) if owner["owner_kind"] == "Deployment" else None

        # Pods stuck deleting (a finalizer that never clears) and pods no node can take: no container status shows these.
        stuck_for = _seconds_since(metadata.get("deletionTimestamp")) if metadata.get("deletionTimestamp") else 0.0
        unsched = next(
            (c for c in status.get("conditions") or [] if c.get("type") == "PodScheduled" and c.get("status") == "False"),
            None,
        )
        # Scheduling gates hold a pod back on purpose; that isn't a failure.
        if unsched and unsched.get("reason") == "SchedulingGated":
            unsched = None
        waiting_for = (
            _seconds_since(unsched.get("lastTransitionTime") or metadata.get("creationTimestamp")) if unsched else 0.0
        )
        if stuck_for > STUCK_TERMINATING_SECONDS and metadata.get("finalizers"):
            seen_pods.add((ns, pod_name))
            issues.append({
                "pod_name": pod_name,
                "namespace": ns,
                "status": "Terminating",
                "restart_count": 0,
                "message": (
                    f"Stuck deleting for {int(stuck_for // 60)} min; waiting on finalizers: "
                    f"{', '.join(str(f) for f in metadata.get('finalizers') or [])}"
                ),
                "last_reason": "Terminating",
                "node_name": spec.get("nodeName"),
                **owner,
            })
        elif phase == "Pending" and unsched and waiting_for >= PENDING_GRACE_SECONDS:
            seen_pods.add((ns, pod_name))
            events = None
            if pending_event_fetches < MAX_PENDING_EVENT_FETCHES:
                pending_event_fetches += 1
                events = fetch_pod_events(pod_name, ns, limit=20) or None
            too_high = too_high_request(p, nodes_list, pods_list, events, usage_measured or bool(_USED), scanned_at)
            issues.append({
                "pod_name": pod_name,
                "namespace": ns,
                "status": "Pending",
                "restart_count": 0,
                "message": unsched.get("message") or "No node can run this pod.",
                "last_reason": unsched.get("reason") or "Unschedulable",
                "recent_events": events[-3:] if events else None,
                **owner,
                **({"requests": too_high} if too_high else {}),
            })

        # A pod being deleted is stopped on purpose: its containers may exit with an error, or be killed (137) when they don't
        # stop in time. That is no failure, and no new one of a pod that crashed.
        for cs in [] if metadata.get("deletionTimestamp") else all_containers:
            if (ns, pod_name) in seen_pods:
                continue
            c_name = cs.get("name", "app")
            restarts = cs.get("restartCount", 0)
            state = cs.get("state", {})
            if of_checked_job and c_name not in _sidecars(p) and is_failed_attempt(cs):
                continue  # counted as an attempt of the job

            waiting = state.get("waiting")
            if waiting:
                reason = waiting.get("reason", "Waiting")
                if reason in ["CrashLoopBackOff", "ImagePullBackOff", "ErrImagePull", "OOMKilled", "CreateContainerConfigError", "InvalidImageName", "CreateContainerError", "RunContainerError", "ErrImageNeverPull"]:
                    seen_pods.add((ns, pod_name))
                    log_tail = fetch_pod_logs(pod_name, ns, c_name, lines=35)
                    events = crash_events(pod_name, ns, cs)
                    issues.append({
                        "pod_name": pod_name,
                        "namespace": ns,
                        "status": reason,
                        "restart_count": restarts,
                        "container_name": c_name,
                        "image": container_images.get(c_name, primary_image),
                        "deployment_revision": pod_dep_rev,
                        "configmap_refs": pod_cm_refs,
                        "pod_template_hash": pod_tmpl_hash,
                        "message": start_error(cs) or waiting.get("message") or f"Container {c_name} in {reason}",
                        "last_reason": _last_termination(cs) or reason,
                        **owner,
                        "node_name": p.get("spec", {}).get("nodeName", "node"),
                        "log_tail": log_tail or None,
                        "recent_events": events or None,
                    })

            terminated = state.get("terminated")
            if terminated and terminated.get("exitCode", 0) != 0 and (ns, pod_name) not in seen_pods:
                exit_code = terminated.get("exitCode")
                # Exit code 137 only says that it was killed; whether for its memory is what the reason says.
                reason = terminated.get("reason") or "TerminatedError"
                seen_pods.add((ns, pod_name))
                log_tail = fetch_pod_logs(pod_name, ns, c_name, lines=35)
                events = crash_events(pod_name, ns, cs)
                issues.append({
                    "pod_name": pod_name,
                    "namespace": ns,
                    "status": reason,
                    "restart_count": restarts,
                    "container_name": c_name,
                    "image": container_images.get(c_name, primary_image),
                    "deployment_revision": pod_dep_rev,
                    "configmap_refs": pod_cm_refs,
                    "pod_template_hash": pod_tmpl_hash,
                    "message": start_error(cs) or f"Exit code {exit_code}: {terminated.get('reason', 'Failed')}",
                    "last_reason": _exit_label(terminated) if start_error(cs) else f"Exit code {exit_code}",
                    **owner,
                    "node_name": p.get("spec", {}).get("nodeName", "node"),
                    "log_tail": log_tail or None,
                    "recent_events": events or None,
                })

        if (ns, pod_name) not in seen_pods:
            unsteady = still_unsteady(p, _failing_pods.get((ns, pod_name)))
            if unsteady:
                seen_pods.add((ns, pod_name))
                issues.append(unsteady)

        starting = unready = init = None
        if (ns, pod_name) not in seen_pods and not metadata.get("deletionTimestamp") and spec.get("nodeName") not in lost_nodes:
            starting = starting_for(p)
            unready = unready_container(p)
            init = unfinished_init(p)
        found = None
        if starting and starting[1] >= STUCK_STARTING_SECONDS:
            events = []
            if unready_details < MAX_UNREADY_DETAILS:
                unready_details += 1
                events = fetch_pod_events(pod_name, ns, limit=8)
            failure = starting_failure(events)
            if failure or starting[1] >= SLOW_STARTING_SECONDS:
                found = {
                    "status": failure[0] if failure else "ContainerCreating",
                    "container_name": starting[0],
                    "message": failure[1] if failure else f"Not started after {SLOW_STARTING_SECONDS // 60} minutes.",
                    "last_reason": failure[0] if failure else "ContainerCreating",
                    "recent_events": events or None,
                }
        elif unready:
            events, log_tail = [], ""
            if unready_details < MAX_UNREADY_DETAILS:
                unready_details += 1
                events = fetch_pod_events(pod_name, ns, limit=5)
                log_tail = fetch_pod_logs(pod_name, ns, unready, lines=35, previous=False)
            found = {
                "status": "NotReady",
                "container_name": unready,
                "message": f"Container {unready} runs, but doesn't become ready.",
                "last_reason": "NotReady",
                "log_tail": log_tail or None,
                "recent_events": events or None,
            }
        elif init:
            log_tail = ""
            if unready_details < MAX_UNREADY_DETAILS:
                unready_details += 1
                log_tail = fetch_pod_logs(pod_name, ns, init, lines=35, previous=False)
            minutes = init_after_seconds() // 60
            found = {
                "status": "InitNotFinished",
                "container_name": init,
                "message": f"Init container {init} still runs after {minutes} minute{'s' if minutes != 1 else ''}, and the app starts only once it has finished.",
                "last_reason": "InitNotFinished",
                "log_tail": log_tail or None,
            }
        if found:
            seen_pods.add((ns, pod_name))
            issues.append({
                "pod_name": pod_name,
                "namespace": ns,
                "restart_count": sum(int(cs.get("restartCount") or 0) for cs in all_containers),
                "image": container_images.get(found["container_name"], primary_image),
                "deployment_revision": pod_dep_rev,
                "configmap_refs": pod_cm_refs,
                "pod_template_hash": pod_tmpl_hash,
                "node_name": spec.get("nodeName"),
                **owner,
                **found,
            })
        if (ns, pod_name) in seen_pods:
            issues[-1].update(memory_facts(p, issues[-1].get("container_name"), largest_node_mb))
            failing[(ns, pod_name)] = (metadata.get("uid"), issues[-1])

        if (ns, pod_name) not in seen_pods and len(workloads) < 50:
            total_c = max(len(status.get("containerStatuses", [])) or len(containers), 1)
            ready_c = sum(1 for cs in status.get("containerStatuses", []) if cs.get("ready", True))
            if not status.get("containerStatuses"):
                ready_c = total_c if phase == "Running" else 0
            total_restarts = sum(int(cs.get("restartCount", 0)) for cs in all_containers)
            mem_pct = int(round((pod_mem_use / pod_mem_req) * 100)) if pod_mem_use is not None and pod_mem_req > 0 else None
            is_warn = mem_pct is not None and mem_pct >= 85
            workloads.append({
                "namespace": ns,
                "pod_name": pod_name,
                **owner,
                "image": primary_image,
                "deployment_revision": pod_dep_rev,
                "configmap_refs": pod_cm_refs,
                "pod_template_hash": pod_tmpl_hash,
                "ready": f"{ready_c}/{total_c}",
                "status": "Warning" if is_warn else phase,
                "memory_pct": mem_pct,
                "restart_count": total_restarts,
                "age": "live",
                "isWarning": is_warn,
                "warningMsg": f"High OOM Risk (Memory at {mem_pct}% of spec)" if is_warn else None,
            })

    namespaces = []
    for ns, cnt in ns_counts.items():
        namespaces.append({
            "namespace": ns,
            "pod_count": cnt,
            "cpu_request_cores": round(ns_cpu_req.get(ns, 0.0), 2),
            "memory_request_mb": round(ns_mem_req.get(ns, 0.0), 1),
            "cpu_usage_cores": round(ns_cpu_use.get(ns, 0.0), 2) if usage_measured else None,
            "memory_usage_mb": round(ns_mem_use.get(ns, 0.0), 1) if usage_measured else None,
            "pods_without_requests": ns_without_requests.get(ns, 0),
        })

    _failing_pods.clear()
    _failing_pods.update(failing)
    claims = list_claims()
    volume_issues, volumes_unknown = collect_volume_issues(claims, nodes_list, pods_list)
    not_pods = collect_job_issues(jobs or [], cron_successes, pods_list) + volume_issues
    services, services_not_checked = read_services()
    service_issues, cut_off, ports_unknown = collect_service_issues(services or [], pods_list, lost_nodes, seen_pods)
    # Without the Services nothing can be said about what points to them: the note on the Services says so.
    routes, routes_not_checked = read_routes() if services is not None else ([], [])
    route_issues, leads, route_ports_unknown = collect_route_issues(routes, _SERVICES.get("all") or {})
    certificates_unread = _read_kinds(
        _CERTIFICATES, _CERTIFICATE_KINDS, lambda kind, item: _slim_certificate(item) if kind == "Certificate" else _slim_gateway(item),
        "(certificates that expire)",
    )
    certificate_issues, certificates_unknown = collect_certificate_issues(
        _CERTIFICATES["lists"].get("Certificate", []), _entrances(routes, _CERTIFICATES["lists"].get("Gateway", [])),
    )
    for issue in issues:
        if names := cut_off.get((issue["namespace"], issue["pod_name"])):
            issue["services"] = names[:20]
            name_addresses(issue, names, leads)
    for issue in service_issues:
        name_addresses(issue, [issue["pod_name"]], leads)
    # Issues are told apart by namespace and name: a pod with the same name comes first, then jobs and
    # volumes, then a Service. An Ingress often has the name of its Service: what is wrong with it is then said there.
    issues += [i for i in not_pods if (i["namespace"], i["pod_name"]) not in seen_pods]
    taken = {(i["namespace"], i["pod_name"]): i for i in issues}
    issues += [i for i in service_issues if (i["namespace"], i["pod_name"]) not in taken]
    taken.update({(i["namespace"], i["pod_name"]): i for i in reversed(issues)})
    for issue in route_issues + certificate_issues:
        first = taken.setdefault((issue["namespace"], issue["pod_name"]), issue)
        if first is issue:
            issues.append(issue)
        else:
            first["also"] = " ".join(filter(None, (first.get("also"), f"{issue['owner_kind']} {issue['pod_name']} has {'another problem' if first['owner_kind'] == issue['owner_kind'] else 'a problem too'}: {issue['message']}")))
    for issue in issues[:1000]:  # those sent; events and log lines are masked when they are read
        _mask_fields(issue, ("message", "last_reason", "also"))
    add_kept_versions(deployments, issues)
    pvcs = collect_pvc_claims(pods_list, claims or [])
    configmaps = collect_configmap_hashes(referenced_cms)
    trivy_findings = scan_images_with_trivy(workloads)
    if trivy_findings:
        security_findings.extend(trivy_findings)
    trivy_operator = collect_trivy_operator_reports()

    return {
        "cluster_name": cluster_name,
        "agent_version": AGENT_VERSION,
        "overall_status": "Critical" if len(issues) > 3 else ("Warning" if len(issues) > 0 else "Healthy"),
        "total_nodes": len(nodes),
        "ready_nodes": ready_nodes,
        "total_pods": len(pods_list),
        "problematic_pods_count": len(issues),
        "cloud_provider": detect_cloud_provider(nodes_list),
        "nodes": nodes[:500],
        "issues": issues[:1000],
        "namespaces": namespaces[:500],
        "workloads": workloads[:2000],
        "deployments": deployments[:500],
        "workload_revisions": collect_workload_revisions(),
        "cheaper_requests": collect_cheaper_requests(pods_list, usage_measured, scanned_at),
        "configmaps": configmaps[:500],
        "pvcs": pvcs[:1000],
        "security_findings": most_severe_findings(security_findings),
        "trivy_operator": trivy_operator,
        # What this agent looks for but can't see in this cluster, in words: silence would read as "no problem".
        "not_checked": [why for why in (jobs_not_checked, services_not_checked) if why] + routes_not_checked + certificates_unread
        + volumes_unknown + ports_not_checked(ports_unknown) + route_ports_not_checked(route_ports_unknown) + certificates_not_checked(certificates_unknown),
        "permissions": agent_permissions(),
        "pushed_at": datetime.now(timezone.utc).isoformat()
    }


# Each check, the standard it comes from, and its id. Only the Pod Security Standards ones belong to a published
# framework (https://kubernetes.io/docs/concepts/security/pod-security-standards/); the rest are ZELQORA best practice.
PSS_BASELINE = "Pod Security Standards (Baseline)"
PSS_RESTRICTED = "Pod Security Standards (Restricted)"
BEST_PRACTICE = "ZELQORA best practice"
_SEVERITY_ORDER = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
MAX_SECURITY_FINDINGS = 50


def most_severe_findings(findings: list[dict], limit: int = MAX_SECURITY_FINDINGS) -> list[dict]:
    """The `limit` most severe findings, in their original order within a severity, so a cap keeps the critical ones."""
    return sorted(findings, key=lambda f: _SEVERITY_ORDER.get(str(f.get("severity", "")).upper(), 4))[:limit]


# Trivy Operator (https://aquasecurity.github.io/trivy-operator/) scans the cluster itself and keeps its results as
# custom resources. The agent reads them, never runs a scan, and sends a capped summary with every push.
TRIVY_OPERATOR_GROUP = "aquasecurity.github.io"
TRIVY_SEVERITIES = ("CRITICAL", "HIGH", "MEDIUM", "LOW", "UNKNOWN")
MAX_TRIVY_IMAGES = 50
MAX_TRIVY_CVES_PER_IMAGE = 5
MAX_TRIVY_FAILED_CHECKS = 200
MAX_TRIVY_COMPLIANCE_REPORTS = 10
MAX_TRIVY_FAILED_CONTROLS = 60
MAX_TRIVY_TEXT = 300
_TRIVY_OPERATOR_CACHE: dict = {"at": None, "data": None}


def _text(value: object, limit: int = MAX_TRIVY_TEXT) -> str:
    return str(value or "").strip()[:limit]


def _count(value: object) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _score(value: object) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _trivy_severity(value: object) -> str:
    sev = str(value or "").upper()
    return sev if sev in TRIVY_SEVERITIES else "UNKNOWN"


def _trivy_rank(sev: str) -> int:
    return TRIVY_SEVERITIES.index(sev) if sev in TRIVY_SEVERITIES else len(TRIVY_SEVERITIES)


# Reports are listed a page at a time and each is cut down to what the summary uses before the next page is read, so
# memory stays bounded however many images the cluster runs (a vulnerability report lists every CVE of its image).
TRIVY_PAGE_SIZE = 20
TRIVY_MAX_PAGES = 500
TRIVY_READ_SECONDS = 120


def _kubectl_raw_json(path: str, timeout: float) -> tuple[dict | None, str]:
    """`kubectl get --raw <path>` as a dict, and ok, not_installed, forbidden or error."""
    try:
        res = _kubectl(["get", "--raw", path], timeout=timeout)
    except (subprocess.TimeoutExpired, OSError) as exc:
        logger.warning("Could not read %s: %s", path, exc)
        return None, "error"
    if res.returncode != 0:
        err = (res.stderr or "").strip()
        lowered = err.lower()
        if "notfound" in lowered or "could not find the requested resource" in lowered or "404" in lowered:
            return None, "not_installed"
        if "forbidden" in lowered:
            return None, "forbidden"
        logger.warning("Could not read %s: %s", path, err[:300])
        return None, "error"
    try:
        data = json.loads(res.stdout or "")
    except ValueError:
        return None, "error"
    return (data, "ok") if isinstance(data, dict) else (None, "error")


def _trivy_api_version() -> tuple[str | None, str]:
    """The version of Trivy Operator's API group the cluster prefers (v1alpha1 today), or why it can't be read."""
    data, status = _kubectl_raw_json(f"/apis/{TRIVY_OPERATOR_GROUP}", timeout=15)
    if data is None:
        return None, status
    version = str((data.get("preferredVersion") or {}).get("version") or "")
    return (version, "ok") if version else (None, "not_installed")


def _slim_vulnerability_report(item: dict) -> dict:
    report = item.get("report") or {}
    vulns = [v for v in (report.get("vulnerabilities") or []) if isinstance(v, dict)]
    vulns.sort(key=lambda v: (_trivy_rank(_trivy_severity(v.get("severity"))), -_score(v.get("score"))))
    return {
        "metadata": item.get("metadata") or {},
        "report": {
            "artifact": report.get("artifact") or {},
            "registry": report.get("registry") or {},
            "summary": report.get("summary") or {},
            "vulnerabilities": vulns[:MAX_TRIVY_CVES_PER_IMAGE],
        },
    }


def _slim_config_audit_report(item: dict) -> dict:
    checks = (item.get("report") or {}).get("checks") or []
    return {
        "metadata": item.get("metadata") or {},
        "report": {"checks": [c for c in checks if isinstance(c, dict) and c.get("success") is False]},
    }


def _slim_compliance_report(item: dict) -> dict:
    # The detailed report (every resource checked) is left out: only the summary is sent.
    status = item.get("status") or {}
    return {
        "metadata": {"name": (item.get("metadata") or {}).get("name")},
        "spec": {"compliance": (item.get("spec") or {}).get("compliance") or {}},
        "status": {
            "totalCounts": status.get("totalCounts"),
            "summary": status.get("summary"),
            "summaryReport": {"controlCheck": (status.get("summaryReport") or {}).get("controlCheck") or []},
        },
    }


_TRIVY_SLIM = {
    "vulnerabilityreports": _slim_vulnerability_report,
    "configauditreports": _slim_config_audit_report,
    "clustercompliancereports": _slim_compliance_report,
}


def read_trivy_operator_resource(plural: str) -> tuple[list[dict], str]:
    """The items of one Trivy Operator report type, in every namespace, cut down to what the summary uses, and why
    they could not be read: ok, not_installed, forbidden or error."""
    version, status = _trivy_api_version()
    if version is None:
        return [], status
    slim = _TRIVY_SLIM.get(plural, lambda item: item)
    base = f"/apis/{TRIVY_OPERATOR_GROUP}/{version}/{plural}?limit={TRIVY_PAGE_SIZE}"
    deadline = time.monotonic() + TRIVY_READ_SECONDS
    items: list[dict] = []
    token = ""
    for _ in range(TRIVY_MAX_PAGES):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            logger.warning("Reading Trivy Operator %s took longer than %ss; skipped this time.", plural, TRIVY_READ_SECONDS)
            return [], "error"
        path = base + (f"&continue={urllib.parse.quote(token, safe='')}" if token else "")
        page, status = _kubectl_raw_json(path, timeout=min(30.0, remaining))
        if page is None:
            return [], status
        items.extend(slim(item) for item in (page.get("items") or []) if isinstance(item, dict))
        del page["items"]  # each page is dropped before the next is read
        token = str((page.get("metadata") or {}).get("continue") or "")
        if not token:
            return items, "ok"
    logger.warning("Trivy Operator %s has more than %s pages; skipped this time.", plural, TRIVY_MAX_PAGES)
    return [], "error"


def _report_owner(item: dict) -> dict:
    meta = item.get("metadata") or {}
    labels = meta.get("labels") or {}
    return {
        "namespace": _text(labels.get("trivy-operator.resource.namespace") or meta.get("namespace"), 253),
        "resource_kind": _text(labels.get("trivy-operator.resource.kind"), 63),
        "resource_name": _text(labels.get("trivy-operator.resource.name") or meta.get("name"), 253),
    }


def summarize_vulnerability_reports(items: list[dict]) -> dict:
    """Totals over every image Trivy Operator scanned, and the most vulnerable images with their worst CVEs."""
    totals = {sev.lower(): 0 for sev in TRIVY_SEVERITIES}
    images = []
    for item in items:
        report = item.get("report") or {}
        summary = report.get("summary") or {}
        counts = {sev.lower(): _count(summary.get(f"{sev.lower()}Count")) for sev in TRIVY_SEVERITIES}
        for key, value in counts.items():
            totals[key] += value
        artifact = report.get("artifact") or {}
        registry = (report.get("registry") or {}).get("server") or ""
        repo = artifact.get("repository") or ""
        image = f"{registry}/{repo}" if registry and repo else repo
        if artifact.get("tag"):
            image = f"{image}:{artifact['tag']}"
        vulns = [v for v in (report.get("vulnerabilities") or []) if isinstance(v, dict)]
        vulns.sort(key=lambda v: (_trivy_rank(_trivy_severity(v.get("severity"))), -_score(v.get("score"))))
        labels = (item.get("metadata") or {}).get("labels") or {}
        images.append({
            **_report_owner(item),
            "container": _text(labels.get("trivy-operator.container.name"), 253),
            "image": _text(image, 512),
            **counts,
            "vulnerabilities": [
                {
                    "id": _text(v.get("vulnerabilityID"), 100),
                    "severity": _trivy_severity(v.get("severity")),
                    "package": _text(v.get("resource"), 200),
                    "installed_version": _text(v.get("installedVersion"), 100),
                    "fixed_version": _text(v.get("fixedVersion"), 100),
                    "title": _text(v.get("title")),
                    "link": _text(v.get("primaryLink"), 500),
                }
                for v in vulns[:MAX_TRIVY_CVES_PER_IMAGE]
            ],
        })
    images.sort(key=lambda i: tuple(-i[sev.lower()] for sev in TRIVY_SEVERITIES))
    return {"reports": len(items), "totals": totals, "images": images[:MAX_TRIVY_IMAGES]}


def summarize_config_audit_reports(items: list[dict]) -> dict:
    """Every failed configuration check, most severe first and capped, with how many there were in all."""
    failed = []
    for item in items:
        owner = _report_owner(item)
        for check in (item.get("report") or {}).get("checks") or []:
            if not isinstance(check, dict) or check.get("success") is not False:
                continue
            messages = [str(m) for m in (check.get("messages") or []) if m]
            failed.append({
                **owner,
                "check_id": _text(check.get("checkID"), 100),
                "title": _text(check.get("title") or check.get("checkID")),
                "category": _text(check.get("category"), 100),
                "severity": _trivy_severity(check.get("severity")),
                "message": _text("; ".join(messages) or check.get("description"), 500),
                "remediation": _text(check.get("remediation"), 500),
            })
    failed.sort(key=lambda c: _trivy_rank(c["severity"]))
    return {"reports": len(items), "failed_total": len(failed), "failed_checks": failed[:MAX_TRIVY_FAILED_CHECKS]}


def summarize_compliance_reports(items: list[dict]) -> dict:
    """Each compliance framework Trivy Operator checked the cluster against, its pass and fail counts, failing controls."""
    reports = []
    for item in items[:MAX_TRIVY_COMPLIANCE_REPORTS]:
        compliance = (item.get("spec") or {}).get("compliance") or {}
        status = item.get("status") or {}
        counts = status.get("totalCounts") or status.get("summary") or {}
        controls = [
            {
                "id": _text(c.get("id"), 50),
                "name": _text(c.get("name")),
                "severity": _trivy_severity(c.get("severity")),
                "total_fail": _count(c.get("totalFail")),
            }
            for c in ((status.get("summaryReport") or {}).get("controlCheck") or [])
            if isinstance(c, dict) and _count(c.get("totalFail")) > 0
        ]
        controls.sort(key=lambda c: (_trivy_rank(c["severity"]), -c["total_fail"]))
        reports.append({
            "name": _text((item.get("metadata") or {}).get("name"), 253),
            "framework_id": _text(compliance.get("id"), 100),
            "title": _text(compliance.get("title") or compliance.get("id")),
            "version": _text(compliance.get("version"), 50),
            "pass_count": _count(counts.get("passCount")),
            "fail_count": _count(counts.get("failCount")),
            "failed_controls": controls[:MAX_TRIVY_FAILED_CONTROLS],
        })
    return {"reports": reports}


def trivy_operator_interval() -> int:
    """How often the reports are read again: TRIVY_OPERATOR_INTERVAL seconds, 60 to 3600, 300 by default."""
    try:
        value = int(os.getenv("TRIVY_OPERATOR_INTERVAL", "300"))
    except ValueError:
        value = 300
    return min(3600, max(60, value))


def collect_trivy_operator_reports(now: float | None = None) -> dict:
    """The Trivy Operator summary, read again once the interval has passed; between reads the last one is sent."""
    now = time.monotonic() if now is None else now
    cached_at = _TRIVY_OPERATOR_CACHE["at"]
    if cached_at is not None and _TRIVY_OPERATOR_CACHE["data"] is not None and now - cached_at < trivy_operator_interval():
        return _TRIVY_OPERATOR_CACHE["data"]
    vuln_items, vuln_status = read_trivy_operator_resource("vulnerabilityreports")
    audit_items, audit_status = read_trivy_operator_resource("configauditreports")
    compliance_items, compliance_status = read_trivy_operator_resource("clustercompliancereports")
    data = {
        "collected_at": datetime.now(timezone.utc).isoformat(),
        "vulnerabilities": {"status": vuln_status, **summarize_vulnerability_reports(vuln_items)},
        "config_audit": {"status": audit_status, **summarize_config_audit_reports(audit_items)},
        "compliance": {"status": compliance_status, **summarize_compliance_reports(compliance_items)},
    }
    _TRIVY_OPERATOR_CACHE.update(at=now, data=data)
    return data


def _extract_pod_security_findings(pod_name: str, ns: str, spec: dict, containers: list) -> list[dict]:
    """Pod Security Standards and best-practice findings for one pod, from its live PodSpec.

    `containers` should include init containers: the standards apply to them too.
    """
    findings = []
    pod_sc = spec.get("securityContext") or {}

    def _add(severity: str, check_id: str, standard: str, category: str, description: str, recommendation: str, container: str = "pod") -> None:
        findings.append({
            "pod_name": pod_name,
            "namespace": ns,
            "container_name": container,
            "severity": severity,
            "check_id": check_id,
            "standard": standard,
            "category": category,
            "description": description,
            "recommendation": recommendation,
        })

    if spec.get("hostNetwork") is True:
        _add(
            "CRITICAL",
            "PSS-HOST-NET",
            PSS_BASELINE,
            "Host Network Sharing",
            f"Pod '{pod_name}' sets hostNetwork=true, bypassing CNI network isolation.",
            "Disable spec.hostNetwork unless running a CNI/ingress daemon.",
        )
    if spec.get("hostPID") is True:
        _add(
            "CRITICAL",
            "PSS-HOST-PID",
            PSS_BASELINE,
            "Host PID Sharing",
            f"Pod '{pod_name}' sets hostPID=true, exposing host processes to containers.",
            "Set spec.hostPID: false to enforce PID namespace isolation.",
        )

    # Windows containers don't use runAsUser / runAsNonRoot (they have runAsUserName).
    is_windows = str((spec.get("os") or {}).get("name") or "").lower() == "windows"

    for c in containers:
        if not isinstance(c, dict):
            continue
        c_name = c.get("name", "app")
        c_sc = c.get("securityContext") or {}
        if c_sc.get("privileged") is True:
            _add(
                "CRITICAL",
                "PSS-PRIVILEGED",
                PSS_BASELINE,
                "Privileged Container",
                f"Container '{c_name}' in '{pod_name}' runs in privileged mode with full host kernel capabilities.",
                "Set securityContext.privileged: false and drop unnecessary capabilities.",
                container=c_name,
            )

        # The container's own setting wins over the pod's.
        run_as_user = c_sc["runAsUser"] if "runAsUser" in c_sc else pod_sc.get("runAsUser")
        run_as_non_root = c_sc["runAsNonRoot"] if "runAsNonRoot" in c_sc else pod_sc.get("runAsNonRoot")
        if is_windows:
            pass
        elif run_as_user == 0:
            _add(
                "HIGH",
                "PSS-RUN-AS-NON-ROOT",
                PSS_RESTRICTED,
                "Root User Execution",
                f"Container '{c_name}' in '{pod_name}' runs as root (runAsUser: 0).",
                "Set securityContext.runAsUser to a non-zero UID and runAsNonRoot: true.",
                container=c_name,
            )
        elif not (isinstance(run_as_user, int) and run_as_user > 0) and run_as_non_root is not True:
            # Neither setting: the container runs as its image's USER, which is root unless the image says otherwise.
            _add(
                "MEDIUM",
                "PSS-RUN-AS-NON-ROOT",
                PSS_RESTRICTED,
                "Root User Execution",
                f"Container '{c_name}' in '{pod_name}' may run as root: it sets neither runAsNonRoot: true nor a "
                "non-zero runAsUser, so it runs as its image's user, which is often root.",
                "Set securityContext.runAsNonRoot: true (Kubernetes then refuses to start it as root) and a non-zero runAsUser.",
                container=c_name,
            )

        res_obj = c.get("resources") or {}
        lims = res_obj.get("limits") or {}
        if not lims.get("cpu") or not lims.get("memory"):
            _add(
                "MEDIUM",
                "ZQ-RESOURCE-LIMITS",
                BEST_PRACTICE,
                "Missing Resource Limits",
                f"Container '{c_name}' in '{pod_name}' lacks strict CPU or memory limits.",
                "Define explicit resources.limits.cpu and resources.limits.memory to prevent noisy-neighbor DoS.",
                container=c_name,
            )

        image = (c.get("image") or "").strip()
        if image and "@sha256:" not in image:
            tag_part = image.split("/")[-1]
            if ":" not in tag_part or tag_part.endswith(":latest"):
                _add(
                    "MEDIUM",
                    "ZQ-IMAGE-TAG",
                    BEST_PRACTICE,
                    "Mutable Image Tag",
                    f"Container '{c_name}' in '{pod_name}' uses mutable image '{image}' (:latest or untagged).",
                    "Pin container images to immutable release tags or SHA256 digests.",
                    container=c_name,
                )

    return findings


def infer_deployment_name(pod_name: str) -> str:
    """Strips ReplicaSet and Pod hash suffixes (e.g. payment-api-7b89f5d69-x92kl -> payment-api)."""
    if "-" in pod_name:
        parts = pod_name.split("-")
        if len(parts) >= 3 and len(parts[-1]) == 5 and len(parts[-2]) in [8, 9, 10]:
            return "-".join(parts[:-2])
        if len(parts) >= 2 and (len(parts[-1]) in [5, 6] or parts[-1].isdigit()):
            return "-".join(parts[:-1])
    return pod_name


def validate_k8s_name(name: str | None, field_name: str = "resource_name") -> str:
    """Validates that a Kubernetes resource name conforms to RFC 1123 and blocks flag/argument injection."""
    if not name or not isinstance(name, str):
        raise ValueError(f"{field_name} must be a non-empty string.")
    clean = name.strip()
    if clean.startswith("-"):
        raise ValueError(f"Security Guard: {field_name} '{clean}' cannot begin with a dash or flag argument.")
    if len(clean) > 253:
        raise ValueError(f"{field_name} cannot exceed 253 characters.")
    import re
    if not re.match(r"^[a-z0-9]([-a-z0-9.]*[a-z0-9])?$", clean):
        raise ValueError(f"Security Guard: {field_name} '{clean}' contains invalid characters.")
    return clean


# --------------------------------------------------------------------------- remediation
# kubectl kinds whose pods can be restarted, rolled back and resized as a whole.
_WORKLOAD_KINDS = {"Deployment": "deployment", "StatefulSet": "statefulset", "DaemonSet": "daemonset"}
_FAILING_WAIT_REASONS = {
    "CrashLoopBackOff", "ImagePullBackOff", "ErrImagePull", "InvalidImageName",
    "CreateContainerConfigError", "CreateContainerError", "RunContainerError",
}
_WORKLOAD_ACTIONS = {"restart", "rollback", "scale_memory", "lower_requests"}
_ACTION_ALIASES = {
    "oom_remediate": "scale_memory", "scale_and_restart": "scale_memory", "undo": "rollback",
    "image_pull_fix": "rollback", "stuck_terminating_fix": "clear_finalizers", "purge_finalizers": "clear_finalizers",
    "dns_reload": "coredns_reload", "dns_fix": "coredns_reload", "delete_pod": "delete",
}


def _kubectl(args: list[str], timeout: float = 15, stdin: str | None = None) -> subprocess.CompletedProcess:
    given = {} if stdin is None else {"input": stdin}
    return subprocess.run(["kubectl", *args], capture_output=True, text=True, timeout=timeout, **given)


def _kubectl_change(args: list[str], stdin: str | None = None) -> subprocess.CompletedProcess:
    """Runs a kubectl command that changes the cluster. Not finishing in time is a failed command, not an exception
    (QA-026): the fix or runbook goes on as after any failure (a rollback still runs) and its report still goes out,
    saying the change may have been made."""
    try:
        return _kubectl(args, KUBECTL_CHANGE_TIMEOUT) if stdin is None else _kubectl(args, KUBECTL_CHANGE_TIMEOUT, stdin)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(
            ["kubectl", *args], KUBECTL_TIMED_OUT, "",
            f"kubectl {' '.join(args[:2])} timed out after {KUBECTL_CHANGE_TIMEOUT} s, so the change may or may not have "
            "been made: check the workload before trying again.",
        )


def _kubectl_get(args: list[str], timeout: float = 8) -> dict | None:
    """`kubectl get ... -o json` as a dict, or None when the object doesn't exist or can't be read."""
    try:
        res = _kubectl(["get", *args, "-o", "json"], timeout)
        if res.returncode != 0 or not res.stdout.strip():
            return None
        data = json.loads(res.stdout)
        return data if isinstance(data, dict) else None
    except Exception as exc:
        logger.debug("kubectl get %s failed: %s", " ".join(args), exc)
        return None


def _controller_of(obj: dict | None) -> tuple[str, str] | None:
    for ref in ((obj or {}).get("metadata") or {}).get("ownerReferences") or []:
        if ref.get("controller") and ref.get("kind") and ref.get("name"):
            return str(ref["kind"]), str(ref["name"])
    return None


def resolve_workload(pod: str, ns: str, pod_obj: dict | None = None) -> tuple[str | None, str | None]:
    """kubectl kind and name of the controller that owns `pod`, read from its ownerReferences.

    A Deployment owns its pods through a ReplicaSet. Pods of a Job, or with no controller, have no workload that
    a restart, rollback or resource change could act on: (None, None).
    """
    if pod_obj is None:
        pod_obj = _kubectl_get(["pod", pod, "-n", ns])
    if pod_obj is None:
        # The target is already a workload name, or the pod was replaced since the last report.
        for name in dict.fromkeys([pod, infer_deployment_name(pod)]):
            if _kubectl_get(["deployment", name, "-n", ns]) is not None:
                return "deployment", name
        return None, None
    owner = _controller_of(pod_obj)
    if owner and owner[0] == "ReplicaSet":
        owner = _controller_of(_kubectl_get(["replicaset", owner[1], "-n", ns]))
    if owner and owner[0] in _WORKLOAD_KINDS:
        return _WORKLOAD_KINDS[owner[0]], owner[1]
    return None, None


def pick_crashing_container(pod_obj: dict | None) -> str | None:
    """The container that was OOM-killed, else the one restarting most, else the first one."""
    pod_obj = pod_obj or {}
    statuses = (pod_obj.get("status") or {}).get("containerStatuses") or []
    for cs in statuses:
        for state in ((cs.get("lastState") or {}).get("terminated"), (cs.get("state") or {}).get("terminated")):
            if (state or {}).get("reason") == "OOMKilled":
                return cs.get("name")
    if statuses:
        return max(statuses, key=lambda c: int(c.get("restartCount") or 0)).get("name")
    ctrs = (pod_obj.get("spec") or {}).get("containers") or []
    return ctrs[0].get("name") if ctrs else None


def largest_node_memory_mb(nodes: list[dict] | None = None) -> float | None:
    """The most memory any node can give pods (status.allocatable), or None when the nodes can't be read."""
    if nodes is None:
        nodes = (_kubectl_get(["nodes"]) or {}).get("items")
    return max((_node_gives(n)[1] for n in nodes or []), default=0.0) or None


def memory_facts(pod_obj: dict, container: str | None, largest_node_mb: float | None) -> dict:
    """What the server needs to say which limit a memory fix would set, in MiB: the limit of the container it would raise
    (0: it has none), and the most a node can give. Empty when that isn't known, or when the fix would raise another
    container's limit than that of the reported one."""
    if not container or pick_crashing_container(pod_obj) != container:
        return {}
    spec = pod_obj.get("spec") or {}
    found = next((c for c in spec.get("containers") or [] if c.get("name") == container), None)
    limits = [((part or {}).get("resources") or {}).get("limits") or {} for part in (found, spec)]
    limit = parse_k8s_memory_mb(limits[0].get("memory"))
    if found is None or (not limit and any(of.get("memory") for of in limits)):
        return {}  # unreadable, or the limit of the whole pod
    return {"memory_limit_mb": limit, **({"largest_node_memory_mb": largest_node_mb} if largest_node_mb else {})}


def plan_memory_increase(
    workload: dict | None, container: str | None, target_hint: str | None = None, ceiling_mb: float | None = None
) -> tuple[str | None, str | None, str]:
    """(new limit, container, note) raising the container's live memory limit by 50%, and by at least 256Mi.

    Returns (None, None, reason) when there's no safe increase: the container isn't found, it has no limit to
    raise, or it is already at `ceiling_mb` (the largest node's memory: a pod asking for more can't be scheduled).
    A server hint is used only when it's higher than the computed limit, so the limit never goes down.
    """
    ctrs = ((((workload or {}).get("spec") or {}).get("template") or {}).get("spec") or {}).get("containers") or []
    if container:
        target = next((c for c in ctrs if c.get("name") == container), None)
    else:
        target = ctrs[0] if len(ctrs) == 1 else None
    if target is None:
        return None, None, f"Couldn't find container '{container or '?'}' in the workload, so its memory wasn't changed."
    name = str(target.get("name") or "")
    raw = ((target.get("resources") or {}).get("limits") or {}).get("memory")
    current = parse_k8s_memory_mb(raw) if raw else 0.0
    if current <= 0:
        return None, None, (
            f"Container '{name}' has no memory limit, so there is no limit to raise: it was killed because the node "
            "ran out of memory. Give it a memory request and limit."
        )
    new_mb = int(round(max(current * 1.5, current + 256.0)))
    hint = str(target_hint or "")
    if hint.endswith("Mi"):
        try:
            new_mb = max(new_mb, int(float(hint[:-2])))
        except ValueError:
            pass
    capped = ""
    if ceiling_mb and new_mb > ceiling_mb:
        new_mb = int(ceiling_mb)
        capped = f" (capped at the largest node's {new_mb}Mi of allocatable memory)"
        if new_mb <= current:
            return None, None, (
                f"Container '{name}' already has {raw}, as much memory as the largest node can give a pod, so the "
                "limit wasn't raised. Find what uses the memory, or add a node with more memory."
            )
    return f"{new_mb}Mi", name, f"Memory limit of container '{name}' raised from {raw} to {new_mb}Mi{capped}."


def _exit_label(term: dict) -> str:
    return f"{term.get('reason') or 'exited'} (exit code {term.get('exitCode')})"


def pod_failure(pod_obj: dict, crashed_within: float | None = None) -> str | None:
    """Why a pod is still failing, or None.

    Failing means a container waiting on an error, a container that has exited with an error (between two
    crash-loop restarts the state is `terminated`, not `waiting`), or a container that crashed in the last
    `crashed_within` seconds. Without `crashed_within`, an earlier OOM kill counts.
    """
    pod_name = (pod_obj.get("metadata") or {}).get("name") or "pod"
    for cs in (pod_obj.get("status") or {}).get("containerStatuses") or []:
        label = f"{pod_name}/{cs.get('name')}"
        state = cs.get("state") or {}
        reason = (state.get("waiting") or {}).get("reason")
        if reason in _FAILING_WAIT_REASONS:
            return f"{label}: {reason}"
        term = state.get("terminated") or {}
        if term and term.get("exitCode") not in (0, None):
            return f"{label}: {_exit_label(term)}"
        last = (cs.get("lastState") or {}).get("terminated") or {}
        if not last or int(cs.get("restartCount") or 0) == 0:
            continue
        if crashed_within is None:
            if last.get("reason") == "OOMKilled":
                return f"{label}: OOMKilled again"
        elif last.get("exitCode") not in (0, None) and _seconds_since(last.get("finishedAt")) <= crashed_within:
            return f"{label}: {last.get('reason') or 'crashed'} again (exit code {last.get('exitCode')})"
    return None


def is_on_delete(workload: dict | None) -> bool:
    """True for a StatefulSet or DaemonSet that only replaces a pod when the pod is deleted."""
    return (((workload or {}).get("spec") or {}).get("updateStrategy") or {}).get("type") == "OnDelete"


def _pod_ready(pod_obj: dict) -> bool:
    conditions = (pod_obj.get("status") or {}).get("conditions") or []
    return any(c.get("type") == "Ready" and c.get("status") == "True" for c in conditions)


def _selector(workload: dict | None) -> str:
    labels = (((workload or {}).get("spec") or {}).get("selector") or {}).get("matchLabels") or {}
    return ",".join(f"{k}={v}" for k, v in sorted(labels.items()))


def _replacement(pods: list[dict], old: dict) -> dict | None:
    """The pod that took over from `old`: the same name (StatefulSet) or the same node (DaemonSet), a new uid."""
    old_meta, old_node = old.get("metadata") or {}, (old.get("spec") or {}).get("nodeName")
    for p in pods:
        meta = p.get("metadata") or {}
        if meta.get("deletionTimestamp") or meta.get("uid") == old_meta.get("uid"):
            continue
        if meta.get("name") == old_meta.get("name") or (old_node and (p.get("spec") or {}).get("nodeName") == old_node):
            return p
    return None


def _wait_replaced(kind: str, name: str, ns: str, old: dict, timeout: int) -> tuple[dict | None, str]:
    """(replacement pod, why not) once the deleted pod `old` has been replaced by a ready pod."""
    selector = _selector(_kubectl_get([kind, name, "-n", ns]))
    if not selector:
        return None, "Couldn't find the workload's pods to wait for the replacement."
    deadline = time.monotonic() + timeout
    while True:
        new = _replacement((_kubectl_get(["pods", "-n", ns, "-l", selector]) or {}).get("items") or [], old)
        if new is not None and _pod_ready(new):
            return new, ""
        if time.monotonic() >= deadline:
            return None, f"The replacement for pod {(old.get('metadata') or {}).get('name')} didn't become ready within {timeout}s."
        time.sleep(3)


def verify_workload(
    kind: str, name: str, ns: str, timeout: int, replaced: dict | None = None
) -> tuple[bool, bool, str]:
    """(rolled_out, healthy, details) after a change to kind/name.

    The rollout must finish (new pods ready), and after a short wait none of the workload's pods may be failing:
    a pod that becomes ready and then crashes or is OOM-killed again means the fix didn't work. A container with no
    readiness probe counts as ready the moment it starts, so a finished rollout alone proves little.
    With `replaced` (the deleted pod of an OnDelete workload, which has no rollout) it waits for that pod's
    replacement and checks only it: the workload's other pods still run the old template.
    """
    started = time.monotonic()
    if replaced is not None:
        new, why = _wait_replaced(kind, name, ns, replaced, timeout)
        if new is None:
            return False, False, why
    else:
        try:
            res = _kubectl(["rollout", "status", f"{kind}/{name}", "-n", ns, f"--timeout={timeout}s"], timeout=timeout + 10)
        except Exception as exc:
            return False, False, f"Couldn't check the rollout: {exc}"
        if res.returncode != 0:
            return False, False, f"The new pods didn't become ready within {timeout}s: {(res.stderr or res.stdout).strip().rstrip('.')}."
    settle = int(os.getenv("VERIFY_SETTLE_SECONDS", "15"))
    if settle > 0:
        time.sleep(settle)
    selector = _selector(_kubectl_get([kind, name, "-n", ns]))
    listing = _kubectl_get(["pods", "-n", ns, "-l", selector]) if selector else None
    if listing is None:
        return True, False, "The rollout finished, but the new pods couldn't be checked."
    pods = [p for p in listing.get("items") or [] if not (p.get("metadata") or {}).get("deletionTimestamp")]
    if replaced is not None:
        pods = [p for p in [_replacement(pods, replaced)] if p]
        if not pods:
            return True, False, "The replacement pod was gone before it could be checked."
    # Crashes since the change (plus a margin for clock skew between the agent and the node) count; older ones
    # on pods the change didn't replace don't.
    since_change = time.monotonic() - started + 30
    failing = [f for f in (pod_failure(p, since_change) for p in pods) if f]
    if failing:
        return True, False, f"The rollout finished, but pods still fail: {'; '.join(failing[:3])}."
    return True, True, f"{len(pods)} pod(s) of {kind}/{name} are running without the error."


def _wait_pod_gone(pod: str, ns: str, timeout: int = 30) -> tuple[bool, str]:
    deadline = time.monotonic() + timeout
    while True:
        try:
            res = _kubectl(["get", "pod", pod, "-n", ns, "-o", "name"], timeout=8)
            if res.returncode != 0 and "notfound" in (res.stderr or "").lower().replace(" ", ""):
                return True, f"Pod {pod} finished deleting."
        except Exception as exc:
            logger.debug("Pod check failed: %s", exc)
        if time.monotonic() >= deadline:
            return False, f"Pod {pod} still exists {timeout}s after its finalizers were cleared."
        time.sleep(2)


# --- Running a failed job again, making a volume bigger (agent 1.20.0) -------------------------------------------------
# Neither can be taken back, so the server only sends them once somebody approved them, and everything is checked again
# here, against the cluster as it is now. `pod_name` is the name the problem was reported under.
_NAMED_ACTIONS = frozenset({"rerun_job", "grow_volume"})
# How long a fix waits for its result. The server calls a fix unconfirmed 10 minutes after it sent it.
JOB_VERIFY_TIMEOUT = 300
VOLUME_VERIFY_TIMEOUT = 300
# Kubernetes sets these on each job and its pods; a copy with them would belong to the first job.
_JOB_LABELS = {"controller-uid", "job-name", "batch.kubernetes.io/controller-uid", "batch.kubernetes.io/job-name"}
# What Helm, Argo CD and Flux find their own objects by. They'd delete a copy that has them, as it isn't in their source.
_TOOL_LABELS = re.compile(r"app\.kubernetes\.io/(managed-by|instance)|helm\.sh/.*|([a-z0-9-]+\.)*(argoproj\.io|fluxcd\.io)/.*")
_NOT_RUN_AGAIN = {
    "running": "It is running again already.",
    "still_trying": "Kubernetes still tries it again by itself.",
    "helm_hook": "It belongs to a Helm release, which runs it at an install or upgrade.",
    "argo_hook": "It belongs to an Argo CD sync, which runs it.",
    "controlled": "Another program in the cluster manages it.",
    "special": "It chooses its pods itself or isn't run by Kubernetes, so a copy could disturb it.",
    "same_name": "A job and a CronJob both have this name.",
    "suspended": "Its CronJob is suspended: somebody switched it off.",
}


def rerun_name(title: str, action_id: str) -> str:
    """The name of the job this fix starts. Always the same one for the same fix, so Kubernetes refuses to start it twice.
    Short enough for the names of its pods."""
    base = re.sub(r"-rerun-[0-9a-f]{8}$", "", title)[:40].rstrip("-.")
    return f"{base}-rerun-{hashlib.sha256(action_id.encode('utf-8')).hexdigest()[:8]}"


def job_copy(item: dict, name: str, title: str) -> dict:
    """A new job that does what the failed one did: its spec without what Kubernetes filled in for that run."""
    spec = json.loads(json.dumps(item.get("spec") or {}))
    for filled_in in ("selector", "manualSelector"):
        spec.pop(filled_in, None)
    pod_meta = (spec.get("template") or {}).get("metadata") or {}
    if pod_meta.get("labels"):
        pod_meta["labels"] = {k: v for k, v in pod_meta["labels"].items() if k not in _JOB_LABELS}
    meta = item.get("metadata") or {}
    labels = {k: v for k, v in (meta.get("labels") or {}).items() if k not in _JOB_LABELS and not _TOOL_LABELS.fullmatch(k)}
    return {
        "apiVersion": "batch/v1", "kind": "Job",
        "metadata": {"name": name, "namespace": meta.get("namespace"), "labels": labels, "annotations": {RERUN_OF_ANNOTATION: title}},
        "spec": spec,
    }


def prepare_rerun(title: str, ns: str, action_id: str) -> tuple[dict | None, str]:
    """(the change, "") to run the failed job or CronJob `title` again, or (None, why it isn't run)."""
    listing = _kubectl_get(["jobs,cronjobs", "-n", ns], timeout=KUBECTL_LIST_TIMEOUT)
    if listing is None:
        return None, f"The agent couldn't read the jobs in namespace {ns}."
    items = listing.get("items") or []
    cron = next((i for i in items if i.get("kind") == "CronJob" and (i.get("metadata") or {}).get("name") == title), None)
    scheduled, suspended = cron is not None, bool(((cron or {}).get("spec") or {}).get("suspend"))
    found = [(_slim_job(i), i) for i in items if i.get("kind") == "Job" and not (i.get("metadata") or {}).get("deletionTimestamp")]
    alone = [(j, i) for j, i in found if not j["cron"] and job_title(j) == title]
    runs = [(j, i) for j, i in found if j["cron"] == title] if scheduled else alone
    if not scheduled and not runs:
        return None, f"There is no job or CronJob {title} in namespace {ns} any more."
    ended = sorted((r for r in runs if r[0]["result"]), key=lambda r: r[0]["created"], reverse=True)
    if ended and ended[0][0]["result"] != "failed":
        return None, "Its last run worked, so there is nothing to run again."
    last = ended[0][0] if ended else runs[0][0] if runs else None
    if last:
        why = rerun_state(last, [j for j, _item in runs], same_name=scheduled and bool(alone), suspended=suspended)
        if why != "ok":
            return None, _NOT_RUN_AGAIN[why]
    elif suspended:
        return None, _NOT_RUN_AGAIN["suspended"]
    new = rerun_name(title, action_id)
    if scheduled:
        args, stdin = ["create", "job", new, f"--from=cronjob/{title}", "-n", ns], None
        shown = " ".join(args)
    else:
        args, stdin = ["create", "-f", "-", "-n", ns], json.dumps(job_copy(ended[0][1], new, title))
        shown = f"create -n {ns} -f <a copy of job {last['name']} with the name {new}>"
    return {
        "target": f"{'cronjob' if scheduled else 'job'}/{title}", "args": args, "stdin": stdin, "shown": shown,
        "verify": lambda: verify_rerun(new, ns, title if scheduled else ""),
    }, ""


def verify_rerun(name: str, ns: str, cron: str = "") -> tuple[bool, bool, str]:
    """(didn't fail, worked, what happened) once the job `name` ended, or JOB_VERIFY_TIMEOUT passed."""
    timeout = _whole_number_from_env("JOB_VERIFY_TIMEOUT", JOB_VERIFY_TIMEOUT, 10, 480)
    deadline = time.monotonic() + timeout
    unread, created = 0, ""
    while True:
        item = _kubectl_get(["job", name, "-n", ns])
        unread = 0 if item else unread + 1
        job = _slim_job(item) if item else None
        created = job["created"] if job else created
        if job and job["result"] == "complete":
            # A report that the agent put together before this still shows the job as failed.
            time.sleep(int(os.getenv("VERIFY_SETTLE_SECONDS", "15")))
            return True, True, f"The new run, job {name}, worked."
        if job and job["result"] == "failed":
            pods = (_kubectl_get(["pods", "-n", ns, "-l", f"job-name={name}"]) or {}).get("items") or []
            return False, False, f"The new run failed too. {_job_message({**job, 'cron': '', 'rerun_of': ''}, 1, _attempt_of(job, pods)[2])} Its log says why: kubectl logs job/{name} -n {ns}"
        if unread >= 3:  # deleted as soon as it ended, when the job or its CronJob is set up like that
            last_success = ((_kubectl_get(["cronjob", cron, "-n", ns]) or {}).get("status") or {}).get("lastSuccessfulTime") if cron else None
            if created and str(last_success or "") > created:
                return True, True, f"The new run, job {name}, worked."
            return True, False, f"The new run, job {name}, was deleted before the agent saw how it ended."
        if time.monotonic() >= deadline:
            return True, False, f"The new run, job {name}, still runs after {timeout // 60} minutes. The incident closes by itself when it works."
        time.sleep(5)


def _claim_sizes(claim: dict | None) -> tuple[str, str]:
    """(the size a storage claim has, the size it asks for)."""
    asked = ((((claim or {}).get("spec") or {}).get("resources") or {}).get("requests") or {}).get("storage")
    return str((((claim or {}).get("status") or {}).get("capacity") or {}).get("storage") or ""), str(asked or "")


def prepare_growth(name: str, ns: str, size: str) -> tuple[dict | None, str]:
    """(the change, "") to make the volume of the storage claim `name` as big as was approved, or (None, why not)."""
    if not re.fullmatch(r"[1-9][0-9]{0,6}Gi", size):
        return None, "The fix names no size for the volume."
    claim = _kubectl_get(["persistentvolumeclaim", name, "-n", ns])
    if claim is None:
        return None, f"The agent couldn't read the storage claim {name} in namespace {ns}. It may have been deleted."
    has, asked = _claim_sizes(claim)
    has_mb, asked_mb, new_mb = (parse_k8s_memory_mb(s) for s in (has, asked, size))
    if has_mb <= 0 or (claim.get("metadata") or {}).get("deletionTimestamp"):
        return None, f"The storage claim {name} has no volume that could be made bigger."
    if new_mb <= has_mb:
        return None, f"The volume already has {has}."
    if asked_mb > has_mb:
        return None, f"The volume is being made bigger already, from {has} to {asked}."
    # The server suggests half as much again, at least 1 GiB more. A bigger step costs money and can't be taken back.
    if new_mb > max(2 * has_mb, has_mb + 2048):
        return None, f"From {has} to {size} is more than this agent makes a volume bigger in one step."
    patch = json.dumps({"spec": {"resources": {"requests": {"storage": size}}}}, separators=(",", ":"))
    args = ["patch", "persistentvolumeclaim", name, "-n", ns, "--type=merge", "-p", patch]
    # A file system is a little smaller than its volume, so one larger than the volume was has grown.
    before = (_VOLUMES["usage"].get((ns, name)) or {}).get("size") or has_mb * 1024 ** 2
    return {
        "target": f"persistentvolumeclaim/{name}", "args": args, "stdin": None, "shown": " ".join(args),
        "verify": lambda: verify_growth(name, ns, new_mb, before),
    }, ""


def verify_growth(name: str, ns: str, new_mb: float, before: float) -> tuple[bool, bool, str]:
    """(True, whether it helped, what happened): the volume has the new size, and the node measured that it has room again.

    The scans keep measuring meanwhile: only new figures count, as the old ones would still say it is full."""
    timeout = _whole_number_from_env("VOLUME_VERIFY_TIMEOUT", VOLUME_VERIFY_TIMEOUT, 10, 480)
    limit = _whole_number_from_env("VOLUME_FULL_PERCENT", VOLUME_FULL_PERCENT, 50, 99)
    deadline = time.monotonic() + timeout
    while True:
        claim = _kubectl_get(["persistentvolumeclaim", name, "-n", ns])
        has, _asked = _claim_sizes(claim)
        grown = parse_k8s_memory_mb(has) >= new_mb
        now = _VOLUMES["usage"].get((ns, name)) or {}
        if grown and now.get("size", 0) > before:
            percent = max(now["space"], now["files"] or 0)
            return True, percent < limit - _VOLUME_CLEAR_MARGIN, f"The volume has {has} now and is {percent}% full."
        if time.monotonic() >= deadline:
            break
        time.sleep(5)
    if grown:
        return True, False, f"The volume has {has} now, but its node hasn't measured it yet. The incident closes by itself when it has room again."
    waiting = [c for c in ((claim or {}).get("status") or {}).get("conditions") or [] if c.get("type") == "FileSystemResizePending"]
    if waiting:
        return True, False, "The disk is bigger, but this storage makes the file system bigger only when the pod that uses it starts again. Restart that pod."
    events = [e for e in fetch_pod_events(name, ns, limit=4) if "Warning" in e]
    said = f" Kubernetes says: {events[-1]}" if events else ""
    return True, False, f"The storage hasn't made the volume bigger after {timeout // 60} minutes.{said} kubectl describe pvc {name} -n {ns} shows what it waits for."


def prepare_named_change(action: str, task: dict, name: str, ns: str) -> tuple[dict | None, str]:
    if action == "rerun_job":
        return prepare_rerun(name, ns, str(task.get("action_id") or ""))
    return prepare_growth(name, ns, str(task.get("target_size") or ""))


# --- Ed25519 signature check (RFC 8032), standard library only ---------------------------------------------------
# The agent has no third-party packages, so it checks the server's Ed25519 signatures itself. It only verifies
# public signatures and holds no secret, so constant-time arithmetic isn't needed. Same check as OpenSSL: the
# public key must decode, S must be below the group order, and [S]B - [k]A must encode to exactly R.
_ED_P = 2**255 - 19
_ED_L = 2**252 + 27742317777372353535851937790883648493
_ED_D = -121665 * pow(121666, _ED_P - 2, _ED_P) % _ED_P
_ED_SQRT_M1 = pow(2, (_ED_P - 1) // 4, _ED_P)


def _ed_add(p1: tuple, p2: tuple) -> tuple:
    x1, y1, z1, t1 = p1
    x2, y2, z2, t2 = p2
    a = (y1 - x1) * (y2 - x2) % _ED_P
    b = (y1 + x1) * (y2 + x2) % _ED_P
    c = 2 * t1 * t2 * _ED_D % _ED_P
    d = 2 * z1 * z2 % _ED_P
    e, f, g, h = b - a, d - c, d + c, b + a
    return (e * f % _ED_P, g * h % _ED_P, f * g % _ED_P, e * h % _ED_P)


def _ed_mul(scalar: int, point: tuple) -> tuple:
    result = (0, 1, 1, 0)
    while scalar > 0:
        if scalar & 1:
            result = _ed_add(result, point)
        point = _ed_add(point, point)
        scalar >>= 1
    return result


def _ed_recover_x(y: int, sign: int) -> int | None:
    if y >= _ED_P:
        return None
    x2 = (y * y - 1) * pow(_ED_D * y * y + 1, _ED_P - 2, _ED_P) % _ED_P
    if x2 == 0:
        return None if sign else 0
    x = pow(x2, (_ED_P + 3) // 8, _ED_P)
    if (x * x - x2) % _ED_P != 0:
        x = x * _ED_SQRT_M1 % _ED_P
    if (x * x - x2) % _ED_P != 0:
        return None
    if (x & 1) != sign:
        x = _ED_P - x
    return x


def _ed_decode(data: bytes) -> tuple | None:
    if len(data) != 32:
        return None
    y = int.from_bytes(data, "little")
    sign = y >> 255
    y &= (1 << 255) - 1
    x = _ed_recover_x(y, sign)
    if x is None:
        return None
    return (x, y, 1, x * y % _ED_P)


def _ed_encode(point: tuple) -> bytes:
    x, y, z, _ = point
    z_inv = pow(z, _ED_P - 2, _ED_P)
    x, y = x * z_inv % _ED_P, y * z_inv % _ED_P
    return (y | ((x & 1) << 255)).to_bytes(32, "little")


_ED_BASE_Y = 4 * pow(5, _ED_P - 2, _ED_P) % _ED_P
_ED_BASE_X = _ed_recover_x(_ED_BASE_Y, 0)
_ED_BASE = (_ED_BASE_X, _ED_BASE_Y, 1, _ED_BASE_X * _ED_BASE_Y % _ED_P)


def ed25519_verify(public_key: bytes, message: bytes, signature: bytes) -> bool:
    """True when `signature` is a valid Ed25519 signature of `message` by `public_key` (raw 32 and 64 bytes)."""
    if len(public_key) != 32 or len(signature) != 64:
        return False
    a_point = _ed_decode(public_key)
    if a_point is None:
        return False
    r_bytes = signature[:32]
    s = int.from_bytes(signature[32:], "little")
    if s >= _ED_L:
        return False
    k = int.from_bytes(hashlib.sha512(r_bytes + public_key + message).digest(), "little") % _ED_L
    ka = _ed_mul(k, a_point)
    neg_ka = (_ED_P - ka[0], ka[1], ka[2], _ED_P - ka[3])
    return hmac.compare_digest(_ed_encode(_ed_add(_ed_mul(s, _ED_BASE), neg_ka)), r_bytes)


# Must match app.core.action_signing.action_message on the server. A dry run is signed under its own prefix, so its
# signature never passes the check for a fix (and a fix's never passes the check for a dry run).
ED25519_MESSAGE_PREFIX = b"zelqora-action-v1\n"
ED25519_DRY_RUN_PREFIX = b"zelqora-dry-run-v1\n"
# A runbook and its dry run (1.11.0): their messages also cover every step.
ED25519_RUNBOOK_PREFIX = b"zelqora-runbook-v1\n"
ED25519_RUNBOOK_DRY_RUN_PREFIX = b"zelqora-runbook-dry-run-v1\n"
# How far the agent's clock may be ahead of the server's before a fix that just expired is still accepted.
ED25519_CLOCK_SKEW_SECONDS = 300


def ed25519_action_message(task: dict, token_hash: str, prefix: bytes = ED25519_MESSAGE_PREFIX) -> bytes:
    """The bytes the server signed for this fix (or dry run, with ED25519_DRY_RUN_PREFIX). Defaults are the values the
    agent acts on when a field is missing."""
    body = {
        "action_id": str(task.get("action_id") or ""),
        "action_type": str(task.get("action_type") or "restart"),
        "cluster_id": str(task.get("cluster_id") or ""),
        "expires_at": int(task.get("expires_at")),
        "key_id": str(task.get("key_id") or ""),
        "namespace": str(task.get("namespace") or "default"),
        "pod_name": str(task.get("pod_name") or ""),
        "target_memory_limit": str(task.get("target_memory_limit") or ""),
        "token_hash": token_hash,
    }
    if task.get("rollback_to"):  # 1.16.0
        body["rollback_to"] = str(task["rollback_to"])
    if task.get("target_size"):  # 1.20.0
        body["target_size"] = str(task["target_size"])
    if prefix in (ED25519_RUNBOOK_PREFIX, ED25519_RUNBOOK_DRY_RUN_PREFIX):
        body["steps"] = list(task.get("runbook_steps") or [])
    return prefix + json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def load_action_public_keys(raw: str | None = None) -> dict[str, bytes]:
    """The server's public keys from ACTION_SIGNING_PUBLIC_KEYS (base64, comma separated), by key id.

    Raises ValueError for a key that isn't a base64 32-byte Ed25519 public key, so a typo stops the agent instead of
    silently falling back to the weaker HMAC check.
    """
    text = os.getenv("ACTION_SIGNING_PUBLIC_KEYS", "") if raw is None else raw
    keys: dict[str, bytes] = {}
    for item in (part.strip() for part in text.split(",")):
        if not item:
            continue
        try:
            key = base64.b64decode(item, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError(f"ACTION_SIGNING_PUBLIC_KEYS: {item[:12]}... is not valid base64") from exc
        if len(key) != 32 or _ed_decode(key) is None:
            raise ValueError(f"ACTION_SIGNING_PUBLIC_KEYS: {item[:12]}... is not an Ed25519 public key")
        keys[hashlib.sha256(key).hexdigest()[:16]] = key
    return keys


REPLAYED_ACTION = "the fix was already received once"
NO_PUBLIC_KEY = (
    "this agent has no server public key (ACTION_SIGNING_PUBLIC_KEYS, chart value actionSigningPublicKey), "
    "so it runs no fixes"
)
# Fixes this agent already accepted, by action id, until their signature expires: a captured fix can't be replayed.
_SEEN_ACTIONS: dict[str, int] = {}
_SEEN_LOCK = threading.Lock()


def _signature_refusal(
    task: dict, token: str, public_keys: dict[str, bytes], prefix: bytes, now: float | None = None
) -> str | None:
    """None when `task` carries a valid, unexpired Ed25519 signature under `prefix` for this cluster; else the reason."""
    if not public_keys:
        return NO_PUBLIC_KEY
    if not token or not token.strip():
        return "the agent has no cluster token"
    key = public_keys.get(str(task.get("key_id") or ""))
    if key is None:
        return "the fix is not signed with a key this agent trusts (ACTION_SIGNING_PUBLIC_KEYS)"
    try:
        expires_at = int(task.get("expires_at"))
        signature = base64.b64decode(str(task.get("signature_ed25519") or ""), validate=True)
    except (TypeError, ValueError, binascii.Error):
        return "the fix has no valid Ed25519 signature"
    if len(signature) != 64:
        return "the fix has no valid Ed25519 signature"
    token_hash = hashlib.sha256(token.strip().encode("utf-8")).hexdigest()
    if not ed25519_verify(key, ed25519_action_message(task, token_hash, prefix), signature):
        return "the Ed25519 signature does not match the fix"
    current = int(now if now is not None else time.time())
    if current > expires_at + ED25519_CLOCK_SKEW_SECONDS:
        return "the fix's signature has expired"
    return None


def verify_action_ed25519(
    task: dict, token: str, public_keys: dict[str, bytes], now: float | None = None, prefix: bytes = ED25519_MESSAGE_PREFIX
) -> str | None:
    """None when the fix (or, with ED25519_RUNBOOK_PREFIX, the runbook) carries a valid, unexpired, unused Ed25519
    signature for this cluster; else the reason."""
    refusal = _signature_refusal(task, token, public_keys, prefix, now)
    if refusal:
        return refusal
    current = int(now if now is not None else time.time())
    expires_at = int(task.get("expires_at"))
    act_id = str(task.get("action_id") or "")
    with _SEEN_LOCK:
        for seen_id, seen_expiry in list(_SEEN_ACTIONS.items()):
            if current > seen_expiry + ED25519_CLOCK_SKEW_SECONDS:
                del _SEEN_ACTIONS[seen_id]
        if act_id in _SEEN_ACTIONS:
            return REPLAYED_ACTION
        _SEEN_ACTIONS[act_id] = expires_at
    return None


# Waits before each resend of a result report. The server ignores a report it already recorded, so resending
# after a lost answer is safe; without the report a verified fix shows as unconfirmed after 10 minutes.
ACK_RETRY_DELAYS = (2, 5, 15)


def _post_remediation_ack(target_push_url: str | None, ack_payload: dict, token: str) -> bool:
    """Sends the result of a fix to the server, resending on network errors and server errors. True when sent."""
    return _post_agent_report(target_push_url, "remediation-ack", ack_payload, token, "action")


# The parts of a fix's or dry run's report that quote kubectl or a pod's error, which can name a secret.
_REPORT_TEXTS = ("details", "verification_details", "stdout", "stderr")


def _post_agent_report(target_push_url: str | None, endpoint: str, payload: dict, token: str, what: str) -> bool:
    """POSTs a report to /api/v1/telemetry/<endpoint>, resending on network errors and server errors. True when sent."""
    if not target_push_url:
        return False
    payload = _mask_fields(dict(payload), _REPORT_TEXTS)
    ack_url = target_push_url.replace("/api/v1/telemetry/push", f"/api/v1/telemetry/{endpoint}")
    body = json.dumps(payload).encode("utf-8")
    error = ""
    for attempt, delay in enumerate((0, *ACK_RETRY_DELAYS)):
        if delay:
            time.sleep(delay)
        req = urllib.request.Request(
            ack_url,
            data=body,
            headers={
                "Content-Type": "application/json",
                "X-Zelqora-Agent-Token": token,
                "User-Agent": "ZelqoraAgent/1.0",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=6):
                return True
        except urllib.error.HTTPError as exc:
            error = describe_push_error(exc)
            # The server refused this report (bad token, wrong cluster, invalid name): sending it again won't help.
            if 400 <= exc.code < 500 and exc.code not in (408, 429):
                break
        except Exception as exc:
            error = str(exc)
    logger.warning(
        "Could not report the result of %s %s to the server (%s); it will show as unconfirmed.",
        what,
        payload.get("action_id"),
        error,
    )
    return False


def rollback_revision(task: dict) -> str:
    """The Deployment revision the server chose for a rollback; "" when it chose none. ValueError when it isn't one."""
    revision = str(task.get("rollback_to") or "")
    if revision and not re.fullmatch(r"[1-9][0-9]{0,8}", revision):
        raise ValueError(f"'{revision[:20]}' is not a revision number")
    return revision


def rollback_args(kind: str, name: str, ns: str, workload: dict | None, rollback_to: str = "") -> tuple[list[str] | None, str]:
    """(kubectl arguments, note) for a rollback; no arguments when there is no other version to go back to.

    `kubectl rollout undo` alone goes one revision back. After a restart that is the same version again, so a
    Deployment goes back to the newest kept revision that runs another version, unless the server chose one.
    """
    undo = ["rollout", "undo", f"{kind}/{name}", "-n", ns]
    if kind != "deployment":
        return undo, ""
    if not rollback_to:
        versions = deployment_versions(workload, ns)
        if not versions:
            return undo, ""
        current = workload_version(((workload or {}).get("spec") or {}).get("template"))
        rollback_to = next((v["revision"] for v in versions if v["version"] != current), "")
        if not rollback_to:
            return None, f"Kubernetes keeps no other version of {kind}/{name} to go back to. Nothing was changed."
    return [*undo, f"--to-revision={rollback_to}"], f"Went back to revision {rollback_to}."


def apply_workload_change(
    action: str,
    kind: str,
    name: str,
    ns: str,
    pod: str,
    pod_obj: dict | None,
    memory_hint: str | None,
    run,
    add,
    rollout_timeout: int,
    rollback_to: str = "",
    lower_to: str = "",
) -> tuple[bool, bool, bool, bool]:
    """Makes one change to kind/name and verifies it: (exec_ok, rolled_out, verified, rolled_back).

    `action` is restart, rollback, scale_memory, lower_requests or delete (pod `pod`). The caller holds the workload's
    lock; `run` runs and records one kubectl command, `add` adds a note to the report. A fix runs one change, a runbook
    one per step: both verify it the same way, and undo a change of the settings or a restart whose new pods never get
    ready. `rollback_to` is the Deployment revision a rollback goes to (see rollback_args), `lower_to` the requests that
    were approved (see lower_requests_args).
    """
    exec_ok = verified = rolled_back = False
    rolled_out = True
    workload = _kubectl_get([kind, name, "-n", ns])
    # An OnDelete StatefulSet/DaemonSet applies a template change only to pods created afterwards:
    # the failing pod is replaced so the fix reaches it (the other pods keep running as they are).
    on_delete = action != "delete" and is_on_delete(workload)
    if action == "delete":
        exec_ok = run(["delete", "pod", pod, "-n", ns, "--wait=false"])
    elif action == "scale_memory":
        limit, container, note = plan_memory_increase(
            workload, pick_crashing_container(pod_obj), memory_hint, largest_node_memory_mb()
        )
        add(note)
        if limit and container:
            # Changing the pod template starts a rolling update by itself.
            exec_ok = run(["set", "resources", f"{kind}/{name}", "-n", ns, "-c", container, f"--limits=memory={limit}"])
    elif action == "lower_requests":
        args, note = lower_requests_args(kind, name, ns, workload, pod_obj, lower_to)
        exec_ok = bool(args) and run(args)
        if exec_ok or not args:
            add(note)
    elif action == "restart":
        exec_ok = run(["rollout", "restart", f"{kind}/{name}", "-n", ns])
    else:
        args, note = rollback_args(kind, name, ns, workload, rollback_to)
        exec_ok = bool(args) and run(args)
        if note and (exec_ok or not args):
            add(note)

    replaced = None
    by_hand = on_delete or must_replace_waiting_pod(action, kind, pod_obj)
    old_pod = pod_obj or {"metadata": {"name": pod}}
    if exec_ok and by_hand:
        exec_ok = run(["delete", "pod", pod, "-n", ns, "--wait=false"])
        if on_delete:
            replaced = old_pod
            add(f"{kind}/{name} uses the OnDelete update strategy, so pod {pod} was replaced to apply the change.")
    if exec_ok:
        rolled_out, verified, check = verify_workload(kind, name, ns, rollout_timeout, replaced)
        add(check)
        if not rolled_out and action in ("restart", "scale_memory", "lower_requests"):
            rolled_back = run(["rollout", "undo", f"{kind}/{name}", "-n", ns])
            if rolled_back and by_hand:
                # The replacement runs the changed template: replace it again to get the old one back.
                listing = _kubectl_get(["pods", "-n", ns, "-l", _selector(workload)]) or {}
                again = _replacement(listing.get("items") or [], old_pod)
                rolled_back = bool(again) and run(
                    ["delete", "pod", again["metadata"]["name"], "-n", ns, "--wait=false"]
                )
            add("Rolled back to the previous version." if rolled_back else "Rolling back failed too.")
    return exec_ok, rolled_out, verified, rolled_back


def execute_and_verify_remediation(
    task: dict,
    cluster_name: str,
    target_push_url: str | None = None,
    token: str = "",
    cluster_id: str | None = None,
) -> dict:
    """Executes a remote self-healing kubectl task, verifies pod state, and sends remediation-ack callback."""
    act_id = task.get("action_id")
    act_type = task.get("action_type", "restart")
    pod = task.get("pod_name", "")
    ns = task.get("namespace", "default")
    resolved_cluster_id = (str(cluster_id or task.get("cluster_id") or "")).strip() or None

    # Every fix needs the server's Ed25519 signature, made for this cluster: a copy of the server's database can't
    # produce one.
    refusal = verify_action_ed25519(task, token, load_action_public_keys())
    if refusal:
        logger.error(f"[SECURITY] Remediation action '{act_id}' rejected: {refusal}.")
        ack_payload = {
            "action_id": act_id,
            "cluster_id": resolved_cluster_id,
            "cluster_name": cluster_name,
            "pod_name": str(pod),
            "namespace": str(ns),
            "action_type": act_type,
            "status": "FAILED",
            "verified": False,
            "stderr": f"Security Guard: {refusal}.",
        }
        # A replayed copy reports nothing: its result would overwrite the result of the real fix.
        if refusal != REPLAYED_ACTION:
            _post_remediation_ack(target_push_url, ack_payload, token)
        return ack_payload

    # Strict parameter sanitization and flag injection defense
    try:
        pod = validate_k8s_name(pod, "pod_name")
        ns = validate_k8s_name(ns, "namespace")
        rollback_to = rollback_revision(task)
    except ValueError as ve:
        logger.error(f"[SECURITY] Remediation target blocked by RFC 1123 validator: {ve}")
        ack_payload = {
            "action_id": act_id,
            "cluster_id": resolved_cluster_id,
            "cluster_name": cluster_name,
            "pod_name": str(pod),
            "namespace": str(ns),
            "action_type": act_type,
            "status": "FAILED",
            "verified": False,
            "stderr": f"Security Guard: {ve}",
        }
        _post_remediation_ack(target_push_url, ack_payload, token)
        return ack_payload

    action = _ACTION_ALIASES.get(act_type, act_type)
    rollout_timeout = int(os.getenv("ROLLOUT_VERIFY_TIMEOUT", "120"))
    commands: list[str] = []
    out: list[str] = []
    err: list[str] = []
    exec_ok = False
    verified = False
    rolled_back = False
    rolled_out = True  # stays True for actions that don't roll pods out
    details: str | None = None

    def run(args: list[str], stdin: str | None = None, shown: str = "") -> bool:
        commands.append("kubectl " + (shown or " ".join(args)))
        res = _kubectl_change(args) if stdin is None else _kubectl_change(args, stdin)
        if res.stdout.strip():
            out.append(res.stdout.strip())
        if res.stderr.strip():
            err.append(res.stderr.strip())
            if res.returncode == KUBECTL_TIMED_OUT:
                add(res.stderr.strip())
            elif res.returncode != 0 and "forbidden" in res.stderr.lower():
                note = forbidden_note(ns if "kube-system" not in args else "kube-system")
                if note not in (details or ""):
                    add(note)
        return res.returncode == 0

    def add(note: str) -> None:
        nonlocal details
        details = f"{details} {note}".strip() if details else note

    # Each action runs exactly what was approved. If it can't run, the report says why and nothing else is tried:
    # deleting the pod instead would hide the failure without fixing the cause.
    try:
        if action in _WORKLOAD_ACTIONS or action == "delete":
            pod_obj = _kubectl_get(["pod", pod, "-n", ns])
            kind, name = resolve_workload(pod, ns, pod_obj)
            if not kind:
                add(
                    f"Pod {pod} isn't managed by a Deployment, StatefulSet or DaemonSet, so there is nothing to "
                    f"{'replace it' if action == 'delete' else action.replace('_', ' ')}. Nothing was changed."
                )
            else:
                # One change at a time per workload: a rollback undoing a failed rollout must not revert another
                # fix's change, and a second memory raise must start from the first one's result.
                with _workload_lock(f"{ns}/{kind}/{name}"):
                    exec_ok, rolled_out, verified, rolled_back = apply_workload_change(
                        action, kind, name, ns, pod, pod_obj, task.get("target_memory_limit"), run, add, rollout_timeout,
                        rollback_to, str(task.get("target_size") or ""),
                    )
        elif action == "clear_finalizers":
            exec_ok = run(["patch", "pod", pod, "-n", ns, "--type=merge", "-p", '{"metadata":{"finalizers":null}}'])
            if exec_ok:
                verified, check = _wait_pod_gone(pod, ns)
                add(check)
        elif action == "coredns_reload":
            exec_ok = run(["rollout", "restart", "deployment/coredns", "-n", "kube-system"])
            if exec_ok:
                rolled_out, verified, check = verify_workload("deployment", "coredns", "kube-system", rollout_timeout)
                add(check)
        elif action in _NAMED_ACTIONS:
            with _workload_lock(f"{ns}/{action}/{pod}"):
                change, refusal = prepare_named_change(action, task, pod, ns)
                if change is None:
                    add(f"{refusal} Nothing was changed.")
                else:
                    exec_ok = run(change["args"], change["stdin"], change["shown"])
                    if exec_ok:
                        rolled_out, verified, check = change["verify"]()
                        add(check)
        else:
            add(f"Unknown action '{act_type}'. Nothing was changed.")
    except Exception as ex:
        err.append(str(ex))
        exec_ok = False
        verified = False

    status = "COMPLETED" if exec_ok and rolled_out and not rolled_back else "FAILED"
    ack_payload = {
        "action_id": act_id,
        "cluster_id": resolved_cluster_id,
        "cluster_name": cluster_name,
        "pod_name": pod,
        "namespace": ns,
        "action_type": act_type,
        "status": status,
        "verified": bool(verified and status == "COMPLETED"),
        "rolled_back": rolled_back,
        "verification_details": details,
        "executed_command": " && ".join(commands),
        "stdout": "\n".join(out) or ("Completed" if exec_ok else ""),
        "stderr": "\n".join(err) or (None if exec_ok else details),
    }
    _post_remediation_ack(target_push_url, ack_payload, token)
    logger.info(f"      Remediation {status} (verified={ack_payload['verified']}): {details or ''}")
    return ack_payload


# ------------------------------------------------------------------------------------------------ runbooks (1.11.0)

# Must match app.services.runbooks on the server: the steps a runbook may have, with the same limits. The server
# checks them when a runbook is saved; the agent checks them again before running anything.
RUNBOOK_MAX_STEPS = 10
RUNBOOK_MAX_TOTAL_WAIT = 1800
_RUNBOOK_STEP_FIELDS = {
    "restart": set(),
    "rollback": set(),
    "scale_memory": {"memory_limit"},
    "scale_replicas": {"replicas"},
    "delete_pod": set(),
    "wait": {"seconds"},
    "check_healthy": set(),
}
_RUNBOOK_CHANGE_STEPS = {"restart": "restart", "rollback": "rollback", "scale_memory": "scale_memory", "delete_pod": "delete"}
_RUNBOOK_MEMORY = re.compile(r"[1-9][0-9]{1,5}Mi")


def _whole(value, low: int, high: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and low <= value <= high


def validate_runbook_steps(steps) -> str | None:
    """None when `steps` is a runbook this agent runs; else what is wrong."""
    if not isinstance(steps, list) or not 1 <= len(steps) <= RUNBOOK_MAX_STEPS:
        return f"a runbook has 1 to {RUNBOOK_MAX_STEPS} steps"
    for index, step in enumerate(steps, start=1):
        if not isinstance(step, dict) or step.get("type") not in _RUNBOOK_STEP_FIELDS:
            return f"step {index} is not a known step"
        kind = step["type"]
        if set(step) - {"type"} - _RUNBOOK_STEP_FIELDS[kind]:
            return f"step {index} ({kind}) has unknown fields"
        if kind == "scale_replicas" and not _whole(step.get("replicas"), 1, 50):
            return f"step {index}: replicas must be 1 to 50"
        if kind == "wait" and not _whole(step.get("seconds"), 5, 600):
            return f"step {index}: a wait is 5 to 600 seconds"
        limit = step.get("memory_limit")
        if kind == "scale_memory" and limit is not None and not (isinstance(limit, str) and _RUNBOOK_MEMORY.fullmatch(limit)):
            return f"step {index}: the memory limit must be in Mi"
    if sum(s.get("seconds", 0) for s in steps) > RUNBOOK_MAX_TOTAL_WAIT:
        return f"a runbook waits at most {RUNBOOK_MAX_TOTAL_WAIT} seconds in all"
    return None


def replicas_patch_args(target: str, namespace: str, replicas: int) -> list[str]:
    """`kubectl patch` setting the replica count: the `patch` permission the remediation profiles already grant."""
    patch = json.dumps({"spec": {"replicas": replicas}}, separators=(",", ":"))
    return ["patch", target, "-n", namespace, "--type=merge", "-p", patch]


def execute_runbook(
    task: dict,
    cluster_name: str,
    target_push_url: str | None = None,
    token: str = "",
    cluster_id: str | None = None,
) -> dict:
    """Runs a signed runbook's steps in order on the pod's workload, and reports the result as one fix.

    Each change step is made and verified like a single fix (apply_workload_change), with the workload locked for the
    whole run. The run stops at the first step that fails, at a change whose new pods never get ready, or at a
    check_healthy step that finds failing pods; the steps before it stay done. `verified` is the last check of the
    workload: the run ended with its pods ready and none failing.
    """
    act_id = task.get("action_id")
    pod = task.get("pod_name", "")
    ns = task.get("namespace", "default")
    steps = task.get("runbook_steps")
    rollout_timeout = int(os.getenv("ROLLOUT_VERIFY_TIMEOUT", "120"))
    commands: list[str] = []
    out: list[str] = []
    err: list[str] = []
    notes: list[str] = []
    results: list[dict] = []
    ack_payload = {
        "action_id": act_id,
        "cluster_id": (str(cluster_id or task.get("cluster_id") or "")).strip() or None,
        "cluster_name": cluster_name,
        "pod_name": str(pod),
        "namespace": str(ns),
        "action_type": "runbook",
        "status": "FAILED",
        "verified": False,
        "rolled_back": False,
    }

    def finish(completed: bool, verified: bool, rolled_back: bool) -> dict:
        status = "COMPLETED" if completed and not rolled_back else "FAILED"
        ack_payload.update(
            {
                "status": status,
                "verified": bool(verified and status == "COMPLETED"),
                "rolled_back": rolled_back,
                "verification_details": " ".join(notes) or None,
                "executed_command": " && ".join(commands),
                "stdout": "\n".join(out) or ("Completed" if status == "COMPLETED" else ""),
                "stderr": "\n".join(err) or (None if status == "COMPLETED" else " ".join(notes) or None),
                "steps": results,
            }
        )
        _post_remediation_ack(target_push_url, ack_payload, token)
        logger.info(f"      Runbook {status} (verified={ack_payload['verified']}): {' '.join(notes)}")
        return ack_payload

    refusal = verify_action_ed25519(task, token, load_action_public_keys(), prefix=ED25519_RUNBOOK_PREFIX)
    if refusal:
        logger.error(f"[SECURITY] Runbook '{act_id}' rejected: {refusal}.")
        ack_payload["stderr"] = f"Security Guard: {refusal}."
        # A replayed copy reports nothing: its result would overwrite the result of the real run.
        if refusal != REPLAYED_ACTION:
            _post_remediation_ack(target_push_url, ack_payload, token)
        return ack_payload
    invalid = validate_runbook_steps(steps)
    if invalid:
        notes.append(f"Security Guard: {invalid}. Nothing was changed.")
        return finish(False, False, False)
    try:
        pod = validate_k8s_name(pod, "pod_name")
        ns = validate_k8s_name(ns, "namespace")
    except ValueError as ve:
        notes.append(f"Security Guard: {ve}")
        return finish(False, False, False)

    def run(args: list[str]) -> bool:
        commands.append("kubectl " + " ".join(args))
        res = _kubectl_change(args)
        if res.stdout.strip():
            out.append(res.stdout.strip())
        if res.stderr.strip():
            err.append(res.stderr.strip())
            if res.returncode == KUBECTL_TIMED_OUT:
                step_notes.append(res.stderr.strip())
            elif res.returncode != 0 and "forbidden" in res.stderr.lower():
                note = forbidden_note(ns)
                if note not in step_notes:
                    step_notes.append(note)
        return res.returncode == 0

    step_notes: list[str] = []

    def add(note: str | None) -> None:
        if note:
            step_notes.append(note)

    pod_obj = _kubectl_get(["pod", pod, "-n", ns])
    kind, name = resolve_workload(pod, ns, pod_obj)
    if not kind:
        notes.append(
            f"Pod {pod} isn't managed by a Deployment, StatefulSet or DaemonSet, so the runbook has nothing to act on. "
            "Nothing was changed."
        )
        return finish(False, False, False)

    completed = True
    verified = False
    rolled_back = False
    try:
        with _workload_lock(f"{ns}/{kind}/{name}"):
            for index, step in enumerate(steps, start=1):
                step_type = step["type"]
                step_notes.clear()
                ok = False
                if step_type in _RUNBOOK_CHANGE_STEPS:
                    # The pod the run was started for may be gone (replaced by an earlier step): read it again.
                    current = _kubectl_get(["pod", pod, "-n", ns]) if index > 1 else pod_obj
                    exec_ok, rolled_out, step_verified, step_rolled_back = apply_workload_change(
                        _RUNBOOK_CHANGE_STEPS[step_type], kind, name, ns, pod, current, step.get("memory_limit"),
                        run, add, rollout_timeout,
                    )
                    ok = exec_ok and rolled_out and not step_rolled_back
                    verified = step_verified
                    rolled_back = rolled_back or step_rolled_back
                elif step_type == "scale_replicas":
                    if kind == "daemonset":
                        add("A DaemonSet runs one pod per node and has no replica count to set.")
                    elif run(replicas_patch_args(f"{kind}/{name}", ns, step["replicas"])):
                        rolled_out, verified, check = verify_workload(kind, name, ns, rollout_timeout)
                        add(check)
                        ok = rolled_out
                elif step_type == "wait":
                    time.sleep(step["seconds"])
                    add(f"Waited {step['seconds']} s.")
                    ok = True
                else:  # check_healthy
                    _, verified, check = verify_workload(kind, name, ns, rollout_timeout)
                    add(check)
                    ok = verified
                results.append({"step": index, "type": step_type, "status": "OK" if ok else "FAILED", "details": redact_sensitive_strings(" ".join(step_notes))[:1000]})
                said = " ".join(step_notes).rstrip(".") or "no details"
                notes.append(f"Step {index} ({step_type}) {'done' if ok else 'failed'}: {said}.")
                if not ok:
                    completed = False
                    skipped = len(steps) - index
                    if skipped:
                        notes.append(f"Stopped there: the {skipped} step(s) after it didn't run.")
                    break
    except Exception as ex:
        err.append(str(ex))
        notes.append(f"The runbook stopped on an error: {ex}")
        completed = False
    return finish(completed, verified, rolled_back)


# ------------------------------------------------------------------------------------------------ dry runs (1.10.0)

# The commands a fix runs that change the cluster. A dry run sends each one with --dry-run=server: Kubernetes checks
# it as it would the real change (the agent's permissions, validation, quotas, admission webhooks) and keeps nothing.
_MUTATING_VERBS = frozenset({"rollout", "set", "delete", "patch", "create"})


def restart_patch_args(target: str, namespace: str) -> list[str]:
    """The patch `kubectl rollout restart <target> -n <namespace>` makes, as kubectl arguments."""
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    patch = {"spec": {"template": {"metadata": {"annotations": {RESTARTED_AT_ANNOTATION: stamp}}}}}
    return ["patch", target, "-n", namespace, "--type=merge", "-p", json.dumps(patch, separators=(",", ":"))]


DRY_RUN_PASSED_NOTE = (
    "Kubernetes accepted the change in a server-side dry run: the agent is allowed to make it, and it passes "
    "validation, quotas and admission checks. Nothing was changed."
)


def verify_dry_run_ed25519(
    task: dict, token: str, public_keys: dict[str, bytes], now: float | None = None, prefix: bytes = ED25519_DRY_RUN_PREFIX
) -> str | None:
    """None when the dry run carries a valid, unexpired Ed25519 dry-run signature for this cluster (a runbook's: under
    ED25519_RUNBOOK_DRY_RUN_PREFIX); else the reason.

    Not checked against replays: a dry run changes nothing, and the server asks for one again when someone wants it.
    """
    return _signature_refusal(task, token, public_keys, prefix, now)


def _dry_run_workload_change(action: str, kind: str, name: str, ns: str, pod: str, pod_obj, memory_hint, run, notes, report, rollback_to="", lower_to="") -> bool:
    """Sends one change to kind/name (restart, rollback, scale_memory, lower_requests, delete) with --dry-run=server through `run`."""
    workload = _kubectl_get([kind, name, "-n", ns])
    on_delete = action != "delete" and is_on_delete(workload)
    if action == "delete":
        ok = run(["delete", "pod", pod, "-n", ns, "--wait=false"], ns)
    elif action == "scale_memory":
        limit, container, note = plan_memory_increase(
            workload, pick_crashing_container(pod_obj), memory_hint, largest_node_memory_mb()
        )
        if limit and container:
            report["memory_limit"], report["container"] = limit, container
            ok = run(["set", "resources", f"{kind}/{name}", "-n", ns, "-c", container, f"--limits=memory={limit}"], ns)
        else:
            notes.append(note)
            ok = False
    elif action == "lower_requests":
        args, note = lower_requests_args(kind, name, ns, workload, pod_obj, lower_to)
        ok = bool(args) and run(args, ns)
        if not args:
            notes.append(note)
    elif action == "restart":
        ok = run(restart_patch_args(f"{kind}/{name}", ns), ns)
    else:
        args, note = rollback_args(kind, name, ns, workload, rollback_to)
        ok = bool(args) and run(args, ns)
        if not args:
            notes.append(note)
    if ok and on_delete:
        notes.append(f"{kind}/{name} uses the OnDelete update strategy, so the fix also replaces pod {pod}.")
        ok = run(["delete", "pod", pod, "-n", ns, "--wait=false"], ns)
    elif ok and must_replace_waiting_pod(action, kind, pod_obj):
        ok = run(["delete", "pod", pod, "-n", ns, "--wait=false"], ns)
    return ok


def _dry_run_runbook_steps(steps, kind: str, name: str, ns: str, pod: str, pod_obj, run, notes, report) -> bool:
    """Dry-runs each change step of a runbook, in order, stopping at the first one Kubernetes refuses.

    Every step is checked against the cluster as it is now: a dry run keeps nothing, so a step can't see what the
    steps before it would change. Waits and health checks change nothing and aren't sent.
    """
    notes.append("Each step was checked against the cluster as it is now; waits and health checks only run for real.")
    for index, step in enumerate(steps, start=1):
        step_type = step["type"]
        if step_type in _RUNBOOK_CHANGE_STEPS:
            ok = _dry_run_workload_change(
                _RUNBOOK_CHANGE_STEPS[step_type], kind, name, ns, pod, pod_obj, step.get("memory_limit"), run, notes, report
            )
        elif step_type == "scale_replicas":
            if kind == "daemonset":
                notes.append("A DaemonSet runs one pod per node and has no replica count to set.")
                ok = False
            else:
                ok = run(replicas_patch_args(f"{kind}/{name}", ns, step["replicas"]), ns)
        else:
            continue
        if not ok:
            notes.append(f"Step {index} ({step_type}) would fail.")
            return False
    return True


def dry_run_remediation(
    task: dict,
    cluster_name: str,
    target_push_url: str | None = None,
    token: str = "",
    cluster_id: str | None = None,
) -> dict:
    """Checks that a fix waiting for approval would be accepted, without making it, and reports the result.

    Resolves the workload the same way a fix does and sends each change with --dry-run=server. The report says
    whether it passed, the commands and the reason it failed; never the objects (they can hold secrets in env).
    """
    act_id = task.get("action_id")
    act_type = task.get("action_type", "restart")
    pod = task.get("pod_name", "")
    ns = task.get("namespace", "default")
    report: dict = {
        "action_id": act_id,
        "cluster_id": (str(cluster_id or task.get("cluster_id") or "")).strip() or None,
        "cluster_name": cluster_name,
        "requested_at": str(task.get("requested_at") or ""),
        "status": "FAILED",
        "workload": None,
        "container": None,
        "memory_limit": None,
        "commands": [],
        "details": None,
        "stderr": None,
    }
    notes: list[str] = []
    errors: list[str] = []

    def finish(ok: bool) -> dict:
        report["status"] = "PASSED" if ok else "FAILED"
        report["details"] = " ".join(([DRY_RUN_PASSED_NOTE] if ok else []) + notes) or None
        report["stderr"] = "\n".join(errors)[:2000] or None
        _post_agent_report(target_push_url, "dry-run-result", report, token, "dry run")
        return report

    is_runbook = act_type == "runbook"
    prefix = ED25519_RUNBOOK_DRY_RUN_PREFIX if is_runbook else ED25519_DRY_RUN_PREFIX
    refusal = verify_dry_run_ed25519(task, token, load_action_public_keys(), prefix=prefix)
    if refusal:
        logger.error(f"[SECURITY] Dry run of '{act_id}' rejected: {refusal}.")
        notes.append(f"Security Guard: {refusal}.")
        return finish(False)
    invalid = validate_runbook_steps(task.get("runbook_steps")) if is_runbook else None
    if invalid:
        notes.append(f"Security Guard: {invalid}.")
        return finish(False)
    try:
        pod = validate_k8s_name(pod, "pod_name")
        ns = validate_k8s_name(ns, "namespace")
    except ValueError as ve:
        notes.append(f"Security Guard: {ve}")
        return finish(False)

    def run(args: list[str], namespace: str, stdin: str | None = None, shown: str = "") -> bool:
        if args[0] not in _MUTATING_VERBS:  # pragma: no cover - a programming error, never a server's choice
            raise ValueError(f"not a change: {args[0]}")
        full = [*args, "--dry-run=server"]
        report["commands"].append(f"kubectl {shown or ' '.join(args)} --dry-run=server")
        res = _kubectl(full) if stdin is None else _kubectl(full, stdin=stdin)
        if res.returncode == 0:
            return True
        message = (res.stderr or res.stdout or "").strip()
        errors.append(redact_sensitive_strings(message)[:500])
        if "forbidden" in message.lower():
            notes.append(forbidden_note(namespace))
        return False

    ok = False
    action = _ACTION_ALIASES.get(act_type, act_type)
    try:
        if action in _WORKLOAD_ACTIONS or action in ("delete", "runbook"):
            pod_obj = _kubectl_get(["pod", pod, "-n", ns])
            kind, name = resolve_workload(pod, ns, pod_obj)
            if not kind:
                notes.append(f"Pod {pod} isn't managed by a Deployment, StatefulSet or DaemonSet, so the fix would change nothing.")
            else:
                report["workload"] = f"{kind}/{name}"
                if action == "runbook":
                    ok = _dry_run_runbook_steps(task.get("runbook_steps"), kind, name, ns, pod, pod_obj, run, notes, report)
                else:
                    ok = _dry_run_workload_change(action, kind, name, ns, pod, pod_obj, task.get("target_memory_limit"), run, notes, report, rollback_revision(task), str(task.get("target_size") or ""))
        elif action == "clear_finalizers":
            ok = run(["patch", "pod", pod, "-n", ns, "--type=merge", "-p", '{"metadata":{"finalizers":null}}'], ns)
        elif action == "coredns_reload":
            report["workload"] = "deployment/coredns"
            ok = run(restart_patch_args("deployment/coredns", "kube-system"), "kube-system")
        elif action in _NAMED_ACTIONS:
            change, refusal = prepare_named_change(action, task, pod, ns)
            if change is None:
                notes.append(f"{refusal} The fix would change nothing.")
            else:
                report["workload"] = change["target"]
                ok = run(change["args"], ns, change["stdin"], change["shown"])
        else:
            notes.append(f"Unknown action '{act_type}'.")
    except Exception as ex:
        errors.append(redact_sensitive_strings(str(ex))[:500])
        ok = False
    return finish(ok)


def start_dry_run_task(task: dict, cluster_name: str, target_url: str, token: str, cluster_id: str | None) -> bool:
    """Runs one dry run in a background thread. Returns False when a dry run of the same fix is already running."""
    key = f"dry-run:{task.get('action_id') or ''}"
    with _RUNNING_LOCK:
        if key in _RUNNING_ACTIONS:
            return False
        _RUNNING_ACTIONS.add(key)

    def _run() -> None:
        try:
            dry_run_remediation(task, cluster_name, target_url, token, cluster_id=cluster_id)
        except Exception as exc:
            logger.warning("Dry run of %s crashed: %s", task.get("action_id"), exc)
        finally:
            with _RUNNING_LOCK:
                _RUNNING_ACTIONS.discard(key)

    threading.Thread(target=_run, name=key, daemon=True).start()
    return True


_RUNNING_ACTIONS: set[str] = set()
_RUNNING_LOCK = threading.Lock()
_WORKLOAD_LOCKS: dict[str, threading.Lock] = {}


def _workload_lock(key: str) -> threading.Lock:
    """The lock that serializes changes to one workload ("namespace/kind/name")."""
    with _RUNNING_LOCK:
        return _WORKLOAD_LOCKS.setdefault(key, threading.Lock())


def start_remediation_task(task: dict, cluster_name: str, target_url: str, token: str, cluster_id: str | None) -> bool:
    """Runs one remediation in a background thread, so verifying a rollout doesn't stop telemetry pushes.

    Returns False when the same action is already running.
    """
    act_id = str(task.get("action_id") or "")
    with _RUNNING_LOCK:
        if act_id and act_id in _RUNNING_ACTIONS:
            return False
        _RUNNING_ACTIONS.add(act_id)
    logger.info(
        f"    Running remote action [{act_id}]: {task.get('action_type', 'restart')} on "
        f"{task.get('namespace', 'default')}/{task.get('pod_name', '')}"
    )

    def _run() -> None:
        try:
            if task.get("action_type") == "runbook":
                execute_runbook(task, cluster_name, target_url, token, cluster_id=cluster_id)
            else:
                execute_and_verify_remediation(task, cluster_name, target_url, token, cluster_id=cluster_id)
        except Exception as exc:
            logger.warning("Remediation %s crashed: %s", act_id, exc)
        finally:
            with _RUNNING_LOCK:
                _RUNNING_ACTIONS.discard(act_id)

    threading.Thread(target=_run, name=f"remediation-{act_id}", daemon=True).start()
    return True


def main():
    import os

    parser = argparse.ArgumentParser(description="ZELQORA Zero-Dependency Outbound Push Agent")
    parser.add_argument("--url", default=os.getenv("SAAS_URL") or os.getenv("SERVER_URL"), help="ZELQORA SaaS base URL or ingest API endpoint")
    parser.add_argument("--token", default=os.getenv("CLUSTER_TOKEN") or os.getenv("AGENT_TOKEN", ""), help="Per-cluster agent token. Prefer the CLUSTER_TOKEN environment variable: --token is visible in shell history and the process list")
    parser.add_argument("--cluster", default=os.getenv("CLUSTER_NAME", "Killercoda-Live-Cluster"), help="Cluster display name")
    parser.add_argument("--cluster-id", default=os.getenv("CLUSTER_ID", ""), help="Registered ZELQORA cluster ID")
    parser.add_argument("--interval", type=int, default=int(os.getenv("POLL_INTERVAL") or os.getenv("SCAN_INTERVAL", "15")), help="Telemetry scan interval in seconds")
    args = parser.parse_args()

    if any(a == "--token" or a.startswith("--token=") for a in sys.argv[1:]):
        logger.warning(
            "--token puts the agent token in your shell history and the process list. "
            "Set the CLUSTER_TOKEN environment variable instead; --token will be removed in a later version."
        )

    args.token = args.token.strip()
    if args.url and not args.token:
        logger.error("CLUSTER_TOKEN / --token is required when pushing telemetry to a ZELQORA server.")
        sys.exit(1)

    if args.url and not args.token.startswith(TOKEN_PREFIX):
        logger.warning("CLUSTER_TOKEN doesn't look like an agent token: those start with %s.%s", TOKEN_PREFIX, TOKEN_HELP)

    try:
        action_keys = load_action_public_keys()
    except ValueError as exc:
        logger.error("%s. Fix the value or leave it empty.", exc)
        sys.exit(1)
    if action_keys:
        logger.info("Fixes must carry an Ed25519 signature from key(s): %s", ", ".join(sorted(action_keys)))
    else:
        logger.warning(
            "ACTION_SIGNING_PUBLIC_KEYS is not set: this agent reports telemetry but runs no fixes. Set the server's "
            "public key (chart value actionSigningPublicKey) to let it apply approved fixes."
        )

    logger.info("=" * 65)
    logger.info("ZELQORA Zero-Dependency Kubernetes Outbound Agent Started")
    logger.info(f"Target Cluster: {args.cluster} | Interval: {args.interval}s")
    logger.info("=" * 65)

    while True:
        try:
            telemetry = collect_cluster_telemetry(args.cluster)
            if args.cluster_id:
                telemetry["cluster_id"] = args.cluster_id
            logger.info(f"Scanned {telemetry['total_nodes']} Nodes ({telemetry['ready_nodes']} Ready), {telemetry['total_pods']} Pods, {telemetry['problematic_pods_count']} Incidents.")

            if telemetry["issues"]:
                for iss in telemetry["issues"]:
                    logger.warning(f"  Incident Detected: [{iss['namespace']}] {iss['pod_name']} -> {iss['status']} ({iss['message']})")
            else:
                logger.info("  Fleet status: All pods healthy & operational.")

            if args.url:
                target_url = args.url.strip()
                if not (target_url.startswith("http://") or target_url.startswith("https://")):
                    target_url = "https://" + target_url
                if not target_url.endswith("/api/v1/telemetry/push"):
                    target_url = target_url.rstrip("/") + "/api/v1/telemetry/push"

                payload_bytes = json.dumps(telemetry).encode("utf-8")
                req = urllib.request.Request(
                    target_url,
                    data=payload_bytes,
                    headers={
                        "Content-Type": "application/json",
                        "X-Zelqora-Agent-Token": args.token,
                        "Bypass-Tunnel-Reminder": "true",
                        "User-Agent": "ZelqoraAgent/1.0"
                    },
                    method="POST"
                )
                try:
                    with urllib.request.urlopen(req, timeout=10) as resp:
                        logger.info(f"  Outbound telemetry pushed to {target_url} (HTTP {resp.status})")
                        resp_body = resp.read().decode("utf-8")
                        try:
                            resp_data = json.loads(resp_body)
                            effective_cluster_id = args.cluster_id or str(resp_data.get("cluster_id") or "")
                            pending = resp_data.get("pending_actions", [])
                            if pending:
                                logger.info(f"  Received {len(pending)} Remote Self-Healing Task(s) from ZELQORA Cloud:")
                                for task in pending:
                                    start_remediation_task(task, args.cluster, target_url, args.token, effective_cluster_id)
                            dry_runs = resp_data.get("dry_run_actions") or []
                            if dry_runs:
                                logger.info(f"  Checking {len(dry_runs)} fix(es) waiting for approval with a server-side dry run.")
                                for task in dry_runs:
                                    start_dry_run_task(task, args.cluster, target_url, args.token, effective_cluster_id)
                        except Exception as exc:
                            logger.warning("Failed to execute or acknowledge remediation action: %s", exc)
                except Exception as ex:
                    logger.warning(f"  Telemetry push failed: {describe_push_error(ex)}")
            else:
                logger.info("  Local Agent Terminal Mode (Running standalone scan without push URL).")

        except KeyboardInterrupt:
            logger.info("Agent stopped by user.")
            break
        except ClusterUnreadable as e:
            # Nothing is pushed: an empty report would close every open incident. The server shows the cluster as
            # not reporting until a scan can read it again.
            logger.error(f"Couldn't read the cluster, so nothing is reported this time: {e}")
        except Exception as e:
            logger.error(f"Error collecting telemetry: {e}")

        try:
            time.sleep(args.interval)
        except KeyboardInterrupt:
            logger.info("Agent stopped by user.")
            break


if __name__ == "__main__":
    main()
