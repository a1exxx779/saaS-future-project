"""The GHCR prune rules of the deploy pipeline (scripts/ghcr_prune.py): the newest 3 commit builds, every release
and the signatures and attestations of every kept image stay; older commit builds, signatures of deleted images and
untagged versions older than a day go."""

import importlib.util
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "ghcr_prune.py"
_spec = importlib.util.spec_from_file_location("ghcr_prune", SCRIPT)
ghcr_prune = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ghcr_prune)

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)


def _digest(n: int) -> str:
    return f"{n:064x}"


def _version(vid, hours_ago, tags, digest_n=None):
    return {
        "id": vid,
        "name": f"sha256:{_digest(digest_n if digest_n is not None else vid)}",
        "created_at": (NOW - timedelta(hours=hours_ago)).isoformat().replace("+00:00", "Z"),
        "metadata": {"package_type": "container", "container": {"tags": tags}},
    }


def _commit(n: int) -> str:
    return f"sha-{n:040x}"


def _sig(vid: int, kind: str = "sig") -> str:
    return f"sha256-{_digest(vid)}.{kind}"


def _deleted(versions):
    return {vid for vid, _reason in ghcr_prune.plan(versions, now=NOW)}


def test_keeps_the_newest_three_commit_builds_with_latest_among_them():
    versions = [
        _version(1, 1, [_commit(1), "latest"]),
        _version(2, 2, [_commit(2)]),
        _version(3, 3, [_commit(3)]),
        _version(4, 4, [_commit(4)]),
        _version(5, 5, [_commit(5)]),
    ]
    assert _deleted(versions) == {4, 5}


def test_releases_are_never_deleted_nor_counted():
    versions = [
        _version(1, 1, [_commit(1), "latest"]),
        _version(2, 2, [_commit(2), "1.14.0", "1.14"]),
        _version(3, 3, [_commit(3)]),
        _version(4, 4, [_commit(4)]),
        _version(5, 500, ["1.0.0"]),
    ]
    assert _deleted(versions) == set()


def test_signatures_and_attestations_go_with_their_image_and_stay_with_kept_ones():
    versions = [
        _version(1, 1, [_commit(1), "latest"]),
        _version(2, 2, [_commit(2)]),
        _version(3, 3, [_commit(3)]),
        _version(4, 4, [_commit(4)]),  # deleted: the 4th commit build
        _version(5, 500, ["1.0.0"]),  # a release
        _version(11, 1, [_sig(1)], digest_n=111),
        _version(12, 1, [_sig(1, "att")], digest_n=112),
        _version(14, 4, [_sig(4)], digest_n=114),
        _version(15, 4, [_sig(4, "att")], digest_n=115),
        _version(16, 500, [_sig(5)], digest_n=116),
        _version(17, 600, [_sig(99)], digest_n=117),  # its image was deleted long ago
    ]
    assert _deleted(versions) == {4, 14, 15, 17}


def test_untagged_versions_go_after_a_day():
    versions = [
        _version(1, 1, [_commit(1), "latest"]),
        _version(20, 2, []),  # a deploy may still be attaching attestations
        _version(21, 30, []),
    ]
    assert _deleted(versions) == {21}


def test_nothing_is_deleted_without_any_image_tag():
    # Every version untagged (an API change, a bad answer): don't guess.
    versions = [_version(1, 100, []), _version(2, 200, [])]
    assert _deleted(versions) == set()
    assert ghcr_prune.plan([], now=NOW) == []


def test_reads_every_page_from_slurp_and_a_single_page():
    page1 = [_version(1, 1, [_commit(1), "latest"]), _version(2, 2, [_commit(2)])]
    page2 = [_version(3, 3, [_commit(3)]), _version(4, 4, [_commit(4)])]
    assert len(ghcr_prune.flatten([page1, page2])) == 4
    assert len(ghcr_prune.flatten(page1 + page2)) == 4
    assert ghcr_prune.flatten({"message": "Not Found"}) == []
    assert {vid for vid, _ in ghcr_prune.plan(ghcr_prune.flatten([page1, page2]), now=NOW)} == {4}


def test_the_script_prints_the_ids(tmp_path, capsys):
    versions = [_version(n, n, [_commit(n)]) for n in range(1, 6)]
    path = tmp_path / "versions.json"
    path.write_text(json.dumps([versions]), encoding="utf-8")
    assert ghcr_prune.main(["ghcr_prune.py", str(path)]) == 0
    out = capsys.readouterr()
    assert out.out.split() == ["4", "5"]
    assert "older than the newest 3" in out.err


@pytest.mark.parametrize("tag", ["sha256-abc.sig", "sha256-" + "0" * 64 + ".sbom"])
def test_only_cosign_signature_tags_count_as_signatures(tag):
    assert not ghcr_prune.SIGNATURE_TAG.match(tag)


def test_the_deploy_pipeline_runs_the_script_with_every_page():
    workflow = (Path(__file__).resolve().parents[2] / ".github" / "workflows" / "deploy.yml").read_text(encoding="utf-8")
    assert "python3 scripts/ghcr_prune.py ghcr-versions.json" in workflow
    assert "--paginate --slurp" in workflow
    assert workflow.count("cosign-release: 'v2.5.2'") == 2
