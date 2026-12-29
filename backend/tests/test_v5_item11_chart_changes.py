"""Fixes in a Helm chart as pull requests (v5 roadmap item 11, part C): which line is changed, and when none is.

Where the real `helm` is installed, as in CI, it says too that nothing else that the chart makes changes."""

from __future__ import annotations

import copy
import difflib
import shutil

import pytest

from app.services.chart_changes import ChartFolder, _piece, folder_for_changes
from app.services.git_repository import RepositoryFiles
from app.services.manifest_changes import IMAGE, CannotChange, ManifestFolder, Target
from tests.helm_charts import DEPLOYMENT, VALUES, standard, umbrella
from tests.test_v5_item11_helm_charts import helm_says
from tests.test_v5_item11_pull_requests import GITHUB, client, cluster, oom  # noqa: F401 (cluster is a fixture)
from tests.test_v5_item11_rollbacks_in_git import CRASH, kept

MEMORY = ("resources", "limits", "memory")
WEB, PROD = "charts/web/values.yaml", "charts/web/values-prod.yaml"
STANDARD = standard()
LIMITED = {**STANDARD, WEB: STANDARD[WEB].replace("resources: {}\n  # limits:\n  #   memory: 128Mi", "resources:\n  limits:\n    memory: 128Mi  # enough")}
TAGGED = {**STANDARD, WEB: STANDARD[WEB].replace('tag: ""', "tag: 1.37  # by the release job")}
# A second workload in the chart that takes the same values
WORKER = DEPLOYMENT.replace("NAME.", "web.").replace('.fullname" . }}\n  labels', '.fullname" . }}-worker\n  labels').replace("- name: {{ .Chart.Name }}", "- name: worker")
WITH_WORKER = {"charts/web/templates/worker.yaml": WORKER}
VOLUME = {
    "charts/web/templates/pvc.yaml": 'apiVersion: v1\nkind: PersistentVolumeClaim\nmetadata: {name: "{{ include "web.fullname" . }}-data"}\n'
    "spec:\n  accessModes: [ReadWriteOnce]\n  resources: {requests: {storage: {{ .Values.persistence.size }}}}\n",
    WEB: STANDARD[WEB] + "persistence:\n  size: 10Gi\n",
}
OF_ALL_VALUES = "  template:\n    metadata:\n      annotations: {checksum/values: {{ toYaml .Values | sha256sum }}}\n"
SUMMED = DEPLOYMENT.replace("NAME.", "web.").replace("  template:\n    metadata:\n", OF_ALL_VALUES)
RESOURCES = "          {{- with .Values.resources }}\n          resources:\n            {{- toYaml . | nindent 12 }}\n          {{- end }}\n"
FIXED = {
    "fixed/Chart.yaml": "name: fixed\nversion: 1.0.0\n",
    "fixed/values.yaml": "team: a\n",
    "fixed/templates/app.yaml": "apiVersion: apps/v1\r\nkind: Deployment\r\nmetadata: {name: fixed}\r\nspec:\r\n  template:\r\n    spec:\r\n      containers:\r\n"
    "        - name: app\r\n          image: 'busybox:1.99' # old: busybox:1.99.1\r\n          resources:\r\n            limits:\r\n              memory: 128Mi\r\n",
}


def web(name="shop-web", container="web", kind="Deployment", namespace="prod"):
    return Target(kind, namespace, name, container)


def image(name, tag="1.36", container="web"):
    return {container: f"{name}:{tag}"}


REPO = "ghcr.io/shop/web"
OF_BACK = "  resources: {limits: {memory: 256Mi}}\n"
CASES = {
    # what is wrong: (files, connected path, target, what it should be, the file and its changed lines, what the note says)
    "a limit that isn't set": (STANDARD, "charts/web", web(), {MEMORY: "256Mi"}, WEB, ["-resources: {}", "+resources:", "+  limits:", "+    memory: 256Mi"], ""),
    "a limit": (LIMITED, "charts/web", web(), {MEMORY: "256Mi"}, WEB, ["-    memory: 128Mi  # enough", "+    memory: 256Mi  # enough"], ""),
    "a limit, with a checksum of all values": (
        {**LIMITED, "charts/web/templates/deployment.yaml": SUMMED}, "charts/web", web(), {MEMORY: "256Mi"}, WEB,
        ["-    memory: 128Mi  # enough", "+    memory: 256Mi  # enough"], "",
    ),
    "two requests": (
        LIMITED, "charts/web", web(), {("resources", "requests", "cpu"): "100m", ("resources", "requests", "memory"): "64Mi"}, WEB,
        ["+  requests:", "+    cpu: 100m", "+    memory: 64Mi"], "",
    ),
    "a limit, for one environment": (
        {**LIMITED, PROD: "replicaCount: 5\n"}, PROD, web(), {MEMORY: "256Mi"}, PROD, ["+resources:", "+  limits:", "+    memory: 256Mi"], "",
    ),
    "a limit that the environment sets": (
        {**LIMITED, PROD: "resources: {limits: {memory: 200Mi}}\n"}, PROD, web(), {MEMORY: "400Mi"}, PROD,
        ["-resources: {limits: {memory: 200Mi}}", "+resources: {limits: {memory: 400Mi}}"], "",
    ),
    "a tag that is the chart's version": (
        STANDARD, "charts/web", web(), image(REPO), "charts/web/Chart.yaml", ['-appVersion: "1.37"', '+appVersion: "1.36"'], "",
    ),
    "a tag": (TAGGED, "charts/web", web(), image(REPO), WEB, ["-  tag: 1.37  # by the release job", '+  tag: "1.36"  # by the release job'], ""),
    "a tag, for one environment": (
        {**TAGGED, PROD: "replicaCount: 5\n"}, PROD, web(), image(REPO), PROD, ["+image:", '+  tag: "1.36"'],
        f"The image is set in `{WEB}`, which other environments may use too, so this pull request sets it in `{PROD}`. Remove that again",
    ),
    "a tag that is the chart's version, for one environment": (
        {**STANDARD, PROD: "replicaCount: 5\n"}, PROD, web(), image(REPO), PROD, ["+image:", '+  tag: "1.36"'],
        f"The chart takes the image's tag from its `appVersion`. This pull request sets the tag itself, in `{PROD}`. Empty it again",
    ),
    "a tag that is also the version of another app": (
        # The other one runs the chart's version too, so that stays, and this one gets a tag of its own.
        {**STANDARD, "charts/web/templates/worker.yaml": WORKER.replace(".Values.image.tag | default ", "")},
        "charts/web", web(), image(REPO), WEB, ['-  tag: ""', '+  tag: "1.36"'], f"sets the tag itself, in `{WEB}`",
    ),
    "a digest": (
        {**STANDARD, WEB: STANDARD[WEB].replace('tag: ""', 'tag: "1.37@sha256:aa"')}, "charts/web", web(), {"web": f"{REPO}:1.36@sha256:bb"}, WEB,
        ['-  tag: "1.37@sha256:aa"', '+  tag: "1.36@sha256:bb"'], "",
    ),
    "a tag and a digest of their own": (
        {
            **TAGGED, WEB: STANDARD[WEB].replace('tag: ""', "tag: 1.37\n  digest: sha256:aa"),
            "charts/web/templates/deployment.yaml": DEPLOYMENT.replace("NAME.", "web.").replace("default .Chart.AppVersion }}", "default .Chart.AppVersion }}@{{ .Values.image.digest }}"),
        },
        "charts/web", web(), {"web": f"{REPO}:1.36@sha256:bb"}, WEB, ["-  tag: 1.37", "-  digest: sha256:aa", '+  tag: "1.36"', "+  digest: sha256:bb"], "",
    ),
    "a tag with something around it": (
        {
            **STANDARD, WEB: STANDARD[WEB].replace('tag: ""', "tag: 1.37.0"),
            "charts/web/templates/deployment.yaml": DEPLOYMENT.replace("NAME.", "web.").replace(":{{ .Values.image.tag | default .Chart.AppVersion }}", ":v{{ .Values.image.tag }}-alpine"),
        },
        "charts/web", web(), {"web": f"{REPO}:v1.36.2-alpine"}, WEB, ["-  tag: 1.37.0", "+  tag: 1.36.2"], "",
    ),
    "a volume": (
        {**STANDARD, **VOLUME}, "charts/web", web("shop-web-data", None, "PersistentVolumeClaim"), {("spec", "resources", "requests", "storage"): "20Gi"}, WEB,
        ["-  size: 10Gi", "+  size: 20Gi"], "",
    ),
    "an inner chart, in the outer one's values": (
        umbrella(), "shop", web("shop-front", "front"), image("ghcr.io/shop/front", "6", "front"), "shop/values.yaml",
        ['-  image: {repository: ghcr.io/shop/front, tag: "7"}', '+  image: {repository: ghcr.io/shop/front, tag: "6"}'], "",
    ),
    "an inner chart that others use too": (
        # Both `front` and `back` are the same chart: changed in its own values, both would change.
        {**umbrella(), "shop/charts/web/values.yaml": LIMITED[WEB], "shop/values.yaml": umbrella()["shop/values.yaml"].replace(OF_BACK, "")},
        "shop", web("shop-front", "front"), {MEMORY: "512Mi"}, "shop/values.yaml", ["+  resources:", "+    limits:", "+      memory: 512Mi"], "",
    ),
    "an inner chart that others use too, but not for this": (
        {**umbrella(), "shop/charts/web/values.yaml": LIMITED[WEB]}, "shop", web("shop-front", "front"), {MEMORY: "512Mi"}, "shop/charts/web/values.yaml",
        ["-    memory: 128Mi  # enough", "+    memory: 512Mi  # enough"], "",
    ),
    "an image written in a template": (
        FIXED, "fixed", web("fixed", "app"), image("busybox", container="app"), "fixed/templates/app.yaml",
        ["-          image: 'busybox:1.99' # old: busybox:1.99.1", "+          image: 'busybox:1.36' # old: busybox:1.99.1"], "",
    ),
    "a limit written in a template": (
        FIXED, "fixed", web("fixed", "app"), {MEMORY: "256Mi"}, "fixed/templates/app.yaml", ["-              memory: 128Mi", "+              memory: 256Mi"], "",
    ),
}


@pytest.mark.parametrize("files, path, target, wanted, changed, lines, note", CASES.values(), ids=CASES)
def test_the_one_line_that_sets_it_is_changed_and_nothing_else_the_chart_makes(files, path, target, wanted, changed, lines, note, tmp_path):
    place = folder_for_changes(RepositoryFiles.of(files), path)
    declared = place.find(target)
    images = isinstance(next(iter(wanted)), str)
    change = place.change_images(declared, wanted) if images else place.change(declared, wanted)
    assert list(change.texts()) == [changed]
    old, new = change.files[changed]
    assert ("\r\n" in old) == ("\r\n" in new) and "\n" not in new.replace("\r\n", "") or "\r\n" not in old
    assert [line for line in difflib.unified_diff(old.splitlines(), new.splitlines(), lineterm="", n=0) if not line.startswith(("---", "+++", "@@"))] == lines
    assert note in change.note and bool(note) == bool(change.note)

    folder, values_file = place.folder, place.values_file
    after = folder_for_changes(RepositoryFiles.of({**files, **change.texts()}), path).find(target)
    settings = {(IMAGE, value) for value in wanted.values()} if images else set(wanted.items())
    assert {(setting, after.value(setting)) for setting, _ in settings} == settings
    if shutil.which("helm"):
        was, becomes = (
            {(d["kind"], d["metadata"]["name"]): d for d in helm_says({**files, **more}, folder, tmp_path / name, values_file)}
            for name, more in (("was", {}), ("becomes", change.texts()))
        )
        key = (target.kind, target.name)
        assert {k: _without_marks(d) for k, d in becomes.items() if k != key} == {k: _without_marks(d) for k, d in was.items() if k != key}
        assert _without_marks(becomes[key]) == _set(_without_marks(was[key]), target, wanted)
        if not images:
            assert {k: d for k, d in becomes.items() if k != key} == {k: d for k, d in was.items() if k != key}


def _without_marks(doc):
    """Without the labels that name the version, which go back with the image, and without checksums."""
    doc = copy.deepcopy(doc)
    for holder in (doc, (doc.get("spec") or {}).get("template") or {}):
        ((holder.get("metadata") or {}).get("labels") or {}).pop("app.kubernetes.io/version", None)
        ((holder.get("metadata") or {}).get("annotations") or {}).pop("checksum/values", None)
    return doc


def _set(doc, target, wanted):
    for setting, value in wanted.items():
        at = doc
        if target.container:
            at = next(c for c in doc["spec"]["template"]["spec"]["containers"] if c["name"] == target.container)
        for key in (IMAGE if isinstance(setting, str) else setting)[:-1]:
            at = at.setdefault(key, {})
        at[(IMAGE if isinstance(setting, str) else setting)[-1]] = value
    return doc


MISSING = "dependencies: [{name: mail, version: 1.x, repository: 'https://charts.example'}]\n"
SELECTED = DEPLOYMENT.replace("NAME.", "web.").replace("    matchLabels:\n", "    matchLabels:\n      version: {{ .Chart.AppVersion | quote }}\n")
REFUSED = {
    "another workload has the same limit": (
        {**LIMITED, **WITH_WORKER}, "charts/web", web(), {MEMORY: "256Mi"}, "that value also changes Deployment shop-web-worker. ZELQORA only changes Deployment shop-web",
    ),
    "another workload restarts when any value changes": (
        {**LIMITED, "charts/web/templates/worker.yaml": WORKER.replace(RESOURCES, "").replace("  template:\n    metadata:\n", OF_ALL_VALUES)},
        "charts/web", web(), {MEMORY: "256Mi"}, "also changes Deployment shop-web-worker",
    ),
    "another workload has the same tag": ({**TAGGED, **WITH_WORKER}, "charts/web", web("shop-web-worker", "worker"), image(REPO, container="worker"), "also changes Deployment shop-web. "),
    "a list in values.yaml, for one environment": (
        {**STANDARD, PROD: "a: 1\n", WEB: STANDARD[WEB] + "apps: [{image: 'x:2'}]\n",
         "charts/web/templates/deployment.yaml": DEPLOYMENT.replace("NAME.", "web.").replace('"{{ .Values.image.repository }}:{{ .Values.image.tag | default .Chart.AppVersion }}"', "{{ (first .Values.apps).image }}")},
        PROD, web(), {"web": "x:1"}, "found no value in the chart",
    ),
    "a version that a selector has too": ({**STANDARD, "charts/web/templates/deployment.yaml": SELECTED, WEB: STANDARD[WEB].replace("  tag: \"\"\n", "").replace("repository:", "name:")
                                           .replace("name: ghcr", "repository: ghcr")}, "charts/web", web(), image("ghcr.io/other/web"), "found no value in the chart"),
    "a template that can't be followed": (
        {**STANDARD, "charts/web/templates/x.yaml": "{{ toToml .Values }}"}, "charts/web", web(), {MEMORY: "256Mi"},
        r"can't follow all of the chart in \"charts/web\", so it can't tell what a change would do. charts/web/templates/x.yaml: it uses the function toToml",
    ),
    "values shared with a chart that isn't there": (
        {**STANDARD, "charts/web/Chart.yaml": STANDARD["charts/web/Chart.yaml"] + MISSING, WEB: STANDARD[WEB] + "global: {memory: 128Mi}\n",
         "charts/web/templates/deployment.yaml": DEPLOYMENT.replace("NAME.", "web.").replace(RESOURCES,
                                                                                               "          resources: {limits: {memory: {{ .Values.global.memory }}}}\n")},
        "charts/web", web(), {MEMORY: "256Mi"}, "found no value in the chart",
    ),
    "a template, which other environments use too": (
        {**FIXED, "fixed/prod.yaml": "team: b\n"}, "fixed/prod.yaml", web("fixed", "app"), {MEMORY: "256Mi"}, "found no value in the chart",
    ),
    "another app": (STANDARD, "charts/web", web("shop-mail"), {MEMORY: "256Mi"}, r"The chart in \"charts/web\" doesn't make Deployment shop-mail\.$"),
    "another app, perhaps in a chart that isn't there": (
        {**STANDARD, "charts/web/Chart.yaml": STANDARD["charts/web/Chart.yaml"] + MISSING}, "charts/web", web("shop-mail"), {MEMORY: "256Mi"},
        "doesn't make Deployment shop-mail. charts/web/Chart.yaml: the chart mail, which it needs, isn't in the repository",
    ),
    "another container": (STANDARD, "charts/web", web(container="side"), {MEMORY: "256Mi"}, "no container 'side' in Git"),
    "a strange name": (STANDARD, "charts/web", web("mail` @everyone"), {MEMORY: "256Mi"}, "isn't one that Kubernetes accepts"),
    "a broken Chart.yaml": ({**STANDARD, "charts/web/Chart.yaml": "name: [a"}, "charts/web", web(), {MEMORY: "256Mi"}, "Chart.yaml can't be read as YAML"),
    "a broken values file": ({**STANDARD, PROD: "a: [1"}, PROD, web(), {MEMORY: "256Mi"}, "values-prod.yaml can't be read as YAML"),
    "an image that Flux writes": (
        {**TAGGED, WEB: TAGGED[WEB].replace("# by the release job", '# {"$imagepolicy": "flux-system:web:tag"}')}, "charts/web", web(), image(REPO),
        "Flux's image automation writes the image in charts/web/values.yaml",
    ),
}


@pytest.mark.parametrize("files, path, target, wanted, why", REFUSED.values(), ids=REFUSED)
def test_when_it_cannot_be_done_safely_nothing_is_changed_and_it_says_why(files, path, target, wanted, why):
    with pytest.raises(CannotChange, match=why):
        place = folder_for_changes(RepositoryFiles.of(files), path)
        declared = place.find(target)
        place.change_images(declared, wanted) if isinstance(next(iter(wanted)), str) else place.change(declared, wanted)


def test_a_folder_is_changed_as_what_it_is():
    files = RepositoryFiles.of({**STANDARD, "k/web.yaml": "a: 1", "both/Chart.yaml": "name: a", "both/kustomization.yaml": "resources: []"})
    assert isinstance(folder_for_changes(files, "charts/web"), ChartFolder)
    for folder in ("k", "k/web.yaml", "both"):
        assert type(folder_for_changes(files, folder)) is ManifestFolder


@pytest.mark.parametrize(
    "leaf, now, value, piece",
    [
        ("1.99", "shop/web:1.99", "shop/web:1.36", "1.36"), ("shop/web:1.99", "shop/web:1.99", "shop/web:1.36", "shop/web:1.36"),
        ("1.9", "shop/web:1.99", "shop/web:1.36", None), ("9", "shop/web:9", "shop/web:8", "8"), ("shop", "shop/web:1", "shop/web:2", None),
        ("web:1", "ghcr.io/web:1", "ghcr.io/web:2", "web:2"), ("1.9.0", "x:v1.9.0", "x:v1.8.0", "1.8.0"), ("1.9.0", "x:rev1.9.0", "x:rev1.8.0", None),
        ("128", "128Mi", "256Mi", "256"), ("128", "128Mi", "1Gi", None), ("28", "128Mi", "256Mi", None), ("a", "x:a", "x:a", None), ("a", "a:a", "a:b", "b"),
    ],
)
def test_a_value_is_only_taken_for_what_the_chart_makes_of_it(leaf, now, value, piece):
    assert _piece(leaf, now, value) == piece


# ------------------------------------------------------------------------------------------------ the whole way


@pytest.fixture
def chart(cluster):  # noqa: F811
    """The connected folder is a chart, and its release `shop` runs in the cluster."""
    from app.services import gitops_service

    gitops_service.save_org_gitops_config(cluster.org, {**cluster.settings, "manifest_path": "charts/web"})
    cluster.files.clear()
    cluster.files.update(LIMITED)
    cluster.oom = lambda **more: oom("shop-web-7d9f8b6c5d-aaaaa", owner_name="shop-web", container_name="web", **{"memory_limit": "128Mi", "memory_limit_mb": 128, **more})
    return cluster


def shown(cluster):  # noqa: F811
    return client.get(f"/api/v1/remediations/{cluster.fix().id}/pull-request")


def test_a_fix_goes_to_a_chart_as_a_pull_request(chart):
    chart.push(chart.oom())
    said, answer = chart.send()
    ((branch, changes, _, _),) = chart.pushed
    assert changes == {WEB: LIMITED[WEB].replace("128Mi", "384Mi")} and branch.startswith("zelqora/shop-web-")
    assert said["title"] == "Raise the memory limit of shop-web to 384Mi" and "Memory limit of container `web`: 128Mi to 384Mi" in said["body"]
    assert "Flux" not in said["body"] and answer["pull_request"]["url"] == GITHUB.replace(".git", "/pull/7")


def test_with_flux_in_the_cluster_the_reviewer_hears_of_the_charts_version(chart, monkeypatch):
    from app.services import fix_pull_requests

    chart.push(chart.oom())
    telemetry = fix_pull_requests._telemetry
    monkeypatch.setattr(fix_pull_requests, "_telemetry", lambda c: {**telemetry(c), "namespaces": [{"namespace": "flux-system"}]})
    assert "raise that version in this pull request too" in shown(chart).json()["body"]


@pytest.mark.parametrize("runs, limit", [(200, "128Mi"), (128, None)], ids=["another limit", "none in the chart"])
def test_a_value_that_is_set_somewhere_else_is_not_changed_in_the_chart(chart, runs, limit):
    chart.push(chart.oom(memory_limit=f"{runs}Mi", memory_limit_mb=runs))
    if limit is None:
        chart.files.update(STANDARD)
    said = shown(chart)
    assert said.status_code == 409 and f"runs with a memory limit of {runs}Mi, but this chart gives it {limit or 'none'}. Either" in said.json()["detail"]


def test_a_rollback_goes_to_a_chart(chart):
    chart.files.clear()
    chart.files.update(STANDARD)
    crash = {**CRASH, "pod_name": "web-7d9f8b6c5d-aaaaa"}
    # The fixture's workload is called `web`: here the release has the chart's own name.
    for _ in range(2):
        chart.push(revision="1", version="v1")
    versions = kept(["label:app.kubernetes.io/version"], f"{REPO}:1.37", f"{REPO}:1.36")
    for version in versions:
        version["images"] = {"web": version["images"]["app"]}
    chart.push({**crash, "container_name": "web"}, revision="2", version="v2", versions=versions)
    said, _ = chart.send()
    ((_, changes, _, _),) = chart.pushed
    assert changes == {"charts/web/Chart.yaml": STANDARD["charts/web/Chart.yaml"].replace('"1.37"', '"1.36"')}
    assert said["title"] == "Roll web back to 1.36" and f"Image of container `web`: {REPO}:1.37 to {REPO}:1.36" in said["body"]


def test_the_values_of_the_usual_chart_are_what_helm_create_makes():
    assert "resources: {}" in VALUES and 'tag: ""' in VALUES
