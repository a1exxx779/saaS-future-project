"""Changing one value in a repository's manifests (v5 roadmap item 11): only that value, or nothing at all."""

from __future__ import annotations

import copy
import shutil
import subprocess

import pytest
import yaml

from app.services import manifest_changes
from app.services.git_repository import RepositoryFiles
from app.services.kustomize_render import CLAIM
from app.services.manifest_changes import CannotChange, ManifestFolder, Target
from app.services.manifest_edit import CannotEdit, Named, add_entry, set_value

MEMORY, CPU_REQUEST = ("resources", "limits", "memory"), ("resources", "requests", "cpu")
MEMORY_REQUEST, SIZE = ("resources", "requests", "memory"), ("spec", "resources", "requests", "storage")
APP_MEMORY = ("spec", "template", "spec", "containers", Named("app"), *MEMORY)
HEAD = "kind: Deployment\nspec:\n  template:\n    spec:\n      containers:\n"


# --------------------------------------------------------------------------------------------- one value in one file


@pytest.mark.parametrize("ending", ["\n", "\r\n"], ids=["LF", "CRLF"])
@pytest.mark.parametrize("was, becomes", [
    # a comment, the other containers and the order stay
    ("      - name: app  # main\n        resources:\n          limits:\n            memory: 256Mi  # too low?\n            cpu: 1\n      - name: side\n",
     "      - name: app  # main\n        resources:\n          limits:\n            memory: 512Mi  # too low?\n            cpu: 1\n      - name: side\n"),
    ("      - name: app\n        resources:\n          limits: {cpu: \"1\", memory: \"256Mi\"}\n",
     "      - name: app\n        resources:\n          limits: {cpu: \"1\", memory: \"512Mi\"}\n"),
    ("      - name: app\n        resources:\n          requests:\n            memory: 128Mi # x\n      # the sidecar\n      - name: side\n",
     "      - name: app\n        resources:\n          requests:\n            memory: 128Mi # x\n          limits:\n            memory: 512Mi\n"
     "      # the sidecar\n      - name: side\n"),
], ids=["a value", "a quoted value between braces", "no limits yet"])
def test_only_that_value_changes(was, becomes, ending):
    text, wanted = (HEAD + was).replace("\n", ending), (HEAD + becomes).replace("\n", ending)
    assert set_value(text, 0, APP_MEMORY, "512Mi") == wanted


@pytest.mark.parametrize("container", [
    "      - image: x\n        name: app\n        args: [\"a\", \"b\"]\n\n\n---\nkind: Service\n",
    "      - name: app\n        resources: {}  # todo\n        ports: []\n",
    "      - name: app\n        resources:\n        ports: []\n",
    "      - name: app\n        resources: {limits: {cpu: 1}}\n",
    "      - {name: app, image: x}\n",
    "      - name: app\n        resources:\n          limits:\n            cpu: 1",
    "      - name: app\n        command:\n        - sh\n        - |\n          echo hi\n\n          echo there\n    metadata: {}\n",
], ids=["no resources", "empty", "null", "limits between braces", "all between braces", "no line break at the end", "after a script"])
def test_a_missing_value_is_added_and_the_rest_reads_the_same(container):
    before, after = (list(yaml.safe_load_all(text)) for text in (HEAD + container, set_value(HEAD + container, 0, APP_MEMORY, "512Mi")))
    app = after[0]["spec"]["template"]["spec"]["containers"][0]
    assert app["resources"]["limits"].pop("memory") == "512Mi"
    was = copy.deepcopy(before[0]["spec"]["template"]["spec"]["containers"][0])
    was["resources"] = {**(was.get("resources") or {})}
    was["resources"]["limits"] = {**(was["resources"].get("limits") or {})}
    before[0]["spec"]["template"]["spec"]["containers"][0] = was
    assert after == before


@pytest.mark.parametrize("container", [
    "      - name: app\n        resources: &r\n          limits:\n            memory: 256Mi\n      - name: side\n        resources: *r\n",
    "      - name: app\n        resources:\n          limits:\n            memory: &m 256Mi\n",
], ids=["used elsewhere too", "named to be used elsewhere"])
def test_a_value_that_is_used_in_several_places_is_left_alone(container):
    with pytest.raises(CannotEdit):
        set_value(HEAD + container, 0, APP_MEMORY, "512Mi")


@pytest.mark.parametrize("text", ["resources:\n- ../base\n", "resources:\n- a\npatches:\n- path: x.yaml\n# end\nimages:\n- name: a\n", "patches: []\nresources:\n  - a"])
def test_a_patch_is_added_to_the_list(text):
    before, after = yaml.safe_load(text), yaml.safe_load(add_entry(text, "patches", {"path": "web.yaml"}))
    assert after.pop("patches") == [*(before.pop("patches", None) or []), {"path": "web.yaml"}]
    assert after == before
    with pytest.raises(CannotEdit):
        add_entry("patches: [{path: a}]\n", "patches", {"path": "web.yaml"})


# ------------------------------------------------------------------------------------------- the right place in a folder


def dep(name="web", limit="256Mi", image=True, extra=""):
    resources = f"          resources:\n            limits:\n              memory: {limit}\n" if limit else ""
    return (f"apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: {name}\nspec:\n  template:\n    spec:\n      containers:\n        - name: app\n"
            f"{'          image: nginx:1.0' + chr(10) if image else ''}{resources}{extra}")


BASE = {"base/kustomization.yaml": "resources:\n- web.yaml\n- api.yaml\n", "base/web.yaml": dep(), "base/api.yaml": dep("api")}
TARGETED = "- path: j.yaml\n  target: {kind: Deployment, name: web}\n"
OPERATION = "- op: replace\n  path: /spec/template/spec/containers/0/resources/limits/memory\n  value: 300Mi\n"
INLINE = "patches:\n- target: {kind: Deployment, name: web}\n  patch: |-\n    " + OPERATION.replace("\n", "\n    ").rstrip() + "\n"


def overlay(kustomization="", **files):
    return {**BASE, "prod/kustomization.yaml": "resources:\n- ../base\n" + kustomization, **{f"prod/{name}.yaml": text for name, text in files.items()}}


# name: (files, connected folder, namespace, name, settings, the files that change)
LAYOUTS = {
    "one file with two apps": ({"k/all.yaml": dep() + "---\n" + dep("api")}, "k", "shop", "web", {MEMORY: "512Mi"}, ["k/all.yaml"]),
    "two values": ({"k/web.yaml": dep(limit=None)}, "k", "shop", "web", {CPU_REQUEST: "100m", MEMORY_REQUEST: "200Mi"}, ["k/web.yaml"]),
    "one file is connected": ({"k/web.yaml": dep(), "k/old.yaml": dep()}, "k/web.yaml", "shop", "web", {MEMORY: "512Mi"}, ["k/web.yaml"]),
    "base elsewhere": (overlay("namespace: shop\nnamePrefix: p-\n"), "prod", "shop", "p-web", {MEMORY: "512Mi"},
                       ["prod/kustomization.yaml", "prod/p-web-resources.yaml"]),
    "base elsewhere, two values": (overlay("namespace: shop\n"), "prod", "shop", "web", {CPU_REQUEST: "100m", MEMORY_REQUEST: "200Mi"},
                                   ["prod/kustomization.yaml", "prod/web-resources.yaml"]),
    "a patch that sets it": (overlay("patches:\n- path: p.yaml\n", p=dep(limit="300Mi", image=False)), "prod", "shop", "web", {MEMORY: "512Mi"}, ["prod/p.yaml"]),
    "a patch about something else": (
        overlay("patches:\n- path: p.yaml\n", p=dep(limit=None, image=False, extra="          env:\n            - {name: A, value: b}\n")),
        "prod", "shop", "web", {MEMORY: "512Mi"}, ["prod/p.yaml"]),
    "a JSON patch": (overlay("patches:\n" + TARGETED, j=OPERATION), "prod", "shop", "web", {MEMORY: "512Mi"}, ["prod/j.yaml"]),
    "a patch inside the kustomization": (overlay(INLINE), "prod", "shop", "web", {MEMORY: "512Mi"}, None),
    "one of two environments": (
        {**overlay("namespace: prod\n"), "test/kustomization.yaml": "resources:\n- ../base\nnamespace: test\n", "kustomization.yaml": "resources:\n- prod\n- test\n"},
        "", "prod", "web", {MEMORY: "512Mi"}, ["kustomization.yaml", "web-resources.yaml"]),
}


def kubectl_says(files, folder, tmp_path):
    """What Kubernetes' own tool makes of the folder: {(kind, namespace, name): resource}."""
    for path, text in files.items():
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_bytes(text.encode())
    out = subprocess.run(["kubectl", "kustomize", str(tmp_path / folder)], capture_output=True, check=True).stdout
    return {(doc["kind"], doc["metadata"].get("namespace"), doc["metadata"]["name"]): doc for doc in yaml.safe_load_all(out)}


def _set(doc, container, settings):
    doc = copy.deepcopy(doc)
    for setting, value in settings.items():
        at = next(c for c in doc["spec"]["template"]["spec"]["containers"] if c["name"] == container)
        for key in setting[:-1]:
            at = at.setdefault(key, {})
        at[setting[-1]] = value
    return doc


@pytest.mark.parametrize("ending", ["\n", "\r\n"], ids=["LF", "CRLF"])
@pytest.mark.parametrize("layout", LAYOUTS)
def test_the_app_gets_the_value_and_nothing_else_changes(layout, ending, tmp_path):
    files, folder, namespace, name, settings, changed = LAYOUTS[layout]
    files = {path: text.replace("\n", ending) for path, text in files.items()}
    place = ManifestFolder(RepositoryFiles.of(files), folder)
    declared = place.find(Target("Deployment", namespace, name, "app"))
    change = place.change(declared, settings)
    if changed is not None:
        assert sorted(change.files) == changed
    for path, (old, new) in change.files.items():
        assert old == files.get(path) and path.startswith(folder)
        assert new.count("\n") == new.count(ending), "the file keeps its line endings"
    # Read again from the changed files, it has the new values.
    after = ManifestFolder(RepositoryFiles.of({**files, **change.texts()}), folder)
    now = after.find(Target("Deployment", namespace, name, "app"))
    assert {setting: now.value(setting) for setting in settings} == settings
    if place.kustomize and shutil.which("kubectl"):
        was, becomes = kubectl_says(files, folder, tmp_path / "was"), kubectl_says({**files, **change.texts()}, folder, tmp_path / "becomes")
        (which,) = [key for key in was if key[2] == name and key[1] in (namespace, None)]
        assert becomes == {**was, which: _set(was[which], "app", settings)}


def test_a_volume_gets_its_size():
    claim = "kind: PersistentVolumeClaim\napiVersion: v1\nmetadata:\n  name: {}\nspec:\n  resources:\n    requests:\n      storage: 10Gi\n"
    files = RepositoryFiles.of({"k/v.yaml": claim.format("data") + "---\n" + claim.format("logs")})
    place = ManifestFolder(files, "k")
    declared = place.find(Target(CLAIM, "shop", "data"))
    assert declared.value(SIZE) == "10Gi"
    (new,) = place.change(declared, {SIZE: "15Gi"}).texts().values()
    assert [doc["spec"]["resources"]["requests"]["storage"] for doc in yaml.safe_load_all(new)] == ["15Gi", "10Gi"]
    with pytest.raises(CannotChange, match="StatefulSet makes from its template"):
        place.find(Target(CLAIM, "shop", "data-db-0"))


NAMED = dep().replace("  name: web\n", "  name: web\n  namespace: {}\n")


@pytest.mark.parametrize("files, folder, target, why", [
    ({"k/web.yaml": dep()}, "k", Target("Deployment", "shop", "other", "app"), "doesn't declare Deployment other in namespace shop"),
    ({"k/web.yaml": dep()}, "k", Target("StatefulSet", "shop", "web", "app"), "doesn't declare StatefulSet web"),
    ({"k/web.yaml": NAMED.format("test")}, "k", Target("Deployment", "shop", "web", "app"), "doesn't declare Deployment web in namespace shop"),
    ({"k/a.yaml": dep(), "k/b.yaml": dep()}, "k", Target("Deployment", "shop", "web", "app"), "more than once"),
    ({"k/web.yaml": dep()}, "k", Target("Deployment", "shop", "web", "side"), "no container 'side' in Git"),
    ({"k/web.yaml": dep(extra="        - name: side\n")}, "k", Target("Deployment", "shop", "web"), "several containers"),
    ({"k/web.yaml": dep()}, "k8s", Target("Deployment", "shop", "web", "app"), 'no folder "k8s"'),
    ({"k/Chart.yaml": "name: web\n", "k/templates/web.yaml": dep()}, "k", Target("Deployment", "shop", "web", "app"), "Helm chart"),
    ({"k/web.yaml": dep()}, "k", Target("Deployment", "shop", "../web", "app"), "isn't one that Kubernetes accepts"),
    ({"k/web.yaml": dep()}, "k", Target("Deployment", "shop` @everyone", "web", "app"), "isn't one that Kubernetes accepts"),
], ids=["another app", "another kind", "another namespace", "twice", "no such container", "which container", "no such folder", "a Helm chart", "a strange name", "a strange namespace"])
def test_what_cant_be_found_is_said(files, folder, target, why):
    with pytest.raises(CannotChange, match=why):
        ManifestFolder(RepositoryFiles.of(files), folder).find(target)


def test_the_manifest_of_the_right_namespace_is_taken():
    files = RepositoryFiles.of({"k/a.yaml": NAMED.format("test"), "k/b.yaml": NAMED.format("shop")})
    place = ManifestFolder(files, "k")
    assert list(place.change(place.find(Target("Deployment", "shop", "web", "app")), {MEMORY: "512Mi"}).files) == ["k/b.yaml"]


def test_a_change_that_wouldnt_have_exactly_this_effect_isnt_proposed():
    """Kustomize applies `patchesJson6902` after `patches`, so a new patch would change nothing here. The base has other users."""
    later = "patchesJson6902:\n- target: {group: apps, version: v1, kind: Deployment, name: web}\n  patch: |-\n    "
    files = overlay(later + OPERATION.replace("\n", "\n    ").rstrip() + "\n")
    place = ManifestFolder(RepositoryFiles.of(files), "prod")
    declared = place.find(Target("Deployment", "shop", "web", "app"))
    assert declared.value(MEMORY) == "300Mi"
    with pytest.raises(CannotChange, match="no safe way"):
        place.change(declared, {MEMORY: "512Mi"})


def test_looking_for_a_way_ends(monkeypatch):
    monkeypatch.setattr(manifest_changes, "MAX_SECONDS", -1)
    place = ManifestFolder(RepositoryFiles.of({"k/web.yaml": dep()}), "k")
    with pytest.raises(CannotChange, match="no safe way"):
        place.change(place.find(Target("Deployment", "shop", "web", "app")), {MEMORY: "512Mi"})
