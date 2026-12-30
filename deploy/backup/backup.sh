#!/bin/sh
# Backs up ZELQORA's PostgreSQL database (docs/BACKUP_AND_DR_RUNBOOK.md). Runs in the image of PostgreSQL itself.
#
#   backup.sh once      make one backup now
#   backup.sh nightly   make one every night, and one at once when the newest is older than a day
#   backup.sh check     is the newest backup recent enough? (the health check of the service)
#
# The database is the one in DATABASE_URL, or in PostgreSQL's own variables (PGHOST, PGUSER, PGPASSWORD, PGDATABASE).
# BACKUP_DIR (/backups), BACKUP_KEEP (14 files) and BACKUP_HOUR_UTC (2) can be changed. BACKUP_STATUS_FILE, when set, is
# touched after each backup: ZELQORA tells the operators when it gets too old.
set -eu
umask 077 # a backup holds everything the database holds

dir=${BACKUP_DIR:-/backups}
keep=${BACKUP_KEEP:-14}
hour=${BACKUP_HOUR_UTC:-2}
retry_seconds=${BACKUP_RETRY_SECONDS:-900}

say() { echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) $*"; }
stop() { say "$*" >&2; exit 2; }

case $keep in '' | *[!0-9]* | 0*) stop "BACKUP_KEEP must be a number from 1, not '$keep'." ;; esac
case $hour in [0-9] | 0[0-9] | 1[0-9] | 2[0-3]) ;; *) stop "BACKUP_HOUR_UTC must be an hour from 0 to 23, not '$hour'." ;; esac

# Where this function is called its status is tested, which turns `set -e` off inside: each step handles its own failure.
backup_once() {
  mkdir -p "$dir" || return 1
  name="zelqora-$(date -u +%Y%m%dT%H%M%SZ).dump"
  part="$dir/.$name.part"
  # Without owners and rights: a backup must also go into a database that belongs to somebody else.
  if ! pg_dump ${DATABASE_URL:+--dbname="$DATABASE_URL"} --format=custom --no-owner --no-privileges --file="$part"; then
    rm -f "${dir:?}/.${name:?}.part"
    say "BACKUP FAILED: the database could not be read. The backups there are were kept." >&2
    return 1
  fi
  # Reads the whole file back: a damaged one is noticed now, not on the day it is needed.
  if ! pg_restore --file=/dev/null "$part" || ! mv "$part" "$dir/$name"; then
    rm -f "${dir:?}/.${name:?}.part"
    say "BACKUP FAILED: the file could not be read back or saved. The backups there are were kept." >&2
    return 1
  fi
  say "Backup made: $dir/$name ($(wc -c < "$dir/$name" | tr -d ' ') bytes)"
  if [ -n "${BACKUP_STATUS_FILE:-}" ]; then
    { touch "$BACKUP_STATUS_FILE" && chmod 644 "$BACKUP_STATUS_FILE"; } || say "The time of this backup could not be written to $BACKUP_STATUS_FILE." >&2
  fi
  # Only now, after a good one, do the oldest go. The names sort by time.
  ls -1 "$dir" | grep -E '^zelqora-[0-9]{8}T[0-9]{6}Z\.dump$' | sort -r | tail -n "+$((keep + 1))" | while read -r old; do
    rm -f "${dir:?}/${old:?}" && say "Removed the old backup $old"
  done
}

newer_than_minutes() { [ -n "$(find "$dir" -maxdepth 1 -name 'zelqora-*.dump' -mmin "-$1" 2>/dev/null | head -n 1)" ]; }

seconds_until_next() {
  now=$(date -u +%s)
  hours=${hour#0} # 08 would be read as an octal number
  at=$((now / 86400 * 86400 + ${hours:-0} * 3600))
  [ "$at" -gt "$now" ] || at=$((at + 86400))
  echo $((at - now))
}

case ${1:-} in
  once) backup_once || exit 1 ;;
  check) newer_than_minutes 1560 || { echo "There is no backup from the last 26 hours in $dir."; exit 1; } ;;
  nightly)
    trap 'exit 0' TERM INT # `wait` lets a stop through at once, a plain sleep doesn't
    due=
    newer_than_minutes 1440 || due=yes
    while :; do
      if [ -z "$due" ]; then
        seconds=$(seconds_until_next)
        say "The next backup is in $((seconds / 60)) minutes."
        sleep "$seconds" & wait $!
      fi
      due=
      until backup_once; do
        say "Trying again in $retry_seconds seconds." >&2
        sleep "$retry_seconds" & wait $!
      done
    done
    ;;
  *) stop "Use: backup.sh once | nightly | check" ;;
esac
