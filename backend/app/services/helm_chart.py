"""What a Helm chart in a Git repository declares, as `helm template` would print it (v5 roadmap item 11, part C).

The chart is rendered in Python (app.services.go_template), not with the real program: a chart comes from an
organization's own repository, so nothing in it is trusted. `tests/test_v5_item11_helm_charts.py` compares the result with
the real `helm template`.

Followed: values.yaml, one more values file of the chart when it is the connected one, subcharts that are folders in the
repository, their conditions, tags and shared (`global`) values. What isn't followed is named: a subchart that has to be
downloaded first, or a template with a function that ZELQORA doesn't know. Values that an Argo CD Application or a Flux
HelmRelease sets itself can't be seen here.

A chart doesn't say under which name it is installed (its release), and most charts make the names of their workloads
from that. So the release is found from the names that run in the cluster.
"""

from __future__ import annotations

import posixpath
import re
import time
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from typing import Any, Iterable, Iterator, Optional

import yaml

from app.services.git_repository import RepositoryFiles, RepositoryUnreadable
from app.services.go_template import Budget, FileSet, Methods, Run, TemplateProblem, read, text_from
from app.services.helm_functions import functions, helm_yaml, to_yaml
from app.services.kustomize_render import WORKLOADS, Resource, items, mapping, resources_in, split_image, text_of
from app.services.manifest_yaml import MAX_MANIFEST_BYTES, load_documents

CHART = "Chart.yaml"
VALUES = "values.yaml"
_YAML = (".yaml", ".yml")
# Longer than this for one rendering means that the chart is too large, or made to take long.
MAX_SECONDS = 10
MAX_SECONDS_IN_ALL = 20  # for all renderings of one chart, for the releases in every cluster or for the changes that are tried
MAX_CHARTS = 50
MAX_RELEASES = 20
_RELEASE = re.compile(r"[a-z0-9]([-a-z0-9.]{0,51}[a-z0-9])?")
_DEFINITION = re.compile(r"^kind: *CustomResourceDefinition *\r?$", re.MULTILINE)
# A name and a namespace that nothing really has: where they show up is where a release's own come.
_ANY_RELEASE = "zq0release"
_ANY_NAMESPACE = "zq0namespace"
# What `helm template` tells a chart about the cluster: a recent one, with what every cluster of that version has.
_KUBERNETES = (1, 34, 0)
_API_VERSIONS = frozenset(
    "v1 apps/v1 batch/v1 autoscaling/v1 autoscaling/v2 policy/v1 networking.k8s.io/v1 rbac.authorization.k8s.io/v1 storage.k8s.io/v1 "
    "apiextensions.k8s.io/v1 admissionregistration.k8s.io/v1 apiregistration.k8s.io/v1 authentication.k8s.io/v1 authorization.k8s.io/v1 "
    "certificates.k8s.io/v1 coordination.k8s.io/v1 discovery.k8s.io/v1 events.k8s.io/v1 flowcontrol.apiserver.k8s.io/v1 node.k8s.io/v1 "
    "scheduling.k8s.io/v1".split()
)


class ChartUnreadable(Exception):
    """Why a chart can't be rendered at all, in words for the person who connected it."""


@dataclass
class Part:
    """The chart, or a chart inside it."""

    name: str
    folder: str
    path: str  # how Helm calls its folder, as in web/charts/redis
    prefix: tuple[str, ...]  # where its values are among those of the whole chart
    about: dict[str, Any]
    values: dict[str, Any]
    templates: list[str]
    parts: list["Part"] = field(default_factory=list)
    missing: list["Part"] = field(default_factory=list)  # those that aren't in the repository
    condition: str = ""
    tags: tuple[str, ...] = ()


@dataclass
class Rendered:
    # The file of each template, and a document it makes
    documents: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    texts: dict[str, str] = field(default_factory=dict)  # what each template makes, by its file
    unread: list[str] = field(default_factory=list)  # the templates that can't be followed, and why
    # The charts that it needs and that aren't in the repository: where their values are, and what to say about it
    missing: dict[tuple[str, ...], str] = field(default_factory=dict)
    namespace: str = "default"

    def problems(self) -> list[str]:
        return [*self.missing.values(), *self.unread]

    def resources(self) -> list[Resource]:
        """The workloads, autoscalers and storage claims."""
        found = resources_in(doc for _, doc in self.documents)
        for resource in found:
            if not mapping(resource.doc.get("metadata")).get("namespace"):
                resource.ids = [(self.namespace, resource.ids[-1][1])]
        return found


@dataclass(frozen=True)
class _Named:
    """How the chart names one of its workloads."""

    kind: str
    before: str
    after: str
    from_release: Optional[str]  # which made-up release was in the name; None: the name is always the same
    namespace: Optional[str]  # None: that of the release
    images: frozenset[str]


def chart_at(files: RepositoryFiles, path: str) -> Optional[tuple[str, Optional[str]]]:
    """The folder of the chart that a path in the repository is, and the values file in it that was named, if any."""
    if posixpath.join(path, CHART) in files.paths:
        return path, None
    if path not in files.paths or not path.endswith(_YAML):
        return None
    folder = path
    while folder:
        folder = posixpath.dirname(folder)
        if posixpath.join(folder, CHART) not in files.paths:
            continue
        inside = posixpath.relpath(path, folder or ".")
        if inside in (CHART, VALUES):
            return folder, None
        if inside.split("/")[0] in ("templates", "charts", "crds"):
            return None
        try:
            document = _yaml(files, path)
        except ChartUnreadable:
            return folder, path  # HelmChart says so
        return None if document.get("kind") and document.get("apiVersion") else (folder, path)
    return None


def _yaml(files: RepositoryFiles, path: str) -> dict[str, Any]:
    """A YAML file of the chart; empty when it doesn't exist."""
    if path not in files.paths:
        return {}
    text = files.text(path)
    try:
        value = helm_yaml(text) if text is not None else ()
    except ValueError:
        value = ()
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ChartUnreadable(f"{path} can't be read as YAML, or is too large.")
    return value


class HelmChart:
    """A chart in a repository. `values_file` is one more values file, which wins over the chart's own values.yaml."""

    def __init__(self, files: RepositoryFiles, folder: str, values_file: Optional[str] = None, read_before: Optional["HelmChart"] = None):
        self.files, self.folder, self.values_file = files, folder, values_file
        # A template's tree and a text's documents stay the same while a change is tried in other files.
        self._trees: dict[str, Any] = read_before._trees if read_before else {}
        self._documents: dict[str, Any] = read_before._documents if read_before else {}
        self._yaml_files: dict[str, dict[str, Any]] = read_before._yaml_files if read_before else {}
        self._spent: list[float] = read_before._spent if read_before else []  # the seconds of each rendering
        self._charts = 0
        self.top = self._part(folder, None, None, ())
        self.given = self._yaml(values_file) if values_file else {}
        self._names: Optional[list[_Named]] = None

    # ------------------------------------------------------------------------------------------------ its files

    def _yaml(self, path: str) -> dict[str, Any]:
        text = (self.files.text(path) or "") if path in self.files.paths else ""
        if text not in self._yaml_files:
            self._yaml_files[text] = _yaml(self.files, path)
        return self._yaml_files[text]

    def _part(self, folder: str, above: Optional[Part], alias: Optional[str], inside: tuple[str, ...]) -> Part:
        self._charts += 1
        if self._charts > MAX_CHARTS or folder in inside:
            raise ChartUnreadable("The chart has too many charts inside it.")
        in_folder = f"{folder}/" if folder else ""
        templates = sorted(p for p in self.files.paths if p.startswith(f"{in_folder}templates/") and _is_template(p, in_folder))
        self.files.load([f"{in_folder}{CHART}", f"{in_folder}{VALUES}", *templates])
        about = self._yaml(f"{in_folder}{CHART}")
        name = alias or text_of(about.get("name"))
        if not name:
            raise ChartUnreadable(f"{in_folder}{CHART} doesn't say what the chart is called.")
        part = Part(
            name, folder, f"{above.path}/charts/{name}" if above else name, (*above.prefix, name) if above else (),
            _about(about, name, above is None), self._yaml(f"{in_folder}{VALUES}"), templates,
        )

        nested = {
            f for p in self.files.paths
            if p.startswith(f"{in_folder}charts/") and p.endswith(f"/{CHART}") and "/" not in (f := posixpath.dirname(p))[len(in_folder) + 7 :]
        }
        by_name: dict[str, list[str]] = {}
        for sub in sorted(nested):
            if not posixpath.basename(sub).startswith(("_", ".")):
                by_name.setdefault(text_of(self._yaml(f"{sub}/{CHART}").get("name")), []).append(sub)
        listed = items(about.get("dependencies")) or items(self._yaml(f"{in_folder}requirements.yaml").get("dependencies"))
        for dependency in map(mapping, listed):
            called = text_of(dependency.get("name"))
            known_as = text_of(dependency.get("alias")) or called
            repository = text_of(dependency.get("repository"))
            found = by_name.get(called, [])
            if not found and repository.startswith("file://"):
                beside = posixpath.normpath(posixpath.join(folder, repository.removeprefix("file://")))
                found = [beside] if f"{beside}/{CHART}" in self.files.paths else []
            if found and dependency.get("import-values"):
                raise ChartUnreadable(f"{in_folder}{CHART} takes values from another chart (import-values), which ZELQORA can't follow.")
            if found:
                sub_part = self._part(found[0], part, known_as, (*inside, folder))
                part.parts.append(sub_part)
            else:
                sub_part = Part(known_as, "", "", (*part.prefix, known_as), {}, {}, [])
                part.missing.append(sub_part)
            sub_part.condition = text_of(dependency.get("condition"))
            sub_part.tags = tuple(map(text_of, items(dependency.get("tags"))))
        names = {text_of(mapping(d).get("name")) for d in listed}
        for called, folders in by_name.items():
            if called not in names:
                part.parts.append(self._part(folders[0], part, None, (*inside, folder)))
        return part

    # ------------------------------------------------------------------------------------------------ its values

    def _values(self, part: Part, given: dict[str, Any], tags: dict[str, Any], used: list[tuple[Part, dict[str, Any]]], gone: list[Part]) -> dict[str, Any]:
        """The values of a chart with those of the charts in it, and in `used` which of these are switched on."""
        values = _over(given, part.values)
        tags = tags or mapping(values.get("tags"))
        used.append((part, values))
        own = {sub.name: values.get(sub.name) for sub in (*part.parts, *part.missing)}
        inner: dict[str, tuple[dict[str, Any], list, list]] = {}
        for sub in part.parts:
            theirs = _over({}, mapping(own[sub.name]))
            shared = _over(mapping(values.get("global")), mapping(theirs.get("global")))
            below: tuple[list, list] = ([], [])
            inner[sub.name] = (self._values(sub, {**theirs, "global": shared}, tags, *below), *below)
            values[sub.name] = inner[sub.name][0]
        on = {sub.name: _is_on(sub, values, tags) for sub in (*part.parts, *part.missing)}
        for sub in part.parts:
            if on[sub.name]:
                used += inner[sub.name][1]
                gone += inner[sub.name][2]
            elif own[sub.name] is None:
                del values[sub.name]
            else:
                values[sub.name] = own[sub.name]
        gone += [sub for sub in part.missing if on[sub.name]]
        return values

    # ------------------------------------------------------------------------------------------------ what it makes

    def render(self, release: str, namespace: str) -> Rendered:
        started = time.monotonic()
        try:
            return self._render(release, namespace, Budget(min(MAX_SECONDS, MAX_SECONDS_IN_ALL - sum(self._spent))))
        finally:
            self._spent.append(time.monotonic() - started)

    def _render(self, release: str, namespace: str, budget: Budget) -> Rendered:
        out = Rendered(namespace=namespace)
        used: list[tuple[Part, dict[str, Any]]] = []
        gone: list[Part] = []
        _drop_nothing(self._values(self.top, self.given, {}, used, gone))
        for sub in gone:
            above = next((p for p, _ in used if p.prefix == sub.prefix[:-1]), self.top)
            out.missing[sub.prefix] = f"{posixpath.join(above.folder, CHART)}: the chart {sub.name}, which it needs, isn't in the repository"

        defined: dict[str, tuple] = {}
        run: Run
        table = functions(lambda: run, budget)
        run = Run(defined, table, budget)
        contexts = self._contexts(used, release, namespace)
        files = []
        for (part, _), context in zip(used, contexts):
            library = part.about["Type"] == "library"
            for path in part.templates:
                name = f"{part.path}/{path[len(part.folder) + 1 if part.folder else 0 :]}"
                only_definitions = posixpath.basename(path).startswith("_")
                if only_definitions or not library:
                    files.append((name, path, context, not only_definitions))
        # In Helm's order: a definition that is read later replaces one of the same name, so the outer chart's win.
        files.sort(key=lambda file: (file[0].count("/"), file[0]), reverse=True)
        trees = {}
        for name, path, _, _ in files:
            try:
                trees[name], theirs = self._tree(path)
            except TemplateProblem as exc:
                out.unread.append(f"{path}: {exc}")
                continue
            for called, body in {**theirs, name: trees[name]}.items():
                if called not in defined or any(node[0] != "text" or node[1].strip() for node in body):
                    defined[called] = body
        for name, path, context, makes_manifests in files:
            if not makes_manifests or name not in trees:
                continue
            context = {**context, "Template": {"Name": name, "BasePath": name[: name.index("/templates/") + 10]}}
            try:
                text = out.texts[path] = run.file(trees[name], context)
                out.documents += [(path, doc) for doc in self._read_documents(text) if isinstance(doc, dict) and doc]
            except TemplateProblem as exc:
                out.unread.append(f"{path}: {exc}")
            except (ValueError, yaml.YAMLError):
                out.unread.append(f"{path}: what it makes isn't readable as YAML, or is too large")
        return out

    def _tree(self, path: str) -> tuple[tuple, dict[str, tuple]]:
        text = self.files.text(path)
        if text is None:
            raise TemplateProblem("it is too large")
        if text not in self._trees:
            self._trees[text] = read(text)
        return self._trees[text]  # type: ignore[no-any-return]

    def _read_documents(self, text: str) -> list[Any]:
        if text not in self._documents:
            self._documents[text] = [doc for part in _documents_in(text) for doc in _read_document(part)]
        return self._documents[text]  # type: ignore[no-any-return]

    def _contexts(self, used: list[tuple[Part, dict[str, Any]]], release: str, namespace: str) -> list[dict[str, Any]]:
        major, minor, patch = _KUBERNETES
        version = f"v{major}.{minor}.{patch}"
        shared = {
            "Release": {"Name": release, "Namespace": namespace, "Service": "Helm", "Revision": 1, "IsInstall": True, "IsUpgrade": False},
            "Capabilities": {
                "KubeVersion": Methods(Version=version, GitVersion=version, Major=str(major), Minor=str(minor)),
                "APIVersions": Methods(Has=lambda name: name in _API_VERSIONS or name.rpartition("/")[0] in _API_VERSIONS),
                "HelmVersion": {"Version": "v3.18.0"},
            },
        }
        contexts = [
            {**shared, "Chart": _copied(part.about), "Values": values, "Files": self._files_of(part), "Subcharts": {}} for part, values in used
        ]
        for (part, _), context in zip(used, contexts):
            for (other, _), theirs in zip(used, contexts):
                if other.prefix[:-1] == part.prefix and other.prefix:
                    context["Subcharts"][other.name] = theirs
        return contexts

    def _files_of(self, part: Part) -> Methods:
        """.Files: the other files of the chart."""
        inside = f"{part.folder}/" if part.folder else ""
        own = {p[len(inside) :] for p in self.files.paths if p.startswith(inside)}
        names = {n for n in own if not n.startswith(("templates/", "charts/")) and n not in (CHART, VALUES)}
        return self._some_files(inside, names)

    def _some_files(self, inside: str, names: set[str]) -> Methods:
        def text(name: str) -> str:
            if name not in names:
                return ""
            try:
                found = self.files.text(inside + name)
            except RepositoryUnreadable:
                found = None
            if found is None or "\ufffd" in found:
                raise TemplateProblem("it uses a file that is too large, or isn't text")
            return found

        def matching(pattern: str) -> Methods:
            # As in a shell, * doesn't go into folders and ** does. `fnmatch` alone doesn't tell them apart.
            depth = pattern.count("/")
            return self._some_files(inside, {n for n in names if fnmatchcase(n, pattern) and ("**" in pattern or n.count("/") == depth)})

        def as_config() -> str:
            return to_yaml({posixpath.basename(name): text(name) for name in sorted(names)}) if names else ""

        return FileSet(names, text, Lines=lambda name: text(name).splitlines(), Glob=matching, AsConfig=as_config)

    # ------------------------------------------------------------------------------------------------ its releases

    def names(self) -> list[_Named]:
        """How the chart names its workloads. Many charts use the release's name alone when the chart's name is in it.
        Afterwards, all files that rendering it needs have been read."""
        if self._names is None:
            self._names = []
            word = self._word()
            for release in (_ANY_RELEASE, f"{word}-{_ANY_RELEASE}"):
                for resource in self.render(release, _ANY_NAMESPACE).resources():
                    namespace, name = resource.ids[-1]
                    before, made_from, after = name.partition(release)
                    pod = mapping(mapping(mapping(resource.doc.get("spec")).get("template")).get("spec"))
                    named = _Named(
                        resource.kind, before, after, release if made_from else None, None if namespace == _ANY_NAMESPACE else namespace,
                        frozenset(split_image(text_of(mapping(c).get("image")))[0] for c in items(pod.get("containers"))) - {""},
                    )
                    if named not in self._names:
                        self._names.append(named)
        return self._names

    def _word(self) -> str:
        """The name that the chart looks for in the release's name."""
        name = text_of(_over(self.given, self.top.values).get("nameOverride")) or self.top.name
        return re.sub(r"[^a-z0-9-]", "", name.lower())[:30] or "chart"

    def default_release(self) -> str:
        return self.top.name if _RELEASE.fullmatch(self.top.name) else self._word()

    def releases_with(self, kind: str, namespace: str, name: str, image: Optional[str] = None) -> Iterator[str]:
        """The names a release can have that makes this resource, the most likely first. With the `image` that it runs, only
        those of which it is likely that this really is the chart's: many apps have a name that ends in "-api"."""
        return self._releases(self.names(), kind, namespace, name, image)

    def _releases(self, names: list[_Named], kind: str, namespace: str, name: str, image: Optional[str]) -> Iterator[str]:
        word = self._word()
        for named in names:
            if named.kind != kind or named.namespace not in (None, namespace):
                continue
            if named.from_release is None:
                if named.before == name:
                    yield self.default_release()
                continue
            if not (name.startswith(named.before) and name.endswith(named.after)):
                continue
            release = name[len(named.before) : len(name) - len(named.after)]
            if not _RELEASE.fullmatch(release) or (named.from_release != _ANY_RELEASE and word not in release):
                continue
            if image is None or release == word or split_image(image)[0] in named.images:
                yield release

    def releases_in(self, running: Iterable[tuple[str, str, str, str]]) -> list[tuple[str, str]]:
        """The releases of this chart among what runs, given as (kind, namespace, name, image): (namespace, release), the
        one that explains the most first. One that explains nothing more isn't one: `shop-web` is the release `shop`."""
        running = [r for r in running if r[0] in WORKLOADS]
        # A workload in a namespace that the chart itself names doesn't tell in which one the release is.
        for names in ([n for n in self.names() if n.namespace is None], self.names()):
            found: dict[tuple[str, str], set[int]] = {}
            for index, (kind, namespace, name, image) in enumerate(running):
                for release in self._releases(names, kind, namespace, name, image):
                    found.setdefault((namespace, release), set()).add(index)
            releases, explained = [], set[int]()
            for release, those in sorted(found.items(), key=lambda entry: -len(entry[1])):
                if not those <= explained:
                    releases.append(release)
                    explained |= those
            if releases:
                return releases[:MAX_RELEASES]
        return []


# ----------------------------------------------------------------------------------------------------- helpers


def _is_template(path: str, in_folder: str) -> bool:
    name = posixpath.basename(path)
    # The text shown after an installation declares nothing. The others are what .helmignore names in a new chart.
    return path != f"{in_folder}templates/NOTES.txt" and not name.endswith((".swp", ".bak", ".tmp", ".orig", "~")) and name != ".DS_Store"


def _documents_in(text: str) -> list[str]:
    """The documents a template makes, separated as Helm does it: by any line that starts with ---, whatever follows it."""
    documents: list[list[str]] = [[]]
    for line in text.split("\n"):
        if line.startswith("---"):
            documents.append([])
            line = line[3:].lstrip()
        documents[-1].append(line)
    return [document for lines in documents if (document := "\n".join(lines)).strip()]


def _read_document(text: str) -> list[Any]:
    if len(text) > MAX_MANIFEST_BYTES // 4 and _DEFINITION.search(text):
        return [{"kind": "CustomResourceDefinition", "text": text}]  # these can be huge, and never are a workload
    return load_documents(text)


def _about(about: dict[str, Any], name: str, top: bool) -> dict[str, Any]:
    """Chart.yaml as templates see it."""
    texts = ("Version", "AppVersion", "Description", "Type", "Home", "Icon", "KubeVersion")
    found = {text: text_from(value) if (value := about.get(text[0].lower() + text[1:])) is not None else "" for text in texts}
    return {
        **found,
        "Name": name,
        "APIVersion": text_of(about.get("apiVersion")),
        "Annotations": mapping(about.get("annotations")),
        "Keywords": items(about.get("keywords")),
        "Sources": items(about.get("sources")),
        "IsRoot": top,
    }


def _over(wins: dict[str, Any], base: dict[str, Any]) -> dict[str, Any]:
    """New values: those of `base`, with those of `wins` over them. One that `wins` sets to nothing stays nothing, as it
    also takes away the default of a chart inside this one (see _drop_nothing)."""
    out: dict[str, Any] = {}
    for key in (*base, *(k for k in wins if k not in base)):
        value = wins[key] if key in wins else base[key]
        out[key] = _over(value, mapping(base.get(key)) if key in wins else {}) if isinstance(value, dict) else _copied(value)
    return out


def _drop_nothing(values: dict[str, Any]) -> None:
    """Templates don't see a value that is set to nothing."""
    for key in [k for k, v in values.items() if v is None]:
        del values[key]
    for value in values.values():
        if isinstance(value, dict):
            _drop_nothing(value)


def _copied(value: Any) -> Any:
    """A template can change the values it is given, so each rendering has its own."""
    if isinstance(value, dict):
        return {key: _copied(v) for key, v in value.items()}
    return [_copied(v) for v in value] if isinstance(value, list) else value


def _is_on(sub: Part, values: dict[str, Any], tags: dict[str, Any]) -> bool:
    """Whether a chart inside another one is used. A condition wins over tags."""
    for condition in sub.condition.split(","):
        at: Any = values
        for key in condition.strip().split("."):
            at = mapping(at).get(key)
        if isinstance(at, bool):
            return at
    switched = [tags[tag] for tag in sub.tags if isinstance(tags.get(tag), bool)]
    return any(switched) or not switched
