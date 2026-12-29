#!/usr/bin/env bash
# Rehearses losing the database: fills a TEST database, backs it up, restores the file into another empty one and checks
# that nothing is missing. It uses the scripts and the images of docker-compose.yml, so it proves what a real restore
# does (docs/BACKUP_AND_DR_RUNBOOK.md). GitHub runs it on every change.
#
#   docker compose up -d && scripts/backup_rehearsal.sh
#
# It works in two databases of its own, which it makes anew and removes. ZELQORA's own database is never touched.
set -euo pipefail
cd "$(dirname "$0")/.."

SOURCE=zq_rehearsal_source
RESTORED=zq_rehearsal_restored
work=$(mktemp -d)

step() { echo "--- $*"; }
fail() { echo "REHEARSAL FAILED: $*" >&2; exit 1; }
sql() { docker compose exec -T postgres psql -U postgres -v ON_ERROR_STOP=1 -X -q -d "$1" -c "$2"; }
# A command of the backend image on one of the two databases.
app() {
  local db=$1; shift
  docker compose run --rm --no-deps -T -v "$PWD/backend/tests:/app/tests:ro" \
    -e DATABASE_URL="postgresql://postgres:${DB_PASSWORD:-postgres_secret}@postgres:5432/$db" migrate "$@"
}
# A command of the backup service on one of the two databases, with a folder of its own for the file.
backup() {
  local db=$1; shift
  docker compose run --rm --no-deps -T -e PGDATABASE="$db" -e BACKUP_DIR=/backups/rehearsal -e BACKUP_KEEP=1 --entrypoint sh backup "$@"
}
restore() { backup "$RESTORED" -c 'exec sh /opt/backup/restore.sh "$(ls /backups/rehearsal/zelqora-*.dump | tail -n 1)"'; }
remove_databases() {
  docker compose exec -T postgres dropdb -U postgres --if-exists --force "$SOURCE"
  docker compose exec -T postgres dropdb -U postgres --if-exists --force "$RESTORED"
}

remove_databases
step "A database with something in every table"
docker compose exec -T postgres createdb -U postgres "$SOURCE"
app "$SOURCE" alembic upgrade head
app "$SOURCE" python -m tests.fill_every_table
app "$SOURCE" python -m app.check_database --save - > "$work/before.json"

step "The backup"
backup "$SOURCE" /opt/backup/backup.sh once

step "The restore into an empty database"
docker compose exec -T postgres createdb -U postgres "$RESTORED"
restore
app "$RESTORED" alembic upgrade head
app "$RESTORED" python -m app.check_database --compare - < "$work/before.json" || fail "the restored database isn't the one that was saved"

step "The restored audit log still refuses changes"
if sql "$RESTORED" "DELETE FROM audit_logs" 2> "$work/delete.log"; then fail "entries of the restored audit log could be deleted"; fi
grep -q "append-only" "$work/delete.log" || { cat "$work/delete.log" >&2; fail "the audit log refused for another reason"; }

step "A database that is in use isn't overwritten"
if restore 2> "$work/again.log"; then fail "a backup was restored over a database with data"; fi
grep -q "isn't empty" "$work/again.log" || { cat "$work/again.log" >&2; fail "the restore was refused for another reason"; }

step "One changed value is noticed"
sql "$RESTORED" "UPDATE clusters SET name = name || '.' WHERE id = (SELECT min(id) FROM clusters)"
if app "$RESTORED" python -m app.check_database --compare - < "$work/before.json" 2> "$work/changed.log"; then fail "a changed value was not noticed"; fi
grep -q "PROBLEM  clusters:" "$work/changed.log" || { cat "$work/changed.log" >&2; fail "the check failed for another reason"; }

remove_databases
echo "REHEARSAL PASSED: everything came back, a changed value is noticed, and nothing is overwritten."
