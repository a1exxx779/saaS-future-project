# ZELQORA — Backup, Point-in-Time Recovery (PITR) & Disaster Recovery Runbook

## 1. Overview & Recovery Objectives

ZELQORA persists multi-tenant control-plane state in **PostgreSQL 16** (with encrypted secrets via `ZELQORA_ENC_KEY`) and uses **Redis 7** as an ephemeral accelerator for SSE pub/sub, rate limiting, and leader election.

| Tier | Target RPO | Target RTO | Mechanism |
|---|---|---|---|
| PostgreSQL 16 Control Plane DB | **≤ 5 minutes** | **≤ 30 minutes** | Continuous WAL archiving + nightly `pg_basebackup` (PITR) |
| Organization Logical State | **On-demand / Daily** | **≤ 5 minutes** | Tenant JSON Export (`GET /api/v1/system/export`) & Import (`POST /api/v1/system/import`) |
| Redis 7 Cache / Queue / Locks | **0 (ephemeral)** | **≤ 2 minutes** | Stateless restart; leader locks & rate-limit windows rebuild automatically |

---

## 2. PostgreSQL 16 Continuous WAL Archiving & PITR Setup

### 2.1 Enable WAL Archiving (`postgresql.conf`)

Configure the PostgreSQL instance with `replica` WAL level and continuous archive shipping to encrypted object storage (e.g., S3 / GCS / Azure Blob via `wal-g` or `pgBackRest`):

```ini
wal_level = replica
archive_mode = on
archive_timeout = 300s
max_wal_senders = 5
archive_command = 'wal-g wal-push %p'
```

### 2.2 Nightly Base Backup Cron

Run a physical base backup every 24 hours:

```bash
# Nightly base backup pushed to encrypted bucket
0 2 * * * postgres wal-g backup-push /var/lib/postgresql/data
# Retain last 14 full base backups + WAL segments
30 2 * * * postgres wal-g delete retain FULL 14 --confirm
```

### 2.3 Point-in-Time Recovery (PITR) Execution Procedure

To recover the PostgreSQL cluster to a specific UTC timestamp prior to an incident or accidental operator action:

1. **Stop the ZELQORA API replicas** so no new writes occur during database restoration:
   ```bash
   docker compose stop backend
   ```
2. **Fetch the base backup** into a clean PostgreSQL data directory:
   ```bash
   rm -rf /var/lib/postgresql/data/*
   wal-g backup-fetch /var/lib/postgresql/data LATEST
   ```
3. **Configure recovery target** in `/var/lib/postgresql/data/postgresql.auto.conf` and create `recovery.signal`:
   ```ini
   restore_command = 'wal-g wal-fetch %f %p'
   recovery_target_time = '2026-11-23 02:30:00+00'
   recovery_target_action = 'promote'
   ```
   ```bash
   touch /var/lib/postgresql/data/recovery.signal
   ```
4. **Start PostgreSQL and verify promotion**:
   ```bash
   docker compose start postgres
   docker compose exec postgres psql -U postgres -d k8s_pulse -c "SELECT pg_is_in_recovery();"
   # Expected output: f (promoted to primary)
   ```
5. **Check the encryption key.** A backup's secrets can be read only with the `ZELQORA_ENC_KEY` in use when it was made. If the key was replaced since, set that older key as `ZELQORA_ENC_KEY_PREVIOUS` before the next step ([how](../README.md#replacing-the-encryption-key)). Keep each replaced key as long as you keep backups made with it, apart from the backups.
6. **Run Alembic migrations & restart the ZELQORA API**:
   ```bash
   docker compose start backend
   curl -fsS http://127.0.0.1:8000/readyz
   ```

---

## 3. Organization-Scoped Logical Backup & Restore

Organization administrators can export and restore their tenant's clusters, remediation policies, incidents, remediation actions, and learned incident memories via the API or on the **Organization** page (**Download all data** / **Import a file**).

The export also holds incident timelines, members, invites, runbooks, alert destinations and the whole audit log. These are for keeping: an import doesn't bring them back. Secrets, the settings that contain them, and the metrics history are left out. An import is limited by `MAX_REQUEST_BODY_BYTES` (6 MiB); the page sends only the parts that are imported.

### 3.1 Export Organization Bundle

```bash
curl -fsS -H "Authorization: Bearer $ADMIN_JWT" \
  https://zelqora.example.com/api/v1/system/export > org-backup.json
```

### 3.2 Restore Organization Bundle

```bash
curl -fsS -X POST \
  -H "Authorization: Bearer $ADMIN_JWT" \
  -H "Content-Type: application/json" \
  --data-binary @org-backup.json \
  https://zelqora.example.com/api/v1/system/import
```

> **Cross-Tenant Isolation Guard:** `POST /api/v1/system/import` binds all restored entities strictly to the authenticated admin's `org_id` and returns `409 Conflict` if any entity ID in the bundle belongs to a different organization.

### 3.3 Delete an Organization

An admin deletes the organization on the **Organization** page (`POST /api/v1/org/delete`) with its name, their password and, with two-step sign-in, a code. Accounts from single sign-on must have signed in within the last 10 minutes instead. Everything goes at once, in one transaction: clusters, incidents, settings, accounts and the audit log. One entry stays in the audit log of the server's own organization (`org-default`): `ORG_DELETED` with the deleted organization's id and the time.

- The server's own organizations (`org-default`, `org-unknown`, `org-unassigned`, and the one named in `OIDC_DEFAULT_ORG_ID`) can't be deleted. With `SIGNUP_INVITE_ONLY=true`, neither can the only one with active accounts: nobody could get in afterwards.
- **Backups still hold the data** until they expire. After restoring one from before a deletion, delete the organization again: the `ORG_DELETED` entries made since that backup are lost with it, so compare with the server's log (`Organization … was deleted with all its data`).
- Agents in the customer's clusters are refused from then on, and keep trying until they are uninstalled.
- A signed audit anchor of a deleted organization no longer verifies: its log is gone.

---

## 4. Post-Recovery Cryptographic Audit Chain Verification

Every `AuditLogDB` record is linked to its predecessor via an append-only per-organization SHA-256 hash chain (`GENESIS -> prev_hash -> entry_hash`).

After any database restore or migration, verify that the organization's audit log has not been truncated, altered, or forked:

```bash
curl -fsS -H "Authorization: Bearer $ADMIN_JWT" \
  https://zelqora.example.com/api/v1/audit-logs/verify | jq .
```

Expected healthy output:

```json
{
  "org_id": "org-default",
  "valid": true,
  "total_records": 42,
  "verified_records": 42,
  "chain_head_hash": "8f4b2c...",
  "broken_at_id": null,
  "reason": null,
  "message": "Verified 42 immutable audit log record(s) in unbroken SHA-256 hash chain."
}
```
