#!/usr/bin/env bash
# Checks that requirements.txt and requirements-dev.txt are the locks of requirements.in and
# requirements-dev.in: re-resolving with the current pins as preferences must give the same versions.
# Hash lines are not compared: a package can publish a new wheel for an existing version later,
# which changes the hash list without changing what gets installed (pip still checks every hash).
# Run from anywhere; needs uv (it is in requirements-dev.txt).
set -euo pipefail
cd "$(dirname "$0")/.."
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

pins() { grep -E '^[A-Za-z0-9]' "$1" | sed 's/[[:space:]]*[\]$//'; }

status=0
for name in requirements requirements-dev; do
  cp "$name.txt" "$tmp/$name.txt"
  # -c requirements.txt in requirements-dev.in resolves against the committed runtime lock.
  uv pip compile "$name.in" -o "$tmp/$name.txt" --universal --python-version 3.11 --generate-hashes --quiet --no-header
  if ! diff -u <(pins "$name.txt") <(pins "$tmp/$name.txt"); then
    echo "::error file=backend/$name.txt::$name.txt does not match $name.in. Regenerate it (command at the top of $name.in) and commit it." >&2
    status=1
  fi
done
[ "$status" -eq 0 ] && echo "Python lock files match their .in files."
exit "$status"
