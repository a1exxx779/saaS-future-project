"""Fixes as pull requests (v5 roadmap item 11): the push, the request on each Git host, who may, and what becomes of the fix."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.auth import require_current_user
from app.core.crypto import encrypt_secret
from app.db.database import SessionLocal
from app.db.models import AuditLogDB, ClusterDB, IncidentEventDB, RemediationActionDB, RunbookDB
from app.main import app
from app.services import connected_repositories, fix_pull_requests, git_repository, remediation_policy
from app.services.git_repository import PushRefused, check_can_push, open_repository
from app.services.pull_request_hosts import PullRequest, opened_by_hand, push_options, request_for
from app.services.remediation_policy import evaluate_and_queue_remediation, upsert_cluster_policy
from tests.db_cleanup import purge_clusters
from tests.git_fakes import connected, disconnected, repository

client = TestClient(app)
needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
NS = "shop"
WEB = (
    "apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: web\nspec:\n  template:\n    spec:\n      containers:\n        - name: app\n"
    "          image: shop/web:1  # the shop\n          resources:\n            limits:\n              memory: 256Mi\n"
)


def allowed(url, **_):
    return url


# -------------------------------------------------------------------------------------------- pushing with git itself


@pytest.fixture
def origin(tmp_path, monkeypatch):
    """A Git server's repository, here a folder: git may use it because the tests allow the file protocol."""
    folder, temp = tmp_path / "origin.git", tmp_path / "temp"
    folder.mkdir()
    temp.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temp))
    monkeypatch.setattr(git_repository, "_ALLOWED_PROTOCOL", "file")
    env = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", **{f"GIT_{who}_{what}": "t@example.com" for who in ("AUTHOR", "COMMITTER") for what in ("NAME", "EMAIL")}}

    def git(*args, stdin=b""):
        return subprocess.run(["git", *args], cwd=folder, input=stdin, env=env, check=True, capture_output=True).stdout.decode()

    git("init", "-q", "--bare", ".")
    entries = ""
    for path, text, mode in (("k8s/web.yaml", WEB.replace("\n", "\r\n"), "100755"), ("README.md", "hello", "100644")):
        entries += f"{mode} {git('hash-object', '-w', '--stdin', stdin=text.encode()).strip()}\t{path}\n"
    git("update-index", "--add", "--index-info", stdin=entries.encode())
    git("update-ref", "refs/heads/main", git("commit-tree", "-m", "x", git("write-tree").strip()).strip())
    return SimpleNamespace(url=folder.as_uri(), git=git, folder=folder, temp=temp)


def _branches(origin):
    return origin.git("for-each-ref", "--format=%(refname:short)").split()


@needs_git
@pytest.mark.parametrize("partial", [True, False], ids=["file by file", "a server that sends everything"])
@pytest.mark.parametrize("options", [[], ["merge_request.create"]], ids=["", "with options the server doesn't know"])
def test_a_change_is_one_commit_on_a_new_branch(origin, partial, options):
    if partial:
        origin.git("config", "uploadpack.allowFilter", "true")
        origin.git("config", "uploadpack.allowAnySHA1InWant", "true")
    main = origin.git("rev-parse", "main")
    with open_repository(origin.url, "main", validator_fn=allowed) as files:
        text = files.text("k8s/web.yaml")
        files.push("zelqora/web-1", {"k8s/web.yaml": text.replace("256Mi", "512Mi"), "k8s/new.yaml": "a: 1\n"}, "Raise it\n\nBecause.\n", options)
        # A second one doesn't replace it, and no other branch can be written to.
        with pytest.raises(PushRefused, match='already has a branch "zelqora/web-1"'):
            files.push("zelqora/web-1", {"k8s/web.yaml": "x: 1\n"}, "again")
        for branch in ("main", "zelqora/", "zelqora/../main", "feature", "refs/heads/main"):
            with pytest.raises(PushRefused):
                files.push(branch, {"k8s/web.yaml": "x: 1\n"}, "no")
    assert _branches(origin) == ["main", "zelqora/web-1"] and origin.git("rev-parse", "main") == main
    assert origin.git("rev-list", "--count", "main..zelqora/web-1").strip() == "1"
    assert origin.git("diff", "--name-status", "main", "zelqora/web-1").split() == ["A", "k8s/new.yaml", "M", "k8s/web.yaml"]
    assert subprocess.run(["git", "show", "zelqora/web-1:k8s/web.yaml"], cwd=origin.folder, capture_output=True, check=True).stdout == WEB.replace(
        "\n", "\r\n").replace("256Mi", "512Mi").encode()
    assert origin.git("ls-tree", "zelqora/web-1", "k8s/web.yaml").startswith("100755"), "it is still a program where it was one"
    author = origin.git("log", "-1", "--format=%an <%ae>|%cn <%ce>|%B", "zelqora/web-1").strip()
    assert author == "ZELQORA <noreply@zelqora.dev>|ZELQORA <noreply@zelqora.dev>|Raise it\n\nBecause."
    assert list(origin.temp.iterdir()) == []


@needs_git
def test_what_the_servers_rules_say_is_shown(origin):
    hook = origin.folder / "hooks" / "pre-receive"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text('#!/bin/sh\necho "Commits need a ticket number, token ghp_0123456789abcdefghijABCDEFGHIJ012345" >&2\nexit 1\n', newline="\n")
    hook.chmod(0o755)
    with open_repository(origin.url, "main", validator_fn=allowed) as files, pytest.raises(PushRefused) as refused:
        files.push("zelqora/web-1", {"a.yaml": "a: 1\n"}, "x")
    assert "refused the new branch: Commits need a ticket number" in str(refused.value) and "ghp_0123456789" not in str(refused.value)
    assert _branches(origin) == ["main"]


@needs_git
def test_asking_whether_it_may_push_pushes_nothing(origin):
    check_can_push(origin.url, None, validator_fn=allowed)
    assert _branches(origin) == ["main"]
    with pytest.raises(PushRefused, match="must be allowed to write"):
        check_can_push(f"{origin.url}-gone", None, validator_fn=allowed)


# ----------------------------------------------------------------------------------------- the request on each Git host

GITHUB, GITLAB = "https://github.com/acme/fleet.git", "https://git.acme.test/platform/fleet"
ASKED = {"base": "main", "branch": "zelqora/web-1", "title": "Raise it", "body": "Why:\nmemory & more"}


class Api:
    """Stands in for the HTTP client; `asked` gets the requests."""

    def __init__(self, status=201, answer=None, fails=False):
        self.status, self.answer, self.fails, self.asked = status, answer if answer is not None else {"number": 7}, fails, []

    def __call__(self, url, timeout):
        def respond(request):
            self.asked.append(request)
            if self.fails:
                raise httpx.ConnectError("no")
            return httpx.Response(self.status, json=self.answer, headers={"location": "https://evil.test/"} if self.status in (301, 307) else {})

        return httpx.Client(transport=httpx.MockTransport(respond), timeout=timeout)


def test_github_opens_it_through_its_api():
    api = Api(answer={"number": 7, "html_url": "https://evil.test/"})
    assert request_for(GITHUB, "tok", **ASKED, said="", http_client=api) == PullRequest("https://github.com/acme/fleet/pull/7", True)
    (request,) = api.asked
    assert (request.method, str(request.url)) == ("POST", "https://api.github.com/repos/acme/fleet/pulls")
    assert request.headers["authorization"] == "Bearer tok"
    assert json.loads(request.content) == {"title": "Raise it", "head": "zelqora/web-1", "base": "main", "body": "Why:\nmemory & more"}
    cloud = Api()
    assert request_for("https://acme.ghe.com/acme/fleet", "tok", **ASKED, said="", http_client=cloud).url == "https://acme.ghe.com/acme/fleet/pull/7"
    assert cloud.asked[0].url.host == "api.acme.ghe.com"


@pytest.mark.parametrize("api", [Api(403), Api(422), Api(307), Api(201, {}), Api(201, ["x"]), Api(fails=True)],
                         ids=["not allowed", "refused", "moved", "no number", "nonsense", "no answer"])
def test_when_github_doesnt_the_person_gets_the_page_to_do_it(api):
    request = request_for(GITHUB, "tok", **ASKED, said="", http_client=api)
    assert not request.opened and len(api.asked) == 1, "a redirect isn't followed: the token goes to GitHub only"
    url = httpx.URL(request.url)
    assert (url.host, url.path) == ("github.com", "/acme/fleet/compare/main...zelqora/web-1")
    assert dict(url.params) == {"quick_pull": "1", "title": "Raise it", "body": "Why:\nmemory & more"}


def test_gitlab_opens_it_while_the_branch_is_pushed():
    options = push_options(GITLAB, "main", "Raise\nit", "Why:\r\nmemory")
    assert options == ["merge_request.create", "merge_request.target=main", "merge_request.title=Raise it", "merge_request.description=Why:\\nmemory",
                       "merge_request.remove_source_branch"]
    said = "remote: View merge request for zelqora/web-1:\nremote:   https://git.acme.test/platform/fleet/-/merge_requests/12\nremote:\n"
    api = Api()
    assert request_for(GITLAB, "tok", **ASKED, said=said, http_client=api) == PullRequest("https://git.acme.test/platform/fleet/-/merge_requests/12", True)
    assert api.asked == []


@pytest.mark.parametrize("said, url", [
    ("remote: To create a merge request, visit:\nremote:   https://git.acme.test/platform/fleet/-/merge_requests/new?x=1\n",
     "https://git.acme.test/platform/fleet/-/merge_requests/new?x=1"),
    ("remote: https://evil.test/-/merge_requests/12\nremote: http://git.acme.test/-/merge_requests/12\n", GITLAB),
    ("remote: https://git.acme.test@evil.test/-/merge_requests/12\nremote: https://git.acme.test.evil.test/-/merge_requests/12\n", GITLAB),
    ("", GITLAB),
], ids=["a page to open it", "links to elsewhere", "links that look like it", "nothing"])
def test_other_servers_give_a_page_of_their_own_or_none(said, url):
    assert request_for(GITLAB, "tok", **ASKED, said=said, http_client=Api()) == PullRequest(url, False)


@pytest.mark.parametrize("repo, page", [
    ("https://bitbucket.org/acme/fleet", "https://bitbucket.org/acme/fleet/pull-requests/new?source=zelqora%2Fweb-1&dest=main"),
    ("https://dev.azure.com/acme/shop/_git/fleet", "https://dev.azure.com/acme/shop/_git/fleet/pullrequestcreate?sourceRef=zelqora%2Fweb-1&targetRef=main"),
], ids=["Bitbucket", "Azure DevOps"])
def test_bitbucket_and_azure_get_their_page(repo, page):
    assert opened_by_hand(repo) and push_options(repo, "main", "t", "b") == []
    assert request_for(repo, "tok", **ASKED, said="", http_client=Api()) == PullRequest(page, False)


# ------------------------------------------------------------------------------------------------------------- a fix


def oom(pod="web-7d9f8b6c5d-aaaaa", **fields):
    return {"pod_name": pod, "namespace": NS, "status": "OOMKilled", "last_reason": "OOMKilled", "restart_count": 3, "memory_limit": "256Mi",
            "memory_limit_mb": 256, "owner_kind": "Deployment", "owner_name": "web", "deployment_revision": "7", "container_name": "app", **fields}


@pytest.fixture
def cluster(monkeypatch):
    """A real cluster of an organization with a repository, in which ZELQORA may open pull requests."""
    monkeypatch.setattr(remediation_policy, "_resolve_ai_config", lambda org_id: {"enabled": True, "auto_heal": True})
    data = client.post("/api/v1/clusters", json={"name": f"git-{uuid.uuid4().hex[:6]}", "is_mock": True}).json()
    cid, headers = data["cluster_id"], {"X-Zelqora-Agent-Token": data["agent_token"]}
    with SessionLocal() as db:
        cluster = db.get(ClusterDB, cid)
        cluster.is_mock, cluster.connection_mode = False, "agent"
        org = cluster.org_id
        # Runbooks that other tests left there would be proposed in place of the built-in fixes.
        db.query(RunbookDB).filter(RunbookDB.org_id == org).update({"triggers_json": None})
        db.commit()
        upsert_cluster_policy(db, cid, org, mode="approve", allowed_actions=["*"], allowed_namespaces=["*"], max_actions_per_hour=100)
    settings = {"url": GITHUB.removesuffix(".git"), "folder": "k8s", "token_enc": encrypt_secret("tok"), "pull_requests": True}

    def connect(**other):
        """The organization's only repository from now on."""
        disconnected(org)
        world.repo = connected(org, **{**settings, **other})

    pushed, opened, api, now = [], [], Api(), datetime.now(timezone.utc)
    world = SimpleNamespace(id=cid, org=org, pushed=pushed, opened=opened, api=api, files={"k8s/web.yaml": WEB}, settings=settings)

    def open_it(*args, **kwargs):
        return repository(world.files, opened, pushed)(*args, **kwargs)

    connect()
    monkeypatch.setattr(git_repository, "open_repository", open_it)
    monkeypatch.setattr(fix_pull_requests, "request_for", lambda *a, **k: request_for(*a, **k, http_client=world.api))

    def push(*issues, revision="7", version="v1", pvcs=None, versions=None):
        entry = {"name": "web", "namespace": NS, "replicas": 2, "ready_replicas": 2 - len(issues), "updated_replicas": 2, "image": "shop/web:1", "revision": revision}
        if version is not None:  # what runs: a plain restart gives a new revision of the same version
            entry["version"] = version
        if versions is not None:  # those that Kubernetes keeps
            entry["versions"] = versions
        payload = {"cluster_id": cid, "cluster_name": "git", "agent_version": "1.23.0", "problematic_pods_count": len(issues), "issues": list(issues),
                   "deployments": [entry], "pvcs": pvcs or []}
        res = client.post("/api/v1/telemetry/push", json=payload, headers=headers)
        assert res.status_code == 200, res.text

    def fix():
        with SessionLocal() as db:
            act = db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == cid).order_by(RemediationActionDB.queued_at).first()
            db.expunge_all()
            return act

    def all_fixes():
        with SessionLocal() as db:
            rows = db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == cid).order_by(RemediationActionDB.queued_at)
            return [(a.action_type, a.status) for a in rows]

    def change(**values):
        with SessionLocal() as db:
            db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == cid).update(values)
            db.commit()

    def earlier(delta):
        """Moves the times of the fix back, as if that much time had passed."""
        act = fix()
        moved = {}
        for name in ("queued_at", "approved_at", "dispatched_at"):
            value = getattr(act, name)
            if value:
                moved[name] = (datetime.fromisoformat(str(value).replace("Z", "+00:00")) - delta).isoformat()
        change(**moved)

    def send():
        """Looks at the pull request and opens it."""
        url = f"/api/v1/remediations/{fix().id}/pull-request"
        shown = client.get(url)
        assert shown.status_code == 200, shown.text
        res = client.post(url, json={"digest": shown.json()["digest"]})
        assert res.status_code == 200, res.text
        return shown.json(), res.json()

    world.connect = connect
    world.push, world.fix, world.all, world.change, world.earlier, world.send, world.now = push, fix, all_fixes, change, earlier, send, now
    yield world
    with SessionLocal() as db:
        purge_clusters(db, cid)
    disconnected(org)


def listed(cluster):
    fixes = client.get("/api/v1/remediations/approvals").json()["approvals"]
    return next(f for f in fixes if f["action_id"] == cluster.fix().id)


def events(cluster):
    with SessionLocal() as db:
        rows = db.query(IncidentEventDB).filter(IncidentEventDB.cluster_id == cluster.id)
        return [(e.event_type, e.details) for e in rows.order_by(IncidentEventDB.ts, IncidentEventDB.id)]


def test_the_change_is_shown_first_and_nothing_is_written(cluster):
    cluster.push(oom())
    assert listed(cluster)["can_open_pull_request"] is True
    res = client.get(f"/api/v1/remediations/{cluster.fix().id}/pull-request")
    assert res.status_code == 200, res.text
    shown = res.json()
    assert (shown["repository"], shown["base"], shown["title"]) == ("https://github.com/acme/fleet", "main", "Raise the memory limit of web to 512Mi")
    assert shown["branch"].startswith("zelqora/web-") and not shown["opened_by_hand"]
    (file,) = shown["files"]
    assert (file["path"], file["created"]) == ("k8s/web.yaml", False)
    assert [(line["kind"], line["text"].strip()) for line in file["lines"] if line["kind"] != "same"] == [
        ("place", "Line 10"), ("removed", "memory: 256Mi"), ("added", "memory: 512Mi")]
    assert "Memory limit of container `app`: 256Mi to 512Mi" in shown["body"] and "used more memory than its limit" in shown["body"]
    assert cluster.opened == [("https://github.com/acme/fleet", "main", "tok")]
    assert cluster.pushed == [] and cluster.api.asked == [] and cluster.fix().status == "PENDING_APPROVAL"


def test_opening_it_pushes_what_was_shown_and_the_fix_waits_for_git(cluster):
    cluster.push(oom())
    shown, answer = cluster.send()
    ((branch, changes, message, options),) = cluster.pushed
    assert (branch, options) == (shown["branch"], []) and changes == {"k8s/web.yaml": WEB.replace("256Mi", "512Mi")}
    assert message == "Raise the memory limit of web to 512Mi\n\nProposed by ZELQORA.\n"
    asked = json.loads(cluster.api.asked[0].content)
    assert asked == {"title": shown["title"], "head": branch, "base": "main", "body": shown["body"]}
    link = {"url": "https://github.com/acme/fleet/pull/7", "opened": True}
    assert (answer["status"], answer["pull_request"]) == ("PULL_REQUEST", link)
    fix = listed(cluster)
    assert (fix["status"], fix["pull_request"], fix["can_open_pull_request"]) == ("PULL_REQUEST", {**link, "arrived_at": None}, False)
    assert fix["approved_by"] and fix["incident_id"]
    assert ("PULL_REQUEST", f"{fix['approved_by']} sent the fix to Git: {link['url']}") in events(cluster)
    with SessionLocal() as db:
        audit = db.query(AuditLogDB).filter(AuditLogDB.action == "REMEDIATION_PULL_REQUEST", AuditLogDB.target.like(f"{cluster.id}/%")).one()
        assert audit.result == "SUCCESS" and f"branch={branch}" in audit.details
    # Nobody's address and nothing that the app wrote goes into the repository.
    assert fix["approved_by"] not in json.dumps([cluster.pushed, asked])
    again = client.get(f"/api/v1/remediations/{fix['action_id']}/pull-request")
    assert again.status_code == 409 and "has a pull request already" in again.json()["detail"]


def test_what_wasnt_shown_isnt_pushed(cluster):
    cluster.push(oom())
    url = f"/api/v1/remediations/{cluster.fix().id}/pull-request"
    digest = client.get(url).json()["digest"]
    cluster.files["k8s/web.yaml"] = WEB.replace("image: shop/web:1", "image: shop/web:2")
    res = client.post(url, json={"digest": digest})
    assert res.status_code == 409 and "changed since this was shown" in res.json()["detail"]
    assert cluster.pushed == [] and cluster.fix().status == "PENDING_APPROVAL"


@pytest.mark.parametrize("files, why", [
    ({"k8s/web.yaml": WEB.replace("256Mi", "1Gi")}, "already sets at least what this fix would"),
    ({"k8s/web.yaml": WEB.replace("256Mi", "${MEMORY}")}, "which another tool fills in"),
    ({"k8s/api.yaml": WEB.replace("name: web", "name: api")}, "doesn't declare Deployment web"),
    ({"other/web.yaml": WEB}, "no folder"),
], ids=["Git has more already", "a placeholder", "another app", "no such folder"])
def test_what_cant_go_to_git_is_said(cluster, files, why):
    cluster.push(oom())
    cluster.change(target_memory_limit="512Mi")
    cluster.files.clear()
    cluster.files.update(files)
    res = client.get(f"/api/v1/remediations/{cluster.fix().id}/pull-request")
    assert res.status_code == 409 and why in res.json()["detail"], res.text


def test_secrets_in_the_file_arent_shown(cluster):
    cluster.push(oom())
    secret = "ghp_0123456789abcdefghijABCDEFGHIJ012345"
    cluster.files["k8s/web.yaml"] = WEB.replace("          resources:", f"          env:\n            - name: API_TOKEN\n              value: {secret}\n          resources:")
    shown, _ = cluster.send()
    assert secret not in json.dumps(shown) and secret in cluster.pushed[0][1]["k8s/web.yaml"], "masked on the screen, untouched in the file"


@pytest.mark.parametrize("switched", ["off", "no token", "no repository", "one file", "for another cluster", "for no cluster any more"])
def test_an_admin_has_to_allow_it(cluster, switched):
    cluster.push(oom())
    if switched == "no repository":
        disconnected(cluster.org)
    else:
        cluster.connect(**{
            "off": {"pull_requests": False},
            "no token": {"token_enc": None},
            "one file": {"url": "https://raw.githubusercontent.com/acme/fleet/main/web.yaml"},
            "for another cluster": {"all_clusters": False, "cluster_ids_json": '["another"]'},
            "for no cluster any more": {"all_clusters": False},
        }[switched])
    assert listed(cluster)["can_open_pull_request"] is False
    url = f"/api/v1/remediations/{cluster.fix().id}/pull-request"
    for res in (client.get(url), client.post(url, json={"digest": "x"})):
        assert res.status_code == 409 and "An admin allows it" in res.json()["detail"]
    assert cluster.opened == []


@pytest.mark.parametrize("values", [{"action_type": "restart"}, {"action_type": "rollback"}, {"status": "REJECTED"}, {"status": "PENDING"}, {"status": "FAILED"}],
                         ids=str)
def test_other_fixes_dont_go_to_git(cluster, values):
    cluster.push(oom())
    cluster.change(**values)
    assert listed(cluster)["can_open_pull_request"] is False
    assert client.get(f"/api/v1/remediations/{cluster.fix().id}/pull-request").status_code == 409


@pytest.mark.parametrize("cluster_is", [{"is_mock": True}, {"connection_mode": "direct"}], ids=["a demo", "without an agent"])
def test_nor_do_those_of_a_cluster_without_an_agent(cluster, cluster_is):
    cluster.push(oom())
    with SessionLocal() as db:
        db.query(ClusterDB).filter(ClusterDB.id == cluster.id).update(cluster_is)
        db.commit()
    assert client.get(f"/api/v1/remediations/{cluster.fix().id}/pull-request").status_code == 409
    assert listed(cluster)["can_open_pull_request"] is False


def test_only_people_who_may_approve_and_of_the_same_organization(cluster):
    cluster.push(oom())
    url = f"/api/v1/remediations/{cluster.fix().id}/pull-request"
    before = app.dependency_overrides.get(require_current_user)
    try:
        for org, role, status in ((cluster.org, "viewer", 403), ("org-somebody-else", "admin", 404)):
            app.dependency_overrides[require_current_user] = lambda o=org, r=role: SimpleNamespace(id="u", org_id=o, role=r, email="x@acme.test", is_active=True)
            assert client.get(url).status_code == status
            assert client.post(url, json={"digest": "x"}).status_code == status
    finally:
        app.dependency_overrides[require_current_user] = before
    assert cluster.opened == []


def test_a_fix_that_ran_can_go_to_git_so_that_it_stays(cluster):
    cluster.push(oom())
    cluster.change(status="COMPLETED", target_memory_limit="512Mi", approved_by="first@acme.test")
    shown, answer = cluster.send()
    assert "keeps Argo CD or Flux from undoing it" in shown["body"]
    assert answer["status"] == "COMPLETED"
    assert (cluster.fix().approved_by, cluster.fix().pull_request_url) == ("first@acme.test", "https://github.com/acme/fleet/pull/7")


def test_a_fix_that_was_undone_can_go_to_git(cluster):
    """What Argo CD and Flux do to a fix that isn't in Git: the app crashes again, with the old limit."""
    cluster.push(oom())
    cluster.change(status="COMPLETED", completed_at=(cluster.now - timedelta(minutes=5)).isoformat(), approved_by="first@acme.test")
    cluster.push(oom("web-7d9f8b6c5d-bbbbb"))
    fix = listed(cluster)
    assert (fix["status"], fix["can_open_pull_request"]) == ("REGRESSED", True)
    shown, answer = cluster.send()
    assert "the error came back" in shown["body"] and "merging this makes it stay" in shown["body"]
    assert cluster.pushed[0][1] == {"k8s/web.yaml": WEB.replace("256Mi", "512Mi")}
    assert (answer["status"], cluster.fix().approved_by, cluster.fix().pull_request_url) == (
        "REGRESSED", "first@acme.test", "https://github.com/acme/fleet/pull/7")


def test_a_fix_that_ran_isnt_raised_a_second_time(cluster):
    """The limit the pod has now is the raised one. Without a number in Git or with the fix, nobody knows the right one."""
    cluster.files["k8s/web.yaml"] = WEB.partition("          resources:")[0]
    cluster.push(oom())
    cluster.change(status="COMPLETED", target_memory_limit=None, dry_run_result=None)
    res = client.get(f"/api/v1/remediations/{cluster.fix().id}/pull-request")
    assert res.status_code == 409 and res.json()["detail"].endswith("Git sets none. Set it there yourself.")


def test_somebody_who_decides_meanwhile_keeps_their_decision(cluster, monkeypatch):
    cluster.push(oom())

    def approved_meanwhile(*args, **kwargs):
        cluster.change(status="PENDING", approved_by="other@acme.test")
        return PullRequest("https://github.com/acme/fleet/pull/7", True)

    monkeypatch.setattr(fix_pull_requests, "request_for", approved_meanwhile)
    _, answer = cluster.send()
    assert answer["status"] == "PENDING"
    assert (cluster.fix().status, cluster.fix().approved_by, cluster.fix().pull_request_url) == (
        "PENDING", "other@acme.test", "https://github.com/acme/fleet/pull/7")


def test_a_push_that_is_refused_changes_nothing(cluster, monkeypatch):
    cluster.push(oom())
    url = f"/api/v1/remediations/{cluster.fix().id}/pull-request"
    digest = client.get(url).json()["digest"]
    cluster.pushed.append(PushRefused("The access token must be allowed to write to this repository."))
    res = client.post(url, json={"digest": digest})
    assert res.status_code == 409 and "allowed to write" in res.json()["detail"]
    assert (cluster.fix().status, cluster.fix().pull_request_url, cluster.api.asked) == ("PENDING_APPROVAL", None, [])


@pytest.mark.parametrize("action, size, pod, files, title, change", [
    ("lower_requests", "app:cpu=100m,memory=200Mi", "web-7d9f8b6c5d-aaaaa",
     {"k8s/web.yaml": WEB.replace("limits:\n              memory: 256Mi", "requests:\n              cpu: 64\n              memory: 128Mi")},
     "Lower what web asks for to 100m CPU", ("cpu: 64", "cpu: 100m")),
    ("grow_volume", "15Gi", "data",
     {"k8s/v.yaml": "apiVersion: v1\nkind: PersistentVolumeClaim\nmetadata:\n  name: data\nspec:\n  resources:\n    requests:\n      storage: 10Gi\n"},
     "Make volume data bigger: 15Gi", ("storage: 10Gi", "storage: 15Gi")),
], ids=["a request", "a volume"])
def test_the_other_fixes_that_a_manifest_sets(cluster, action, size, pod, files, title, change):
    cluster.push(oom())
    cluster.change(action_type=action, target_size=size, pod_name=pod)
    cluster.files.clear()
    cluster.files.update(files)
    shown, _ = cluster.send()
    lines = [(line["kind"], line["text"].strip()) for line in shown["files"][0]["lines"] if line["kind"] in ("added", "removed")]
    assert shown["title"] == title and lines == [("removed", change[0]), ("added", change[1])], "what Git has less of already stays"


def test_an_organization_with_several_clusters_is_told_to_check_which_one(cluster):
    cluster.push(oom())
    other = client.post("/api/v1/clusters", json={"name": f"git-{uuid.uuid4().hex[:6]}", "is_mock": True}).json()["cluster_id"]
    try:
        with SessionLocal() as db:
            db.query(ClusterDB).filter(ClusterDB.id == other).update({"is_mock": False})
            db.commit()
        shown = client.get(f"/api/v1/remediations/{cluster.fix().id}/pull-request").json()
        assert shown["check_cluster"] == listed(cluster)["cluster_name"]
    finally:
        with SessionLocal() as db:
            purge_clusters(db, other)


# --------------------------------------------------------------------------------------------- until it is applied


@pytest.fixture
def in_git(cluster):
    cluster.push(oom())
    cluster.send()
    cluster.earlier(timedelta(minutes=1))
    return cluster


NEW = "web-5c4d3b2a1f-bbbbb"


def test_it_ends_when_the_change_runs_and_the_error_is_gone(in_git):
    in_git.push(oom())
    assert in_git.fix().status == "PULL_REQUEST"
    for _ in range(2):
        in_git.push(revision="8", version="v2")
        assert in_git.fix().status == "PULL_REQUEST", "new pods get a moment"
    in_git.earlier(timedelta(minutes=3))
    in_git.push(revision="8", version="v2")
    fix = in_git.fix()
    assert (fix.status, fix.verification_details) == ("COMPLETED", "The app runs another version since the pull request was opened, and the error is gone.")
    assert events(in_git)[-1] == ("VERIFIED", fix.verification_details)


def test_a_restart_or_a_quiet_moment_isnt_the_change(in_git):
    in_git.push(revision="8")  # restarted: another revision of the same version
    in_git.earlier(timedelta(days=2))
    in_git.push(revision="8")
    assert (in_git.fix().status, in_git.fix().dispatched_at) == ("PULL_REQUEST", None), "a crash that comes and goes would end it too early"


def test_it_says_so_when_the_change_didnt_help(in_git):
    failing = oom(NEW, deployment_revision="8")
    in_git.push(failing, revision="8", version="v2")
    in_git.earlier(timedelta(minutes=5))
    in_git.push(failing, revision="8", version="v2")
    assert in_git.fix().status == "PULL_REQUEST"
    in_git.earlier(timedelta(minutes=6))
    in_git.push(failing, revision="8", version="v2")
    fix = in_git.fix()
    assert (fix.status, fix.verification_details) == ("UNVERIFIED", "The app runs another version since the pull request was opened, but the error is still there.")


def test_an_agent_that_doesnt_keep_versions_is_followed_by_the_revision(in_git):
    in_git.push(revision="8", version=None)
    in_git.earlier(timedelta(minutes=3))
    in_git.push(revision="8", version=None)
    assert in_git.fix().status == "COMPLETED"


def test_a_volume_is_followed_by_its_size(cluster):
    cluster.push(oom())
    cluster.change(action_type="grow_volume", target_size="15Gi", pod_name="data", status="PULL_REQUEST", approved_at=cluster.now.isoformat())
    for size, seen in ((10, False), (15, True)):
        cluster.push(oom(), revision="9", pvcs=[{"name": "data", "namespace": "other", "capacity_gb": 99}, {"name": "data", "namespace": NS, "capacity_gb": size}])
        assert bool(cluster.fix().dispatched_at) is seen


def test_a_command_that_never_ran_isnt_shown_with_the_fix(in_git):
    """The cluster got the fix from Git: the command it was proposed with, "--limits=memory=<new limit>", did nothing."""
    command, link = in_git.fix().proposed_command, "Pull request: `https://github.com/acme/fleet/pull/7`"
    incident = listed(in_git)["incident_id"]

    def shown():
        [in_incident] = client.get(f"/api/v1/incidents/{incident}").json()["fixes"]
        if in_incident["status"] == "PULL_REQUEST":  # the list is short: finished ones can be missing from it
            assert in_incident["proposed_command"] == listed(in_git)["proposed_command"]
        report = client.get(f"/api/v1/incidents/{incident}/postmortem").text.split("Verification Evidence")[1]
        return in_incident["proposed_command"], link in report, "Command: `" in report

    assert "kubectl set resources" in command and shown() == (command, True, False), "it can still be run as well"
    failing = oom(NEW, deployment_revision="8")
    in_git.push(failing, revision="8", version="v2")
    assert (in_git.fix().status, shown()) == ("PULL_REQUEST", (None, True, False))
    in_git.earlier(timedelta(minutes=11))
    in_git.push(failing, revision="8", version="v2")
    assert (in_git.fix().status, shown()) == ("UNVERIFIED", (None, True, False))
    in_git.change(status="REGRESSED", verification_details="The volume has its new size, and the error is gone. Fixed, but the error came back: web-0.")
    assert shown() == (None, True, False)
    # The agent ran it, and it went to Git too.
    in_git.change(status="COMPLETED", verification_details="[Before/after: OOMKilled -> Running] Memory limit raised.")
    assert shown() == (command, False, True)
    in_git.change(status="COMPLETED", verification_details=None)
    assert shown() == (command, False, True)


def test_nobody_waits_for_a_forgotten_pull_request_forever(in_git):
    in_git.earlier(timedelta(days=13))
    in_git.push(oom())
    assert in_git.fix().status == "PULL_REQUEST"
    in_git.earlier(timedelta(days=2))
    in_git.push(oom())
    assert in_git.fix().status == "EXPIRED" and "within 14 days" in in_git.fix().verification_details
    in_git.change(status="PULL_REQUEST", approved_at=None)  # as a restored backup leaves it
    in_git.push(oom())
    assert in_git.fix().status == "EXPIRED"


def test_the_same_fix_isnt_proposed_next_to_it_but_another_one_is(in_git):
    in_git.push(oom(), oom("web-7d9f8b6c5d-ccccc"))
    assert in_git.all() == [("scale_memory", "PULL_REQUEST")]
    with SessionLocal() as db:
        again = evaluate_and_queue_remediation(db, in_git.id, in_git.org, oom()["pod_name"], NS, "scale_memory", reason="t", initiated_by="human")
        assert (again["status"], again["blocked_by"]) == ("BLOCKED_BY_POLICY", "pull_request") and "waits for its pull request" in again["reason"]
        assert evaluate_and_queue_remediation(db, in_git.id, in_git.org, oom()["pod_name"], NS, "restart", reason="t")["status"] == "PENDING_APPROVAL"
        db.rollback()


def test_nor_is_a_runbook_that_stands_in_for_it(in_git):
    """A runbook linked to an error is proposed in place of the built-in fix: that one waits in Git."""
    steps = json.dumps([{"type": "restart"}, {"type": "check_healthy"}])
    rid = f"rb-{uuid.uuid4().hex[:8]}"
    with SessionLocal() as db:
        db.add(RunbookDB(id=rid, org_id=in_git.org, name=f"git-{rid}", steps_json=steps, triggers_json=json.dumps(["oom_killed"])))
        db.commit()
    try:
        in_git.push(oom())
        in_git.push(oom())
        assert in_git.all() == [("scale_memory", "PULL_REQUEST")]
        crash = oom(status="CrashLoopBackOff", last_reason="Error")
        with SessionLocal() as db:
            db.query(RunbookDB).filter(RunbookDB.id == rid).update({"triggers_json": json.dumps(["crash_loop"])})
            db.commit()
        in_git.push(crash)
        assert in_git.all()[1:] == [("runbook", "PENDING_APPROVAL")], "another error gets its own"
    finally:
        with SessionLocal() as db:
            db.query(RunbookDB).filter(RunbookDB.id == rid).delete()
            db.commit()


def test_it_can_be_run_in_the_cluster_as_well(in_git):
    in_git.change(dispatched_at=in_git.now.isoformat())
    in_git.earlier(timedelta(days=3))
    res = client.post(f"/api/v1/remediations/{in_git.fix().id}/approve")
    assert res.status_code == 200, res.text
    fix = in_git.fix()
    assert (fix.status, fix.dispatched_at, fix.pull_request_url) == ("PENDING", None, "https://github.com/acme/fleet/pull/7")


def test_but_not_once_another_version_runs(in_git):
    in_git.push(revision="8", version="v2")
    res = client.post(f"/api/v1/remediations/{in_git.fix().id}/approve")
    assert res.status_code == 409 and res.json()["detail"].startswith("Not run")
    assert in_git.fix().status == "PULL_REQUEST", "it is still followed"


def test_it_can_be_given_up(in_git):
    assert client.post(f"/api/v1/remediations/{in_git.fix().id}/reject").status_code == 200
    in_git.push(oom())
    assert in_git.all() == [("scale_memory", "REJECTED")]


def test_the_incident_says_where_the_fix_is(in_git):
    incident = client.get(f"/api/v1/incidents/{listed(in_git)['incident_id']}").json()
    assert incident["fixes"][0]["pull_request"]["url"] == "https://github.com/acme/fleet/pull/7"


# ------------------------------------------------------------------------------------------------------- the switch


@pytest.fixture
def admin(cluster, monkeypatch):
    asked = []
    monkeypatch.setattr(connected_repositories, "check_can_push", lambda url, token, validator_fn: asked.append((url, token)))
    monkeypatch.setattr(connected_repositories, "discover_remote_branches", lambda *a, **k: ["main"])
    monkeypatch.setattr("app.core.egress._resolve_and_validate_addrinfo", lambda host, port, **kw: [(2, 1, 6, "", ("93.184.216.34", port))])
    cluster.asked = asked
    cluster.connect(pull_requests=False)
    cluster.save = lambda **settings: client.patch(f"/api/v1/gitops/repositories/{cluster.repo}", json=settings)
    return cluster


def repositories():
    return client.get("/api/v1/gitops/repositories").json()["repositories"]


def test_switching_it_on_asks_the_git_server_first(admin, monkeypatch):
    assert [r["pull_requests"] for r in repositories()] == [False]
    res = admin.save(pull_requests=True)
    assert res.status_code == 200 and res.json()["pull_requests"] is True, res.text
    assert admin.asked == [("https://github.com/acme/fleet", "tok")]
    assert admin.save(target_branch="main").json()["pull_requests"] is True, "another setting leaves it on"
    assert admin.save(pull_requests=False).json()["pull_requests"] is False

    def refuse(*args, **kwargs):
        raise PushRefused("The access token must be allowed to write to this repository.")

    monkeypatch.setattr(connected_repositories, "check_can_push", refuse)
    res = admin.save(pull_requests=True, manifest_path="other")
    assert res.status_code == 400 and "allowed to write" in res.json()["detail"]
    assert [(r["pull_requests"], r["manifest_path"]) for r in repositories()] == [(False, "k8s")], "nothing is saved"


@pytest.mark.parametrize("settings, why", [
    ({"url": "https://raw.githubusercontent.com/acme/fleet/main/web.yaml"}, "A link to one file"),
    ({"token_enc": None}, "no access token"),
    ({"url": "https://gitlab.com/acme/fleet", "token_enc": encrypt_secret("ghp_x")}, "no access token"),
], ids=["one file", "no token", "a token of another host"])
def test_it_needs_a_repository_and_a_token(admin, settings, why):
    admin.connect(pull_requests=False, **settings)
    res = admin.save(pull_requests=True)
    assert res.status_code == 400 and why in res.json()["detail"], res.text
    assert admin.asked == []


@pytest.mark.parametrize("url", ["https://github.com/acme/other", "https://github.com/acme/fleet"], ids=["another one", "the same one, another folder"])
def test_another_repository_needs_its_own_permission(admin, url):
    admin.connect()
    res = client.post("/api/v1/gitops/repositories", json={"repo_url": url, "auth_token": "ghp_other", "manifest_path": "charts/web"})
    assert res.status_code == 200, res.text
    assert [(r["repo_url"], r["pull_requests"]) for r in repositories()] == [("https://github.com/acme/fleet", True), (url, False)]


def test_only_an_admin_switches_it(admin):
    before = app.dependency_overrides.get(require_current_user)
    try:
        app.dependency_overrides[require_current_user] = lambda: SimpleNamespace(id="u", org_id=admin.org, role="operator", email="x@acme.test", is_active=True)
        assert admin.save(pull_requests=True).status_code == 403
    finally:
        app.dependency_overrides[require_current_user] = before


def test_an_address_that_isnt_allowed_isnt_asked():
    def refuse(url, **_):
        raise ValueError("private")

    with pytest.raises(git_repository.RepositoryUnreadable):
        check_can_push("https://10.0.0.1/acme/fleet", "tok", validator_fn=refuse)
