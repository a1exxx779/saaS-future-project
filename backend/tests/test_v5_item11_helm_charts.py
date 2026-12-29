"""What a Helm chart declares, rendered in Python (v5 roadmap item 11, part C).

`helm_answers.json` holds what the real program (4.2.3) makes of single templates; null is a template that it refuses.
Whole charts are compared with the real `helm template` where it is installed, as it is in CI."""

import json
import random
import re
import shutil
import subprocess
import time
from itertools import product
from pathlib import Path

import pytest

from app.services.git_manifests import read_manifests
from app.services.git_repository import RepositoryFiles
from app.services.go_pattern import Pattern, PatternProblem
from app.services.go_template import MAX_STEPS, Budget
from app.services.helm_chart import ChartUnreadable, HelmChart, chart_at
from app.services.helm_functions import functions, helm_yaml
from app.services.manifest_yaml import load_documents
from tests.git_fakes import repository
from tests.helm_charts import DEPLOYMENT, VALUES, standard, umbrella

ANSWERS = json.loads((Path(__file__).parent / "helm_answers.json").read_text(encoding="utf-8"))
AGENT_CHART = Path(__file__).parents[2] / "charts" / "zelqora-agent"
needs_helm = pytest.mark.skipif(not shutil.which("helm"), reason="compares with the real helm")


def rendered(files, folder="web", values_file=None, release="shop", namespace="prod"):
    return HelmChart(RepositoryFiles.of(files), folder, values_file).render(release, namespace)


def one(template, values="", **files):
    """What one template makes, or why it can't be followed."""
    out = rendered({"web/Chart.yaml": "name: web\nversion: 1.0.0\n", "web/values.yaml": values, "web/templates/t.yaml": template, **files})
    return out.unread[0].partition(": ")[2] if out.unread else out.texts["web/templates/t.yaml"]


# ------------------------------------------------------------------------------------------------ as the real Helm does it


@pytest.mark.parametrize("template, answer", ANSWERS["answers"], ids=[str(i) for i in range(len(ANSWERS["answers"]))])
def test_a_template_makes_what_helm_makes_of_it(template, answer):
    files = {
        "web/Chart.yaml": ANSWERS["chart"], "web/values.yaml": ANSWERS["values"], "web/templates/t.yaml": f"R[{template}]R",
        "web/conf/a.txt": "hello {{ x }}\n", "web/conf/b.txt": "b",
    }
    out = rendered(files)
    if answer is None:
        assert out.unread and not out.texts
    else:
        assert out.texts.get("web/templates/t.yaml") == f"R[{answer}]R", out.unread


def _of(doc):
    meta = doc.get("metadata") or {}
    return doc.get("kind"), meta.get("namespace") or "", meta.get("name")


def helm_says(files, folder, tmp_path, values_file=None, release="shop"):
    """What the real program makes of the chart."""
    for path, text in files.items():
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_bytes(text.encode())
    if "common/Chart.yaml" in files:  # `helm dependency build` puts the library in the chart
        shutil.copytree(tmp_path / "common", tmp_path / folder / "charts" / "common", dirs_exist_ok=True)
    chosen = ["-f", str(tmp_path / values_file)] if values_file else []
    out = subprocess.run(["helm", "template", release, str(tmp_path / folder), "-n", "prod", *chosen], capture_output=True)
    assert out.returncode == 0, out.stderr.decode()
    return sorted((doc for doc in load_documents(out.stdout.decode()) if doc), key=_of)


def _agent_chart(values):
    files = {f"agent/{p.relative_to(AGENT_CHART).as_posix()}": p.read_text(encoding="utf-8") for p in AGENT_CHART.rglob("*") if p.is_file()}
    return {**files, "agent/mine.yaml": "saasUrl: https://zelqora.example\nclusterToken: abc\nclusterId: c1\n" + values}


ODD = standard(
    values=VALUES.replace("REPOSITORY", "r/web") + "config: &c {a: 1, b: [x, y]}\nagain: *c\nmerged: {<<: *c, c: 3}\nport: 08080\n",
    deployment=DEPLOYMENT + """          env:
            {{- range $k, $v := .Values.merged }}
            - {name: {{ $k }}, value: {{ $v | toString | quote }}}
            {{- end }}
            {{- $_ := set .Values.again "a" 9 }}
            - {name: again, value: {{ printf "%v %v" .Values.config.a .Values.again.a | quote }}}
            - {name: port, value: {{ .Values.port | quote }}}
            - {name: tpl, value: {{ tpl (toYaml .Values.merged) $ | quote }}}
{{ range $i := until 3 }}
---# a comment right behind the line
apiVersion: v1
kind: ConfigMap
metadata: {name: "c-{{ $i }}"}
{{- end }}
""",
)
OTHER_VALUES = """cache: {enabled: true, image: {tag: null}, resources: {limits: {cpu: 1}}}
tags: {extras: true}
back: {resources: null, replicaCount: null}
global: {registry: quay.io, zone: b}
queue: {inner: {deep: null}}
front: {autoscaling: {enabled: true}}
"""
SCALED = "autoscaling: {enabled: true}\nresources: {limits: {memory: 128Mi, cpu: 1}}\nimage: {tag: 1.10}\nnameOverride: shop\n"
CHARTS = {
    "the usual one": (standard(), "charts/web", None, "shop"),
    "the release has the chart's name": (standard(), "charts/web", None, "my-web"),
    "other values": ({**standard(), "charts/web/prod.yaml": SCALED}, "charts/web", "charts/web/prod.yaml", "shop"),
    "charts in a chart": (umbrella(), "shop", None, "shop"),
    "charts in a chart, other values": ({**umbrella(), "shop/prod.yaml": OTHER_VALUES}, "shop", "shop/prod.yaml", "shop"),
    "anchors, and several documents": (ODD, "charts/web", None, "shop"),
    "our agent": (_agent_chart(""), "agent", "agent/mine.yaml", "zelqora"),
    "our agent, with fixes": (
        _agent_chart("actionSigningPublicKey: k\nrbac: {profile: remediation-namespaced, remediationNamespaces: [a, b, a]}\nproxyUrl: http://proxy:3128\n"),
        "agent", "agent/mine.yaml", "zelqora",
    ),
}


@needs_helm
@pytest.mark.parametrize("files, folder, values_file, release", CHARTS.values(), ids=CHARTS)
def test_a_chart_makes_what_helm_makes_of_it(files, folder, values_file, release, tmp_path):
    out = rendered(files, folder, values_file, release)
    assert out.problems() == []
    assert sorted((doc for _, doc in out.documents), key=_of) == helm_says(files, folder, tmp_path, values_file, release)


@needs_helm
def test_a_chart_that_helm_itself_starts_makes_the_same(tmp_path):
    made = tmp_path / "made"
    made.mkdir()
    subprocess.run(["helm", "create", str(made / "web")], check=True, capture_output=True)
    files = {p.relative_to(made).as_posix(): p.read_text(encoding="utf-8") for p in made.rglob("*") if p.is_file()}
    out = rendered(files)
    assert out.problems() == [] and sorted((doc for _, doc in out.documents), key=_of) == helm_says(files, "web", tmp_path / "copy")


# ------------------------------------------------------------------------------------------------ what isn't followed


def test_what_cannot_be_followed_is_named_and_the_rest_is_read():
    files = {
        **standard(),
        "charts/web/templates/toml.yaml": "{{ toToml .Values }}",
        "charts/web/templates/needs.yaml": '{{ required "set secretName in your values" .Values.secretName }}',
        "charts/web/templates/unset.yaml": "a: {{ .Values.database.host }}",
        "charts/web/templates/half.yaml": "{{ if .Values.x }}a: 1",
        "charts/web/templates/text.yaml": "a: b: c",
    }
    out = rendered(files, "charts/web")
    assert sorted(out.unread) == [
        "charts/web/templates/half.yaml: it isn't written the way a Helm template must be",
        "charts/web/templates/needs.yaml: the chart stops there itself: set secretName in your values",
        "charts/web/templates/text.yaml: what it makes isn't readable as YAML, or is too large",
        "charts/web/templates/toml.yaml: it uses the function toToml, which ZELQORA can't follow",
        "charts/web/templates/unset.yaml: it needs .Values.database.host, but what that is part of isn't set",
    ]
    assert [r.ids[-1] for r in out.resources()] == [("prod", "shop-web")]


def test_a_chart_that_has_to_be_downloaded_is_named_when_it_is_used():
    needs = "dependencies:\n  - {name: postgresql, version: 1.x, repository: 'https://charts.example', condition: postgresql.enabled}\n"
    files = standard(chart="apiVersion: v2\nname: web\nversion: 1.0.0\nappVersion: '1'\n" + needs)
    said = "charts/web/Chart.yaml: the chart postgresql, which it needs, isn't in the repository"
    assert rendered(files, "charts/web").problems() == [said]
    files["charts/web/values.yaml"] += "postgresql: {enabled: false}\n"
    assert rendered(files, "charts/web").problems() == []


@pytest.mark.parametrize(
    "files, said",
    [
        ({"web/Chart.yaml": "version: 1.0.0"}, "web/Chart.yaml doesn't say what the chart is called."),
        ({"web/Chart.yaml": "name: web", "web/values.yaml": "a: [1"}, "web/values.yaml can't be read as YAML, or is too large."),
        ({"web/Chart.yaml": "name: web", "web/values.yaml": "- a"}, "web/values.yaml can't be read as YAML, or is too large."),
        (
            {"web/Chart.yaml": "name: web\ndependencies: [{name: a, import-values: [b]}]", "web/charts/a/Chart.yaml": "name: a"},
            "web/Chart.yaml takes values from another chart (import-values), which ZELQORA can't follow.",
        ),
        ({"web/Chart.yaml": "name: web\ndependencies: [{name: web, repository: 'file://.'}]"}, "The chart has too many charts inside it."),
    ],
)
def test_a_chart_that_cannot_be_read_says_why(files, said):
    with pytest.raises(ChartUnreadable, match=re.escape(said)):
        HelmChart(RepositoryFiles.of(files), "web")


# ------------------------------------------------------------------------------------------------ a chart isn't trusted

DOUBLING = '{{- $x := "aaaaaaaaaaaaaaaa" }}{{ range until 40 }}{{ $x = print $x $x }}{{ end }}{{ $x }}'
SHARED = '{{- $x := dict "a" 1 }}{{ range until 60 }}{{ $x = dict "a" $x "b" $x }}{{ end }}{{ HERE $x }}'
HOSTILE = {
    "forever": '{{ define "a" }}{{ include "a" . }}{{ end }}{{ include "a" . }}',
    "forever, as a text": '{{ $_ := set .Values "t" "{{ tpl .Values.t . }}" }}{{ tpl .Values.t . }}',
    "loops in loops": "{{ range until 40000 }}{{ range until 40000 }}{{ end }}{{ end }}",
    "a text that doubles": DOUBLING,
    "a list that doubles": "{{ $x := list 1 2 3 }}{{ range until 40 }}{{ $x = concat $x $x }}{{ end }}",
    "a huge repeat": '{{ repeat 999999999 "a" }}',
    "a huge count": "{{ until 999999999 }}",
    "a huge indent": '{{ indent 999999999 "a" }}',
    "a huge width": '{{ printf "%999999999d" 1 }}',
    "a huge random text": "{{ randAlphaNum 999999999 }}",
    "a mapping in itself": '{{ $d := dict }}{{ $_ := set $d "a" $d }}{{ toYaml $d }}',
    "a mapping in itself, merged": '{{ $d := dict }}{{ $_ := set $d "a" $d }}{{ $e := merge (dict "a" (dict)) $d }}{{ deepCopy $e }}',
    "the same mapping 2^60 times, as YAML": SHARED.replace("HERE", "toYaml"),
    "the same mapping 2^60 times, as JSON": SHARED.replace("HERE", "toJson"),
    "the same mapping 2^60 times, printed": SHARED.replace("HERE", "print"),
    "the same mapping 2^60 times, compared": SHARED.replace("HERE $x", "deepEqual $x $x"),
    "the same mapping 2^60 times, copied": SHARED.replace("HERE", "deepCopy"),
    "many parentheses": "{{ " + "(" * 5000 + "1" + ")" * 5000 + " }}",
    "many ifs": "{{ if 1 }}" * 5000 + "{{ end }}" * 5000,
    "a long list in a list": "{{ $x := list }}{{ range until 3000 }}{{ $x = list $x }}{{ end }}{{ toYaml $x }}",
}


@pytest.mark.parametrize("template", HOSTILE.values(), ids=HOSTILE)
def test_a_chart_made_to_take_forever_is_stopped(template):
    started = time.monotonic()
    said = one(template, "a: 1")
    assert re.search("too long|too deeply|more than ZELQORA reads|isn't written the way|can't use", said), said[:200]
    assert time.monotonic() - started < 5


def test_what_a_template_does_to_the_values_is_gone_the_next_time():
    template = '{{ range .Values.apps }}{{ $_ := set . "size" (add 1 .size) }}{{ .size }}{{ end }}{{ $_ := set .Chart.Annotations "a" "2" }}{{ .Chart.Annotations.a }}'
    files = {"web/Chart.yaml": "name: web\nannotations: {a: '1'}\n", "web/values.yaml": "apps: [{size: 1}, {size: 5}]", "web/templates/t.yaml": f"a: x{template}"}
    chart = HelmChart(RepositoryFiles.of(files), "web")
    for _ in range(2):
        assert chart.render("shop", "prod").texts["web/templates/t.yaml"] == "a: x262"


def test_all_renderings_of_a_chart_together_have_a_limit_and_what_is_left_out_is_named(monkeypatch):
    found = read_manifests("https://git.example.com/a/b", "main", "charts/web", open_repository_fn=repository(standard()), validator_fn=lambda url, **_: url)
    monkeypatch.setattr("app.services.helm_chart.MAX_SECONDS_IN_ALL", sum(found.chart._spent))
    running = [("Deployment", "prod", "shop-web", "ghcr.io/shop/web:1")]
    assert found.running_in(running) == found.workloads and len(found.unread) == 3
    assert "charts/web/templates/deployment.yaml: rendering it takes too long" in found.unread
    found.running_in(running)
    assert len(found.unread) == 3, "said once"


@pytest.mark.parametrize("reach", ["__class__", "keys", "items", "pop", "__init__", "text", "names"])
def test_a_template_never_reaches_a_python_object(reach):
    for start in (".Values", ".Files", ".Chart", ".Capabilities.APIVersions", ".Release", "$"):
        assert one(f"[{{{{ {start}.{reach} }}}}]", "a: 1") == "[]"
    assert one(f'{{{{ "text".{reach} }}}}').startswith("it isn't written the way")
    assert one(f'{{{{ $x := "text" }}}}{{{{ $x.{reach} }}}}').startswith("it needs")


def test_a_template_reads_only_the_other_files_of_its_own_chart():
    files = {"web/conf/a.txt": "mine", "secret.txt": "not mine", "web/charts/b/Chart.yaml": "name: b", "web/charts/b/c.txt": "of another"}
    template = '{{ .Files.Get "conf/a.txt" }}|{{ .Files.Get "../secret.txt" }}|{{ .Files.Get "/etc/passwd" }}|{{ .Files.Get "charts/b/c.txt" }}|{{ .Files.Get "values.yaml" }}'
    assert one(template, "a: 1", **files) == "mine||||"


def test_yaml_with_too_many_copies_is_refused():
    levels = ["a0: &a0 [1, 2, 3, 4, 5, 6, 7, 8, 9]", *(f"a{n}: &a{n} [{', '.join([f'*a{n - 1}'] * 4)}]" for n in range(1, 11))]
    with pytest.raises(ValueError):
        helm_yaml("\n".join(levels))


def test_one_rendering_does_not_change_the_values_of_the_next():
    files = {
        "web/Chart.yaml": "name: web", "web/values.yaml": "a: {b: 1}\nl: [{c: 1}]",
        "web/templates/t.yaml": '{{ $_ := set .Values.a "b" 2 }}{{ $_ := set (first .Values.l) "c" 2 }}{{ $_ := set .Chart "Name" "x" }}{{ $_ := set .Release "Name" "x" }}',
        "web/templates/a.yaml": "x: {{ .Values.a.b }}{{ (first .Values.l).c }}{{ .Chart.Name }}{{ .Release.Name }}",  # Helm runs it after t.yaml
    }
    chart = HelmChart(RepositoryFiles.of(files), "web")
    assert [chart.render("shop", "prod").texts["web/templates/a.yaml"] for _ in range(2)] == ["x: 22xx"] * 2


def test_what_is_made_anew_at_each_run_stays_the_same_here():
    template = "{{ randAlphaNum 5 }}{{ now | date \"2006\" }}{{ uuidv4 }}{{ (genCA \"a\" 5).Cert }}"
    assert one(template) == one(template) and "xxxxx" in one(template)


# ------------------------------------------------------------------------------------------------ patterns


def test_patterns_find_what_python_finds():
    """Both must agree on these. Python's `$` also matches before a last line break, so it is written as \\Z there."""
    pick = random.Random(11)
    atoms = ["a", "b", ".", "[ab]", "[^a]", r"\d", r"\w", "(a|b)", "(ab)", "(a*)", "(?:a|ab)", "(a|ab)", "$", "^", r"\b", "[a-c1]", "-", "(b|)", "(?i:A)", "(a+b?)"]
    counts = ["", "", "", "*", "+", "?", "*?", "+?", "??", "{2}", "{1,2}", "{0,2}?", "{1,}"]
    texts = ["".join(t) for n in range(5) for t in product("ab1", repeat=n)] + ["ab-ab b", "aab\nab", "-a-", "A1b"]
    compared = 0
    for _ in range(1500):
        pattern = "".join(pick.choice(atoms) + pick.choice(counts) for _ in range(pick.randint(1, 4)))
        try:
            theirs, ours = re.compile(pattern.replace("$", r"\Z"), re.ASCII), Pattern(pattern)
        except (re.error, PatternProblem):
            continue
        for text in pick.sample(texts, 10):
            found, mine = theirs.search(text), ours.first(text)
            assert (mine and mine[:2]) == (found and found.span()), (pattern, text)
            compared += 1
    assert compared > 5000


@pytest.mark.parametrize("pattern", ["(a*)*b", "(a|a)*b", "(a+)+$", "^(a|aa)+$", "(.*)(.*)(.*)(.*)x", "(a?){30}a{30}b"])
def test_a_pattern_never_takes_forever(pattern):
    started = time.monotonic()
    assert Pattern(pattern).first("a" * 2000 + "!") is None
    assert time.monotonic() - started < 3


@pytest.mark.parametrize(
    "pattern, text, whole",
    [
        ("[[:alpha:]]+", "1ab2", "ab"), ("[^[:digit:]]+", "1ab2", "ab"), (r"(?m)^b$", "a\nb\nc", "b"), (r"(?s)a.b", "a\nb", "a\nb"), ("a.b", "a\nb", None),
        (r"[\w-\.]+", "a-b.c d", "a-b.c"), (r"\x61\x{62}", "ab", "ab"), ("[]a]+", "]a", "]a"), ("[a-]+", "a-a", "a-a"), ("(?i)É", "é", "é"),
        (r"\Ba", "aa", "a"), (r"\Aa\z", "a\n", None), ("a$", "a\n", None), ("x*", "aaa", ""), ("{a}", "{a}", "{a}"), (r"[\]\\]+", "a]\\", "]\\"),
    ],
)
def test_patterns_are_read_as_go_reads_them(pattern, text, whole):
    found = Pattern(pattern).first(text)
    assert (text[found[0] : found[1]] if found else None) == whole


@pytest.mark.parametrize("pattern", ["(a", "a)", "[a", "*a", "a**", "a{3}{2}", "a{1001}", "a{3,2}", r"\pL", r"a\Q", "(?=a)", "(?<!a)b", r"(a)\1", "[b-a]", "[[:nope:]]", "\\", "a" * 1001, "((((a{1000}){1000}){1000}){1000})"])
def test_a_pattern_that_go_does_not_have_is_refused(pattern):
    with pytest.raises(PatternProblem):
        Pattern(pattern)


# ------------------------------------------------------------------------------------------------ which release runs


@pytest.mark.parametrize(
    "kind, name, release",
    [
        ("Deployment", "shop-web", "shop"), ("Deployment", "web", "web"), ("Deployment", "my-web-2", "my-web-2"),
        ("Deployment", "a-long-name-web", "a-long-name"), ("StatefulSet", "shop-web", None), ("Deployment", "shop", None), ("Deployment", "-web", None),
    ],
)
def test_the_release_is_found_from_a_name_in_the_cluster(kind, name, release):
    chart = HelmChart(RepositoryFiles.of(standard()), "charts/web")
    assert next(chart.releases_with(kind, "prod", name), None) == release


def _drifted(files, path, running):
    """What the GitOps page compares: the workloads of the chart as they are called where these run."""
    found = read_manifests("https://git.example.com/a/b", "main", path, open_repository_fn=repository(files), validator_fn=lambda url, **_: url)
    return {key: (w["replicas"], w["containers"][0][1]) for key, w in found.running_in(running).items()}


def test_every_release_in_a_cluster_is_compared_under_its_own_name():
    image = "ghcr.io/shop/web:1.30"
    running = [("Deployment", "prod", "shop-web", image), ("Deployment", "test", "web", image), ("Deployment", "test", "other", "x:1")]
    assert _drifted(standard(), "charts/web", running) == {
        ("prod", "shop-web"): (2, "ghcr.io/shop/web:1.37"), ("test", "web"): (2, "ghcr.io/shop/web:1.37"),
    }


def test_another_app_whose_name_ends_the_same_is_not_compared():
    """`billing-web` runs something else: comparing it with this chart would report a difference that isn't one."""
    running = [("Deployment", "prod", "billing-web", "ghcr.io/shop/billing:5"), ("Deployment", "prod", "shop-web", "ghcr.io/shop/web:1.30")]
    assert list(_drifted(standard(), "charts/web", running)) == [("prod", "shop-web")]
    # Without a release that is likely the chart's, only the names it has by itself are looked for.
    assert list(_drifted(standard(), "charts/web", running[:1])) == [("default", "web")]


def test_the_release_that_explains_most_names_wins():
    """`shop-front` could be the release `shop` or, as it ends in the inner chart's name, one called `shop-front`."""
    running = [
        ("Deployment", "prod", "shop-front", "ghcr.io/shop/front:7"), ("Deployment", "prod", "shop-api", "ghcr.io/shop/web:1"),
        ("StatefulSet", "prod", "shop-worker", "ghcr.io/shop/worker:1"), ("DaemonSet", "queues", "queue", "ghcr.io/shop/queue:1.0.0"),
    ]
    found = _drifted(umbrella(), "shop", running)
    assert {("prod", "shop-front"), ("prod", "shop-api"), ("prod", "shop-worker"), ("queues", "queue")} == set(found)


def test_one_values_file_of_the_chart_can_be_the_connected_path():
    files = {**standard(), "charts/web/values-prod.yaml": "replicaCount: 9\nimage: {tag: '8'}\n"}
    running = [("Deployment", "prod", "shop-web", "ghcr.io/shop/web:8")]
    assert _drifted(files, "charts/web/values-prod.yaml", running) == {("prod", "shop-web"): (9, "ghcr.io/shop/web:8")}
    assert _drifted(files, "charts/web/values.yaml", running) == {("prod", "shop-web"): (2, "ghcr.io/shop/web:1.37")}


@pytest.mark.parametrize(
    "path, chart",
    [
        ("charts/web", ("charts/web", None)), ("charts/web/Chart.yaml", ("charts/web", None)), ("charts/web/values.yaml", ("charts/web", None)),
        ("charts/web/envs/prod.yaml", ("charts/web", "charts/web/envs/prod.yaml")), ("charts/web/templates/hpa.yaml", None),
        ("charts/web/extra.yaml", None), ("charts/web/README.md", None), ("charts", None), ("k8s/web.yaml", None), ("charts/web/gone.yaml", None),
    ],
)
def test_what_a_connected_path_is(path, chart):
    files = {
        **standard(), "charts/web/envs/prod.yaml": "a: 1", "charts/web/extra.yaml": "apiVersion: v1\nkind: Service", "charts/web/README.md": "", "k8s/web.yaml": "a: 1",
    }
    assert chart_at(RepositoryFiles.of(files), path) == chart


def test_the_repository_can_be_closed_while_releases_are_looked_for():
    """The files a chart needs are read while it is open."""
    contents = {**standard(), "charts/web/conf/a.yaml": "a: 1"}
    contents["charts/web/templates/conf.yaml"] = 'apiVersion: v1\nkind: ConfigMap\nmetadata: {name: "{{ .Release.Name }}"}\ndata: {a: {{ .Files.Get "conf/a.yaml" | quote }}}'
    opened = [True]

    def load(paths):
        assert opened[0], paths
        return {p: contents[p] for p in paths}

    chart = HelmChart(RepositoryFiles(contents, load), "charts/web")
    chart.names()
    opened[0] = False
    assert chart.releases_in([("Deployment", "prod", "shop-web", "ghcr.io/shop/web:1")]) == [("prod", "shop")]
    assert chart.render("shop", "prod").problems() == []


def test_every_function_has_a_name_that_helm_knows():
    """A name with a typing error would never be found, and its real one would be named as unknown."""
    names = set(functions(lambda: None, Budget(1)))  # type: ignore[arg-type,return-value]
    assert len(names) > 180 and all(re.fullmatch(r"[a-z][a-zA-Z0-9]*", name) for name in names)
    assert MAX_STEPS >= 400_000  # what the largest public charts need
