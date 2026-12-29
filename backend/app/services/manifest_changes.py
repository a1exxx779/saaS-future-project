"""Where in a Git repository a workload's memory, CPU or volume size is set, and the smallest change that sets it to
something else (v5 roadmap item 11).

A change is made in the connected folder only. A value that comes from a Kustomize base elsewhere isn't changed there, as
other environments may use that base too: the folder gets a patch of its own instead. Each possible change is tried on a
copy of the files, and taken only when what the folder declares afterwards is what it declared before with exactly these
values changed. So a change that would do more, or less, is never proposed.
"""

from __future__ import annotations

import copy
import posixpath
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Iterator, Optional

import yaml

from app.services.git_manifests import kustomize_folder
from app.services.git_repository import RepositoryFiles
from app.services.kustomize_render import (
    CLAIM,
    WORKLOADS,
    Resource,
    items,
    kustomization_file,
    mapping,
    render,
    resources_in,
    text_of,
)
from app.services.manifest_edit import CannotEdit, Named, add_entry, set_value
from app.services.manifest_yaml import load_documents

_IN_CONTAINER = ("spec", "template", "spec", "containers")
_CONTAINER_LISTS = ("containers", "initContainers")
_K8S_NAME = re.compile(r"[a-z0-9]([-a-z0-9.]{0,251}[a-z0-9])?")
# Trying longer than this, or more ways, means that the folder is too large or too unusual to change by itself.
MAX_TRIES = 25
MAX_SECONDS = 15


class CannotChange(Exception):
    """Why this can't be changed in Git by ZELQORA, in words for the person who asked."""


@dataclass(frozen=True)
class Target:
    """What to change: a container of a workload, or a storage claim (`container` is then None)."""

    kind: str
    namespace: str
    name: str
    container: Optional[str] = None


@dataclass
class Change:
    # path: (what the file says now, None for a new file; what it would say)
    files: dict[str, tuple[Optional[str], str]] = field(default_factory=dict)

    def texts(self) -> dict[str, str]:
        return {path: new for path, (_, new) in self.files.items()}


@dataclass
class Declared:
    """The resource in Git that is the target, and its container."""

    resource: Resource
    container: Optional[str]

    def value(self, setting: tuple[str, ...]) -> str:
        """What Git sets now, or "" when it sets nothing."""
        at: Any = self.resource.doc if self.container is None else _container(self.resource.doc, self.container)
        for key in setting:
            at = mapping(at).get(key)
        return text_of(at)


class ManifestFolder:
    """The folder of a repository that an organization connected, as far as a change needs it."""

    def __init__(self, files: RepositoryFiles, folder: str):
        self.deadline = time.monotonic() + MAX_SECONDS
        self.original = files
        self.files = files
        self.folder = kustomize_folder(files, folder)
        if self.folder not in files.paths and self.folder not in files.folders:
            raise CannotChange(f'The repository has no folder "{self.folder}" on this branch.')
        self.kustomize = self.folder in files.folders and kustomization_file(files, self.folder) is not None
        if not self.kustomize and posixpath.join(self.folder, "Chart.yaml") in files.paths:
            raise CannotChange("This folder is a Helm chart. ZELQORA can't change one yet: set the new value in the chart's values yourself.")

    def find(self, target: Target) -> Declared:
        """The target among what the folder declares. A manifest without a namespace fits any: Argo CD and Flux set it."""
        # An agent reports them, and they go into a file's name and the text of the pull request.
        if not _K8S_NAME.fullmatch(target.name) or not _K8S_NAME.fullmatch(target.namespace):
            raise CannotChange("The name of this app or of its namespace isn't one that Kubernetes accepts.")
        declared = [r for r in self._declared(self.files) if r.kind == target.kind and r.ids[-1][1] == target.name]
        here = [r for r in declared if r.ids[-1][0] == target.namespace]
        anywhere = [r for r in declared if not mapping(r.doc.get("metadata")).get("namespace")]
        found = here or anywhere
        if len(found) != 1:
            where = f'"{self.folder or "/"}"'
            what = f"{target.kind} {target.name}"
            if found:
                raise CannotChange(f"The folder {where} declares {what} more than once.")
            if target.kind == CLAIM:
                raise CannotChange(
                    f"The folder {where} doesn't declare the volume {target.name}. A volume that a StatefulSet makes from its template "
                    "can't be changed there later."
                )
            raise CannotChange(f"The folder {where} doesn't declare {what} in namespace {target.namespace}.")
        return Declared(found[0], self._container_of(found[0], target))

    def _container_of(self, resource: Resource, target: Target) -> Optional[str]:
        if target.kind == CLAIM:
            return None
        names = [text_of(mapping(c).get("name")) for c in items(_pod(resource.doc).get("containers"))]
        if target.container:
            if target.container not in names:
                raise CannotChange(f"{target.kind} {target.name} has no container '{target.container}' in Git.")
            return target.container
        if len(names) != 1:
            raise CannotChange(f"{target.kind} {target.name} has several containers, and it isn't known which one this fix is for. Run its dry run first.")
        return names[0]

    def change(self, declared: Declared, settings: dict[tuple[str, ...], str]) -> Change:
        """The change that gives the resource these values, or CannotChange."""
        for setting, value in settings.items():
            self._change_one(declared, setting, value)
        return Change({p: (self._now(p), self.files.text(p) or "") for p in self._changed_paths()})

    def _changed_paths(self) -> list[str]:
        return sorted(p for p in self.files.paths if p in self.files.files_read() and self.files.text(p) != self._now(p))

    def _now(self, path: str) -> Optional[str]:
        return self.original.text(path) if path in self.original.paths else None

    def _change_one(self, declared: Declared, setting: tuple[str, ...], value: str) -> None:
        before = self._declared(self.files)
        kind, ids = declared.resource.kind, declared.resource.ids
        wanted = [
            (key, _with(doc, declared.container, setting, value) if key == (kind, ids[-1]) else doc) for key, doc in _comparable(before)
        ]
        tries = 0
        for changes in self._possible_changes(declared, setting, value):
            tries += 1
            if tries > MAX_TRIES or time.monotonic() > self.deadline:
                break
            changed = self.files.with_changes(changes)
            if _comparable(self._declared(changed)) == wanted:
                self.files = changed
                return
        raise CannotChange(
            f"ZELQORA found no safe way to change this in the folder \"{self.folder or '/'}\": the way its files are written, or how they "
            "refer to each other, is too unusual. Make the change yourself."
        )

    def _declared(self, files: RepositoryFiles) -> list[Resource]:
        if self.kustomize:
            return render(files, self.folder)[0]
        paths = [self.folder] if self.folder in files.paths else files.yaml_in(self.folder)
        files.load(paths)
        return [resource for path in paths for resource in resources_in(_documents(files, path))]

    def _possible_changes(self, declared: Declared, setting: tuple[str, ...], value: str) -> Iterator[dict[str, str]]:
        """The changed files of each way to set the value, the best first."""
        inside = [p for p in self.files.files_read() if p == self.folder or not self.folder or p.startswith(f"{self.folder}/")]
        places = [place for path in inside for place in self._places(path, declared)]
        steps = (*_IN_CONTAINER, Named(declared.container)) if declared.container else ()
        # Where the folder sets it now, then where it says something else about the same container.
        for sets_it in (True, False):
            for path, document, member, doc in places:
                at: Any = doc if declared.container is None else _container(doc, declared.container)
                if at is None or bool(_lookup(at, setting)) != sets_it:
                    continue
                yield from self._edited(path, lambda text, d=document, m=member: set_value(text, d, (*m, *steps, *setting), value))
            if sets_it and declared.container:
                for path in inside:
                    yield from self._in_json_patch(path, setting, value)
        if self.kustomize:
            yield from self._new_patch(declared, setting, value)

    def _edited(self, path: str, edit: Callable[[str], str]) -> Iterator[dict[str, str]]:
        if "\ufffd" in path:  # its real name isn't UTF-8, so it can't be written back under it
            return
        try:
            yield {path: edit(self.files.text(path) or "")}
        except CannotEdit:
            return

    def _places(self, path: str, declared: Declared) -> Iterator[tuple[str, int, tuple, dict[str, Any]]]:
        """Where a file says something about the resource: (path, document, the steps to it inside a List, itself)."""
        names = {name for _, name in declared.resource.ids}
        if not any(name in (self.files.text(path) or "") for name in names):
            return
        for document, doc in enumerate(_documents(self.files, path)):
            if not isinstance(doc, dict):
                continue
            listed = text_of(doc.get("kind")).endswith("List")
            for index, member in enumerate(items(doc.get("items")) if listed else [doc]):
                meta = mapping(mapping(member).get("metadata"))
                if mapping(member).get("kind") == declared.resource.kind and text_of(meta.get("name")) in names:
                    yield path, document, ("items", index) if listed else (), member

    def _in_json_patch(self, path: str, setting: tuple[str, ...], value: str) -> Iterator[dict[str, str]]:
        """A patch that is a list of operations on places like /spec/template/spec/containers/0/resources/limits/memory."""
        ending = "/" + "/".join(setting)
        for document, doc in enumerate(_documents(self.files, path)):
            for index, operation in enumerate(items(doc)):
                if text_of(mapping(operation).get("path")).endswith(ending) and "value" in operation:
                    yield from self._edited(path, lambda text, d=document, i=index: set_value(text, d, (i, "value"), value))

    def _new_patch(self, declared: Declared, setting: tuple[str, ...], value: str) -> Iterator[dict[str, str]]:
        kustomization = kustomization_file(self.files, self.folder) or ""
        name = self._free_name(declared.resource.ids[-1][1], "size" if declared.container is None else "resources")
        for listed in self._edited(kustomization, lambda text: add_entry(text, "patches", {"path": name})):
            # Under the name it has where it is declared; two environments made from one base differ only in a later one.
            for known_as in declared.resource.ids:
                text = _patch(declared, known_as, setting, value)
                if "\r\n" in (self.files.text(kustomization) or ""):
                    text = text.replace("\n", "\r\n")
                yield {**listed, posixpath.join(self.folder, name): text}

    def _free_name(self, name: str, what: str) -> str:
        names = (f"{name}-{what}{f'-{n}' if n else ''}.yaml" for n in range(100))
        return next((n for n in names if posixpath.join(self.folder, n) not in self.files.paths), f"{name}-{what}-zelqora.yaml")


def _documents(files: RepositoryFiles, path: str) -> list[Any]:
    try:
        return load_documents(files.text(path) or "")
    except (ValueError, yaml.YAMLError):
        return []


def _pod(doc: Any) -> dict[str, Any]:
    return mapping(mapping(mapping(mapping(doc).get("spec")).get("template")).get("spec"))


def _container(doc: Any, name: str) -> Optional[dict[str, Any]]:
    return next((c for c in items(_pod(doc).get("containers")) if isinstance(c, dict) and text_of(c.get("name")) == name), None)


def _lookup(at: Any, setting: tuple[str, ...]) -> str:
    for key in setting:
        at = mapping(at).get(key)
    return text_of(at)


def _comparable(resources: list[Resource]) -> list[tuple[tuple, dict[str, Any]]]:
    """What the resources say, whatever the order of the containers: a patch can change that, and it means nothing."""
    out = []
    for resource in resources:
        doc = copy.deepcopy(resource.doc)
        pod = _pod(doc)
        for key in _CONTAINER_LISTS:
            if isinstance(pod.get(key), list):
                pod[key] = sorted(pod[key], key=lambda c: text_of(mapping(c).get("name")))
        out.append(((resource.kind, resource.ids[-1]), doc))
    return out


def _with(doc: dict[str, Any], container: Optional[str], setting: tuple[str, ...], value: str) -> dict[str, Any]:
    doc = copy.deepcopy(doc)
    at: Any = doc if container is None else _container(doc, container)
    for key in setting[:-1]:
        if not isinstance(at.get(key), dict):
            at[key] = {}
        at = at[key]
    at[setting[-1]] = value
    return doc


def _patch(declared: Declared, known_as: tuple[str, str], setting: tuple[str, ...], value: str) -> str:
    """A patch file that sets one value, for a workload or claim under one of the names it has had."""
    resource = declared.resource
    namespace, name = known_as
    fallback = "apps/v1" if resource.kind in WORKLOADS else "v1"
    metadata = {"name": name, **({"namespace": namespace} if namespace != "default" else {})}
    says: Any = value
    for key in reversed(setting):
        says = {key: says}
    if declared.container is not None:
        says = {"spec": {"template": {"spec": {"containers": [{"name": declared.container, **says}]}}}}
    doc = {"apiVersion": text_of(resource.doc.get("apiVersion")) or fallback, "kind": resource.kind, "metadata": metadata, **says}
    return yaml.safe_dump(doc, sort_keys=False, default_flow_style=False)
