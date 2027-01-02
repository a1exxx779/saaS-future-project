# Tests by hand

The steps to try every part of ZELQORA yourself, on a real cluster, as often as you like. Each test says what to do, what ZELQORA should show, and how to clean up.

The automatic checks run on every pull request and cover most of this too. These tests are for what they can't judge: whether it works on your cluster, with your accounts, and whether a person understands it.

**This repository is public.** Don't put tokens, keys, passwords, email addresses or private screenshots in this file or in an issue.

## How to run a round

1. Do [Before you start](#before-you-start) once.
2. Copy the [checklist](#checklist-for-one-round) into a new issue named, for example, "Test round, January 2027".
3. Tick what works. If something doesn't, write under the checklist: the test's number, what you saw, and the time.
4. Do as many or as few as you like. Each test stands on its own, unless it names another one.

A short round, about half an hour: C1, F1, F2, D2, A2 and O1.

## All tests

**Automatic** says what the checks on every pull request already try: *real cluster* means on a real Kubernetes cluster, *partly* means with made-up data or only some of the steps.
**By hand** says whether somebody did it on a real cluster and confirmed it. Change it when you have.

| Test | Automatic | By hand |
|---|---|---|
| **Connecting** | | |
| [C1](#c1-connect-a-cluster-with-the-script) Connect a cluster with the script | partly | December 2026 |
| [C2](#c2-connect-a-cluster-with-helm) Connect a cluster with Helm | real cluster | not yet |
| [C3](#c3-the-agent-goes-silent) The agent goes silent | partly | December 2026 |
| [C4](#c4-replace-the-token) Replace the token | partly | December 2026 |
| [C5](#c5-update-the-agent) Update the agent | partly | December 2026 |
| [C6](#c6-the-demo-cluster) The demo cluster | partly | not yet |
| **Problems and fixes** | | |
| [F1](#f1-out-of-memory) Out of memory | real cluster | December 2026 |
| [F2](#f2-an-image-that-doesnt-exist) An image that doesn't exist | real cluster | not yet |
| [F3](#f3-a-new-version-that-crashes) A new version that crashes | real cluster | December 2026 |
| [F4](#f4-an-app-that-always-crashes) An app that always crashes | real cluster | not yet |
| [F5](#f5-a-missing-secret) A missing secret | real cluster | December 2026 |
| [F6](#f6-an-app-that-is-never-ready) An app that is never ready | real cluster | not yet |
| [F7](#f7-a-wrong-start-command) A wrong start command | real cluster | not yet |
| [F8](#f8-an-app-that-asks-for-too-much) An app that asks for too much | real cluster | December 2026 |
| [F9](#f9-a-failed-job) A failed job | real cluster | not yet |
| [F10](#f10-a-failed-scheduled-job) A failed scheduled job | real cluster | not yet |
| [F11](#f11-a-volume-that-is-almost-full) A volume that is almost full | real cluster | not yet |
| [F12](#f12-a-pod-that-is-stuck-deleting) A pod that is stuck deleting | partly | not yet |
| [F13](#f13-problems-without-an-automatic-fix) Problems without an automatic fix | real cluster | not yet |
| [F14](#f14-an-app-that-was-killed-but-not-for-its-memory) An app that was killed, but not for its memory | real cluster | not yet |
| [F15](#f15-a-startup-step-that-never-finishes) A startup step that never finishes | real cluster | not yet |
| [F16](#f16-a-service-that-leads-to-no-pod) A Service that leads to no pod | real cluster | January 2027 |
| [F17](#f17-a-web-address-that-leads-nowhere) A web address that leads nowhere | real cluster | not yet |
| [F18](#f18-a-certificate-that-expires) A certificate that expires | real cluster | not yet |
| [F19](#f19-an-app-that-asks-for-more-than-it-uses) An app that asks for more than it uses | real cluster | not yet |
| **Decisions and rules** | | |
| [D1](#d1-approve-after-a-dry-run) Approve after a dry run | real cluster | partly, December 2026 |
| [D2](#d2-reject) Reject | partly | December 2026 |
| [D3](#d3-let-a-fix-expire) Let a fix expire | partly | not yet |
| [D4](#d4-run-without-asking) Run without asking | real cluster | not yet |
| [D5](#d5-no-fixes) No fixes | partly | not yet |
| [D6](#d6-limit-the-kinds-and-the-places) Limit the kinds and the places | partly | not yet |
| [D7](#d7-run-a-runbook) Run a runbook | real cluster | not yet |
| [D8](#d8-a-runbook-for-one-kind-of-problem) A runbook for one kind of problem | partly | not yet |
| **Git** | | |
| [G1](#g1-connect-a-repository-and-see-a-difference) Connect a repository and see a difference | partly | partly, December 2026 |
| [G2](#g2-a-memory-fix-as-a-pull-request) A memory fix as a pull request | partly | December 2026 |
| [G3](#g3-a-rollback-as-a-pull-request) A rollback as a pull request | partly | December 2026 |
| [G4](#g4-a-helm-chart) A Helm chart | partly | December 2026 |
| [G5](#g5-several-repositories) Several repositories | partly | not yet |
| **People and access** | | |
| [A1](#a1-a-new-customer) A new customer | partly | not yet |
| [A2](#a2-invite-somebody) Invite somebody | partly | December 2026 |
| [A3](#a3-what-each-role-may-do) What each role may do | partly | not yet |
| [A4](#a4-suspend-somebody) Suspend somebody | partly | not yet |
| [A5](#a5-forgot-password) Forgot password | partly | not yet |
| [A6](#a6-two-factor) Two-factor | partly | not yet |
| [A7](#a7-delete-an-organization) Delete an organization | partly | not yet |
| [A8](#a8-only-some-clusters) Only some clusters | partly | not yet |
| [A9](#a9-a-team) A team | partly | not yet |
| [A10](#a10-an-api-key) An API key | partly | not yet |
| **Signing in with Okta** | | |
| [S1](#s1-sign-in-through-okta) Sign in through Okta | partly | not yet |
| [S2](#s2-okta-adds-an-account) Okta adds an account | partly | not yet |
| [S3](#s3-a-group-gives-a-role) A group gives a role | partly | not yet |
| [S4](#s4-somebody-leaves-the-company) Somebody leaves the company | partly | not yet |
| **Everything else** | | |
| [O1](#o1-an-alert-by-email-slack-or-teams) An alert by email, Slack or Teams | partly | not yet |
| [O2](#o2-an-alert-from-another-tool) An alert from another tool | partly | not yet |
| [O3](#o3-work-on-an-incident) Work on an incident | partly | not yet |
| [O4](#o4-the-copilot) The copilot | partly | not yet |
| [O5](#o5-what-changed-in-the-last-24-hours) What changed in the last 24 hours | partly | not yet |
| [O6](#o6-idle-costs-and-the-report) Idle costs and the report | partly | not yet |
| [O7](#o7-the-audit-log) The audit log | partly | not yet |
| [O8](#o8-download-your-data) Download your data | partly | not yet |
| [O9](#o9-security-checks) Security checks | partly | not yet |
| [O10](#o10-on-a-phone) On a phone | partly | not yet |
| [T1](#t1-somebody-new-finds-and-fixes-a-problem) Somebody new finds and fixes a problem | no | not yet |

Not here yet, because each needs an account somewhere else: single sign-on with Microsoft Entra ID, approving from Slack, alerts from PagerDuty and Opsgenie, Argo CD and Flux, Prometheus and Loki, and private repositories on GitLab, Bitbucket and Azure DevOps.

---

## Before you start

You need an admin account on ZELQORA (these steps use `https://zelqora.dev`) and a **test** cluster. Never use a cluster that real people depend on: the tests break things on purpose.

### A free test cluster

1. Open <https://github.com/codespaces> and start a blank codespace. `kubectl`, `helm` and `minikube` are already in it.
2. In its terminal:

   ```bash
   minikube start
   minikube addons enable metrics-server
   ```

3. Connect it to ZELQORA with [C1](#c1-connect-a-cluster-with-the-script).

Use **two terminals**: the agent runs in the first, and you type the commands of the tests in the second. When you are done for the day, stop the codespace at <https://github.com/codespaces>, or it keeps using your free hours.

### A place for the test apps

Everything happens in the namespace `shop`:

```bash
kubectl create namespace shop --dry-run=client -o yaml | kubectl apply -f -
```

### The rules for these tests

On **Automation**, **Rules**, choose your test cluster, then:

1. Choose **Ask first**.
2. Open **Limits** and set **Most fixes in an hour** to `30`. The usual 6 is soon used up in a test round.
3. Press **Save the rules**.

### Where a fix comes from

- **ZELQORA proposes it by itself**, and it appears on **Approvals**. That happens only when **Use your own AI** and **Prepare fixes automatically** are both on, under **Settings**, **AI and data sources**.
- **You start it:** on **Clusters**, open the cluster. On its **Pods** tab, press the button beside the failing pod, for example **Raise the memory limit**. With **Ask first**, it then waits on **Approvals** too.

Every test below works either way. "Approve the fix" means: open **Approvals**, read the card, press **Approve**.

### How long things take

| What | How long |
|---|---|
| The agent reports | every 15 seconds as a script, every 30 with Helm |
| A crash, or an app out of memory | the next report |
| A pod that can't start | 2 minutes, or 15 when Kubernetes gives no reason |
| A new pod that isn't ready | 5 minutes |
| An init container that doesn't finish | 15 minutes |
| A Service that leads to no ready pod | 5 minutes |
| An Ingress or route to a missing Service or port | 5 minutes |
| A certificate that expires within 21 days | the next report, but a changed one can take an hour |
| An app is named on Costs | once it was measured for 24 hours |
| The incident of a certificate closes | within 5 minutes after the new one is in use |
| A crash incident closes by itself | after the pod ran 5 minutes without a crash |
| ZELQORA watches an app after a fix | 15 minutes |
| A fix nobody decides on expires | after 24 hours |

If a second or third fix for the same app is refused, wait 10 minutes: ZELQORA stops after two attempts in that time.

### If nothing shows up

1. Look at the agent's terminal. It should say `HTTP 200` at every report.
2. Look at the pods: `kubectl -n shop get pods`.
3. Compare the time with the table above.

---

## Connecting

### C1. Connect a cluster with the script

**Do**

1. On **Clusters**, press **Connect a cluster**.
2. Give it a name, choose where it runs (**Docker Desktop / Kind / Minikube** for the codespace), and press **Register and get the token**.
3. Copy the token. It is shown only once.
4. Under **Option B**, copy the commands into the first terminal, and paste the token when it asks.

**You should see**

- The terminal says `HTTP 200`.
- The window in ZELQORA says **Connected: the first report arrived.** within a minute.
- The cluster is **Healthy** on **Clusters**, with its nodes and pods.

**Clean up:** keep it, the other tests need it. To remove it: stop the script with Ctrl+C, open the cluster and press **Remove cluster**.

### C2. Connect a cluster with Helm

Use a second cluster name, or remove the one from C1 first: two agents must not report for the same cluster.

**Do**

1. Register a cluster as in C1.
2. Under **Option A**, choose what the agent may change, and run the commands of step 1 and step 2.

**You should see**

- `kubectl get pods -n zelqora-system` shows one pod that is `Running`.
- ZELQORA says **Connected: the first report arrived.** The first time can take a few minutes, while the cluster downloads the agent.
- With the read-only choice, no fix runs: ZELQORA says that the agent is installed read-only.

**Clean up**

```bash
helm uninstall zelqora-agent -n zelqora-system
kubectl delete namespace zelqora-system
```

Then open the cluster in ZELQORA and press **Remove cluster**.

### C3. The agent goes silent

**Do**

1. Stop the agent: Ctrl+C in its terminal.
2. Watch the **Overview** for two minutes.
3. Start it again with the same commands as in C1.

**You should see**

- After 45 seconds the cluster turns amber. After 90 seconds it is **Offline**, and the page says when it last reported.
- Nothing about it is shown as healthy meanwhile.
- After the restart it is back with the next report, without doing anything in ZELQORA.

### C4. Replace the token

**Do**

1. Open the cluster, choose the tab **Agent and token**, and press **Replace the token**.
2. Look at the agent's terminal.
3. Stop the agent and start it with the new token.

**You should see**

- The agent with the old token is refused at once (`403`), and the cluster goes silent as in C3.
- With the new token it reports again.

### C5. Update the agent

**Do**

1. On **Clusters**, press **Show all details** to see each agent's version.
2. Stop the agent and start it again with the commands of C1. They download the newest script.

**You should see:** the version on the page is the newest, and the cluster's window says **Up to date**.

### C6. The demo cluster

**Do:** on **Clusters**, press **Connect a cluster**, choose **Demo cluster**, then **Add the demo cluster**.

**You should see:** a healthy, made-up cluster on every page, marked as a demo everywhere. Nothing in it fails.

**Clean up:** open it and press **Remove cluster**.

---

## Problems and fixes

Each test breaks an app in `shop`. To remove everything at once, see [Clean up everything](#clean-up-everything).

### F1. Out of memory

The app needs about 40 MB and may use 32, so the fix really helps.

**Do**

```bash
kubectl apply -f - <<'EOF'
apiVersion: apps/v1
kind: Deployment
metadata:
  name: memtest
  namespace: shop
spec:
  selector:
    matchLabels: {app: memtest}
  template:
    metadata:
      labels: {app: memtest}
    spec:
      containers:
      - name: memtest
        image: busybox
        command: ["sh", "-c", "dd if=/dev/zero of=/dev/null bs=40M count=1 && echo started && sleep 3600"]
        resources:
          limits:
            memory: 32Mi
EOF
```

**You should see**

- Within a minute, an incident for `memtest` that says it ran out of memory.
- The fix: raise the memory limit **from 32Mi to 288Mi**.

Approve it. Then:

- **Approvals** lists it under **Recent fixes** as completed.
- This prints `288Mi`:

  ```bash
  kubectl -n shop get deployment memtest -o jsonpath='{.spec.template.spec.containers[0].resources.limits.memory}{"\n"}'
  ```

- The incident is resolved.

**Clean up:** `kubectl -n shop delete deployment memtest`

### F2. An image that doesn't exist

**Do**

```bash
kubectl -n shop create deployment web --image=nginx:alpine
kubectl -n shop rollout status deployment web
```

Wait until the agent reported twice, about 30 seconds. Then release a version with a wrong image:

```bash
kubectl -n shop set image deployment/web nginx=nginx:does-not-exist
```

**You should see**

- An incident that names the image `nginx:does-not-exist` and says that the tag doesn't exist.
- The fix: roll back to the version before, which worked.

Approve it. Then this prints `nginx:alpine`, and the incident is resolved:

```bash
kubectl -n shop get deployment web -o jsonpath='{.spec.template.spec.containers[0].image}{"\n"}'
```

**Clean up:** `kubectl -n shop delete deployment web`

### F3. A new version that crashes

**Do**

```bash
kubectl -n shop create deployment api --image=nginx:alpine --replicas=2
kubectl -n shop rollout status deployment api
```

Wait about 30 seconds, then release a version that crashes:

```bash
kubectl -n shop patch deployment api -p '{"spec":{"template":{"spec":{"containers":[{"name":"nginx","command":["sh","-c","echo Error: cannot reach the database; exit 1"]}]}}}}'
```

**You should see**

- An incident that says the new version keeps crashing, with the line `Error: cannot reach the database` from its log.
- The fix: roll back to the version that worked.

Approve it. Then `kubectl -n shop get pods` shows two `api` pods that are `Running`, and the incident is resolved.

**Clean up:** `kubectl -n shop delete deployment api`

### F4. An app that always crashes

No version of it ever worked, so there is nothing to go back to.

**Do**

```bash
kubectl -n shop create deployment checkout --image=busybox -- sh -c 'echo "cannot reach the database"; exit 1'
```

**You should see**

- An incident that says the app keeps crashing, with `cannot reach the database` in its log.
- The fix: **Try a restart**. The text says that it only helps if the cause was temporary.

Approve it. Here it can't help. ZELQORA should say so, and not offer a restart again for an hour.

**Clean up:** `kubectl -n shop delete deployment checkout`

### F5. A missing secret

**Do**

```bash
kubectl -n shop create deployment payments --image=nginx:alpine
kubectl -n shop rollout status deployment payments
```

Wait about 30 seconds, then release a version that needs a secret nobody made:

```bash
kubectl -n shop patch deployment payments -p '{"spec":{"template":{"spec":{"containers":[{"name":"nginx","envFrom":[{"secretRef":{"name":"payments-db"}}]}]}}}}'
```

**You should see:** an incident that names the secret `payments-db`, and two ways out: roll back, or create the secret.

**Don't approve the rollback this time.** Leave it waiting, and create the secret by hand:

```bash
kubectl -n shop create secret generic payments-db --from-literal=password=test
```

The pod starts by itself, the incident is resolved without a fix, and the rollback no longer waits for approval.

**If you approved the rollback:** that is fine too, the app runs its first version again. If you then run the `patch` command once more within 15 minutes, before the secret exists, the fix says that the version with the error was released again.

**Clean up:** `kubectl -n shop delete deployment/payments secret/payments-db`

### F6. An app that is never ready

It runs, but its health check fails, so nobody reaches it.

**Do**

```bash
kubectl -n shop create deployment unready --image=nginx:alpine
kubectl -n shop rollout status deployment unready
```

Wait about 30 seconds, then:

```bash
kubectl -n shop patch deployment unready -p '{"spec":{"template":{"spec":{"containers":[{"name":"nginx","readinessProbe":{"httpGet":{"path":"/no-such-page","port":80}}}]}}}}'
```

**You should see**

- Nothing for 5 minutes. That is on purpose: many apps only start slowly.
- Then an incident that says the app runs but isn't ready, with what the check answered (`404`).
- The fix: roll back. It waits for approval also when the rules say **Run without asking**, unless you start it yourself.

Approve it. Then `kubectl -n shop get pods` shows `unready` as `1/1`.

**Clean up:** `kubectl -n shop delete deployment unready`

### F7. A wrong start command

**Do**

```bash
kubectl -n shop create deployment badcommand --image=nginx:alpine
kubectl -n shop rollout status deployment badcommand
```

Wait about 30 seconds, then:

```bash
kubectl -n shop patch deployment badcommand -p '{"spec":{"template":{"spec":{"containers":[{"name":"nginx","command":["/no/such/program"]}]}}}}'
```

**You should see:** an incident that says the container can't be started and names `/no/such/program`. The fix: roll back. Approve it, and the app runs again.

**Clean up:** `kubectl -n shop delete deployment badcommand`

### F8. An app that asks for too much

Needs `metrics-server` (see [Before you start](#before-you-start)).

**Do**

```bash
kubectl -n shop create deployment bigapp --image=nginx:alpine
kubectl -n shop rollout status deployment bigapp
```

**Wait 10 minutes**, so that ZELQORA can measure what the app uses. This must print a number first:

```bash
kubectl -n shop top pods
```

Then ask for far more than any node has:

```bash
kubectl -n shop set resources deployment bigapp --requests=cpu=64
```

**You should see**

- After 2 minutes, an incident that says the pod asks for 64 CPUs, and how many the largest node has.
- The fix: **Lower the request**, with the number and what the app really used. If it still says that ZELQORA is measuring, wait a few minutes more.

Approve it. Then `kubectl -n shop get pods` shows `bigapp` as `Running`.

**Clean up:** `kubectl -n shop delete deployment bigapp`

### F9. A failed job

The job fails until somebody creates its table, here a ConfigMap. After that it works.

**Do**

```bash
kubectl apply -f - <<'EOF'
apiVersion: batch/v1
kind: Job
metadata:
  name: migrate
  namespace: shop
spec:
  backoffLimit: 1
  template:
    spec:
      restartPolicy: Never
      containers:
      - name: migrate
        image: busybox
        command: ["sh", "-c", "[ -n \"$TABLE\" ] && echo migrated && exit 0; echo 'migration failed: no such table: orders'; exit 3"]
        envFrom:
        - configMapRef: {name: orders-table, optional: true}
EOF
```

**You should see**

- Within about a minute, an incident for the job `migrate`, with `no such table: orders` from its log. With your own AI on, the cause is in its words: it names the missing table, and speaks of a job, not of a pod.
- The fix: **Run the job again**. It waits for approval with every rule, also when you start it.

**Before you approve it**, remove the cause. The fix only repeats the job, it can't create what is missing:

```bash
kubectl -n shop create configmap orders-table --from-literal=TABLE=orders
```

Now approve the fix. `kubectl -n shop get jobs` then shows a new job, `migrate-rerun-…`, that is complete. The incident is resolved.

**If you approved it first:** the new run fails too. The incident then says "It was run again and failed too. Remove the cause first", and the button is no longer the filled one. Create the ConfigMap, then press **Run the job again** and approve it.

**Clean up:** `kubectl -n shop delete jobs --all && kubectl -n shop delete configmap orders-table`

### F10. A failed scheduled job

Its next run is a year away, so you run it once by hand.

**Do**

```bash
kubectl apply -f - <<'EOF'
apiVersion: batch/v1
kind: CronJob
metadata:
  name: yearly
  namespace: shop
spec:
  schedule: "0 0 1 1 *"
  jobTemplate:
    spec:
      backoffLimit: 0
      template:
        spec:
          restartPolicy: Never
          containers:
          - name: report
            image: busybox
            command: ["sh", "-c", "[ -n \"$SERVER\" ] && echo sent && exit 0; echo 'report server is not reachable'; exit 1"]
            envFrom:
            - configMapRef: {name: report-server, optional: true}
EOF
kubectl -n shop create job yearly-first --from=cronjob/yearly
```

**You should see:** one incident for the scheduled job `yearly`, not for `yearly-first`. The fix: run it once now.

Remove the cause, then approve the fix:

```bash
kubectl -n shop create configmap report-server --from-literal=SERVER=up
```

The new run works, and the incident is resolved.

**Clean up:** `kubectl -n shop delete cronjob yearly && kubectl -n shop delete configmap report-server`

### F11. A volume that is almost full

**On minikube** the storage doesn't say how full it is. ZELQORA must say that, and not that all is well.

**Do**

```bash
kubectl apply -f - <<'EOF'
apiVersion: v1
kind: PersistentVolumeClaim
metadata:
  name: full-data
  namespace: shop
spec:
  accessModes: [ReadWriteOnce]
  resources:
    requests:
      storage: 1Gi
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: disk-app
  namespace: shop
spec:
  selector:
    matchLabels: {app: disk-app}
  template:
    metadata:
      labels: {app: disk-app}
    spec:
      containers:
      - name: app
        image: busybox
        command: ["sh", "-c", "dd if=/dev/zero of=/data/fill bs=1M count=900; sleep 36000"]
        volumeMounts:
        - {name: data, mountPath: /data}
      volumes:
      - name: data
        persistentVolumeClaim: {claimName: full-data}
EOF
```

**You should see on minikube:** after about 6 minutes, the **Pods** tab of the cluster lists the volume under **Not checked in this cluster**, with the reason.

**On a cloud cluster** (Amazon EKS, Azure AKS or Google GKE; the disk costs a little while it exists) you should see an incident that says the volume is at least 90% full. Where the storage can grow, the fix is **Make the volume bigger**, from 1Gi to 2Gi, and it always waits for approval. After it, this prints `2Gi`:

```bash
kubectl -n shop get pvc full-data -o jsonpath='{.spec.resources.requests.storage}{"\n"}'
```

**Clean up:** `kubectl -n shop delete deployment/disk-app pvc/full-data`

### F12. A pod that is stuck deleting

**Do**

```bash
kubectl -n shop create deployment stuck --image=nginx:alpine
kubectl -n shop rollout status deployment stuck
POD=$(kubectl -n shop get pods -l app=stuck -o name)
kubectl -n shop patch "$POD" -p '{"metadata":{"finalizers":["example.com/test"]}}'
kubectl -n shop delete "$POD" --wait=false
```

**You should see**

- After about 6 minutes, an incident that says the pod is stuck deleting.
- The fix: **Clear finalizers**. It warns that this skips a clean-up step, and asks first.

Approve it. Then `kubectl -n shop get pods` shows only the new `stuck` pod.

**Clean up:** if you didn't approve it, first run `kubectl -n shop patch "$POD" -p '{"metadata":{"finalizers":null}}'`. Then `kubectl -n shop delete deployment stuck`.

### F13. Problems without an automatic fix

ZELQORA must say what to do, and not offer a fix that can't help.

**Do**

```bash
kubectl -n shop run lonely --image=busybox --restart=Always -- sh -c 'echo "stopped"; exit 1'
kubectl -n shop create deployment private --image=zelqora-test/no-such-private-app:1
kubectl -n shop create deployment newapp --image=nginx:does-not-exist
```

**You should see**

| App | What ZELQORA says |
|---|---|
| `lonely` | It doesn't belong to a Deployment, StatefulSet or DaemonSet, so there is no automatic fix |
| `private` | The registry refused the login: add or fix the image pull secret |
| `newapp` | The image can't be downloaded, and there is no earlier version: check the name and the tag |

None of them has a button that runs a fix.

**Clean up:** `kubectl -n shop delete pod/lonely deployment/private deployment/newapp`

### F14. An app that was killed, but not for its memory

Needs agent 1.25.0 or newer ([C5](#c5-update-the-agent)). Older ones called this out of memory.

**Do**

```bash
kubectl -n shop create deployment killed --image=busybox -- sh -c 'sleep 5; exit 137'
```

**You should see**

- Within a minute, an incident for `killed`. It doesn't say that the app ran out of memory.
- What's wrong: it was killed (exit code 137), but Kubernetes doesn't say that it ran out of memory.
- No button that raises the memory limit.

**Clean up:** `kubectl -n shop delete deployment killed`

### F15. A startup step that never finishes

Needs agent 1.25.0 or newer ([C5](#c5-update-the-agent)). The app has an init container that waits for a database that doesn't exist.

**Do**

```bash
kubectl -n shop apply -f - <<'EOF'
apiVersion: apps/v1
kind: Deployment
metadata: {name: waits}
spec:
  selector: {matchLabels: {app: waits}}
  template:
    metadata: {labels: {app: waits}}
    spec:
      initContainers:
        - name: wait-for-db
          image: busybox
          command: ["sh", "-c", "while true; do echo 'waiting for orders-db'; sleep 5; done"]
      containers:
        - {name: app, image: nginx:alpine}
EOF
```

**You should see**

- Nothing for 15 minutes. That is on purpose: some init containers do long work, such as moving data.
- Then an incident that names `wait-for-db`, with its log: `waiting for orders-db`.
- No automatic fix. ZELQORA says to look for what it waits for.

To wait only one minute, stop the agent, run `export INIT_AFTER_SECONDS=60` in its terminal, and start it again there.

**Clean up:** `kubectl -n shop delete deployment waits`. The incident closes by itself.

### F16. A Service that leads to no pod

Needs agent 1.26.0 or newer ([C5](#c5-update-the-agent)). The app runs fine, but two Services don't reach it: one looks for the wrong label, the other for a port name the app doesn't have.

**Do**

```bash
kubectl -n shop create deployment checkout --image=nginx:alpine --port=80
kubectl -n shop create service clusterip checkout --tcp=80:80
kubectl -n shop set selector service/checkout app=chekout
kubectl -n shop expose deployment checkout --name=checkout-web --port=80 --target-port=web
kubectl -n shop expose deployment checkout --name=checkout-good --port=80
```

**You should see**

- Nothing for 5 minutes, so an update or a new app doesn't count.
- Then an incident for the Service `checkout`: no pod has the label `app=chekout`, and the pods of Deployment `checkout` have `app=checkout`.
- An incident for the Service `checkout-web`: its pods have no port named `web`.
- No incident for `checkout-good`, and none for the app itself.
- No button that runs a fix. ZELQORA says what to compare.

To wait only 30 seconds, stop the agent, run `export SERVICE_AFTER_SECONDS=30` in its terminal, and start it again there.

**Then:** put the label right, and the first incident closes with the next report:

```bash
kubectl -n shop set selector service/checkout app=checkout
```

**Then let the app crash.** It gets one incident, which also names its Services, and they get none of their own:

```bash
kubectl -n shop patch deployment checkout --type=json -p '[{"op":"add","path":"/spec/template/spec/containers/0/command","value":["sh","-c","sleep 5; exit 1"]},{"op":"add","path":"/spec/strategy","value":{"type":"Recreate"}}]'
```

**Scaled to zero is no problem:** run `kubectl -n shop scale deployment checkout --replicas=0`, and all of these incidents close.

**Clean up:** `kubectl -n shop delete deployment/checkout service/checkout service/checkout-web service/checkout-good`

### F17. A web address that leads nowhere

Needs agent 1.27.0 or newer ([C5](#c5-update-the-agent)). The app runs fine, but two addresses don't reach it: one names a Service that doesn't exist, the other a port its Service doesn't have. The addresses needn't work, and the cluster needs no Ingress controller: ZELQORA looks at what they point to.

**Do**

```bash
kubectl -n shop create deployment store --image=nginx:alpine --port=80
kubectl -n shop expose deployment store --port=80
kubectl -n shop create ingress store-typo --rule="store.example.com/*=stoer:80"
kubectl -n shop create ingress store-port --rule="port.example.com/*=store:81"
kubectl -n shop create ingress store-good --rule="good.example.com/*=store:80"
```

**You should see**

- Nothing for 5 minutes, as in F16. The same `export SERVICE_AFTER_SECONDS=30` makes it 30 seconds.
- An incident for the Ingress `store-typo`: `store.example.com/` leads to Service `stoer`, which doesn't exist, and there is a Service `store`.
- An incident for the Ingress `store-port`: Service `store` has no port 81, it has 80.
- No incident for `store-good`, and no button that runs a fix.

**Then:** put the first one right, and its incident closes with the next report:

```bash
kubectl -n shop create ingress store-typo --rule="store.example.com/*=store:80" --dry-run=client -o yaml | kubectl apply -f -
```

kubectl warns that the Ingress wasn't created with `apply`. That is fine.

**Then let the Service lead nowhere:**

```bash
kubectl -n shop set selector service/store app=stoer
```

After 5 minutes there is one new incident, for the Service `store`. It names the addresses `good.example.com/` and `store.example.com/`, and their Ingresses get none.

**Clean up:** `kubectl -n shop delete deployment/store service/store ingress/store-typo ingress/store-port ingress/store-good`

### F18. A certificate that expires

Needs agent 1.28.0 or newer ([C5](#c5-update-the-agent)), and a program that answers for Ingresses. On minikube this turns one on:

```bash
minikube addons enable ingress
sudo apt-get update && sudo apt-get install -y faketime
```

**Do:** make a certificate for 90 days that already has 80 of them behind it, and use it for an address:

```bash
faketime '80 days ago' openssl req -x509 -newkey rsa:2048 -nodes -days 90 -subj "/CN=secure.example.com" -addext "subjectAltName=DNS:secure.example.com" -keyout old.key -out old.crt
kubectl -n shop create secret tls secure-tls --cert=old.crt --key=old.key
kubectl -n shop create deployment secure --image=nginx:alpine --port=80
kubectl -n shop expose deployment secure --port=80
kubectl -n shop create ingress secure --class=nginx --rule="secure.example.com/*=secure:80,tls=secure-tls"
```

**You should see**

- After a minute or so, `kubectl -n shop get ingress secure` shows an address. Until then, the cluster's **Pods** tab names `secure.example.com` under **Not checked in this cluster**.
- Within about 5 minutes after that, an incident for the Ingress `secure`: `secure.example.com` shows a certificate that expires in 10 days, with the exact date, and its Secret is `secure-tls`.
- No button that runs a fix.

**Then:** replace the certificate with a new one. The incident closes within about 5 minutes:

```bash
openssl req -x509 -newkey rsa:2048 -nodes -days 90 -subj "/CN=secure.example.com" -addext "subjectAltName=DNS:secure.example.com" -keyout new.key -out new.crt
kubectl -n shop create secret tls secure-tls --cert=new.crt --key=new.key --dry-run=client -o yaml | kubectl apply -f -
```

To wait only 30 seconds instead of 5 minutes, stop the agent, run `export CERTIFICATE_RECHECK_SECONDS=30` in its terminal, and start it again there.

**Then a certificate that cert-manager can't get.** Stop the agent, run `export CERTIFICATE_AFTER_SECONDS=60` (an hour otherwise), and start it again. Install cert-manager and ask for a certificate from an issuer that doesn't exist:

```bash
kubectl apply -f https://github.com/cert-manager/cert-manager/releases/download/v1.22.0/cert-manager.yaml
kubectl -n cert-manager rollout status deployment/cert-manager-webhook --timeout=180s
kubectl apply -f - <<'YAML'
apiVersion: cert-manager.io/v1
kind: Certificate
metadata: {name: nobody, namespace: shop}
spec: {secretName: nobody, dnsNames: [nobody.example.com], issuerRef: {name: missing}}
YAML
```

The agent looks for cert-manager every 10 minutes, so start it again once more if you don't want to wait. Then, after about a minute, there is an incident for the Certificate `nobody`: cert-manager hasn't issued it yet, and what cert-manager says about it.

**Clean up:** `kubectl -n shop delete certificate/nobody deployment/secure service/secure ingress/secure secret/secure-tls`, then `kubectl delete -f https://github.com/cert-manager/cert-manager/releases/download/v1.22.0/cert-manager.yaml`, and `rm old.key old.crt new.key new.crt`.

### F19. An app that asks for more than it uses

Needs agent 1.29.0 or newer ([C5](#c5-update-the-agent)) and `metrics-server`.

ZELQORA measures an app for 24 hours before it names it. To wait only 5 minutes, stop the agent, run `export COST_MEASURED_SECONDS=300` in its terminal, and start it again there.

**Do**

```bash
kubectl -n shop create deployment idle --image=nginx:alpine
kubectl -n shop set resources deployment idle --requests=cpu=300m,memory=400Mi
```

Wait about 7 minutes, then open **Costs**.

**You should see**

- Before the 5 minutes are over, under **Apps that ask for too much**, for how long the agent of your cluster has measured.
- Then `shop/idle`, with the most it used, **Measured for 5 min** or more, 0.1 cores and 128 MiB as enough, and a saving that is called estimated.

**Then**

1. Press **Propose a lower request**. The row says **Waiting for approval**, and nothing changed yet.
2. Press **Open Approvals**. The card says what the app asks for now and then, for how long it was measured, and that its pods are replaced. Approve it.
3. This prints `100m` and `128Mi`:

   ```bash
   kubectl -n shop get deployment idle -o jsonpath='{.spec.template.spec.containers[0].resources.requests}'
   ```

4. On **Costs**, the app is gone from the list after the next report.

**Now an app that can't do with less.** It is ready only while it asks for 300m:

```bash
kubectl apply -f - <<'YAML'
apiVersion: apps/v1
kind: Deployment
metadata: {name: needs-it, namespace: shop}
spec:
  selector: {matchLabels: {app: needs-it}}
  template:
    metadata: {labels: {app: needs-it}}
    spec:
      containers:
        - name: web
          image: nginx:alpine
          resources: {requests: {cpu: 300m}}
          env:
            - name: ASKS
              valueFrom: {resourceFieldRef: {containerName: web, resource: requests.cpu, divisor: 1m}}
          readinessProbe:
            exec: {command: [sh, -c, '[ "$ASKS" -ge 300 ]']}
YAML
```

Wait about 7 minutes, propose the lower request and approve it. After 2 to 3 minutes, **Costs** says **Not lowered** and why, and `kubectl -n shop get pods` shows `needs-it` as ready. The app asks for 300m again.

**Clean up:** `kubectl -n shop delete deployment idle needs-it`. Then stop the agent, run `unset COST_MEASURED_SECONDS`, and start it again.

---

## Decisions and rules

These use the app of [F1](#f1-out-of-memory). Delete it first if it is still there: `kubectl -n shop delete deployment memtest --ignore-not-found`.

### D1. Approve after a dry run

**Do:** create the app of F1. When the fix waits on **Approvals**, look at the card. If there is no dry run yet, press **Run a dry run**.

**You should see**

- The card says what changes, whether it can be undone, and what happens if it fails.
- The dry run says **Passed**. Until you approve, the limit is still `32Mi` (the command is in F1).
- After **Approve**, the limit is `288Mi`.

### D2. Reject

**Do**

1. Create the app of F1 and wait for the fix.
2. Press **Reject**.
3. Wait 5 minutes.
4. Release a new version: `kubectl -n shop set env deployment memtest VERSION=2`

**You should see**

- After step 2, nothing changes in the cluster, and the incident says who rejected the fix.
- After step 3, ZELQORA hasn't proposed it again. You can still start it yourself.
- After step 4, ZELQORA proposes a fix again, because it is another version. (Only when it prepares fixes by itself.)

### D3. Let a fix expire

**Do:** create the app of F1, wait for the fix, and leave it for 24 hours. The cluster must stay connected.

**You should see:** the fix moves to **Recent fixes** as expired, decided by nobody. Nothing changed in the cluster.

A faster variant: delete the app instead of waiting. The fix then expires by itself, because its error is gone.

### D4. Run without asking

**Do**

1. On **Automation**, **Rules**, choose **Run without asking** and save.
2. Create the app of F1. If ZELQORA doesn't prepare fixes by itself, start the fix on the cluster's **Pods** tab.

**You should see:** the fix runs at once, without **Approvals**, and is listed there under **Recent fixes** with "No approval needed". A failed job (F9) still waits.

**Clean up:** choose **Ask first** again and save.

### D5. No fixes

**Do:** choose **No fixes** and save. Create the app of F1, and try to start the fix on the cluster's **Pods** tab.

**You should see:** the incident is there, with its cause. Nothing runs, and ZELQORA says that this cluster's rules allow no fixes. The limit is still `32Mi`.

**Clean up:** choose **Ask first** again and save.

### D6. Limit the kinds and the places

**Do**

1. On **Rules**, open **Allowed fixes** and untick **Raise the memory limit**. Save. Try the fix of F1.
2. Allow it again. Open **Limits** and set **Namespaces** to `payments`. Save. Try it again.

**You should see:** both times ZELQORA refuses and says why. The limit is still `32Mi`.

**Clean up:** set **Namespaces** back to `*` and save.

### D7. Run a runbook

**Do**

1. Create a healthy app and note its pod's name:

   ```bash
   kubectl -n shop create deployment rb-app --image=nginx:alpine
   kubectl -n shop rollout status deployment rb-app
   kubectl -n shop get pods -l app=rb-app -o name
   ```

2. On **Automation**, **Rules**, open **Allowed fixes**, tick **Change the number of pods**, and save.
3. On **Automation**, **Runbooks**, find **Scale to 3 copies** under **Ready-made runbooks**. Press **Use this one**, then **Create runbook**.
4. Press **Run** beside it. Choose the cluster, the namespace `shop`, and the pod's name without `pod/`.
5. Approve it.

**You should see:** the card on **Approvals** lists the three steps before you approve. Afterwards `kubectl -n shop get deployment rb-app` shows `3/3`, and the run is completed.

**Clean up:** `kubectl -n shop delete deployment rb-app`, delete the runbook, and take the permission away again.

### D8. A runbook for one kind of problem

**Do**

1. On **Runbooks**, use the ready-made **More memory, then check again**. Under **Propose it for these errors**, **Out of memory (OOMKilled)** is chosen already. Save it.
2. Create the app of F1.

**You should see:** ZELQORA proposes the runbook instead of its own fix, and it waits for approval. After you approve it, the limit is `288Mi`.

**Clean up:** delete the runbook, or F1 keeps using it.

---

## Git

You need a **test repository** on GitHub, not one that real apps use. These steps use a folder `k8s`, and assume that you cloned the repository into your codespace:

```bash
cd ~ && git clone https://github.com/<you>/<test-repository>.git zelqora-test
```

For pull requests, make a GitHub token that can reach **only** this repository, with **Contents** and **Pull requests** set to read and write. Give it a short life.

### G1. Connect a repository and see a difference

**Do**

1. Add this file to the repository as `k8s/rolltest.yaml`:

   ```yaml
   apiVersion: apps/v1
   kind: Deployment
   metadata:
     name: rolltest
     namespace: shop
   spec:
     replicas: 1
     selector:
       matchLabels:
         app: rolltest
     template:
       metadata:
         labels:
           app: rolltest
       spec:
         containers:
           - name: rolltest
             image: busybox:1.36
             command: ["sh", "-c", "echo started && sleep 36000"]
   ```

2. Apply it: `cd ~/zelqora-test && git pull && kubectl apply -f k8s/rolltest.yaml`
3. On **Changes**, **GitOps Drift**, press **Connect a repository**. Enter its address, the folder `k8s` and the token, choose your test cluster, and press **Connect**.
4. Change the cluster, but not Git: `kubectl -n shop scale deployment rolltest --replicas=2`
5. Press **Refresh**.

**You should see:** first no difference for `rolltest`. After step 5, one: Git says 1 copy and the cluster runs 2, with a command that puts it back.

**Clean up:** `kubectl apply -f k8s/rolltest.yaml`. Keep the repository connected for G2 and G3.

### G2. A memory fix as a pull request

**Do**

1. On **GitOps Drift**, press **Settings** on the repository, switch on **Fixes as pull requests**, and save.
2. Add a file `k8s/gittest.yaml` with the app of [F1](#f1-out-of-memory), named `gittest` everywhere instead of `memtest`. Then:

   ```bash
   cd ~/zelqora-test && git pull && kubectl apply -f k8s/gittest.yaml
   ```

3. When the fix waits on **Approvals**, press **Send to Git instead**. Read the change, and press **Open the pull request**.
4. Merge the pull request on GitHub.
5. Apply it: `cd ~/zelqora-test && git pull && kubectl apply -f k8s/gittest.yaml`

**You should see**

- Before you confirm, the exact line: `32Mi` becomes `288Mi`. A comment on that line stays.
- The pull request on GitHub changes only that line.
- Until step 5 nothing changes in the cluster, and the fix is shown as waiting in Git. Merging alone isn't enough, unless Argo CD or Flux applies it.
- After step 5, ZELQORA notices the change, and the incident is resolved.

**Clean up:** `kubectl -n shop delete deployment gittest`, and delete the file in the repository.

### G3. A rollback as a pull request

**Do**

1. Start with `rolltest` from G1, running.
2. In the repository, change its image to `busybox:does-not-exist`. Then:

   ```bash
   cd ~/zelqora-test && git pull && kubectl apply -f k8s/rolltest.yaml
   ```

3. When the fix waits, press **Send to Git instead** and continue as in G2.

**You should see:** the pull request puts `busybox:1.36` back and changes nothing else. After you merged and applied it, the app runs, and the incident is resolved.

**Clean up:** `kubectl -n shop delete deployment rolltest`, and delete the file in the repository.

### G4. A Helm chart

**Do**

1. Add a small chart to the repository:

   `charts/helmtest/Chart.yaml`

   ```yaml
   apiVersion: v2
   name: helmtest
   description: A small app to test ZELQORA with
   version: 0.1.0
   ```

   `charts/helmtest/values.yaml`

   ```yaml
   image:
     repository: busybox
     tag: "1.36"
   memory: 32Mi
   ```

   `charts/helmtest/templates/deployment.yaml`

   ```yaml
   apiVersion: apps/v1
   kind: Deployment
   metadata:
     name: {{ .Release.Name }}-web
   spec:
     selector:
       matchLabels:
         app: {{ .Release.Name }}-web
     template:
       metadata:
         labels:
           app: {{ .Release.Name }}-web
       spec:
         containers:
           - name: web
             image: "{{ .Values.image.repository }}:{{ .Values.image.tag }}"
             command: ["sh", "-c", "dd if=/dev/zero of=/dev/null bs=40M count=1 && echo started && sleep 36000"]
             resources:
               limits:
                 memory: {{ .Values.memory }}
   ```

2. Install it:

   ```bash
   cd ~/zelqora-test && git pull && helm upgrade --install demo charts/helmtest -n shop
   ```

3. Connect the repository a second time, now with the folder `charts/helmtest`, and switch on **Fixes as pull requests** for it.
4. When the fix for `demo-web` waits, press **Send to Git instead** and open the pull request.
5. Merge it and run the command of step 2 again.

**You should see:** the pull request changes only `memory` in `values.yaml`, from `32Mi` to `288Mi`. After step 5 the app runs, and the incident is resolved.

**Clean up:** `helm uninstall demo -n shop`

### G5. Several repositories

**Do:** connect two repositories, or two folders of one. In the settings of the second, choose another cluster.

**You should see:** each has its own branch, folder and settings. Each is compared only with its own clusters. Removing one leaves the other as it was.

---

## People and access

You need a **second email address**, and a private browser window, so that you can be signed in twice.

### A1. A new customer

Only for who runs the server: your address must be in `OPERATOR_EMAILS`.

**Do**

1. Under **Settings**, **This server**, invite the second address as a new customer, and press **Invite customer**.
2. Open the link in the email in the private window, and create the account.

**You should see**

- The new person is the admin of an empty organization. They see none of your clusters, incidents or people.
- You don't see theirs.

Somebody who is already in an organization must be removed there first.

### A2. Invite somebody

**Do**

1. Under **Settings**, **People**, enter the second address, choose the role **Viewer**, and press **Create invite**.
2. Open the link in the email in the private window, and create the account.
3. Open the same link again.

**You should see:** the person is listed under **Members** as a viewer, and sees your clusters. The link doesn't work a second time.

### A3. What each role may do

**Do:** with the person of A2, open **Clusters**, **Approvals** and **Rules** in the private window. Then make them **Operator**, and after that **Admin**. Reload their page each time.

| | Viewer | Operator | Admin |
|---|---|---|---|
| Sees clusters, incidents and fixes | yes | yes | yes |
| Connects a cluster, approves and starts fixes | no | yes | yes |
| Changes the rules, runbooks, people and alerts | no | no | yes |
| Reads the audit log | no | no | yes |

**You should see:** exactly that. Where somebody may not do something, the page says so, or doesn't offer it.

### A4. Suspend somebody

**Do:** under **People**, press **Suspend** beside the person of A2 and confirm. Use their window. Then press **Let back in**.

**You should see:** they are signed out with their next click and can't sign in. After **Let back in** they can.

### A5. Forgot password

**Do:** sign out in the private window. Press **Forgot password?**, enter the address, and open the link in the email. Choose a new password. Then open the link again.

**You should see:** the new password works and the old one doesn't. Other devices are signed out. The link works once, and for one hour. For an address without an account, the page says the same as for one with an account.

### A6. Two-factor

**Do**

1. Under **Settings**, **Your account**, press **Set up two-factor authentication**, and scan the code with an authenticator app.
2. **Save the recovery codes.**
3. Sign out and in again.
4. Sign out, and sign in with a recovery code instead of the app. Do it again with the same code.

**You should see:** signing in asks for a code. A recovery code works once.

To test it for everybody: under **Settings**, **Sign-in**, require it. The person of A2 has to set it up at their next sign-in. Make it optional again afterwards.

### A7. Delete an organization

**Only with the throwaway organization of A1, never with your own.** It can't be undone.

**Do:** in the private window, under **Settings**, **Your data**, press **Delete organization…**. Read the list, type the organization's name and the password, and press **Delete everything**.

**You should see:** the person is signed out, and can't sign in any more. Your own organization is unchanged.

---

### A8. Only some clusters

You need two clusters: the test cluster, and a [demo cluster](#c6-the-demo-cluster). Do this before A7, which deletes the organization.

**Do**

1. Under **Settings**, **People**, make the person of A2 a **Viewer**. Press **Choose** beside them, untick **All clusters, including ones added later**, tick only the demo cluster, and press **Save**.
2. Reload their window. Open **Overview**, **Clusters**, **Incidents**, **Approvals**, **Costs**, and **Reports** there.
3. Open the test cluster yourself, copy the address, and open it in their window.
4. Make them an **Operator**, and reload their window.
5. Press **Choose** again, tick **All clusters, including ones added later**, and press **Save**. Reload their window.

**You should see**

- After step 2, only the demo cluster, its problems and its costs. **Clusters**, **Costs** and **Reports** say that an admin chose what they see. **Settings**, **Your account** says it too.
- After step 3, a message that the cluster was removed or that they can't see it.
- After step 4, they can approve fixes of the demo cluster, but there is no **Connect a cluster**.
- After step 5, both clusters. Under **Audit log** you find both changes, with the clusters before and after.

### A9. A team

Needs the two clusters and the person of A8. Do this before A7 too.

**Do**

1. Under **Settings**, **People**, press **New team**. Name it `Everybody`, leave the role **Viewer** and all clusters, and tick the person. Press **See what changes**, then **Create the team**.
2. Make a second team, `Demo`: the role **Operator**, only the demo cluster, and the same person. Read what it says before you press **Create the team**.
3. Reload their window. Open **Clusters**, then each of the two clusters.
4. Look at the person under **Members**.
5. Press **Delete** beside `Demo`, read what changes, and press **Delete the team**. Reload their window.
6. Delete `Everybody` too. Then set the person's role and clusters by hand, as they were before.

**You should see**

- In step 2, before you press the button: the person goes from Viewer to Operator, and is an operator of the demo cluster only.
- After step 3: they see both clusters, but only the demo cluster has **Diagnose and fix**. There is no **Connect a cluster**.
- After step 4: their role says **from Demo**, and there is nothing to choose for the role or the clusters.
- After step 5: they are a Viewer, and still see both clusters.
- After step 6, you can choose their role and clusters again. Under **Audit log** you find the teams, and each change of what the person may do.

### A10. An API key

Needs the demo cluster and one more, and a terminal (the Codespace's is fine).

**Do**

1. Under **Settings**, **Your data**, press **New key** under **API keys**. Name it `Test`, choose **30 days**, untick all clusters and tick only the demo cluster. Press **Create the key**.
2. Copy the key. In the terminal, type `read -s KEY`, press Enter, paste the key and press Enter again. Nothing appears while you paste: that keeps it off the screen. Don't put the key in a screenshot.
3. Run these:

   ```bash
   curl -H "Authorization: Bearer $KEY" https://zelqora.dev/api/public/v1/clusters
   curl -H "Authorization: Bearer $KEY" https://zelqora.dev/api/public/v1/incidents
   curl -H "Authorization: Bearer $KEY" https://zelqora.dev/api/v1/clusters
   ```

4. Reload the page, and look at the key in the list.
5. Press **Withdraw** beside it, then **Confirm withdraw**. Run the first command again.

**You should see**

- After step 3: the first answer has only the demo cluster, with `"demo": true`. The second has only that cluster's incidents. The third is refused: a key opens only the public addresses.
- After step 4: the key itself is gone, and only its last four characters are left. **Last used** has a time.
- After step 5: the answer asks for a valid API key.
- Under **Audit log**: the key created, used and withdrawn.

## Signing in with Okta

Okta is a service companies use to manage who works there and what they may open. These tests use a free Okta account for trying things out. Do them in order: each one builds on the one before. About an hour for all four.

The names of Okta's buttons come from Okta's documentation and can change. If one is called something else, write it down, and correct it here.

### Before S1

1. **Two free places in your organization.** Open **Settings**, **Plan**. The Free plan has 3 people. If there is no room for two more, suspend somebody under **People**, and let them back in afterwards.
2. **An Okta account.** Open <https://developer.okta.com/signup/>, choose **Sign up for Integrator Free Plan**, and follow the email Okta sends. Okta asks for a business email address and can refuse a private one. Setting up a second factor for yourself is part of it.
3. **Okta's admin page.** Sign in to your new Okta address. If you see your apps and not the menu **Directory** and **Applications**, press **Admin** at the top right.
4. **Two test people.** In Okta, open **Directory**, **People**, and press **Add person**. Do this twice:

   | Field | First person | Second person |
   |---|---|---|
   | First name, Last name | Anna Test | Ben Test |
   | Username, Primary email | `you+anna@gmail.com` | `you+ben@gmail.com` |

   Use your own address in front of the `+`. Gmail delivers both to your own inbox, and Okta and ZELQORA treat them as two people. Tick **I will set password**, choose one, and untick **User must change password on first login**. Then press **Save**.

**Don't give yourself the app in Okta.** The address that runs the ZELQORA server can only sign in with its password, and ZELQORA refuses it here on purpose. Your own sign-in doesn't change during these tests.

Use a **private window** for Anna and Ben, so that you stay signed in as yourself in the normal one.

### S1. Sign in through Okta

**Do, in ZELQORA**

1. Open **Settings**, **Sign-in**. Under **Single sign-on with SAML**, press **Set up SAML**. Leave this page open.

**Do, in Okta**

2. Open **Applications**, **Applications**, and press **Create App Integration**. If Okta asks which wizard, choose **Classic experience**. Choose **SAML 2.0** and press **Next**.
3. App name: `ZELQORA test`. Press **Next**.
4. Fill in these fields and leave everything else as it is:

   | In Okta | What to enter |
   |---|---|
   | Single sign-on URL | In ZELQORA: **Assertion consumer service (ACS / Reply URL)** |
   | Audience URI (SP Entity ID) | In ZELQORA: **Entity ID (Audience URI)** |
   | Name ID format | EmailAddress |
   | Application username | Okta username |

5. Press **Next**. Say that it is an internal app you created, and press **Finish**.
6. On the app's **Sign On** tab, press **View SAML setup instructions**. Leave that page open.
7. On the app's **Assignments** tab, press **Assign**, **Assign to People**, and choose Anna only.

**Do, in ZELQORA again**

8. Fill in the form with what Okta's instructions show:

   | In ZELQORA | In Okta's instructions |
   |---|---|
   | **Name shown at sign-in** | Type `Okta` |
   | **Identity provider’s entity ID (issuer)** | Identity Provider Issuer |
   | **Identity provider’s sign-in address (SSO URL, HTTP-Redirect)** | Identity Provider Single Sign-On URL |
   | **Signing certificate (PEM; add a second one while you replace it)** | X.509 Certificate, with its BEGIN and END lines |

   Keep **Role of new members** on **Viewer**, and **Create an account at somebody’s first sign-in** ticked.
9. Tick **Let members sign in with SAML** and press **Save SAML settings**. Copy the **Organization ID** that now appears.
10. In a private window, open ZELQORA and press **Sign in with SSO**. Enter the Organization ID and press **Continue with Okta (SAML)**. Sign in to Okta as Anna. If Okta asks her for a second factor, set one up, for example in an authenticator app.

**You should see**

- After step 9: **On**, and "Members can sign in with Okta."
- After step 10: the doors open, and Anna is signed in to ZELQORA without a ZELQORA password.
- Under **Settings**, **People**, in your own window: Anna, as a Viewer. Her name is the first part of her address, because these steps send nothing else.
- On **Changes**, **Audit Log**: **Sign-in with SSO (SAML)**.

**Also try:** in Okta's own page, as Anna, press the tile of the app. ZELQORA answers that the sign-in wasn't started from ZELQORA. That is right: it only accepts sign-ins that start on its own page.

### S2. Okta adds an account

Needs S1.

**Do, in ZELQORA**

1. Open **Settings**, **Sign-in**. Under **Automatic accounts (SCIM)**, press **Set up SCIM**, and then **Create a SCIM token**. Copy the token: it is shown only once. Don't put it in a screenshot.
2. Under **Single sign-on with SAML**, press **Change the SAML settings**, untick **Create an account at somebody’s first sign-in**, and save. From now on, only Okta adds people.

**Do, in Okta**

3. Open the app's **General** tab. Beside **App Settings**, press **Edit**, set **Provisioning** to **SCIM**, and press **Save**. If there is no such choice, Okta has to turn it on for your account: see [If Okta does nothing](#if-okta-does-nothing).
4. Open the new **Provisioning** tab, **Integration**, and press **Edit**:

   | In Okta | What to enter |
   |---|---|
   | SCIM connector base URL | In ZELQORA: **SCIM base URL (Tenant URL)** |
   | Unique identifier field for users | `userName` |
   | Supported provisioning actions | Tick Push New Users, Push Profile Updates and Push Groups |
   | Authentication Mode | HTTP Header |
   | Authorization | The token |

5. Press **Test Connector Configuration**, and then **Save**. If the test says 401, put the word `Bearer` and a space in front of the token.
6. Still under **Provisioning**, open **To App** and press **Edit**. Turn on **Create Users**, **Update User Attributes** and **Deactivate Users**, and press **Save**.
7. On **Assignments**, assign the app to Ben.

**You should see**

- After step 5: Okta says that the connector works.
- Within a minute after step 7: Ben under **Settings**, **People**, as an active Viewer, although he never signed in.
- On the **Audit Log**: **User added through SCIM**.
- Ben can sign in the way Anna did.

Okta may mark Anna, because she got the app before this was set up. She can still sign in. If Okta offers **Provision User** beside her, press it, and it takes over her account too.

**Also try:** change Ben's last name in Okta. ZELQORA shows the new name within a minute.

### S3. A group gives a role

Needs S2.

**Do**

1. In Okta, open **Directory**, **Groups**, and add a group `zelqora-operators`. Put Ben in it. Don't use this group to assign the app: Okta doesn't support one group for both.
2. On the app's **Push Groups** tab, press **Push Groups**, **Find groups by name**, choose the group, and press **Save**.
3. In ZELQORA, reload **Settings**, **Sign-in**. Under **Groups and roles**, give the group the role **Operator**. ZELQORA first says whose role that changes. Press **Give the role Operator**.
4. Look at Ben under **People**.
5. If you have two clusters: press **Choose** beside the group's clusters, choose only one, press **See what changes** and **Save the clusters**. Look at Ben again.
6. In Okta, take Ben out of the group. Wait a minute, and look again.

**You should see**

- After step 2: the group in ZELQORA, with 1 member and no role. Nobody's role has changed.
- In step 3: Ben's name, from Viewer to Operator, before you press the button.
- After step 4: Ben is an Operator.
- After step 5: Ben's clusters are the one you chose.
- After step 6: Ben is a Viewer again. If you did step 5, he sees no cluster until you choose some for him.

### S4. Somebody leaves the company

Needs S2. This is the test that matters most: whoever leaves must lose access at once, without anybody thinking of ZELQORA.

**Do**

1. Sign in as Ben in a private window and leave it open.
2. In Okta, take the app away from Ben: on **Assignments**, press the cross beside his name.
3. Wait a minute. In Ben's window, open another page of ZELQORA.
4. Try to sign in as Ben again.
5. Give Ben the app back in Okta.

**You should see**

- After step 2: Ben is **Suspended** under **People**, and the audit log says **User changed through SCIM**.
- After step 3: Ben's window is signed out.
- After step 4: he doesn't get in.
- After step 5: he is active again, and can sign in.

**Clean up after S1 to S4**

1. In ZELQORA, on **Sign-in**: set the group to **No role**, press **Take the role off**, and remove the group. Press **Change the SCIM settings**, and **Revoke** beside the token. Press **Change the SAML settings**, untick **Let members sign in with SAML** and save.
2. Under **People**, remove Anna and Ben, and let back in whoever you suspended before S1.
3. In Okta, deactivate the app. Okta closes a free account by itself when nobody signs in for 90 days.

### If Okta does nothing

| What you see | What it means |
|---|---|
| The connector test works, but assigning somebody changes nothing in ZELQORA. In Okta, **Reports**, **System Log** shows no line that starts with `application.provision` | Provisioning isn't running in your Okta account. Others reported this in 2026, and Okta fixed it for each account after a post on [its developer forum](https://devforum.okta.com/t/scim-provisioning-never-runs-on-the-integrator-trial-org/34854) |
| Okta shows a red mark beside somebody, with an error | Read the error there, and the same line on ZELQORA's **Audit Log**, which says why ZELQORA refused |
| "every place is taken" | The plan has no room: see step 1 of [Before S1](#before-s1) |
| "This address can't use single sign-on here" | You signed in to Okta as yourself. Use Anna or Ben in a private window |
| "The identity provider's answer is meant for a different service" | The **Entity ID** and the **ACS** address are swapped or cut off in Okta |
| "The identity provider's signature is not valid for the saved certificate" | Copy the certificate again, with its BEGIN and END lines |

Write what you saw in the issue of the round, without tokens or addresses.

---

## Everything else

### O1. An alert by email, Slack or Teams

**Do**

1. Under **Settings**, **Alerts**, press **Add destination**. Choose the channel, and enter the address. Press **Add destination**.
2. Press **Send a test** beside it.
3. Create the app of [F1](#f1-out-of-memory).
4. Stop the agent for two minutes, as in [C3](#c3-the-agent-goes-silent).

**You should see**

- The test message arrives, and the list says **Delivered**.
- One message for the incident. It says what broke, where, when and why. Its link opens that incident, after a sign-in if needed.
- One message about the silent agent, with a link to its cluster.
- The saved address is never shown in full again.

### O2. An alert from another tool

This plays the part of Alertmanager.

**Do**

1. Under **Settings**, **Alerts**, press **Add a tool**, choose **Alertmanager**, name it, and press **Create token**. Copy the token.
2. Find the cluster's ID: open the cluster, it is in the address of the page and in the commands on the tab **Agent and token**.
3. In a terminal. It asks for the token, so that it isn't kept in the history:

   ```bash
   printf 'Token: '; read -rs TOKEN; echo
   CLUSTER=cluster-xxxxxxxx
   send() {
     curl -sS -X POST https://zelqora.dev/api/v1/integrations/alertmanager/webhook \
       -H 'Content-Type: application/json' -H "X-Zelqora-Integration-Token: $TOKEN" \
       -d '{"alerts":[{"status":"'"$1"'","labels":{"alertname":"HighLatency","cluster_id":"'"$CLUSTER"'","namespace":"shop","pod":"checkout-test","severity":"critical"},"annotations":{"summary":"Checkout answers slowly"}}]}'
     echo
   }
   send firing
   ```

4. Later: `send resolved`

**You should see:** the first answer has one entry under `created_incidents`, and the incident "Checkout answers slowly" is on **Incidents**. After step 4 it is resolved.

**Clean up:** press **Revoke** beside the token. `send firing` is then refused.

### O3. Work on an incident

**Do:** create the app of F1 and open its incident. Press **Claim**. Look at it as the person of A2. Press **Release**. Press **Download postmortem**. Open **Timeline**.

**You should see:** the page goes from what happened, to why, the fix and the result. The other person sees who has it. The timeline lists every step, with times. The downloaded file says the same as the page.

### O4. The copilot

**Do**

1. With a failing app in `shop`, open the copilot at the top of the page and ask: "Are any pods failing?"
2. Ask: "Why does it fail?", with the name of the app. Then: "How do I fix it?"
3. Stop the agent as in C3, wait two minutes, and ask: "Is every cluster reporting?" Start the agent again afterwards.
4. On the incident, open **Ask the copilot about this incident** and ask: "What should I do?"

**You should see:** it names the app that really fails, and nothing that doesn't exist. It gives the cause that the incident shows too, with the error. Where it offers a fix, it is the same one as on the incident, and it runs only after you press **Send the fix**, under the same rules. For a failed job, a full volume or a request that is too high, it sends you to the incident's page instead. With the agent off, it says that the cluster sends no data and how old its last report is.

Try both with your own AI on, and off. Without one, answers come from the built-in rules.

### O5. What changed in the last 24 hours

**Do:** after a few of the tests above, open the cluster and choose **History**.

**You should see:** the incidents, changes and fixes in the right order on one time line. Where the agent was off (C3), the lines stop, and the page says from when to when.

### O6. Idle costs and the report

Needs `metrics-server`.

**Do**

1. Create an app that asks for much more than it uses:

   ```bash
   kubectl -n shop create deployment idle --image=nginx:alpine
   kubectl -n shop set resources deployment idle --requests=cpu=500m,memory=256Mi
   ```

2. After 5 minutes, open **Costs**, and then **Reports**.

**You should see**

- On **Costs**, the namespace `shop`, with what it asks for, what it uses, and an amount that is marked as an estimate.
- On **Reports**, the incidents and fixes of your tests, and how long they took. **Download** saves the same as a file.

**Clean up:** `kubectl -n shop delete deployment idle`

### O7. The audit log

**Do:** after a few of the tests above, open **Changes**, **Audit Log**. Press **Check again**.

**You should see:** who approved, rejected, invited and changed what, and when. The check says **Nothing was changed or removed**.

### O8. Download your data

**Do:** under **Settings**, **Your data**, press **Download all data**. Open the file in a text editor.

**You should see:** your clusters, incidents, fixes, people and audit log. No passwords, whole tokens or keys. Search the file for `zq_live_`: the audit log names a token by its first letters, such as `zq_live_AbCd...`, and never more than that.

**Clean up:** delete the file. It holds names and email addresses.

### O9. Security checks

**Do**

```bash
kubectl apply -f - <<'EOF'
apiVersion: apps/v1
kind: Deployment
metadata:
  name: risky
  namespace: shop
spec:
  selector:
    matchLabels: {app: risky}
  template:
    metadata:
      labels: {app: risky}
    spec:
      containers:
      - name: risky
        image: nginx:alpine
        securityContext: {privileged: true}
EOF
```

After a minute, open your account menu at the top right, then **Security checks**.

**You should see:** `risky` is listed as a privileged container, with what to do about it. After the clean-up it is gone.

**Clean up:** `kubectl -n shop delete deployment risky`

### O10. On a phone

**Do:** sign in on a real phone. With the app of F1 failing, go from the **Overview** to the incident, and approve its fix.

**You should see:** nothing is cut off, nothing has to be scrolled sideways, and every button is easy to press with a thumb.

### T1. Somebody new finds and fixes a problem

The most useful test of all. You need somebody who doesn't know ZELQORA, with an account as **Operator** ([A2](#a2-invite-somebody)).

**Do**

1. Create the app of [F1](#f1-out-of-memory), and wait until its incident is there.
2. Send them only this:

   > Something is wrong in one of our apps. Please open ZELQORA, find out what it is, and fix it. Say out loud, or write down, whatever you are unsure about.

3. Watch and don't help. Note the time, where they stop, what they read twice, and what they press by mistake.

**It worked when** they fixed it without a question to you. Write down every hesitation, also when they made it: each one is something to improve.

---

## Clean up everything

```bash
helm uninstall demo -n shop --ignore-not-found
kubectl delete namespace shop
```

If that hangs, a pod still has the finalizer of [F12](#f12-a-pod-that-is-stuck-deleting): see the clean-up there.

In ZELQORA:

- Set the **Rules** of the test cluster back to what you want.
- Delete the runbooks, the alert destinations and the tokens of these tests.
- Remove the repositories on **GitOps Drift**, and delete the GitHub token.
- Remove the people of A1 and A2.

Then stop the agent with Ctrl+C, and stop the codespace.

## Checklist for one round

Copy this into a new issue.

```markdown
Date:
ZELQORA version (Settings, Your account):
Agent version (Clusters, Show all details):
Cluster (for example minikube in Codespaces):

**Connecting**
- [ ] C1 Connect a cluster with the script
- [ ] C2 Connect a cluster with Helm
- [ ] C3 The agent goes silent
- [ ] C4 Replace the token
- [ ] C5 Update the agent
- [ ] C6 The demo cluster

**Problems and fixes**
- [ ] F1 Out of memory
- [ ] F2 An image that doesn't exist
- [ ] F3 A new version that crashes
- [ ] F4 An app that always crashes
- [ ] F5 A missing secret
- [ ] F6 An app that is never ready
- [ ] F7 A wrong start command
- [ ] F8 An app that asks for too much
- [ ] F9 A failed job
- [ ] F10 A failed scheduled job
- [ ] F11 A volume that is almost full
- [ ] F12 A pod that is stuck deleting
- [ ] F13 Problems without an automatic fix
- [ ] F14 An app that was killed, but not for its memory
- [ ] F15 A startup step that never finishes
- [ ] F16 A Service that leads to no pod
- [ ] F17 A web address that leads nowhere
- [ ] F18 A certificate that expires
- [ ] F19 An app that asks for more than it uses

**Decisions and rules**
- [ ] D1 Approve after a dry run
- [ ] D2 Reject
- [ ] D3 Let a fix expire
- [ ] D4 Run without asking
- [ ] D5 No fixes
- [ ] D6 Limit the kinds and the places
- [ ] D7 Run a runbook
- [ ] D8 A runbook for one kind of problem

**Git**
- [ ] G1 Connect a repository and see a difference
- [ ] G2 A memory fix as a pull request
- [ ] G3 A rollback as a pull request
- [ ] G4 A Helm chart
- [ ] G5 Several repositories

**People and access**
- [ ] A1 A new customer
- [ ] A2 Invite somebody
- [ ] A3 What each role may do
- [ ] A4 Suspend somebody
- [ ] A5 Forgot password
- [ ] A6 Two-factor
- [ ] A7 Delete an organization
- [ ] A8 Only some clusters
- [ ] A9 A team
- [ ] A10 An API key

**Signing in with Okta**
- [ ] S1 Sign in through Okta
- [ ] S2 Okta adds an account
- [ ] S3 A group gives a role
- [ ] S4 Somebody leaves the company

**Everything else**
- [ ] O1 An alert by email, Slack or Teams
- [ ] O2 An alert from another tool
- [ ] O3 Work on an incident
- [ ] O4 The copilot
- [ ] O5 What changed in the last 24 hours
- [ ] O6 Idle costs and the report
- [ ] O7 The audit log
- [ ] O8 Download your data
- [ ] O9 Security checks
- [ ] O10 On a phone
- [ ] T1 Somebody new finds and fixes a problem

**What didn't work** (test, what you saw, the time)
-
```
