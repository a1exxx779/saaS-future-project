"""A small in-memory Kubernetes for agent tests: answers the kubectl commands the remediation code runs.

Objects are kept per (kind, namespace, name). `get` returns them as JSON (or NotFound), `rollout` and
`set resources` act on workloads, `patch`/`delete pod` remove the pod. `fail` overrides any command by substring,
and `after_rollout` lets a test decide what the pods look like once a rollout finishes. A command with
`--dry-run=server` succeeds and changes nothing, as the API server's dry run does.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Callable

_KINDS = {
    "pod": "pod", "pods": "pod", "deployment": "deployment", "deployments": "deployment",
    "replicaset": "replicaset", "statefulset": "statefulset", "daemonset": "daemonset", "nodes": "node",
}


def proc(returncode: int = 0, stdout: str = "", stderr: str = "") -> SimpleNamespace:
    return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)


def container_status(name="app", restarts=0, waiting=None, last_reason=None, running=True, terminated=None, finished_at=None):
    """A containerStatuses entry. `terminated` is (reason, exit code) for a container that has exited."""
    cs = {"name": name, "restartCount": restarts, "state": {}}
    if waiting:
        cs["state"] = {"waiting": {"reason": waiting}}
    elif terminated:
        cs["state"] = {"terminated": {"reason": terminated[0], "exitCode": terminated[1]}}
    elif running:
        cs["state"] = {"running": {}}
    if last_reason:
        cs["lastState"] = {"terminated": {"reason": last_reason, "exitCode": 137 if last_reason == "OOMKilled" else 1}}
        if finished_at:
            cs["lastState"]["terminated"]["finishedAt"] = finished_at
    return cs


class FakeCluster:
    def __init__(self, default=None):
        self.objects: dict[tuple[str, str, str], dict] = {}
        self.calls: list[list[str]] = []
        self.fail: list[tuple[str, object]] = []
        self.default = default if default is not None else proc(0, "ok")
        self.after_rollout: Callable[[], None] | None = None
        self.finalizers_stick = False
        self.node_memory: list[str] = []  # allocatable memory of each node; empty = nodes can't be read
        # Statuses of the pod a StatefulSet/DaemonSet creates when one of its pods is deleted (None: no new pod).
        self.replacement_statuses: list[dict] | None = None
        self._uids = 0

    # ------------------------------------------------------------------ building objects
    def workload(self, name, ns="prod", kind="Deployment", containers=None, pod_statuses=None, pod_name=None, update_strategy=None):
        """A Deployment (owning a ReplicaSet) or StatefulSet/DaemonSet with one pod."""
        containers = containers or [{"name": "app", "resources": {"limits": {"memory": "256Mi"}}}]
        labels = {"app": name}
        k = kind.lower()
        self.objects[(k, ns, name)] = {
            "kind": kind,
            "metadata": {"name": name, "namespace": ns},
            "spec": {"selector": {"matchLabels": labels}, "template": {"spec": {"containers": containers}}},
        }
        if update_strategy:
            self.objects[(k, ns, name)]["spec"]["updateStrategy"] = {"type": update_strategy}
        owner = {"kind": kind, "name": name, "controller": True}
        if kind == "Deployment":
            rs = f"{name}-7b89f5d69"
            self.objects[("replicaset", ns, rs)] = {"metadata": {"name": rs, "ownerReferences": [owner]}}
            owner = {"kind": "ReplicaSet", "name": rs, "controller": True}
            pod_name = pod_name or f"{rs}-x92kl"
        else:
            pod_name = pod_name or f"{name}-0"
        self.pod(pod_name, ns, labels=labels, owner=owner, statuses=pod_statuses or [container_status(c["name"]) for c in containers])
        return pod_name

    def pod(self, name, ns="prod", labels=None, owner=None, statuses=None, finalizers=None, node="node-1"):
        self._uids += 1
        meta = {"name": name, "namespace": ns, "labels": labels or {}, "uid": f"uid-{self._uids}"}
        if owner:
            meta["ownerReferences"] = [owner]
        if finalizers:
            meta["finalizers"] = finalizers
        self.objects[("pod", ns, name)] = {
            "metadata": meta,
            "spec": {"containers": [{"name": s["name"]} for s in statuses or []], "nodeName": node},
            "status": {
                "containerStatuses": statuses or [],
                "conditions": [{"type": "Ready", "status": "True" if all("running" in (s.get("state") or {}) for s in statuses or []) else "False"}],
            },
        }

    def set_pod_statuses(self, ns, selector_app, statuses):
        for (k, n, _), obj in self.objects.items():
            if k == "pod" and n == ns and obj["metadata"]["labels"].get("app") == selector_app:
                obj["status"]["containerStatuses"] = statuses

    def limit(self, name, ns="prod", kind="deployment", container="app"):
        ctrs = self.objects[(kind, ns, name)]["spec"]["template"]["spec"]["containers"]
        return next(c for c in ctrs if c["name"] == container)["resources"].get("limits", {}).get("memory")

    # ------------------------------------------------------------------ kubectl
    def ran(self, needle: str) -> bool:
        return any(needle in " ".join(c) for c in self.calls)

    def __call__(self, cmd, *args, **kwargs):
        self.calls.append(list(cmd))
        joined = " ".join(cmd)
        for needle, result in self.fail:
            if needle in joined:
                if isinstance(result, BaseException):
                    raise result
                return result
        argv = list(cmd[1:])
        ns = argv[argv.index("-n") + 1] if "-n" in argv else "default"
        verb = argv[0] if argv else ""
        if "--dry-run=server" in argv:
            if argv[:2] == ["rollout", "restart"]:  # as real kubectl: rollout restart has no --dry-run flag
                return proc(1, "", "error: unknown flag: --dry-run")
            return proc(0, f"{' '.join(argv[:3])} (server dry run)")
        if verb == "get":
            return self._get(argv, ns)
        if verb == "rollout" and len(argv) > 2:
            sub, target = argv[1], argv[2]
            if sub == "status":
                if self.after_rollout:
                    self.after_rollout()
                return proc(0, f'{target} successfully rolled out')
            return proc(0, f"{target} {'restarted' if sub == 'restart' else 'rolled back'}")
        if verb == "set" and argv[1] == "resources":
            kind, name = argv[2].split("/", 1)
            container = argv[argv.index("-c") + 1] if "-c" in argv else None
            limit = next(a.split("=", 2)[2] for a in argv if a.startswith("--limits=memory="))
            for c in self.objects[(kind, ns, name)]["spec"]["template"]["spec"]["containers"]:
                if container is None or c["name"] == container:
                    c.setdefault("resources", {}).setdefault("limits", {})["memory"] = limit
            return proc(0, f"{kind}.apps/{name} resource requirements updated")
        if verb in ("patch", "delete") and argv[1] == "pod":
            if not (verb == "patch" and self.finalizers_stick):
                old = self.objects.pop(("pod", ns, argv[2]), None)
                owner = ((old or {}).get("metadata") or {}).get("ownerReferences") or [{}]
                if verb == "delete" and owner[0].get("kind") in ("StatefulSet", "DaemonSet") and self.replacement_statuses is not None:
                    new_name = argv[2] if owner[0]["kind"] == "StatefulSet" else f"{argv[2]}-new"
                    self.pod(new_name, ns, labels=old["metadata"]["labels"], owner=owner[0], statuses=self.replacement_statuses,
                             node=old["spec"]["nodeName"])
            return proc(0, f"pod/{argv[2]} {'patched' if verb == 'patch' else 'deleted'}")
        return self.default

    def _get(self, argv, ns):
        kind = _KINDS.get(argv[1])
        if kind is None:
            return self.default
        if kind == "node":
            if not self.node_memory:
                return proc(1, "", "Error from server (Forbidden): nodes is forbidden")
            return proc(0, json.dumps({"items": [{"status": {"allocatable": {"memory": m}}} for m in self.node_memory]}))
        if kind == "pod" and "-l" in argv:
            want = dict(kv.split("=", 1) for kv in argv[argv.index("-l") + 1].split(","))
            items = [
                o for (k, n, _), o in self.objects.items()
                if k == "pod" and n == ns and all(o["metadata"]["labels"].get(a) == b for a, b in want.items())
            ]
            return proc(0, json.dumps({"items": items}))
        name = argv[2]
        obj = self.objects.get((kind, ns, name))
        if obj is None:
            return proc(1, "", f'Error from server (NotFound): {argv[1]} "{name}" not found')
        if "name" in argv[argv.index("-o") + 1:argv.index("-o") + 2]:
            return proc(0, f"{kind}/{name}")
        return proc(0, json.dumps(obj))
