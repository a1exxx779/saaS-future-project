"""Comparing with more kinds of Git repositories (v5 roadmap item 21): any Git host, Kustomize folders that use other
folders, every YAML file of a folder, and the copies of a StatefulSet."""

from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace

import pytest
import yaml
from fastapi import HTTPException

from app.db.database import SessionLocal
from app.db.models import ClusterDB, OrgSettingDB
from app.services import git_manifests, git_repository, gitops_service, kustomize_render
from app.services.git_repository import RepositoryFiles, RepositoryUnreadable, open_repository
from app.services.manifest_yaml import load_document, load_documents
from tests.db_cleanup import ensure_orgs
from tests.git_fakes import repository
from tests.kustomize_cases import CASES, app, patch

needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")


def allowed(url, **_):
    return url


# ------------------------------------------------------------------------------------------- reading with git itself


@pytest.fixture
def origin(tmp_path, monkeypatch):
    """A Git server's repository, here a folder: git may read it because the tests allow the file protocol."""
    folder = tmp_path / "origin.git"
    folder.mkdir()
    temp = tmp_path / "temp"
    temp.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temp))
    monkeypatch.setattr(git_repository, "_ALLOWED_PROTOCOL", "file")

    def git(*args, stdin=b""):
        env = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_DATE": "2026-12-29T10:00:00Z", "GIT_COMMITTER_DATE": "2026-12-29T10:00:00Z"}
        for who in ("AUTHOR", "COMMITTER"):
            env |= {f"GIT_{who}_NAME": "T", f"GIT_{who}_EMAIL": "t@example.com"}
        return subprocess.run(["git", *args], cwd=folder, input=stdin, env=env, check=True, capture_output=True).stdout.decode().strip()

    def commit(files, links=()):
        entries = [("100644", git("hash-object", "-w", "--stdin", stdin=text.encode()), path) for path, text in files.items()]
        entries += [("120000", git("hash-object", "-w", "--stdin", stdin=target.encode()), path) for path, target in links]
        index = "".join(f"{mode} {blob}\t{path}\n" for mode, blob, path in entries)
        git("update-index", "--add", "--index-info", stdin=index.encode())
        git("update-ref", "refs/heads/main", git("commit-tree", "-m", "x", git("write-tree")))

    git("init", "-q", "--bare", ".")
    return SimpleNamespace(url=folder.as_uri(), git=git, commit=commit, temp=temp)


@needs_git
@pytest.mark.parametrize("partial", [True, False], ids=["file by file", "a server that sends everything"])
@pytest.mark.parametrize("ahead", [2000, 0], ids=["fetched ahead", "fetched when asked for"])
def test_the_files_of_a_branch_are_read_and_nothing_stays_behind(origin, monkeypatch, partial, ahead):
    if partial:
        origin.git("config", "uploadpack.allowFilter", "true")
        origin.git("config", "uploadpack.allowAnySHA1InWant", "true")
    monkeypatch.setattr(git_repository, "MAX_FILES_FETCHED_AHEAD", ahead)
    origin.commit({"k8s/base/web.yaml": "a: 1\n", "k8s/base/öl.yml": "b: ü\n", "README.md": "hello", "big.yaml": "x" * (512 * 1024 + 1)})
    with open_repository(origin.url, "main", validator_fn=allowed) as files:
        assert files.paths == {"k8s/base/web.yaml", "k8s/base/öl.yml", "README.md", "big.yaml"}
        assert files.folders == {"", "k8s", "k8s/base"}
        assert files.yaml_in("k8s/base") == ["k8s/base/web.yaml", "k8s/base/öl.yml"]
        files.load(files.yaml_in("k8s/base"))
        assert files.text("k8s/base/web.yaml") == "a: 1\n" and files.text("k8s/base/öl.yml") == "b: ü\n"
        assert files.text("README.md") == "hello"
        assert files.text("big.yaml") is None and files.text("missing.yaml") is None
        assert list(origin.temp.iterdir())
    assert list(origin.temp.iterdir()) == []


@needs_git
def test_a_link_in_a_repository_leads_nowhere(origin, tmp_path):
    (tmp_path / "secret.yaml").write_text(app("stolen"))
    origin.commit({"k8s/web.yaml": app("web")}, links=[("k8s/secret.yaml", str(tmp_path / "secret.yaml")), ("other", "k8s")])
    with open_repository(origin.url, "main", validator_fn=allowed) as files:
        assert files.paths == {"k8s/web.yaml"} and files.text("k8s/secret.yaml") is None


@needs_git
def test_only_https_is_spoken_and_a_missing_branch_is_named(origin, monkeypatch):
    origin.commit({"a.yaml": "a: 1"})
    with pytest.raises(RepositoryUnreadable, match='no branch "prod"'), open_repository(origin.url, "prod", validator_fn=allowed):
        pass
    monkeypatch.setattr(git_repository, "_ALLOWED_PROTOCOL", "https")
    with pytest.raises(RepositoryUnreadable, match="didn't let ZELQORA read"), open_repository(origin.url, "main", validator_fn=allowed):
        pass
    assert list(origin.temp.iterdir()) == []


@needs_git
def test_a_redirect_is_not_followed(monkeypatch, tmp_path):
    """The address it leads to was never checked: it may be inside the server's own network."""
    asked = []

    class Redirects(BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.path)
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/inside{self.path}")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *args):
            pass

    monkeypatch.setattr(git_repository, "_ALLOWED_PROTOCOL", "http")
    with HTTPServer(("127.0.0.1", 0), Redirects) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_port}/acme/fleet.git"
        with pytest.raises(RepositoryUnreadable, match="didn't let ZELQORA read"), open_repository(url, "main", validator_fn=allowed):
            pass
        assert git_repository.discover_remote_branches(url, validator_fn=allowed) == []
        server.shutdown()
    assert len(asked) == 2 and not any("/inside" in path for path in asked)


@pytest.mark.parametrize("limit, value, said", [("READ_TIMEOUT_SECONDS", 0, "within 0 seconds"), ("MAX_FETCH_BYTES", -1, "too large")])
def test_a_server_that_is_too_slow_or_sends_too_much_is_cut_off(monkeypatch, limit, value, said):
    monkeypatch.setattr(git_repository, limit, value)
    monkeypatch.setattr(git_repository, "_reading", SimpleNamespace(acquire=lambda timeout: True, release=lambda: None))
    monkeypatch.setattr(git_repository, "_command", lambda url, *args: [sys.executable, "-c", "import time; time.sleep(60)"])
    begun = time.monotonic()
    with pytest.raises(RepositoryUnreadable, match=said), open_repository("https://git.example.com/a", "main", validator_fn=allowed):
        pass
    assert time.monotonic() - begun < 20


def test_only_a_few_repositories_are_read_at_once(monkeypatch):
    monkeypatch.setattr(git_repository, "WAIT_SECONDS", 0.01)
    monkeypatch.setattr(git_repository, "_fetched", lambda *args: RepositoryFiles.of({}))
    held = [open_repository("https://git.example.com/a", "main") for _ in range(git_repository.MAX_READS_AT_ONCE)]
    for one in held:
        one.__enter__()
    try:
        with pytest.raises(RepositoryUnreadable, match="Try again"), open_repository("https://git.example.com/a", "main"):
            pass
    finally:
        for one in held:
            one.__exit__(None, None, None)
    with open_repository("https://git.example.com/a", "main"):
        pass


def test_too_many_files_are_refused(monkeypatch):
    monkeypatch.setattr(git_repository, "MAX_FILES_READ", 2)
    files = RepositoryFiles.of({f"{n}.yaml": "" for n in range(3)})
    with pytest.raises(RepositoryUnreadable, match="more than 2 files"):
        files.load(files.paths)


# ---------------------------------------------------------------------------------------------- addresses and tokens


@pytest.mark.parametrize(
    "url, token, host, user",
    [
        ("https://github.com/acme/fleet", "ghp_1", "github.com", "x-access-token"),
        ("https://acme.ghe.com/acme/fleet", "ghp_1", "acme.ghe.com", "x-access-token"),
        ("https://gitlab.com/acme/fleet", "glpat-1", "gitlab.com", "oauth2"),
        ("https://git.example.com:8443/acme/fleet", "glpat-1", "git.example.com:8443", "oauth2"),
        ("https://bitbucket.org/acme/fleet", "ATCTT1", "bitbucket.org", "x-token-auth"),
        ("https://dev.azure.com/acme/shop/_git/fleet", "pat", "dev.azure.com", "oauth2"),
    ],
)
def test_the_token_goes_to_the_repositorys_host_only(monkeypatch, url, token, host, user):
    monkeypatch.setenv("JWT_SECRET_KEY", "the-servers-own")
    env = git_repository._environment(url, token, "home")
    assert env["GIT_CONFIG_KEY_0"] == f"http.https://{host}/.extraheader"
    assert env["GIT_CONFIG_VALUE_0"] == "Authorization: Basic " + base64.b64encode(f"{user}:{token}".encode()).decode()
    assert "the-servers-own" not in env.values()
    assert token not in " ".join(git_repository._command(url, "fetch", url))


@pytest.mark.parametrize(
    "url, token",
    [
        ("https://evil.example.com/github.com/x", "ghp_1"),
        ("https://github.com.evil.example/x/y", "github_pat_1"),
        ("https://xghe.com/x/y", "gho_1"),
        ("http://github.com/acme/fleet", "ghp_1"),  # not encrypted
        ("https://github.com/acme/fleet", " "),
    ],
)
def test_a_token_is_not_sent_where_it_does_not_belong(url, token):
    assert not [key for key in git_repository._environment(url, token, "home") if key.startswith("GIT_CONFIG_") and key != "GIT_CONFIG_NOSYSTEM"]


@pytest.mark.parametrize(
    "url, tried",
    [
        ("https://github.com/acme/fleet/", ["https://github.com/acme/fleet"]),
        ("gitlab.com/acme/fleet", ["https://gitlab.com/acme/fleet.git", "https://gitlab.com/acme/fleet"]),
        ("https://gitlab.com/acme/fleet.git", ["https://gitlab.com/acme/fleet.git"]),
        ("https://dev.azure.com/acme/shop/_git/fleet", ["https://dev.azure.com/acme/shop/_git/fleet"]),
        ("", []),
    ],
)
def test_the_address_works_without_git_at_its_end(url, tried):
    assert git_repository._git_addresses(url) == tried


def test_git_connects_to_the_checked_address(monkeypatch):
    checked = [(2, 1, 6, "", ("93.184.216.34", 443)), (10, 1, 6, "", ("2606:2800:220:1::1", 443, 0, 0))]
    monkeypatch.setattr("app.core.egress._resolve_and_validate_addrinfo", lambda *a, **k: checked)
    git_repository.validate_outbound_url("https://pinned.example.com/a")
    assert "http.curloptResolve=pinned.example.com:443:93.184.216.34,[2606:2800:220:1::1]" in git_repository._command("https://pinned.example.com/a", "fetch")


def test_an_address_inside_the_network_is_refused_before_git_runs(monkeypatch):
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail("git was started"))
    with pytest.raises(RepositoryUnreadable, match="public internet"), open_repository("https://10.0.0.8/a/b", "main"):
        pass


@pytest.mark.parametrize(
    "address, saved",
    [
        ("https://acme@dev.azure.com/acme/shop/_git/fleet", "https://dev.azure.com/acme/shop/_git/fleet"),
        ("https://gitlab.com/acme/fleet", "https://gitlab.com/acme/fleet"),
        ("git.example.com:8443/acme/fleet", "git.example.com:8443/acme/fleet"),
    ],
)
def test_addresses_that_are_accepted(address, saved):
    assert gitops_service.validate_gitops_repo_url(address, validator_fn=allowed) == saved


@pytest.mark.parametrize(
    "address, said",
    [
        ("git@github.com:acme/fleet.git", "SSH address"),
        ("ssh://git@github.com/acme/fleet", "SSH address"),
        ("https://bob:secret@github.com/acme/fleet", "Leave the password or token out"),
    ],
)
def test_addresses_that_are_refused_say_why(address, said):
    with pytest.raises(ValueError, match=said) as refused:
        gitops_service.validate_gitops_repo_url(address, validator_fn=allowed)
    assert "secret" not in str(refused.value)


# ------------------------------------------------------------------------------------------------------- Kustomize


def _facts(resources):
    out = {}
    for r in resources:
        if r.kind in kustomize_render.WORKLOADS:
            pod = r.doc["spec"]["template"]["spec"]
            out[(r.kind, *r.ids[-1])] = (r.doc["spec"].get("replicas"), [c.get("image") for c in pod["containers"]])
    return out


@pytest.mark.parametrize("name", CASES)
def test_a_kustomize_folder_declares_what_kustomize_says(name):
    files, folder, expected = CASES[name]
    found, unread = kustomize_render.render(RepositoryFiles.of(files), folder)
    assert _facts(found) == expected and unread == []


@pytest.mark.skipif(shutil.which("kubectl") is None, reason="needs kubectl")
@pytest.mark.parametrize("name", CASES)
def test_the_real_kustomize_says_the_same(name, tmp_path):
    files, folder, expected = CASES[name]
    for path, text in files.items():
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(text, encoding="utf-8")
    res = subprocess.run(["kubectl", "kustomize", str(tmp_path / folder)], capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stderr
    assert _facts(kustomize_render.resources_in(yaml.safe_load_all(res.stdout))) == expected


WEB = {"web.yaml": app("web"), "db.yaml": app("db", kind="StatefulSet")}
IMAGE_FROM_ELSEWHERE = (
    "replacements:\n  - source: {kind: ConfigMap, name: v}\n    targets:\n      - select: {kind: Deployment}\n"
    "        fieldPaths: ['spec.template.spec.containers.0.image']\n"
)


@pytest.mark.parametrize(
    "spec, left, unread",
    [
        ("resources: [web.yaml, 'https://github.com/acme/base//k8s?ref=v1']", {"web"}, "https://github.com/acme/base//k8s?ref=v1 is outside this repository"),
        ("resources: [web.yaml, github.com/acme/base]", {"web"}, "is outside this repository"),
        ("resources: [web.yaml, ../outside.yaml]", {"web"}, "../outside.yaml doesn't exist in the repository"),
        ("resources: [web.yaml, /etc/passwd]", {"web"}, "/etc/passwd doesn't exist"),
        ("resources: [web.yaml, '%2e%2e/x.yaml']", {"web"}, "doesn't exist"),
        ("resources: [web.yaml, missing.yaml]", {"web"}, "missing.yaml doesn't exist"),
        ("resources: [web.yaml, broken.yaml]", {"web"}, "broken.yaml: not readable as YAML"),
        ("resources: [web.yaml, loop]", {"web"}, "refer to each other"),
        ("resources: [web.yaml]\nhelmCharts: [{name: redis}]", {"web"}, "helmCharts"),
        ("resources: [web.yaml]\npatches: [{path: gone.yaml}]", {"web"}, "gone.yaml doesn't exist"),
        # Where an image or a number of copies may be different from what is read, nothing is compared.
        ("resources: [web.yaml]\n" + IMAGE_FROM_ELSEWHERE, set(), "replacements"),
        ("resources: [web.yaml]\ntransformers: [prefix.yaml]", set(), "transformers"),
        ("resources: [web.yaml, db.yaml]\npatches:\n  - target: {kind: StatefulSet}\n    patch: '[{op: remove, path: /spec/nothing}]'", {"web"}, "doesn't fit StatefulSet db"),
        ("resources: [web.yaml]\npatches:\n  - target: {name: '(a+)+b'}\n    patch: '[{op: remove, path: /spec/replicas}]'", {"web"}, "a patch for name (a+)+b"),
        ("resources: [web.yaml]\npatches:\n  - target: {labelSelector: 'a in (b, c)'}\n    path: web.yaml", {"web"}, "a patch for labelSelector a in (b"),
    ],
)
def test_what_cannot_be_followed_is_named(spec, left, unread):
    files = {
        "k/kustomization.yaml": spec, **{f"k/{name}": text for name, text in WEB.items()}, "k/broken.yaml": "a: [", "k/loop/kustomization.yaml": "resources: [..]",
        "k/prefix.yaml": "apiVersion: builtin\nkind: PrefixTransformer\nmetadata: {name: p}\nprefix: x-\n",
    }
    found, said = kustomize_render.render(RepositoryFiles.of(files), "k")
    assert sorted(r.ids[-1][1] for r in found) == sorted(left)  # and none twice
    assert any(unread in line for line in said), said


def test_a_pattern_made_to_run_for_ever_does_not():
    for pattern in ("(a|a)*b", "(a*)*b", "a*a*a*a*b", "a{1,9}a{1,9}a{1,9}a{1,9}", "x" * 201, "("):
        assert kustomize_render._simple_pattern(pattern) is None
    begun = time.monotonic()
    assert not kustomize_render._simple_pattern(".*a.*a.*b")("a" * 253)
    assert time.monotonic() - begun < 2


def test_folders_that_refer_to_many_others_end(monkeypatch):
    monkeypatch.setattr(kustomize_render, "MAX_FOLDERS", 20)
    files = {f"{n}/kustomization.yaml": f"resources: [../{n + 1}, ../{n + 1}]" for n in range(40)}
    begun = time.monotonic()
    _, unread = kustomize_render.render(RepositoryFiles.of(files), "0")
    assert any("too many folders" in line for line in unread) and time.monotonic() - begun < 5


def test_yaml_that_grows_with_every_level_is_refused():
    levels = "".join(f"l{n}: &l{n} [{','.join([f'*l{n - 1}'] * 9)}]\n" for n in range(1, 9))
    with pytest.raises(ValueError, match="aliases"):
        load_document("l0: &l0 [x, x]\n" + levels)
    # A script with many && and * is no such thing.
    assert len(load_documents("run: |\n" + "  a && b && rm *.log\n" * 60)) == 1


# ------------------------------------------------------------------------------- what a repository's folder declares


def _read(contents, folder="", branch="main", url="https://gitlab.com/acme/fleet"):
    return git_manifests.read_manifests(url, branch, folder, open_repository_fn=repository(contents))


def test_every_yaml_file_of_a_folder_is_read_whatever_its_name():
    found = _read({"k8s/web.yaml": app("web"), "k8s/data.yml": app("db", kind="StatefulSet"), "k8s/old/x.yaml": app("old"), "k8s/bad.yaml": "a: ["}, "k8s/")
    assert set(found.workloads) == {("default", "web"), ("default", "db")} and found.source == "LIVE_GIT_FETCH"
    assert found.unread == ["k8s/bad.yaml: not readable as YAML, or too large"]
    assert set(_read({"k8s/web.yaml": app("web"), "k8s/db.yaml": app("db")}, "k8s/web.yaml").workloads) == {("default", "web")}
    assert set(_read({"web.yaml": app("web")}, "").workloads) == {("default", "web")}


def test_a_folder_that_is_not_there_names_those_that_are():
    files = {"apps/prod/kustomization.yaml": "resources: [web.yaml]", "apps/prod/web.yaml": app("web"), "chart/Chart.yaml": "name: x", "notes/a.yaml": "a: 1"}
    assert _read(files, "k8s/overlays/production").problem == (
        'There is no folder "k8s/overlays/production" on branch "main". Folders with manifests: chart, apps/prod.'
    )
    found = _read(files, "notes")
    assert found.problem == 'No Deployment, StatefulSet or DaemonSet was found in "notes" on branch "main". Folders with manifests: chart, apps/prod.'
    assert found.source is None and found.workloads == {}
    many = _read({f"env{n}/web.yaml": app("web") for n in range(8)} | {".github/ci.yaml": "a: 1"}, "x").problem
    assert many.endswith("Folders with manifests: env0, env1, env2, env3, env4, env5 and others.")
    assert _read({"README.md": "x"}, "k8s").problem == 'There is no folder "k8s" on branch "main".'


@pytest.mark.parametrize("folder, branch", [("../other", "main"), ("%2e%2e/other", "main"), ("k8s", "../../x"), ("k8s", "main:refs/heads/x"), ("k8s", "")])
def test_a_folder_or_branch_that_leads_elsewhere_is_not_asked_for(folder, branch):
    found = git_manifests.read_manifests("https://gitlab.com/a/b", branch, folder, open_repository_fn=lambda *a, **k: pytest.fail("it was opened"))
    assert found.workloads == {} and "can't be read" in found.problem


def test_copies_an_autoscaler_decides_and_images_filled_in_later_are_not_compared():
    scaler = "---\napiVersion: autoscaling/v2\nkind: HorizontalPodAutoscaler\nmetadata: {name: web}\nspec:\n  scaleTargetRef: {kind: Deployment, name: web}\n"
    files = {
        "p/kustomization.yaml": "namePrefix: p-\nresources: [all.yaml]",
        "p/all.yaml": app("web") + scaler + "---\n" + app("flux", "shop/web:${TAG}", 2),
    }
    found = _read(files, "p")
    assert [(name, w["replicas"], w["containers"]) for (_, name), w in found.workloads.items()] == [
        ("p-web", None, [("app", "shop/web:1")]), ("p-flux", 2, [("app", "")]),
    ]


def test_every_template_of_a_chart_is_read_and_one_that_cannot_be_is_named():
    found = _read(
        {
            "chart/Chart.yaml": "name: shop\nappVersion: '3'",
            "chart/values.yaml": "image: {repository: shop/web, tag: ''}\ncopies: 2",
            "chart/templates/db.yaml": app("{{ .Chart.Name }}-db", "'pg:{{ .Chart.AppVersion }}'", "{{ .Values.copies }}", "StatefulSet"),
            "chart/templates/web.yaml": app("web", "'{{ .Values.image.repository }}:{{ .Values.image.tag | default .Chart.AppVersion }}'"),
            "chart/templates/off.yaml": "{{- if .Values.x }}\n" + app("x") + "{{- end }}\n",
            "chart/templates/hard.yaml": app("y", "'{{ toToml .Values }}'"),
        },
        "chart",
    )
    assert {name: (w["kind"], w["replicas"], w["containers"]) for (_, name), w in found.workloads.items()} == {
        "shop-db": ("StatefulSet", 2, [("app", "pg:3")]),
        "web": ("Deployment", 1, [("app", "shop/web:3")]),
    }
    assert found.unread == ["chart/templates/hard.yaml: it uses the function toToml, which ZELQORA can't follow"]


@pytest.mark.parametrize(
    "link, asked, with_token",
    [
        ("https://github.com/acme/fleet/blob/main/k8s/web.yaml", "https://raw.githubusercontent.com/acme/fleet/main/k8s/web.yaml", True),
        ("https://gitlab.com/acme/fleet/-/blob/main/web.yaml?ref_type=heads", "https://gitlab.com/acme/fleet/-/raw/main/web.yaml", False),
        ("https://files.example.com/web.yml", "https://files.example.com/web.yml", False),
    ],
)
def test_a_link_to_one_file_copied_from_the_browser_works(monkeypatch, link, asked, with_token):
    monkeypatch.setattr("app.core.egress._resolve_and_validate_addrinfo", lambda host, port, **kw: [(2, 1, 6, "", ("93.184.216.34", port))])
    seen = []

    def get(url, headers=None, **_):
        seen.append((url, "Authorization" in headers))
        return SimpleNamespace(status_code=200, text=app("web"))

    found = git_manifests.read_manifests(link, "main", "", auth_token="t", http_get_fn=get)
    assert seen == [(asked, with_token)] and set(found.workloads) == {("default", "web")}
    broken = git_manifests.read_manifests(link, "main", "", http_get_fn=lambda *a, **k: SimpleNamespace(status_code=404, text=""))
    assert "connect its repository instead" in broken.problem


# ---------------------------------------------------------------------------------------------------- the comparison


@pytest.fixture
def org(monkeypatch):
    org_id, cid = f"org-g21-{uuid.uuid4().hex[:8]}", f"cls-{uuid.uuid4().hex[:8]}"
    monkeypatch.setattr("app.core.egress._resolve_and_validate_addrinfo", lambda host, port, **kw: [(2, 1, 6, "", ("93.184.216.34", port))])
    with SessionLocal() as db:
        ensure_orgs(db, org_id)
        db.add(ClusterDB(id=cid, org_id=org_id, name="prod"))
        db.commit()
    user = SimpleNamespace(id="u", org_id=org_id, role="admin", email="a@acme.test")

    def compare(contents, telemetry):
        monkeypatch.setattr(gitops_service, "open_repository", repository(contents))
        with SessionLocal() as db:
            db.query(ClusterDB).filter(ClusterDB.id == cid).update({"raw_telemetry_json": json.dumps(telemetry)})
            db.commit()
            return gitops_service.detect_gitops_drift_service(db, user=user, validator_fn=allowed)

    cfg = {**gitops_service._DEFAULT_GITOPS_CONFIG, "repo_url": "https://gitlab.com/acme/fleet", "available_branches": ["main"], "manifest_path": ""}
    gitops_service.save_org_gitops_config(org_id, cfg)
    yield SimpleNamespace(id=org_id, user=user, compare=compare)
    with SessionLocal() as db:
        db.query(ClusterDB).filter(ClusterDB.org_id == org_id).delete()
        db.query(OrgSettingDB).filter(OrgSettingDB.org_id == org_id).delete()
        db.commit()


def _found(drift):
    return [(d["resource_type"], d["git_value"], d["live_value"], d["gitops_sync_command"]) for d in drift["drifts"]]


def test_the_copies_of_a_statefulset_are_compared(org):
    files = {"all.yaml": app("db", "pg:2", 3, "StatefulSet") + "---\n" + app("logs", "fluent:2", None, "DaemonSet")}
    pods = [{"namespace": "default", "pod_name": "db-0", "image": "pg:1"}, {"namespace": "default", "pod_name": "logs-x7k2p", "image": "fluent:2"}]
    listed = [
        {"kind": "DaemonSet", "name": "db", "namespace": "default", "revision": "1", "image": "other:1"},
        {"kind": "StatefulSet", "name": "db", "namespace": "default", "revision": "db-1", "image": "pg:2", "replicas": 1},
        {"kind": "DaemonSet", "name": "logs", "namespace": "default", "revision": "4", "image": "fluent:1"},
    ]
    drift = org.compare(files, {"workloads": pods, "workload_revisions": listed})
    assert _found(drift) == [
        ("StatefulSet", "3", "1", "kubectl scale statefulset/db --replicas=3 -n default"),
        ("DaemonSet", "fluent:2", "fluent:1", "kubectl set image daemonset/logs app=fluent:2 -n default"),
    ]
    assert drift["git_problem"] is None and drift["git_unread"] == []


def test_an_older_agents_statefulset_is_compared_by_its_pods_image_only(org):
    listed = [{"kind": "StatefulSet", "name": "db", "namespace": "default", "revision": "db-1"}]
    telemetry = {"workload_revisions": listed, "workloads": [{"namespace": "default", "pod_name": "db-0", "image": "pg:1", "ready": "1/1"}]}
    assert _found(org.compare({"db.yaml": app("db", "pg:2", 3, "StatefulSet")}, telemetry)) == [
        ("StatefulSet", "pg:2", "pg:1", "kubectl set image statefulset/db app=pg:2 -n default")
    ]


def test_the_running_image_is_compared_with_the_same_one_in_git(org):
    """The agent reports the first container's image. In Git a sidecar may come first."""
    files = {"web.yaml": app("web", "envoy:1", containers=[("web", "shop/web:2")])}
    running = {"deployments": [{"namespace": "default", "name": "web", "image": "shop/web:1", "replicas": 1}]}
    assert _found(org.compare(files, running)) == [("Deployment", "shop/web:2", "shop/web:1", "kubectl set image deployment/web web=shop/web:2 -n default")]
    running["deployments"][0]["image"] = "shop/web:2"
    assert org.compare(files, running)["fleet_sync_status"] == "100.0% Synced"


def test_the_answer_says_what_was_not_read_and_why_nothing_was(org):
    files = {"kustomization.yaml": "resources: [web.yaml, " + ", ".join(f"https://x.example/{n}.yaml" for n in range(12)) + "]", "web.yaml": app("web")}
    drift = org.compare(files, {})
    assert drift["git_status"] == "READ" and drift["git_unread_count"] == 12 and len(drift["git_unread"]) == 10
    assert drift["git_unread"][0] == "kustomization.yaml: https://x.example/0.yaml is outside this repository"
    drift = org.compare({"README.md": "x"}, {})
    assert drift["git_status"] == "NOT_READ" and drift["git_problem"].startswith("No Deployment, StatefulSet or DaemonSet was found")


def test_no_database_connection_is_held_while_git_is_read(org, monkeypatch):
    held = []

    with SessionLocal() as db:
        db.query(ClusterDB).first()
        assert db.in_transaction()

        def opened(*args, **kwargs):
            held.append(db.in_transaction())
            return repository({"web.yaml": app("web")})(*args, **kwargs)

        monkeypatch.setattr(gitops_service, "open_repository", opened)
        gitops_service.detect_gitops_drift_service(db, user=org.user, validator_fn=allowed)
    assert held == [False]


def test_a_github_token_for_another_server_is_explained(org, monkeypatch):
    monkeypatch.setattr(gitops_service, "discover_remote_branches", lambda *a, **k: [])
    with SessionLocal() as db, pytest.raises(HTTPException) as refused:
        gitops_service.connect_gitops_repository_service(
            db, user=org.user, client_ip=None, repo_url="https://gitlab.com/acme/x", auth_token="ghp_secret1", validator_fn=allowed
        )
    assert "one of GitHub's" in refused.value.detail and "ghp_secret1" not in refused.value.detail


def test_a_patch_file_among_plain_manifests_is_not_needed_to_understand_them():
    # `patch` is only a manifest without containers here: it must not break the reading.
    found = _read({"a.yaml": app("web"), "b.yaml": patch("other", "spec: {}\n")})
    assert found.workloads[("default", "other")]["containers"] == []
