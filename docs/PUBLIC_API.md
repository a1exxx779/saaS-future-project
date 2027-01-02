# The public API

Your own scripts and dashboards can read your clusters, incidents, fixes and costs from ZELQORA with an API key. A key only reads: it can't approve or start a fix, or change a setting.

These addresses are a promise. New fields and new addresses can be added to version 1, so let your script ignore a field it doesn't know. Nothing in it is renamed, removed or given another meaning. The rest of ZELQORA's API belongs to its website, can change at any time, and doesn't accept a key.

## Get a key

1. An admin opens **Settings**, **Your data**, and presses **New key** under **API keys**.
2. Give it a name that says what uses it, choose when it ends (a year at most) and which clusters it may read, and press **Create the key**.
3. Copy the key. It is shown once; ZELQORA keeps only a hash of it.

Make a key for each script, so you can withdraw one without stopping the others. Keep it where you keep passwords, never in a repository or a web page. Whoever has it reads what it reads.

- **Withdraw** stops a key at once.
- A key that ended is refused with a message that says when. Make a new one before that day: a key can't be made longer.
- A key stays when the admin who made it leaves. The list then says so, because they may have kept a copy.
- The audit log says who made or withdrew a key, and from which addresses it was used (an address once in 24 hours, up to 20 addresses for each key).

## Ask

Send the key in the `Authorization` header:

```bash
curl -H "Authorization: Bearer $ZELQORA_API_KEY" https://zelqora.dev/api/public/v1/clusters
```

Use your own server's address if you run ZELQORA yourself. The same list for tools that read OpenAPI is at `/api/public/v1/openapi.json`, without a key.

| Address | Answers with |
| --- | --- |
| `GET /api/public/v1/key` | The key's own name, end and clusters. Use it to check that a key works. |
| `GET /api/public/v1/clusters` | Your clusters and how each one is, the oldest first |
| `GET /api/public/v1/clusters/{cluster_id}` | One cluster, with what fails in it |
| `GET /api/public/v1/incidents` | Incidents, the newest first |
| `GET /api/public/v1/incidents/{incident_id}` | One incident, with its likely cause and its fixes |
| `GET /api/public/v1/fixes` | Fixes that were proposed, approved or done, the newest first |
| `GET /api/public/v1/costs` | What your clusters reserve and don't use, as an estimate, the most expensive first |

**Pages.** Clusters, incidents and fixes come in pages: `limit` (1 to 200, normally 50) and `offset` (how many to skip). The answer has `total`, how many there are, and `items`, this page.

**Filters.**

| For | Filter | Meaning |
| --- | --- | --- |
| Incidents | `status` | `open` or `resolved` |
| Incidents | `severity` | `critical` or `warning` |
| Incidents | `namespace` | Only this namespace |
| Incidents | `since_hours` | Open at some point in the last N hours |
| Fixes | `status` | One of the states below |
| Fixes | `since_hours` | Proposed in the last N hours |
| Both | `cluster_id` | Only this cluster |

**Limits.** 120 requests a minute for each key, and 600 a minute from one address. Above that the answer is 429; wait as many seconds as its `Retry-After` header says. Asking once a minute is plenty for a dashboard.

**When something is wrong.** The answer is JSON with `detail`, a sentence.

| Code | Meaning |
| --- | --- |
| 401 | The key is missing, wrong, withdrawn or ended |
| 404 | There is no such cluster or incident, or this key may not read it |
| 422 | A filter has a value that doesn't exist |
| 429 | Too many requests |

## What the answers hold

Every field is always there, and null when it isn't known. Times are in UTC, like `2027-01-02T19:38:38Z`. Nobody's name or email address is in an answer.

### The key

| Field | Meaning |
| --- | --- |
| `name`, `ends_at` | Its name, and when it stops working |
| `all_clusters` | True when it reads every cluster, including ones added later |
| `cluster_ids` | Otherwise, the clusters it reads |

### A cluster

| Field | Meaning |
| --- | --- |
| `id`, `name`, `provider` | Which cluster it is |
| `demo` | True for a demo cluster: nothing about it is real |
| `status` | `healthy`, `warning`, `critical`, `offline` (it stopped reporting), `unreachable` or `no_report` (it hasn't reported yet, or said something unknown) |
| `last_report_at` | When it last reported |
| `nodes`, `nodes_ready`, `pods` | From its last report |
| `problem_count` | How many things failed in its last report |
| `agent_version` | The version of its agent |
| `problems` | Only for one cluster: what fails in it |

**Look at `status` before the numbers.** With `offline`, `unreachable` and `no_report`, nothing is known about the cluster now, so 0 problems doesn't mean that it is well.

Each of its `problems` has:

| Field | Meaning |
| --- | --- |
| `type` | As Kubernetes or ZELQORA calls it, for example `CrashLoopBackOff` |
| `critical` | True for a pod that keeps crashing or ran out of memory |
| `namespace`, `name` | Where it is: a pod, or the job, volume, Service, route or certificate |
| `reason`, `message` | What the cluster said about it |
| `restarts` | How often the pod restarted |

### An incident

| Field | Meaning |
| --- | --- |
| `id`, `cluster_id`, `cluster_name` | Which incident, and in which cluster |
| `type`, `severity`, `message` | What is wrong; the severity is `critical` or `warning` |
| `status` | `open` or `resolved` |
| `namespace`, `name` | What fails, usually a pod |
| `opened_at`, `resolved_at` | When |
| `likely_cause` | Only for one incident: what ZELQORA takes for the cause. It can be wrong |
| `fixes` | Only for one incident: its fixes, the newest first |

### A fix

| Field | Meaning |
| --- | --- |
| `id`, `cluster_id`, `namespace`, `name` | Which fix, and where |
| `action` | What it does, in words |
| `status` | See below |
| `undone` | True when the agent took the change back |
| `reason`, `result` | Why it was proposed, and how it ended |
| `proposed_at`, `approved_at`, `ended_at` | When |

The states of a fix: `waiting_for_approval`, `approved` (waits for the agent), `sent_to_agent`, `pull_request` (waits for its pull request to be merged), `worked`, `failed`, `came_back` (it worked, and the problem returned), `unknown` (the result couldn't be confirmed), `rejected`, `expired` and `simulated` (a demo cluster).

### Costs

| Field | Meaning |
| --- | --- |
| `estimate` | Always true: worked out from list prices, not from your bill |
| `monthly_waste_usd` | The sum, in US dollars a month |
| `namespaces_measured` | For how many namespaces the use is known |
| `not_measured` | The `cluster_name` and `namespace` of the others. Nothing is known about them, so they aren't in the sum |
| `items` | What costs how much |

Each of its `items` has `cluster_id`, `cluster_name`, `namespace`, and:

| Field | Meaning |
| --- | --- |
| `type` | `cpu`, `memory`, or `storage` that no pod uses |
| `name` | The storage claim. Null for `cpu` and `memory`, which are for the whole namespace |
| `requested`, `used`, `unit` | How much is reserved and used, in `cores`, `MiB` or `GiB`. `used` is null for storage |
| `monthly_usd` | The estimate for this one |
