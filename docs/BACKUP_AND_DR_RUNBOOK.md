# ZELQORA: backups and restoring

For whoever runs a ZELQORA server. Everything here is built and tested: on every change, GitHub fills a test database, backs it up, restores it into an empty one and checks that nothing is missing ([scripts/backup_rehearsal.sh](../scripts/backup_rehearsal.sh)).

## 1. Overview

| What | Where it is | Backup | You can lose |
|---|---|---|---|
| Everything ZELQORA knows | PostgreSQL 16 | A file every night (section 2) | What changed since the last backup, up to a day |
| One organization's data | The same database | **Download all data** (section 3), for keeping; only a part can be imported again | |
| Live events, locks, rate limits | Redis 7 | Not needed: it fills itself again | Nothing that lasts |
| The keys in `.env` | Your server | **Not in any backup.** Keep a copy yourself, apart from the backups | |

Without `ZELQORA_ENC_KEY`, a restored database works, but its stored secrets (alert destinations, Git tokens, AI and single sign-on settings, two-step sign-in) can't be read. Without `ACTION_SIGNING_PRIVATE_KEY`, agents refuse your fixes until they get a new public key.

Not built: going back to a chosen minute (point-in-time recovery). If losing up to a day is too much, use a managed PostgreSQL that offers it.

---

## 2. The whole server

### 2.1 The nightly backup

`docker compose up -d` starts the `backup` service. It makes a backup at once when there is none from the last day, and then one every night at 02:00 UTC. Each file is read back before it counts, and only then is the oldest removed. A failed backup is tried again every 15 minutes, and removes nothing.

| Setting in `.env` | Default | |
|---|---|---|
| `BACKUP_PATH` | `./backups` | The folder for the files |
| `BACKUP_KEEP` | `14` | How many files to keep |
| `BACKUP_HOUR_UTC` | `2` | The hour, 0 to 23 |

- **Is it working?** `docker compose ps backup` says `unhealthy` when there is no backup from the last 26 hours. `docker compose logs backup` says why. ZELQORA also emails the people in `OPERATOR_EMAILS` about it ([how](../README.md#problems-of-the-server-itself)).
- **One more, now** (before an update, for example): `docker compose exec backup sh /opt/backup/backup.sh once`

> **Copy the files to another place.** They are on the same machine as the database: if the machine is lost, so are they.
>
> **Protect them like the database.** They hold every organization's data and the password hashes. Only the machine's administrator (root) can read them; keep it so where you copy them. Secrets in them are encrypted, so never keep `ZELQORA_ENC_KEY` next to them.

### 2.2 Restore

A backup goes into a new, empty database next to the old one. The old one stays until you are sure. In these commands, use your own file name and your `DB_PASSWORD`.

1. **Stop ZELQORA**, but not the database:
   ```bash
   docker compose stop frontend backend worker backup
   ```
   On a new machine: put `.env` and the backup files in place, then `docker compose up -d --wait postgres`.
2. **Choose the file.** The names have the date and time, in UTC:
   ```bash
   sudo ls -l backups
   ```
   If the old database still answers, this says when something was last written in its audit log. What came after the backup will be missing:
   ```bash
   docker compose exec postgres psql -U postgres -d k8s_pulse -c "SELECT max(created_at) FROM audit_logs"
   ```
3. **Restore it** into a new database. A database that isn't empty is refused:
   ```bash
   docker compose exec postgres createdb -U postgres k8s_pulse_restored
   docker compose run --rm --no-deps -e PGDATABASE=k8s_pulse_restored --entrypoint sh backup \
     /opt/backup/restore.sh /backups/zelqora-20270101T020000Z.dump
   ```
4. **Check the encryption key.** The secrets in a backup can be read only with the `ZELQORA_ENC_KEY` in use when it was made. If the key was replaced since, set that older key as `ZELQORA_ENC_KEY_PREVIOUS` in `.env` before the next step ([how](../README.md#replacing-the-encryption-key)). Keep each replaced key as long as you keep backups made with it, apart from the backups.
5. **Bring it up to date and check it.** The second command must end with `OK`:
   ```bash
   RESTORED=postgresql://postgres:<DB_PASSWORD>@postgres:5432/k8s_pulse_restored
   docker compose run --rm --no-deps -e DATABASE_URL="$RESTORED" migrate alembic upgrade head
   docker compose run --rm --no-deps -e DATABASE_URL="$RESTORED" migrate python -m app.check_database
   ```
   It reads everything and names each problem: a schema of another version, secrets that this server's key can't read, a changed audit log, or an audit log that no longer refuses changes.
6. **Swap the two databases:**
   ```bash
   docker compose exec postgres psql -U postgres -c "ALTER DATABASE k8s_pulse RENAME TO k8s_pulse_old"
   docker compose exec postgres psql -U postgres -c "ALTER DATABASE k8s_pulse_restored RENAME TO k8s_pulse"
   ```
7. **Start ZELQORA** and sign in:
   ```bash
   docker compose up -d
   curl -fsS http://127.0.0.1:8000/readyz
   ```

What was done after the backup is undone, so look at these:
- Removed users have their account again. Remove them again.
- Agents whose token was replaced since then are refused. Replace the token again and give it to the agent.
- Sessions that were ended since then can work again until they expire. To sign everybody out, change `JWT_SECRET_KEY`.
- Organizations that were deleted since then are back (section 3.3).

When all is well, remove the old database: `docker compose exec postgres dropdb -U postgres k8s_pulse_old`. This can't be undone.

### 2.3 Rehearse it

A backup nobody has restored is a hope. Do steps 2 to 5 now and then with your newest file: ZELQORA keeps running (skip step 1) and its own database isn't touched. Then remove the copy: `docker compose exec postgres dropdb -U postgres k8s_pulse_restored`.

To compare two databases exactly, table by table:
```bash
python -m app.check_database --save before.json      # on the first one
python -m app.check_database --compare before.json   # on the second one
```
The file has numbers of rows and checksums, no contents. On a database in use the numbers keep changing, so this is for one that nobody writes to.

### 2.4 A database elsewhere

The two scripts also work with a PostgreSQL that isn't in Docker Compose, such as a managed one. Give its address in `DATABASE_URL`, and use the image of its own version:
```bash
docker run --rm -e DATABASE_URL -v "$PWD/deploy/backup:/opt/backup:ro" -v "$PWD/backups:/backups" \
  postgres:16 sh /opt/backup/backup.sh once
```

---

## 3. One organization

Organization administrators can export and restore their tenant's clusters, remediation policies, incidents, remediation actions, and learned incident memories via the API or under **Settings**, **Your data** (**Download all data** / **Import a file**).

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

An admin deletes the organization under **Settings**, **Your data** (`POST /api/v1/org/delete`) with its name, their password and, with two-step sign-in, a code. Accounts from single sign-on must have signed in within the last 10 minutes instead. Everything goes at once, in one transaction: clusters, incidents, settings, accounts and the audit log. One entry stays in the audit log of the server's own organization (`org-default`): `ORG_DELETED` with the deleted organization's id and the time.

- The server's own organizations (`org-default`, `org-unknown`, `org-unassigned`, and the one named in `OIDC_DEFAULT_ORG_ID`) can't be deleted. With `SIGNUP_INVITE_ONLY=true`, neither can the only one with active accounts: nobody could get in afterwards.
- **Backups still hold the data** until they expire. After restoring one from before a deletion, delete the organization again: the `ORG_DELETED` entries made since that backup are lost with it, so compare with the server's log (`Organization … was deleted with all its data`).
- Agents in the customer's clusters are refused from then on, and keep trying until they are uninstalled.
- A signed audit anchor of a deleted organization no longer verifies: its log is gone.

---

## 4. The audit log after a restore

Every `AuditLogDB` record is linked to its predecessor via an append-only per-organization SHA-256 hash chain (`GENESIS -> prev_hash -> entry_hash`).

`python -m app.check_database` (section 2.2) checks the log of every organization. An admin can check their own organization's log on the **Audit Log** page, or with:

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
  "message": "All 42 entries match their hashes."
}
```
