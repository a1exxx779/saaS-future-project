"""Several Git repositories for an organization (v5 roadmap item 23): each with its own branch, folder, access token and clusters."""

from __future__ import annotations

import json
import sqlite3
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.api.auth import require_current_user
from app.core.crypto import encrypt_secret
from app.db.database import SessionLocal
from app.db.models import AuditLogDB, ClusterDB
from app.main import app
from app.services import connected_repositories, fix_pull_requests, git_repository, gitops_service
from app.services.git_repository import RepositoryUnreadable
from tests.db_cleanup import ensure_orgs, purge_clusters
from tests.git_fakes import connected, disconnected, repository
from tests.test_v5_item11_pull_requests import WEB, client, cluster, listed, oom  # noqa: F401 - `cluster` is a fixture

URL = "/api/v1/gitops/repositories"
FLEET, SHOP = "https://github.com/acme/fleet", "https://github.com/acme/shop"
CHARTS = "https://gitlab.com/acme/charts"


def manifest(name, image="shop/web:2", replicas=3):
    return (
        f"apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: {name}\n  namespace: shop\nspec:\n  replicas: {replicas}\n"
        f"  template:\n    spec:\n      containers:\n        - name: web\n          image: {image}\n"
    )


@pytest.fixture
def org(monkeypatch):
    """An organization with two clusters, `eu` and `us`, and one of somebody else. No Git server is contacted for real."""
    ids = SimpleNamespace(org=f"org-g23-{uuid.uuid4().hex[:8]}", other=f"org-g23x-{uuid.uuid4().hex[:8]}")
    eu, us, theirs = (f"cls-{uuid.uuid4().hex[:8]}" for _ in range(3))
    running = {"deployments": [{"namespace": "shop", "name": n, "image": "shop/web:1", "replicas": 3} for n in ("web", "api")]}
    with SessionLocal() as db:
        ensure_orgs(db, ids.org, ids.other)
        for cid, org_id, name in ((eu, ids.org, "eu"), (us, ids.org, "us"), (theirs, ids.other, "theirs")):
            db.add(ClusterDB(id=cid, org_id=org_id, name=name, raw_telemetry_json=json.dumps(running)))
        db.commit()
    asked, opened, contents = [], [], {}

    def open_it(url, branch, token=None, *args, **kwargs):
        opened.append((url, branch, token or kwargs.get("auth_token") or ""))
        found = contents.get(url, {})
        if isinstance(found, Exception):
            raise found
        return repository(found)(url, branch)

    monkeypatch.setattr(gitops_service, "open_repository", open_it)
    monkeypatch.setattr(
        connected_repositories, "discover_remote_branches", lambda url, token=None, **k: asked.append((url, token)) or ["main", "prod"]
    )
    monkeypatch.setattr("app.core.egress._resolve_and_validate_addrinfo", lambda host, port, **kw: [(2, 1, 6, "", ("93.184.216.34", port))])
    user = SimpleNamespace(id="u-1", org_id=ids.org, role="admin", email="admin@acme.test", is_active=True)
    before = dict(app.dependency_overrides)
    app.dependency_overrides[require_current_user] = lambda: user

    def connect(url=FLEET, **body):
        return client.post(URL, json={"repo_url": url, **body})

    yield SimpleNamespace(
        id=ids.org, other=ids.other, eu=eu, us=us, theirs=theirs, user=user, asked=asked, opened=opened, contents=contents, connect=connect
    )
    app.dependency_overrides.clear()
    app.dependency_overrides.update(before)
    disconnected(ids.org)
    disconnected(ids.other)
    with SessionLocal() as db:
        purge_clusters(db, eu, us, theirs)


def ok(res):
    assert res.status_code == 200, res.text
    return res.json()


def all_of(org):
    return ok(client.get(URL))["repositories"]


# ------------------------------------------------------------------------------------------------ connecting several


def test_each_repository_keeps_its_own_branch_folder_token_and_clusters(org):
    first = ok(org.connect(auth_token="ghp_fleet", manifest_path="k8s"))["repository"]
    second = ok(org.connect(CHARTS, auth_token="glpat-charts", all_clusters=False, cluster_ids=[org.us, org.us, " "]))["repository"]
    ok(client.patch(f"{URL}/{second['id']}", json={"target_branch": "prod"}))
    assert [(r["repo_url"], r["target_branch"], r["manifest_path"], r["all_clusters"], r["cluster_ids"]) for r in all_of(org)] == [
        (FLEET, "main", "k8s", True, []), (CHARTS, "prod", "", False, [org.us]),
    ], "the one connected first comes first"
    with SessionLocal() as db:
        saved = connected_repositories.connected_repositories(db, org.id)
        assert [(r.id, r.token) for r in saved] == [(first["id"], "ghp_fleet"), (second["id"], "glpat-charts")]
        assert [e.details for e in db.query(AuditLogDB).filter(AuditLogDB.org_id == org.id, AuditLogDB.action == "GITOPS_REPOSITORY_CONNECT")
                .order_by(AuditLogDB.created_at)] == ["branch=main, folder=k8s, clusters=all", "branch=main, folder=/, clusters=1"]
    assert not {"ghp_fleet", "glpat-charts"} & set(client.get(URL).text.split('"'))

    ok(client.delete(f"{URL}/{first['id']}"))
    assert [r["id"] for r in all_of(org)] == [second["id"]], "only that one goes"


@pytest.mark.parametrize("again", [FLEET, f"{FLEET}.git", f"{FLEET}/", "github.com/acme/fleet", "https://GitHub.com/acme/fleet"])
def test_the_same_repository_goes_in_twice_only_with_another_folder_or_branch(org, again):
    ok(org.connect(manifest_path="k8s"))
    res = org.connect(again, manifest_path="/k8s/")
    assert res.status_code == 409 and "connected already" in res.json()["detail"]
    other = ok(org.connect(again, manifest_path="charts/web"))["repository"]["id"]
    # Nor by changing the settings of the second one afterwards.
    res = client.patch(f"{URL}/{other}", json={"manifest_path": "k8s"})
    assert res.status_code == 409 and [r["manifest_path"] for r in all_of(org)] == ["k8s", "charts/web"]
    assert ok(client.patch(f"{URL}/{other}", json={"manifest_path": "k8s", "target_branch": "prod"}))["target_branch"] == "prod"
    assert ok(client.patch(f"{URL}/{other}", json={"manifest_path": "k8s"}))["manifest_path"] == "k8s", "its own place isn't taken"


def test_a_saved_token_is_used_again_for_the_same_repository_only(org):
    ok(org.connect(auth_token="ghp_fleet"))
    org.asked.clear()
    again = ok(org.connect(f"{FLEET}.git", manifest_path="charts"))
    assert org.asked == [(f"{FLEET}.git", "ghp_fleet")] and again["repository"]["auth_token_configured"] is True
    assert "uses the access token that was saved for this repository before" in again["message"]
    org.asked.clear()
    for url in (SHOP, "https://github.com.evil.test/acme/fleet", "https://evil.test/acme/fleet", "https://github.com:8443/acme/fleet"):
        other = ok(org.connect(url))
        assert other["repository"]["auth_token_configured"] is False and "access token" not in other["message"]
    assert {token for _, token in org.asked} == {None}
    # The one that is entered wins.
    ok(org.connect(manifest_path="other", auth_token="ghp_entered"))
    assert org.asked[-1] == (FLEET, "ghp_entered")


def test_another_organizations_repositories_stay_out_of_reach(org):
    theirs = connected(org.other, FLEET, token_enc=encrypt_secret("ghp_theirs"), pull_requests=True)
    assert all_of(org) == []
    for res in (client.patch(f"{URL}/{theirs}", json={"target_branch": "prod"}), client.delete(f"{URL}/{theirs}"),
                client.get(f"/api/v1/gitops/drift?repository_id={theirs}")):
        assert res.status_code == 404 and "acme" not in res.text
    assert ok(org.connect())["repository"]["auth_token_configured"] is False and org.asked == [(FLEET, None)]
    res = org.connect(SHOP, all_clusters=False, cluster_ids=[org.theirs])
    assert res.status_code == 400 and res.json()["detail"] == f"Unknown cluster(s): {org.theirs}."


def test_there_is_a_limit(org, monkeypatch):
    monkeypatch.setattr(connected_repositories, "MAX_REPOSITORIES", 2)
    ok(org.connect())
    ok(org.connect(SHOP))
    org.asked.clear()
    res = org.connect(CHARTS)
    assert res.status_code == 409 and "2 repositories are connected" in res.json()["detail"] and org.asked == []
    assert ok(client.get(URL))["limit"] == 2


def test_the_clusters_can_be_changed_but_not_to_none(org):
    repo = f"{URL}/{ok(org.connect())['repository']['id']}"
    res = client.patch(repo, json={"all_clusters": False, "cluster_ids": []})
    assert res.status_code == 400 and "Choose at least one cluster" in res.json()["detail"]
    assert client.patch(repo, json={"all_clusters": False, "cluster_ids": ["nope", org.eu]}).status_code == 400
    assert all_of(org)[0]["all_clusters"] is True, "nothing was saved"
    changed = ok(client.patch(repo, json={"all_clusters": False, "cluster_ids": [org.eu]}))
    assert (changed["all_clusters"], changed["cluster_ids"]) == (False, [org.eu])
    assert ok(client.patch(repo, json={"target_branch": "prod"}))["cluster_ids"] == [org.eu], "another setting leaves them"
    changed = ok(client.patch(repo, json={"all_clusters": True}))
    assert (changed["all_clusters"], changed["cluster_ids"]) == (True, [])


def test_a_deleted_cluster_leaves_the_list_and_the_repository_doesnt_widen(org):
    both, one, every = (connected(org.id, url, all_clusters=a, cluster_ids_json=json.dumps(ids))
                        for url, a, ids in ((FLEET, False, [org.eu, org.us]), (SHOP, False, [org.eu]), (CHARTS, True, [])))
    ok(client.delete(f"/api/v1/clusters/{org.eu}"))
    after = {r["id"]: (r["all_clusters"], r["cluster_ids"]) for r in all_of(org)}
    assert after == {both: (False, [org.us]), one: (False, []), every: (True, [])}
    org.contents[SHOP] = {"web.yaml": manifest("web")}
    assert ok(client.get(f"/api/v1/gitops/drift?repository_id={one}"))["total_workloads_audited"] == 0


# --------------------------------------------------------------------------------------------------------- comparing


def test_each_is_compared_with_its_own_clusters_only(org):
    fleet = connected(org.id, FLEET, folder="k8s", token_enc=encrypt_secret("ghp_fleet"))
    shop = connected(org.id, SHOP, branch="prod", all_clusters=False, cluster_ids_json=json.dumps([org.us]))
    org.contents.update({FLEET: {"k8s/web.yaml": manifest("web")}, SHOP: {"api.yaml": manifest("api"), "k8s/web.yaml": manifest("nothing")}})
    drift = ok(client.get(f"/api/v1/gitops/drift?repository_id={fleet}"))
    assert sorted((d["cluster_name"], d["deployment"]) for d in drift["drifts"]) == [("eu", "web"), ("us", "web")]
    assert (drift["repository_id"], drift["git_repo_url"], drift["manifest_path"]) == (fleet, FLEET, "k8s")
    drift = ok(client.get(f"/api/v1/gitops/drift?repository_id={shop}"))
    assert [(d["cluster_id"], d["deployment"]) for d in drift["drifts"]] == [(org.us, "api")]
    assert (drift["repository_id"], drift["target_branch"], drift["total_workloads_audited"]) == (shop, "prod", 1)
    assert org.opened == [(FLEET, "main", "ghp_fleet"), (SHOP, "prod", "")], "each is read with its own token"


def test_which_one_has_to_be_said_when_there_are_several(org):
    only = connected(org.id, FLEET)
    assert ok(client.get("/api/v1/gitops/drift"))["repository_id"] == only
    connected(org.id, SHOP)
    org.opened.clear()
    res = client.get("/api/v1/gitops/drift")
    assert res.status_code == 400 and "say which one" in res.json()["detail"]
    assert client.get("/api/v1/gitops/drift?repository_id=repo-gone").status_code == 404 and org.opened == []


def test_a_viewer_compares_connected_repositories_but_no_other_address(org):
    connected(org.id, FLEET)
    shop = connected(org.id, SHOP)
    org.user.role = "viewer"
    assert ok(client.get("/api/v1/gitops/drift", params={"repo_url": f"{SHOP}.git"}))["repository_id"] == shop
    org.opened.clear()
    assert client.get("/api/v1/gitops/drift", params={"repo_url": CHARTS}).status_code == 403 and org.opened == []


def test_an_export_of_the_organization_lists_them_without_tokens(org):
    connected(org.id, FLEET, folder="k8s", token_enc=encrypt_secret("ghp_fleet"))
    connected(org.other, SHOP)
    res = client.get("/api/v1/system/export")
    exported = ok(res)["git_repositories"]
    assert [(r["repo_url"], r["manifest_path"], r["auth_token_configured"]) for r in exported] == [(FLEET, "k8s", True)]
    assert "token_enc" not in res.text and "ghp_fleet" not in res.text


# ------------------------------------------------------------------------------------- a fix finds its repository


@pytest.fixture
def places(cluster, monkeypatch):  # noqa: F811
    """The cluster of a fix with several repositories. `contents` holds the files of each address, or why it can't be read."""
    contents: dict = {}

    def open_it(url, branch, token=None, **kwargs):
        found = contents.get(url, {})
        cluster.opened.append((url, branch, token))
        if isinstance(found, Exception):
            raise found
        return repository(found, None, cluster.pushed)(url, branch)

    monkeypatch.setattr(git_repository, "open_repository", open_it)
    disconnected(cluster.org)

    def connect(url, **fields):
        return connected(cluster.org, url, **{"token_enc": encrypt_secret("tok"), "pull_requests": True, **fields})

    cluster.contents, cluster.add = contents, connect
    cluster.push(oom())
    cluster.look = lambda: client.get(f"/api/v1/remediations/{cluster.fix().id}/pull-request")
    cluster.open = lambda **body: client.post(f"/api/v1/remediations/{cluster.fix().id}/pull-request", json=body)
    return cluster


API = WEB.replace("name: web", "name: api")


def test_a_fix_goes_to_the_one_that_has_the_app(places):
    places.add(FLEET)
    shop = places.add(SHOP, branch="prod", folder="k8s")
    places.contents.update({FLEET: {"api.yaml": API}, SHOP: {"k8s/web.yaml": WEB}})
    shown = ok(places.look())
    assert (shown["repository_id"], shown["repository"], shown["folder"], shown["base"]) == (shop, SHOP, "k8s", "prod")
    assert shown["elsewhere"] == [] and shown["not_read"] == []
    places.opened.clear()
    answer = ok(places.open(digest=shown["digest"], repository_id=shop))
    assert answer["pull_request"]["url"] == f"{SHOP}/pull/7"
    assert places.opened == [(SHOP, "prod", "tok")] and len(places.pushed) == 1, "only that one is read again"


def test_with_the_app_in_two_of_them_a_person_chooses(places):
    every = places.add(FLEET)
    own = places.add(SHOP, all_clusters=False, cluster_ids_json=json.dumps([places.id]))
    places.contents.update({FLEET: {"web.yaml": WEB}, SHOP: {"web.yaml": WEB.replace("256Mi", "300Mi")}})
    shown = ok(places.look())
    assert shown["repository_id"] == own, "the one that an admin linked to this cluster comes first"
    (other,) = shown["elsewhere"]
    assert (other["repository_id"], other["base"]) == (every, "main") and other["digest"] != shown["digest"] and other["files"]
    res = places.open(digest=other["digest"])
    assert res.status_code == 409 and "Say which one" in res.json()["detail"]
    res = places.open(digest=other["digest"], repository_id=own)
    assert res.status_code == 409 and "changed since this was shown" in res.json()["detail"] and places.pushed == []
    assert ok(places.open(digest=other["digest"], repository_id=every))["pull_request"]["url"] == f"{FLEET}/pull/7"


def test_the_ones_that_have_it_but_cant_take_the_fix_are_named_too(places):
    fleet, shop = places.add(FLEET), places.add(SHOP)
    places.contents.update({FLEET: {"web.yaml": WEB.replace("256Mi", "4Gi")}, SHOP: {"web.yaml": WEB}})
    shown = ok(places.look())
    assert shown["repository_id"] == shop
    (other,) = shown["elsewhere"]
    assert other["repository_id"] == fleet and "already sets at least" in other["problem"] and "digest" not in other


def test_one_that_cant_be_read_is_said_and_doesnt_stop_the_others(places):
    places.add(FLEET, folder="k8s")
    shop = places.add(SHOP)
    places.contents.update({FLEET: RepositoryUnreadable("The Git server didn't answer in time."), SHOP: {"web.yaml": WEB}})
    shown = ok(places.look())
    assert shown["repository_id"] == shop and shown["elsewhere"] == []
    assert shown["not_read"] == [{"repository": "github.com/acme/fleet, folder k8s", "problem": "The Git server didn't answer in time."}]


def test_when_it_can_go_to_none_of_them_each_reason_is_given(places):
    places.add(FLEET, folder="k8s")
    places.add(CHARTS)
    places.contents.update({FLEET: {"k8s/api.yaml": API}, CHARTS: RepositoryUnreadable("The Git server didn't answer in time.")})
    res = places.look()
    first, second = res.json()["detail"].split("\n")
    assert res.status_code == 409 and first.startswith("github.com/acme/fleet, folder k8s: ") and "doesn't declare Deployment web" in first
    assert second == "gitlab.com/acme/charts, top folder: The Git server didn't answer in time."
    # Where the app is, is all that matters once it is found.
    places.contents[FLEET] = {"k8s/web.yaml": WEB.replace("256Mi", "4Gi")}
    assert places.look().json()["detail"].startswith("Git already sets at least what this fix would.")
    # And a reason they share is said once.
    places.contents.update({FLEET: RepositoryUnreadable("Same."), CHARTS: RepositoryUnreadable("Same.")})
    assert places.look().json()["detail"] == "Same."


def test_one_repository_with_two_folders_is_read_once(places):
    plain, chart = places.add(FLEET, folder="k8s"), places.add(FLEET, folder="other")
    places.contents[FLEET] = {"k8s/web.yaml": WEB, "other/web.yaml": WEB}
    shown = ok(places.look())
    assert [shown["repository_id"], *(p["repository_id"] for p in shown["elsewhere"])] == [plain, chart]
    assert places.opened == [(FLEET, "main", "tok")]


def test_a_repository_of_other_clusters_or_without_permission_isnt_read(places):
    others = places.add(FLEET, all_clusters=False, cluster_ids_json='["another-cluster"]')
    not_allowed = places.add(CHARTS, pull_requests=False)
    places.contents.update({FLEET: {"web.yaml": WEB}, CHARTS: {"web.yaml": WEB}, SHOP: {"web.yaml": WEB}})
    assert listed(places)["can_open_pull_request"] is False and places.look().status_code == 409 and places.opened == []
    shop = places.add(SHOP)
    assert listed(places)["can_open_pull_request"] is True
    shown = ok(places.look())
    assert shown["repository_id"] == shop and shown["elsewhere"] == [] and shown["not_read"] == []
    for wrong in (others, not_allowed, "repo-gone"):
        assert places.open(digest=shown["digest"], repository_id=wrong).status_code == 409
    assert {url for url, *_ in places.opened} == {SHOP} and places.pushed == []


def test_only_a_repository_for_every_cluster_asks_to_check_which_one_it_is_for(places):
    second = client.post("/api/v1/clusters", json={"name": f"git-{uuid.uuid4().hex[:6]}", "is_mock": True}).json()["cluster_id"]
    try:
        with SessionLocal() as db:
            db.query(ClusterDB).filter(ClusterDB.id == second).update({"is_mock": False})
            db.commit()
        places.add(FLEET)
        places.add(SHOP, all_clusters=False, cluster_ids_json=json.dumps([places.id, second]))
        places.contents.update({FLEET: {"web.yaml": WEB}, SHOP: {"web.yaml": WEB}})
        shown = ok(places.look())
        assert shown["check_cluster"] is None and shown["elsewhere"][0]["check_cluster"] == listed(places)["cluster_name"]
    finally:
        with SessionLocal() as db:
            purge_clusters(db, second)


def test_slow_repositories_dont_keep_the_page_waiting(places, monkeypatch):
    first = places.add(FLEET)
    places.add(SHOP)
    places.contents.update({FLEET: {"web.yaml": WEB}, SHOP: {"web.yaml": WEB}})
    monkeypatch.setattr(fix_pull_requests, "READ_TOGETHER", 1)
    clock = iter([0, 1, fix_pull_requests.LOOK_SECONDS + 1])
    monkeypatch.setattr(fix_pull_requests, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    shown = ok(places.look())
    assert shown["repository_id"] == first
    assert shown["not_read"] == [{"repository": "github.com/acme/shop, top folder", "problem": "The other repositories took too long, so this one wasn't read."}]


@pytest.mark.parametrize("fields, why", [
    ({"token_enc": "enc:v1:gAAAAnot-a-token"}, "access token can't be used any more"),
    ({"folder": "../x"}, "folder or branch can't be read"),
    ({"branch": "a..b"}, "folder or branch can't be read"),
], ids=["a token of another key", "a folder outside", "no branch name"])
def test_settings_that_cant_be_used_are_said(places, fields, why):
    repo = places.add(FLEET, **fields)
    places.contents[FLEET] = {"web.yaml": WEB}
    for res in (places.look(), places.open(digest="x", repository_id=repo)):
        assert res.status_code == 409 and why in res.json()["detail"]
    assert places.opened == []


# -------------------------------------------------------------------------------------- the repository that is there


@pytest.fixture
def old_database(tmp_path, monkeypatch):
    """A database of the version before, and `alembic` for it."""
    from alembic.config import Config

    from alembic import command

    backend = Path(__file__).resolve().parents[1]
    path = tmp_path / "m037.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{path.as_posix()}")
    cfg = Config(str(backend / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend / "alembic"))
    command.upgrade(cfg, "036_rollback_change")

    def run(sql, *values):
        with sqlite3.connect(path) as conn:
            conn.row_factory = sqlite3.Row
            return [dict(row) for row in conn.execute(sql, values)]

    def setting(org_id, **value):
        run("INSERT OR IGNORE INTO organizations (id, name, created_at) VALUES (?, ?, '2026-01-01')", org_id, org_id)
        run("INSERT INTO org_settings (org_id, key, value_json, updated_at) VALUES (?, 'gitops_config', ?, '2026-01-01')", org_id, json.dumps(value))

    return SimpleNamespace(run=run, setting=setting, up=lambda: command.upgrade(cfg, "037_git_repositories"), down=lambda: command.downgrade(cfg, "036_rollback_change"))


EXAMPLE = "https://github.com/a1exxx779/saaS-future-project"


def test_the_migration_keeps_the_connected_repository_and_leaves_no_second_copy_of_its_token(old_database):
    full = {"repo_url": FLEET, "target_branch": "prod", "available_branches": ["main", "prod"], "manifest_path": "charts/web",
            "auto_sync_interval_sec": 30, "auth_token_enc": "enc-1", "auth_token_configured": True, "pull_requests": True}
    old_database.setting("full", **full)
    old_database.setting("bare", repo_url=SHOP)
    old_database.setting("top", repo_url=SHOP, manifest_path="", auth_token_enc="", available_branches=["main", "develop", "master", "staging", "release/v1.0"])
    old_database.setting("none", repo_url="", target_branch="main")
    old_database.setting("example", repo_url=EXAMPLE, target_branch="main")
    old_database.setting("chosen", repo_url=EXAMPLE, manifest_path="deploy")
    old_database.setting("nonsense")
    old_database.run("UPDATE org_settings SET value_json = 'not json' WHERE org_id = 'nonsense'")
    old_database.run("INSERT INTO org_settings (org_id, key, value_json, updated_at) VALUES ('full', 'ai_config', '{}', '2026-01-01')")
    old_database.up()

    rows = {r["org_id"]: r for r in old_database.run("SELECT * FROM git_repositories")}
    assert set(rows) == {"full", "bare", "top", "chosen"}
    moved = rows["full"]
    assert (moved["url"], moved["branch"], moved["folder"], moved["token_enc"], moved["pull_requests"]) == (FLEET, "prod", "charts/web", "enc-1", 1)
    assert (json.loads(moved["branches_json"]), moved["all_clusters"], moved["cluster_ids_json"]) == (["main", "prod"], 1, "[]"), "for every cluster, as before"
    assert (rows["bare"]["branch"], rows["bare"]["folder"], rows["bare"]["token_enc"], rows["bare"]["pull_requests"]) == ("main", "k8s/overlays/production", None, 0)
    assert (rows["top"]["folder"], rows["top"]["branches_json"]) == ("", "[]"), "the branches that ZELQORA had invented are gone"
    assert [r["key"] for r in old_database.run("SELECT key FROM org_settings")] == ["ai_config"], "no copy of a token stays behind"

    old_database.run("INSERT INTO git_repositories SELECT 'repo-later', org_id, url, branch, branches_json, 'later', token_enc, pull_requests, "
                     "all_clusters, cluster_ids_json, created_by, '2099-01-01', updated_at FROM git_repositories WHERE org_id = 'full'")
    old_database.down()
    back = {r["org_id"]: json.loads(r["value_json"]) for r in old_database.run("SELECT * FROM org_settings WHERE key = 'gitops_config'")}
    assert back["full"] == full and set(back) == {"full", "bare", "top", "chosen"}
    assert old_database.run("SELECT name FROM sqlite_master WHERE name = 'git_repositories'") == []
    old_database.up()
    assert len(old_database.run("SELECT * FROM git_repositories")) == 4


@pytest.mark.parametrize("own", [True, False], ids=["it has its own since", "only the old one"])
def test_the_setting_from_before_organizations_moves_to_the_first_one(old_database, own):
    if own:
        old_database.setting("org-default", repo_url=SHOP)
    old_database.run("INSERT INTO system_settings (key, value_json) VALUES ('gitops_config', ?)", json.dumps({"repo_url": FLEET, "auth_token_enc": "enc-0"}))
    old_database.up()
    assert [(r["org_id"], r["url"]) for r in old_database.run("SELECT * FROM git_repositories")] == [("org-default", SHOP if own else FLEET)]
    assert old_database.run("SELECT * FROM system_settings WHERE key = 'gitops_config'") == []
