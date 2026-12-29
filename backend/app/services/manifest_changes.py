"""Where in a Git repository a workload's image, memory or CPU or a volume's size is set, and the smallest change that
sets it to something else (v5 roadmap item 11).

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
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Callable, Iterator, Optional

import yaml

from app.services.git_manifests import kustomize_folder
from app.services.git_repository import RepositoryFiles
from app.services.kustomize_render import (
    CLAIM,
    FILE_NAMES,
    WORKLOADS,
    Resource,
    items,
    kustomization_file,
    mapping,
    render,
    resources_in,
    split_image,
    text_of,
)
from app.services.manifest_edit import CannotEdit, Named, add_entry, set_value
from app.services.manifest_yaml import load_documents

_IN_POD = ("spec", "template", "spec")
IMAGE = ("image",)
# In a comment beside an image that Flux's image automation keeps up to date.
_FLUX_WRITES_IT = "$imagepolicy"
_CONTAINER_LISTS = ("containers", "initContainers")
_K8S_NAME = re.compile(r"[a-z0-9]([-a-z0-9.]{0,251}[a-z0-9])?")
# Trying longer than this, or more ways, means that the folder is too large or too unusual to change by itself.
MAX_TRIES = 25
MAX_SECONDS = 15


class CannotChange(Exception):
    """Why this can't be changed in Git by ZELQORA, in words for the person who asked. `declared`: whether the folder declares
    the app or volume at all; None when that isn't known, because the folder can't be read."""

    def __init__(self, why: str, declared: Optional[bool] = True):
        super().__init__(why)
        self.declared = declared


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
    note: str = ""  # what the reviewer should know about the way it is done

    def texts(self) -> dict[str, str]:
        return {path: new for path, (_, new) in self.files.items()}

    def adds(self) -> bool:
        """Whether something is set in a place that didn't set it before, and not only changed where it is set."""
        return sum(new.count("\n") - (old or "").count("\n") for old, new in self.files.values()) > 0


@dataclass
class Declared:
    """The resource in Git that is the target, and its container."""

    resource: Resource
    container: Optional[str]

    def value(self, setting: tuple[str, ...]) -> str:
        """What Git sets now, or "" when it sets nothing."""
        at = _part(self.resource.doc, self.container)
        for key in setting:
            at = mapping(at).get(key)
        return text_of(at)

    def only_container(self) -> bool:
        return len(items(_pod(self.resource.doc).get("containers"))) == 1


class ManifestFolder:
    """The folder of a repository that an organization connected, as far as a change needs it. A Helm chart is changed in
    another way: see app.services.chart_changes."""

    def __init__(self, files: RepositoryFiles, folder: str):
        self.deadline = time.monotonic() + MAX_SECONDS
        self.original = files
        self.files = files
        self.folder = kustomize_folder(files, folder)
        if self.folder not in files.paths and self.folder not in files.folders:
            raise CannotChange(f'The repository has no folder "{self.folder}" on this branch.', declared=None)
        self.kustomize = self.folder in files.folders and kustomization_file(files, self.folder) is not None

    def find(self, target: Target) -> Declared:
        """The target among what the folder declares. A manifest without a namespace fits any: Argo CD and Flux set it."""
        _check_names(target)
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
                    "can't be changed there later.",
                    declared=False,
                )
            raise CannotChange(f"The folder {where} doesn't declare {what} in namespace {target.namespace}.", declared=False)
        return Declared(found[0], self._container_of(found[0], target))

    def _container_of(self, resource: Resource, target: Target) -> Optional[str]:
        if target.kind == CLAIM:
            return None
        names = [text_of(mapping(c).get("name")) for c in items(_pod(resource.doc).get("containers"))]
        if target.container:
            if _container(resource.doc, target.container) is None:
                raise CannotChange(f"{target.kind} {target.name} has no container '{target.container}' in Git.")
            return target.container
        if len(names) != 1:
            raise CannotChange(f"{target.kind} {target.name} has several containers, and it isn't known which one this fix is for. Run its dry run first.")
        return names[0]

    def change(self, declared: Declared, settings: dict[tuple[str, ...], str]) -> Change:
        """The change that gives the resource these values, or CannotChange."""
        return self._changed(declared.resource, {(declared.container, setting): value for setting, value in settings.items()})

    def change_images(self, declared: Declared, images: dict[str, str]) -> Change:
        """The change that gives the containers of the resource these images, or CannotChange."""
        change = self._changed(declared.resource, {(container, IMAGE): image for container, image in images.items()})
        for path, (old, new) in change.files.items():
            if any(_FLUX_WRITES_IT in line for line in Counter(new.splitlines()) - Counter((old or "").splitlines())):
                raise CannotChange(
                    f"Flux's image automation writes the image in {path}, so it would set the newer one again. Change its image policy instead."
                )
        return change

    def _changed(self, resource: Resource, wanted: dict[tuple[Optional[str], tuple[str, ...]], str]) -> Change:
        left = dict(wanted)
        while left:
            for done in self._change_one(resource, left):
                del left[done]
        return Change({p: (self._now(p), self.files.text(p) or "") for p in self._changed_paths()})

    def _changed_paths(self) -> list[str]:
        return sorted(p for p in self.files.paths if p in self.files.files_read() and self.files.text(p) != self._now(p))

    def _now(self, path: str) -> Optional[str]:
        return self.original.text(path) if path in self.original.paths else None

    def _change_one(self, resource: Resource, left: dict[tuple[Optional[str], tuple[str, ...]], str]) -> list[tuple]:
        """Changes the first of the values that are `left`, and returns which of them are set now: one line of a Kustomize
        file can give several containers their image."""
        (container, setting), value = next(iter(left.items()))
        declared = Declared(resource, container)
        before = _comparable(self._declared(self.files))
        target = (resource.kind, resource.ids[-1])
        tries = 0
        for changes in self._possible_changes(declared, setting, value):
            tries += 1
            if tries > MAX_TRIES or time.monotonic() > self.deadline:
                break
            changed = self.files.with_changes(changes)
            after = _comparable(self._declared(changed))
            now = next((doc for key, doc in after if key == target), {})
            done = [part for part, wanted in left.items() if _lookup(_part(now, part[0]), part[1]) == wanted]
            expected = before
            for part in done:
                expected = [(key, _with(doc, *part, left[part]) if key == target else doc) for key, doc in expected]
            if (container, setting) in done and after == expected:
                self.files = changed
                return done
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
        steps = (*_IN_POD, _list_of(declared.resource.doc, declared.container), Named(declared.container)) if declared.container else ()
        if setting == IMAGE:
            yield from self._in_images(inside, declared.value(setting), value)
        # Where the folder sets it now, then where it says something else about the same container.
        for sets_it in (True, False):
            for path, document, member, doc in places:
                at = _part(doc, declared.container)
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

    def _in_images(self, paths: list[str], now: str, value: str) -> Iterator[dict[str, str]]:
        """The entries of `images` in Kustomize's own files, which give an image its name and its tag or digest."""
        old, new = split_image(now), split_image(value)
        for path in paths:
            if posixpath.basename(path) not in FILE_NAMES:
                continue
            for index, entry in enumerate(items(mapping(next(iter(_documents(self.files, path)), None)).get("images"))):
                entry = mapping(entry)
                if old[0] not in (text_of(entry.get("newName")), text_of(entry.get("name"))):
                    continue
                parts = {key: part for key, part, was in zip(("newName", "newTag", "digest"), new, old) if part and part != was}

                def edit(text: str, i: int = index, parts: dict[str, str] = parts) -> str:
                    for key, part in parts.items():
                        text = set_value(text, 0, ("images", i, key), part)
                    return text

                yield from self._edited(path, edit)

    def _in_json_patch(self, path: str, setting: tuple[str, ...], value: str) -> Iterator[dict[str, str]]:
        """A patch that is a list of operations on places like /spec/template/spec/containers/0/resources/limits/memory."""
        ending = "/" + "/".join(setting)
        for document, doc in enumerate(_documents(self.files, path)):
            for index, operation in enumerate(items(doc)):
                if text_of(mapping(operation).get("path")).endswith(ending) and "value" in operation:
                    yield from self._edited(path, lambda text, d=document, i=index: set_value(text, d, (i, "value"), value))

    def _new_patch(self, declared: Declared, setting: tuple[str, ...], value: str) -> Iterator[dict[str, str]]:
        kustomization = kustomization_file(self.files, self.folder) or ""
        if setting == IMAGE:  # Kustomize's own way, which also gives it to the other containers that run this image
            old, new = split_image(declared.value(setting)), split_image(value)
            parts = {key: part for key, part, was in zip(("newName", "newTag", "digest"), new, (old[0], "", "")) if part and part != was}
            yield from self._edited(kustomization, lambda text: add_entry(text, "images", {"name": old[0], **parts}))
        name = self._free_name(declared.resource.ids[-1][1], "size" if declared.container is None else "image" if setting == IMAGE else "resources")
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


def _check_names(target: Target) -> None:
    """An agent reports them, and they go into a file's name and the text of the pull request."""
    if not _K8S_NAME.fullmatch(target.name) or not _K8S_NAME.fullmatch(target.namespace):
        raise CannotChange("The name of this app or of its namespace isn't one that Kubernetes accepts.")


def _documents(files: RepositoryFiles, path: str) -> list[Any]:
    try:
        return load_documents(files.text(path) or "")
    except (ValueError, yaml.YAMLError):
        return []


def _pod(doc: Any) -> dict[str, Any]:
    return mapping(mapping(mapping(mapping(doc).get("spec")).get("template")).get("spec"))


def _container(doc: Any, name: str) -> Optional[dict[str, Any]]:
    """The container of this name. A pod's names are unique, those of the containers that run before the app included."""
    found = (c for key in _CONTAINER_LISTS for c in items(_pod(doc).get(key)))
    return next((c for c in found if isinstance(c, dict) and text_of(c.get("name")) == name), None)


def _list_of(doc: Any, container: str) -> str:
    return next((key for key in _CONTAINER_LISTS if any(mapping(c).get("name") == container for c in items(_pod(doc).get(key)))), "containers")


def _part(doc: Any, container: Optional[str]) -> Any:
    return doc if container is None else _container(doc, container)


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
    at = _part(doc, container)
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
        says = {"spec": {"template": {"spec": {_list_of(resource.doc, declared.container): [{"name": declared.container, **says}]}}}}
    doc = {"apiVersion": text_of(resource.doc.get("apiVersion")) or fallback, "kind": resource.kind, "metadata": metadata, **says}
    return yaml.safe_dump(doc, sort_keys=False, default_flow_style=False)
