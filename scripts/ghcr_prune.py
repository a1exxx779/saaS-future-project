"""Which GHCR package versions the deploy pipeline deletes after pushing an image (backend, frontend, agent).

Kept:
- the newest KEEP_COMMIT_BUILDS (3) commit builds: images tagged `sha-<commit>`, the newest also `latest`;
- every release (an image with any other tag, such as `1.13.0`), however old;
- the cosign signature (`sha256-<digest>.sig`) and attestations (`sha256-<digest>.att`) of every kept image, so
  `cosign verify` and `cosign verify-attestation` keep working for it;
- untagged versions less than a day old (a deploy still running may be attaching an attestation).

Deleted:
- older commit builds;
- signatures and attestations whose image was deleted;
- untagged versions older than a day: cosign moves the `.att` tag to a new manifest for each attestation it attaches,
  leaving the previous one untagged. The images are pushed single-platform, so no untagged version is a platform
  image of a kept one.

When no version has an image tag (an API change, an empty answer) nothing is deleted.

Usage, with every page of versions (`--slurp` makes one list per page; both forms are read):

    gh api --paginate --slurp "/users/<owner>/packages/container/<package>/versions?per_page=100" > versions.json
    python scripts/ghcr_prune.py versions.json

prints the IDs to delete, one per line; why each is deleted goes to stderr.
"""

from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timedelta, timezone
from typing import Any

KEEP_COMMIT_BUILDS = 3
UNTAGGED_MIN_AGE = timedelta(days=1)

COMMIT_TAG = re.compile(r"^(sha-)?[0-9a-f]{40}$")
SIGNATURE_TAG = re.compile(r"^sha256-([0-9a-f]{64})\.(sig|att)$")


def _tags(version: dict[str, Any]) -> list[str]:
    return list(((version.get("metadata") or {}).get("container") or {}).get("tags") or [])


def _created(version: dict[str, Any]) -> datetime | None:
    try:
        created = datetime.fromisoformat(str(version.get("created_at", "")).replace("Z", "+00:00"))
    except ValueError:
        return None
    return created if created.tzinfo else created.replace(tzinfo=timezone.utc)


def flatten(data: Any) -> list[dict[str, Any]]:
    """The versions from one API page (a list of versions) or from `--slurp` (a list of pages)."""
    if not isinstance(data, list):
        return []
    versions: list[dict[str, Any]] = []
    for item in data:
        if isinstance(item, list):
            versions.extend(v for v in item if isinstance(v, dict))
        elif isinstance(item, dict):
            versions.append(item)
    return versions


def plan(
    versions: list[dict[str, Any]],
    now: datetime | None = None,
    keep: int = KEEP_COMMIT_BUILDS,
) -> list[tuple[Any, str]]:
    """(version ID, reason) for each version to delete."""
    now = now or datetime.now(timezone.utc)
    ordered = sorted(versions, key=lambda v: str(v.get("created_at", "")), reverse=True)
    images = [v for v in ordered if _tags(v) and not all(SIGNATURE_TAG.match(t) for t in _tags(v))]
    if not images:
        return []

    delete: list[tuple[Any, str]] = []
    deleted_ids = set()
    commit_builds = 0
    for version in images:
        tags = _tags(version)
        if not all(COMMIT_TAG.match(t) or t == "latest" for t in tags):
            continue  # a release: never deleted, not counted
        commit_builds += 1
        if commit_builds > keep and "latest" not in tags:
            delete.append((version.get("id"), f"commit build {tags[0]} (older than the newest {keep})"))
            deleted_ids.add(version.get("id"))

    kept_digests = {v.get("name") for v in images if v.get("id") not in deleted_ids}
    for version in ordered:
        tags = _tags(version)
        if not tags:
            created = _created(version)
            if created is not None and now - created >= UNTAGGED_MIN_AGE:
                delete.append((version.get("id"), "untagged, older than a day"))
            continue
        matches = [SIGNATURE_TAG.match(t) for t in tags]
        if all(matches) and not any(f"sha256:{m.group(1)}" in kept_digests for m in matches):
            delete.append((version.get("id"), f"{tags[0]}: its image was deleted"))
    return delete


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: ghcr_prune.py versions.json", file=sys.stderr)
        return 2
    with open(argv[1], encoding="utf-8") as handle:
        versions = flatten(json.load(handle))
    for version_id, reason in plan(versions):
        print(f"delete {version_id}: {reason}", file=sys.stderr)
        print(version_id)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
