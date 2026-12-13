---
# Claude Code reads only `paths`: this rule loads when a matching file is read or edited.
# Changes to the in-cluster agent, remediation (self-heal) logic, the agent's Helm chart and live-cluster tests.
paths:
  - "agent/**"
  - "backend/app/agent/**"
  - "backend/app/k8s/**"
  - "backend/app/services/fix_planner.py"
  - "backend/app/services/remediation_*.py"
  - "backend/app/services/self_healing.py"
  - "backend/app/services/restart_impact.py"
  - "backend/app/api/telemetry_routes.py"
  - "backend/app/api/ops_routes.py"
  - "charts/**"
  - "scripts/kind_*.py"
---

# Kubernetes Operations Rules

These actions change customers' production clusters. A wrong fix, or a fix reported as working when it didn't, is worse than no fix.

## The agent
- The agent's only source is `backend/app/agent/push_agent.py`. The agent image is built from it (`agent/Dockerfile`, built from the repository root), the server serves it as `/agent.py`, and the root `agent.py` runs it from a checkout. Don't add a copy: `backend/tests/test_agent_packaging.py::test_agent_has_one_source` fails if `agent/main.py` exists.
- Bump `AGENT_VERSION` when agent behavior changes, and keep the server working with older agents: they don't send fields added later (for example `owner_kind` is absent before 1.2.0).
- When a version adds something users would miss, add it to `_ADDED` in `backend/app/services/agent_versions.py`: the cluster view tells users with an older agent what they're missing.
- Every action names its target and runs exactly once. Never fall back to another action (for example deleting the pod when a rollout fails) and report it as the original.
- Act on the pod's real controller, found through `ownerReferences`, never a name guessed from the pod name. Only Deployments, StatefulSets and DaemonSets can be restarted, rolled back or resized; refuse anything else and say why.
- Never lower a resource limit. Memory increases start from the live limit of the container that needs it, and never go above the largest node's allocatable memory.
- A StatefulSet or DaemonSet with the `OnDelete` update strategy has no rollout: after changing it, replace the failing pod and verify its replacement.
- Validate every name with `validate_k8s_name` before it reaches a `kubectl` argument; remediation tasks must carry a valid HMAC signature.

## Reporting outcomes
- `COMPLETED` means the agent verified the original error is gone. A command that exited 0, a finished rollout, or a pod name no longer in the issue list are not proof.
- The server decides the final status from the agent's report (`fix_planner.classify_agent_result`); don't add other paths that mark an action `COMPLETED`.
- A `COMPLETED` fix becomes `REGRESSED` when the same kind of error (`fix_planner.failure_family`) comes back on what it fixed within 15 minutes (`telemetry_routes._watch_for_regressions`). What it fixed is the workload, or the pod itself for clearing finalizers or deleting a pod (`remediation_policy.same_target`).
- The agent resends a result report it couldn't deliver; the ack endpoint ignores a report it already recorded (`_already_reported`), so the outcome counts once.
- `fix_planner.plan_fix` is the single source of which fix an error gets. The UI, copilot, auto-heal and API use it; an LLM never chooses the action.

## Concurrency and policy
- One open fix per workload (pod-level fixes such as clearing finalizers: per pod). Two fixes on the same workload at once can undo each other.
- The AI doesn't repeat a fix that regressed on the same workload, and a third memory raise on one workload within 24 hours is blocked as a likely leak (`remediation_policy._repeat_block_reason`).
- A waiting fix (PENDING_APPROVAL or PENDING) that must not run any more becomes EXPIRED, never dispatched: its incident resolved, its Deployment moved off `target_revision`, or it waited longer than `APPROVAL_EXPIRY_HOURS` (`app/services/stale_fixes.py`). Record `target_revision` (`stale_fixes.target_revision_for`) when queuing a fix.
- Queue a fix only for a cluster that runs it (an agent cluster). On a kubeconfig cluster nothing does: show the command instead; its waiting fixes expire. Choose the action with `fix_planner.plan_fix`, not the keyword rules in `ai_gateway`. Keep `collector.ISSUE_WAITING_REASONS` the same as the agent's list (a test compares them).
- Pod names repeat across namespaces: match incidents, fixes and diagnoses by namespace and pod (`app/services/incidents.py`: `same_pod`, `pod_key`), never by pod name alone.
- Usage figures are measured (metrics-server) or null: never estimate usage from requests or give a pod without requests an invented one (`app/services/usage.py`). The frontend shows null as *Not measured* (`frontend/src/utils/usage.ts`).
- AI-initiated actions respect the cluster's remediation policy (approve / auto / off, allowed actions and namespaces, hourly limit). Clearing finalizers always needs a person's approval when the AI proposes it.

## Permissions (RBAC)
- Any new `kubectl` verb or resource the agent uses must be granted in `zelqora-agent.remediationRules` (`charts/zelqora-agent/templates/_helpers.tpl`), which both the `remediation` profile (ClusterRole) and `remediation-namespaced` (a Role per listed namespace) use. Reads go in the ClusterRole in `rbac.yaml`. The `readonly` profile stays read-only.
- The server refuses a fix the agent's reported profile doesn't allow (`remediation_policy.agent_permission_block_reason`); a fix that changes a fixed namespace (such as `coredns_reload` in kube-system) is checked against that namespace too.

## Testing
- Test agent behavior against the in-memory cluster in `backend/tests/agent_fakes.py` rather than mocks that return success for every command.
- Cover the failure paths: no controller, command fails, rollout never ready, pods still failing after the rollout, `kubectl` timeout.
- The live-cluster check is the `live-kind-k8s-e2e` job in `.github/workflows/ci.yml` (it needs Docker; it can't run on a machine without it). New remediation behavior should get a scenario there.
- CI fails if `push_agent.py` coverage drops below 75%.
