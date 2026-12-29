"""What a Kustomize folder declares, as `kubectl kustomize` would print it, for the fields the GitOps page compares.

It follows bases and components in other folders of the repository, patches, namespace, name prefix and suffix, numbers of
copies and images, in the order Kustomize applies them. Only the resources that matter are kept: workloads, the autoscalers
that decide their number of copies, and storage claims, which a fix can make bigger (app.services.manifest_changes).

What can't be followed is named in `unread`: a base in another repository, a Helm chart, a missing file. Where it could
change an image, a name or a number of copies, the workloads concerned are left out, as comparing them would report
differences that don't exist. `tests/test_v5_item21_more_repositories.py` compares the result with the real program.

Everything here comes from an organization's own repository, so nothing is trusted: no network, no paths outside the
repository, no program is run, and the work is limited.
"""

from __future__ import annotations

import copy
import posixpath
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Optional

import yaml

from app.services.git_repository import RepositoryFiles
from app.services.manifest_yaml import load_documents

FILE_NAMES = ("kustomization.yaml", "kustomization.yml", "Kustomization")
WORKLOADS = ("Deployment", "StatefulSet", "DaemonSet")
AUTOSCALERS = ("HorizontalPodAutoscaler", "ScaledObject")
CLAIM = "PersistentVolumeClaim"
_KEPT = (*WORKLOADS, *AUTOSCALERS, CLAIM)
MAX_FOLDERS = 300
MAX_SECONDS = 10

_CONTAINER_LISTS = ("containers", "initContainers", "ephemeralContainers")
_OTHER_REPOSITORY = re.compile(r"://|^git@|^(?:www\.)?(?:github|gitlab|bitbucket)\.(?:com|org)/|[?]ref=")
# A pattern of a patch's target runs against names that come from the same repository. Python's regular expressions can
# take forever on some, so only simple ones run: no repeated groups, and few repetitions.
_REPEATED_GROUP = re.compile(r"\)\s*[*+?{]")
_REPETITION = re.compile(r"[*+{]")
_HARMLESS_TRANSFORMERS = {"LabelTransformer", "AnnotationsTransformer"}
# The fields whose value the page compares or finds a workload by.
_COMPARED_FIELD = re.compile(r"image|replicas|^metadata\.name")


@dataclass
class Resource:
    doc: dict[str, Any]
    # Every (namespace, name) it has had, the first one first: bases and patches refer to it by the old ones too.
    ids: list[tuple[str, str]] = field(default_factory=list)

    @property
    def kind(self) -> str:
        return text_of(self.doc.get("kind"))

    def remember_id(self) -> None:
        meta = mapping(self.doc.get("metadata"))
        now = (text_of(meta.get("namespace")) or "default", text_of(meta.get("name")))
        if now not in self.ids:
            self.ids.append(now)


def text_of(value: Any) -> str:
    """A text or a number as text. Anything else, for example a list built from aliases, as nothing."""
    return str(value).strip() if isinstance(value, (str, int, float)) and not isinstance(value, bool) else ""


def mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def items(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def resources_in(documents: Iterable[Any]) -> list[Resource]:
    """The workloads, autoscalers and storage claims among some YAML documents, also those in a `List`."""
    found = []
    for doc in documents:
        members = items(doc.get("items")) if isinstance(doc, dict) and text_of(doc.get("kind")).endswith("List") else [doc]
        for member in members:
            resource = Resource(member) if isinstance(member, dict) else None
            if resource and resource.kind in _KEPT and text_of(mapping(member.get("metadata")).get("name")):
                resource.remember_id()
                found.append(resource)
    return found


def kustomization_file(files: RepositoryFiles, folder: str) -> Optional[str]:
    return next((path for name in FILE_NAMES if (path := posixpath.join(folder, name)) in files.paths), None)


def render(files: RepositoryFiles, folder: str) -> tuple[list[Resource], list[str]]:
    """The resources the Kustomize folder declares, and what of it couldn't be read."""
    renderer = _Renderer(files)
    return renderer.build(folder, ()), list(dict.fromkeys(renderer.unread))


class _Renderer:
    def __init__(self, files: RepositoryFiles):
        self.files = files
        self.unread: list[str] = []
        self.folders = 0
        self.deadline = time.monotonic() + MAX_SECONDS

    def build(self, folder: str, inside: tuple[str, ...], into: Optional[list[Resource]] = None) -> list[Resource]:
        """What a folder declares. A component adds to and changes what its parent has so far (`into`)."""
        self.folders += 1
        if folder in inside or self.folders > MAX_FOLDERS or time.monotonic() > self.deadline:
            self.unread.append(f"{folder or '/'}: too many folders refer to each other")
            return into if into is not None else []
        path = kustomization_file(self.files, folder)
        spec = mapping(next(iter(self._documents(path)), None)) if path else {}
        if not spec:
            self.unread.append(f"{path or folder or '/'}: no readable kustomization")
            return into if into is not None else []

        found: list[Resource] = into if into is not None else []
        refs = [r for key in ("resources", "bases") for r in items(spec.get(key))]
        for target in self._inside_repository(refs, folder, path):
            if target in self.files.paths:
                found.extend(resources_in(self._documents(target)))
            else:
                found.extend(self.build(target, (*inside, folder)))
        for target in self._inside_repository(items(spec.get("components")), folder, path):
            found = self.build(target, (*inside, folder), found)
        for key in ("helmCharts", "helmChartInflationGenerator", "generators"):
            if spec.get(key):
                self.unread.append(f"{path}: {key}")
        return self._transform(found, spec, folder, path)

    def _documents(self, path: str) -> list[Any]:
        text = self.files.text(path)
        try:
            if text is not None:
                return load_documents(text)
        except (ValueError, yaml.YAMLError):
            pass
        self.unread.append(f"{path}: not readable as YAML, or too large")
        return []

    def _inside_repository(self, refs: Iterable[Any], folder: str, path: str) -> list[str]:
        """The files and folders some references mean. Those that are elsewhere, or missing, are named as unread."""
        targets = []
        for ref in refs:
            ref = text_of(ref)
            if _OTHER_REPOSITORY.search(ref):
                self.unread.append(f"{path}: {ref} is outside this repository")
                continue
            target = posixpath.normpath(posixpath.join(folder, ref)) if ref and not ref.startswith("/") else ".."
            target = "" if target == "." else target
            if target in self.files.paths or target in self.files.folders:
                targets.append(target)
            else:
                self.unread.append(f"{path}: {ref} doesn't exist in the repository")
        self.files.load(t if t in self.files.paths else kustomization_file(self.files, t) or "" for t in targets)
        return targets

    # The order of Kustomize's own transformers (kusttarget_configplugin.go).
    def _transform(self, found: list[Resource], spec: dict[str, Any], folder: str, path: str) -> list[Resource]:
        for entry in items(spec.get("patchesStrategicMerge")):
            found = self._merge_by_id(found, self._patch_documents(text_of(entry), folder, path))
        for entry in items(spec.get("patches")):
            found = self._patch(found, mapping(entry), folder, path)

        namespace = text_of(spec.get("namespace"))
        prefix, suffix = text_of(spec.get("namePrefix")), text_of(spec.get("nameSuffix"))
        labels = [mapping(spec.get("commonLabels")), *(mapping(mapping(p).get("pairs")) for p in items(spec.get("labels")))]
        annotations = mapping(spec.get("commonAnnotations"))
        for resource in found:
            meta = dict(mapping(resource.doc.get("metadata")))
            if namespace:
                meta["namespace"] = namespace
            meta["name"] = f"{prefix}{text_of(meta.get('name'))}{suffix}"
            meta["labels"] = {k: v for some in (mapping(meta.get("labels")), *labels) for k, v in some.items()}
            meta["annotations"] = {**mapping(meta.get("annotations")), **annotations}
            resource.doc = {**resource.doc, "metadata": meta}
            resource.remember_id()

        for entry in items(spec.get("patchesJson6902")):
            found = self._patch(found, mapping(entry), folder, path)
        for entry in items(spec.get("replicas")):
            self._set_copies(found, mapping(entry))
        for entry in items(spec.get("images")):
            for resource in found:
                resource.doc = _with_containers(resource.doc, lambda c, e=mapping(entry): _with_image(c, e))
        return self._without_unsure(found, spec, folder, path)

    def _patch(self, found: list[Resource], entry: dict[str, Any], folder: str, path: str) -> list[Resource]:
        documents = self._patch_documents(text_of(entry.get("path")) or text_of(entry.get("patch")), folder, path)
        target = mapping(entry.get("target"))
        operations = next((d for d in documents if isinstance(d, list)), None)
        if operations is None and not target:
            return self._merge_by_id(found, documents)
        chosen = self._chosen(found, target, path)
        if operations is None:
            for document in documents:
                found = _merged(found, chosen, document)
            return found
        for resource in chosen:
            try:
                resource.doc = _operated(resource.doc, operations)
            except (KeyError, IndexError, ValueError, TypeError):
                self.unread.append(f"{path}: a JSON patch doesn't fit {resource.kind} {resource.ids[-1][1]}")
                found = [r for r in found if r is not resource]
        return found

    def _patch_documents(self, ref: str, folder: str, path: str) -> list[Any]:
        """A patch: written in place, or in a file."""
        if "\n" not in ref and not ref.startswith(("{", "[")) and ": " not in ref:
            return [d for t in self._inside_repository([ref], folder, path) if t in self.files.paths for d in self._documents(t)]
        try:
            return load_documents(ref)
        except (ValueError, yaml.YAMLError):
            self.unread.append(f"{path}: a patch isn't readable as YAML")
            return []

    def _merge_by_id(self, found: list[Resource], documents: list[Any]) -> list[Resource]:
        """Applies patches that say themselves which resource they are for."""
        for patch in resources_in(documents):
            namespace, name = patch.ids[0]
            chosen = [r for r in found if r.kind == patch.kind and (namespace, name) in r.ids]
            found = _merged(found, chosen, patch.doc)
        return found

    def _chosen(self, found: list[Resource], target: dict[str, Any], path: str) -> list[Resource]:
        """The resources a patch's `target` selects."""
        checks: list[Callable[[Resource], bool]] = []
        for key, values in (
            ("kind", lambda r: [r.kind]),
            ("name", lambda r: [r.ids[0][1], r.ids[-1][1]]),
            ("namespace", lambda r: [r.ids[0][0], r.ids[-1][0]]),
        ):
            pattern = text_of(target.get(key))
            if not pattern:
                continue
            matches = _simple_pattern(pattern)
            if matches is None:
                self.unread.append(f"{path}: a patch for {key} {pattern}")
                return []
            checks.append(lambda r, m=matches, v=values: any(m(value) for value in v(r)))
        for key, where in (("labelSelector", "labels"), ("annotationSelector", "annotations")):
            for part in filter(None, (p.strip() for p in text_of(target.get(key)).split(","))):
                match = re.fullmatch(r"([^\s=!()]+)\s*(?:(==?|!=)\s*([^\s=!()]*))?", part)
                if not match:
                    self.unread.append(f"{path}: a patch for {key} {part}")
                    return []
                checks.append(lambda r, m=match, w=where: _selected(mapping(mapping(r.doc.get("metadata")).get(w)), *m.groups()))
        return [r for r in found if all(check(r) for check in checks)]

    def _set_copies(self, found: list[Resource], entry: dict[str, Any]) -> None:
        name, copies = text_of(entry.get("name")), entry.get("count")
        for resource in found:
            if resource.kind in ("Deployment", "StatefulSet") and copies is not None and name in [n for _, n in resource.ids]:
                resource.doc = {**resource.doc, "spec": {**mapping(resource.doc.get("spec")), "replicas": copies}}

    def _without_unsure(self, found: list[Resource], spec: dict[str, Any], folder: str, path: str) -> list[Resource]:
        """Leaves everything out when a field that isn't followed could change what is compared."""
        unsure = ""
        for entry in items(spec.get("transformers")):
            kinds = {text_of(mapping(d).get("kind")) for d in self._patch_documents(text_of(entry), folder, path)}
            if not kinds or kinds - _HARMLESS_TRANSFORMERS:
                unsure = "transformers"
        for entry in map(mapping, items(spec.get("replacements"))):
            ref = text_of(entry.get("path"))
            for replacement in map(mapping, self._patch_documents(ref, folder, path) if ref else [entry]):
                paths = [text_of(p) for t in items(replacement.get("targets")) for p in items(mapping(t).get("fieldPaths"))]
                if any(_COMPARED_FIELD.search(p) for p in paths):
                    unsure = "replacements"
        if not unsure:
            return found
        self.unread.append(f"{path}: {unsure}")
        return []


def _simple_pattern(pattern: str) -> Optional[Callable[[str], bool]]:
    if _REPEATED_GROUP.search(pattern) or len(_REPETITION.findall(pattern)) > 3 or len(pattern) > 200:
        return None
    try:
        compiled = re.compile(f"^(?:{pattern})$")
    except re.error:
        return None
    return lambda value: compiled.match(value[:253]) is not None


def _selected(pairs: dict[str, Any], key: str, operator: Optional[str], value: Optional[str]) -> bool:
    if operator is None:
        return key in pairs
    return (key in pairs and text_of(pairs[key]) == value) != (operator == "!=")


def _merged(found: list[Resource], chosen: list[Resource], patch: Any) -> list[Resource]:
    if not isinstance(patch, dict):
        return found
    if patch.get("$patch") == "delete":
        return [r for r in found if not any(r is c for c in chosen)]
    for resource in chosen:
        meta = mapping(resource.doc.get("metadata"))
        merged = _strategic(resource.doc, patch)
        # A patch can't rename what it changes, unless it is told to.
        merged["kind"] = resource.doc.get("kind")
        named = {key: meta[key] for key in ("name", "namespace") if key in meta}
        merged["metadata"] = {**{k: v for k, v in mapping(merged.get("metadata")).items() if k != "namespace"}, **named}
        resource.doc = merged
    return found


def _strategic(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    """A strategic merge patch. Lists other than those of containers are replaced: what is in them isn't compared."""
    if patch.get("$patch") == "replace":
        return {k: v for k, v in patch.items() if k != "$patch"}
    merged = dict(base)
    for key, value in patch.items():
        old = merged.get(key)
        if value is None or (isinstance(value, dict) and value.get("$patch") == "delete"):
            merged.pop(key, None)
        elif isinstance(value, dict):
            merged[key] = _strategic(mapping(old), value)
        elif key in _CONTAINER_LISTS and isinstance(value, list) and isinstance(old, list):
            merged[key] = _merged_containers(old, value)
        else:
            merged[key] = value
    return merged


def _merged_containers(old: list[Any], new: list[Any]) -> list[Any]:
    changes = {text_of(c.get("name")): c for c in new if isinstance(c, dict)}
    if any(c.get("$patch") == "replace" for c in changes.values()):
        return [c for c in changes.values() if c.get("$patch") != "replace"]
    known = {text_of(mapping(c).get("name")): mapping(c) for c in old}
    # Kustomize puts the containers a patch names first, in the patch's order.
    changed = [_strategic(known[n], c) if n in known else c for n, c in changes.items() if c.get("$patch") != "delete"]
    return changed + [c for c in old if text_of(mapping(c).get("name")) not in changes]


def _operated(doc: dict[str, Any], operations: list[Any]) -> dict[str, Any]:
    """A JSON patch (RFC 6902). Raises when one of its paths doesn't exist, as Kustomize does."""
    doc = copy.deepcopy(doc)
    for operation in operations:
        op, path = operation["op"], _pointer(operation["path"])
        if op in ("move", "copy"):
            parent, key = _parent(doc, _pointer(operation["from"]))
            value = copy.deepcopy(parent[key])
            if op == "move":
                del parent[key]
            op = "add"
        else:
            value = operation.get("value")
        parent, key = _parent(doc, path)
        if op == "add" and isinstance(parent, list):
            parent.insert(len(parent) if key == "-" else key, value)
        elif op == "add":
            parent[key] = value
        elif op == "replace":
            if not isinstance(parent, list) and key not in parent:
                raise KeyError(key)
            parent[key] = value
        elif op == "remove":
            del parent[key]
        elif op != "test" or parent[key] != value:
            raise ValueError(op)
    return doc


def _pointer(path: Any) -> list[str]:
    if not isinstance(path, str) or not path.startswith("/"):
        raise ValueError("not a JSON pointer")
    return [part.replace("~1", "/").replace("~0", "~") for part in path[1:].split("/")]


def _parent(doc: Any, path: list[str]) -> tuple[Any, Any]:
    for index, part in enumerate(path):
        key = int(part) if isinstance(doc, list) and part != "-" else part
        if isinstance(key, int) and key < 0:
            raise IndexError(key)
        if index == len(path) - 1:
            return doc, key
        doc = doc[key]
    raise ValueError("an empty path")


def _with_containers(doc: dict[str, Any], change: Callable[[dict[str, Any]], dict[str, Any]]) -> dict[str, Any]:
    spec = mapping(doc.get("spec"))
    template = mapping(spec.get("template"))
    pod = mapping(template.get("spec"))
    changed = {
        key: [change(c) if isinstance(c, dict) else c for c in pod[key]] for key in _CONTAINER_LISTS if isinstance(pod.get(key), list)
    }
    if not changed:
        return doc
    return {**doc, "spec": {**spec, "template": {**template, "spec": {**pod, **changed}}}}


def split_image(image: str) -> tuple[str, str, str]:
    """An image's name, tag and digest."""
    rest, _, digest = image.partition("@")
    slash = rest.rfind("/")
    colon = rest.find(":", slash + 1)
    return (rest, "", digest) if colon < 0 else (rest[:colon], rest[colon + 1 :], digest)


def _with_image(container: dict[str, Any], entry: dict[str, Any]) -> dict[str, Any]:
    """The container with the image an entry of `images` gives it."""
    name, tag, digest = split_image(text_of(container.get("image")))
    if not name or name != text_of(entry.get("name")):
        return container
    name = text_of(entry.get("newName")) or name
    new_tag, new_digest = text_of(entry.get("newTag")), text_of(entry.get("digest"))
    if new_tag or new_digest:
        tag, digest = new_tag, new_digest
    elif entry.get("tagSuffix"):
        tag, digest = f"{tag}{text_of(entry['tagSuffix'])}", ""
    return {**container, "image": name + (f":{tag}" if tag else "") + (f"@{digest}" if digest else "")}
