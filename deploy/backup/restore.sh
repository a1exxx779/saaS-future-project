#!/bin/sh
# Restores a backup made by backup.sh into an EMPTY database (docs/BACKUP_AND_DR_RUNBOOK.md).
#
#   restore.sh /backups/zelqora-20270101T020000Z.dump
#
# The database is the one in DATABASE_URL, or in PostgreSQL's own variables (PGHOST, PGUSER, PGPASSWORD, PGDATABASE).
# It never overwrites anything: a database with tables in it is refused. It restores everything or nothing.
set -eu

file=${1:-}
stop() { echo "$*" >&2; exit 1; }

[ -n "$file" ] || stop "Use: restore.sh <backup file>"
[ -f "$file" ] || stop "There is no file $file."

target=${DATABASE_URL:-dbname=${PGDATABASE:?Set DATABASE_URL, or PGDATABASE and the other variables of PostgreSQL}}
tables=$(psql --dbname="$target" --no-psqlrc --tuples-only --no-align --command \
  "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
   WHERE c.relkind IN ('r', 'p', 'v', 'm', 'S', 'f') AND n.nspname !~ '^pg_' AND n.nspname <> 'information_schema'") \
  || stop "The database can't be reached. Nothing was changed."
[ "$tables" = 0 ] || stop "This database isn't empty. Restore into a new, empty one. Nothing was changed."

pg_restore --dbname="$target" --no-owner --no-privileges --exit-on-error --single-transaction "$file" \
  || stop "The backup was not restored. The database is still empty."

echo "Restored $file. Next: run the migrations, then \`python -m app.check_database\` (the guide has the commands)."
