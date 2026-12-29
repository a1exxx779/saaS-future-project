"""Changes one value of a workload that a Helm chart in Git makes (v5 roadmap item 11, part C).

A chart gives no place for "the memory limit of web": the value is somewhere in values.yaml, in Chart.yaml or in a
template, under a name that the chart's author chose. So each value that could be the one is changed in a copy, and the
chart is rendered again. A change is taken only when everything the chart makes stays as it was, except the value that
was asked for. An image takes its version along in labels, as the release that is undone did.

With one values file of the chart connected, such as values-prod.yaml, only that file is changed: the chart's own values
may be used by other environments too.
"""

from __future__ import annotations

import copy
import posixpath
import re
import time
from dataclasses import dataclass
from typing import Any, Iterator, Optional

from app.services.git_repository import RepositoryFiles
from app.services.go_template import text_from
from app.services.helm_chart import CHART, VALUES, ChartUnreadable, HelmChart, Part, Rendered, chart_at
from app.services.kustomize_render import Resource, kustomization_file, mapping, split_image, text_of
from app.services.manifest_changes import (
    IMAGE,
    MAX_TRIES,
    CannotChange,
    Change,
    Declared,
    ManifestFolder,
    Target,
    _check_names,
    _lookup,
    _part,
    _with,
)
from app.services.manifest_edit import CannotEdit, set_value

MAX_PLACES = 5000  # values of a chart that are looked at
_IMAGE_KEYS = ("tag", "image", "version", "digest", "repository")
_SIZE_KEYS = ("size", "storage", "capacity")

Way = tuple[dict[str, str], str]  # the changed files, and what the reviewer should know about this way
Edit = tuple[str, tuple, str]  # a file, a place in it, and what it says then
_THIS_FILE = "\0"  # in a note: the file that is changed


@dataclass(frozen=True)
class _File:
    """One of the files that give the chart its values."""

    path: str
    prefix: tuple[str, ...]  # where its values are among those of the whole chart
    values: dict[str, Any]
    ours: bool  # whether changing it only changes this chart


def folder_for_changes(files: RepositoryFiles, folder: str) -> ManifestFolder:
    """The connected folder, as what it is: a chart, a Kustomize folder or plain manifests."""
    chart = chart_at(files, folder) if not kustomization_file(files, folder) else None
    return ChartFolder(files, *chart) if chart else ManifestFolder(files, folder)


class ChartFolder(ManifestFolder):
    def __init__(self, files: RepositoryFiles, folder: str, values_file: Optional[str] = None):
        super().__init__(files, folder)
        self.values_file = values_file
        self.release = self.namespace = ""
        self.note = ""
        try:
            self.chart = HelmChart(files, folder, values_file)
        except ChartUnreadable as exc:
            raise CannotChange(str(exc), declared=None) from exc

    # ------------------------------------------------------------------------------------------------ what it declares

    def find(self, target: Target) -> Declared:
        """The target among what the chart makes, under the name of the release that makes it."""
        _check_names(target)
        if not self.release or self.namespace != target.namespace:
            self._find_release(target)
        return super().find(target)

    def _find_release(self, target: Target) -> None:
        likely = [*self.chart.releases_with(target.kind, target.namespace, target.name), target.name, self.chart.default_release()]
        first: Optional[Rendered] = None
        for release in dict.fromkeys(likely):
            out = self.chart.render(release, target.namespace)
            first = first or out
            if any((r.kind, r.ids[-1]) == (target.kind, (target.namespace, target.name)) for r in out.resources()):
                first = out
                self.release, self.namespace = release, target.namespace
                break
        problems = first.problems() if first else []
        if first and first.unread:
            raise CannotChange(
                f"ZELQORA can't follow all of the chart in \"{self.folder or '/'}\", so it can't tell what a change would do. {problems[0]}.",
                declared=bool(self.release) or None,
            )
        if not self.release:
            more = f" {problems[0]}." if problems else ""
            raise CannotChange(f"The chart in \"{self.folder or '/'}\" doesn't make {target.kind} {target.name}.{more}", declared=False)

    def _declared(self, files: RepositoryFiles) -> list[Resource]:
        return self.chart.render(self.release, self.namespace).resources()

    # ------------------------------------------------------------------------------------------------ changing it

    def _changed(self, resource: Resource, wanted: dict[tuple[Optional[str], tuple[str, ...]], str]) -> Change:
        self.note = ""
        change = super()._changed(resource, wanted)
        change.note = self.note
        return change

    def _change_one(self, resource: Resource, left: dict[tuple[Optional[str], tuple[str, ...]], str]) -> list[tuple]:
        (container, setting), value = next(iter(left.items()))
        target = (resource.kind, *resource.ids[-1])
        before = self.chart.render(self.release, self.namespace)
        now = next((r for r in before.resources() if (r.kind, *r.ids[-1]) == target), resource)
        shared: list[str] = []
        for tries, (changes, note) in enumerate(self._ways(Declared(now, container), setting, value, before)):
            if tries >= MAX_TRIES or time.monotonic() > self.deadline:
                break
            files = self.files.with_changes(changes)
            try:
                chart = HelmChart(files, self.folder, self.values_file, read_before=self.chart)
            except ChartUnreadable:
                continue
            after = chart.render(self.release, self.namespace)
            new = next((r for r in after.resources() if (r.kind, *r.ids[-1]) == target), None)
            done = [part for part, wanted in left.items() if new and _lookup(_part(new.doc, part[0]), part[1]) == wanted]
            if (container, setting) not in done:
                continue
            others = self._others_changed(before, after, target, now.doc, {part: left[part] for part in done})
            if not others:
                self.files, self.chart, self.note = files, chart, note or self.note
                return done
            shared = shared or others
        if shared:
            raise CannotChange(
                f"In this chart, that value also changes {_listed(shared)}. ZELQORA only changes {target[0]} {target[2]}, so make the change yourself."
            )
        raise CannotChange(
            f"ZELQORA found no value in the chart in \"{self.folder or '/'}\" that it can safely change for this. Make the change yourself."
        )

    def _others_changed(
        self, before: Rendered, after: Rendered, target: tuple[str, str, str], doc: dict[str, Any], done: dict[tuple, str]
    ) -> list[str]:
        """What the chart makes that is different now, besides the values that are done."""
        if after.unread or len(before.documents) != len(after.documents):
            return ["what else the chart makes"]
        expected, swaps = doc, []
        for (container, setting), value in done.items():
            if setting == IMAGE:
                old, new = split_image(_lookup(_part(doc, container), IMAGE)), split_image(value)
                swaps += [(was, becomes) for was, becomes in zip(old[1:], new[1:]) if was and was != becomes]
            expected = _with(expected, container, setting, value)
        others = []
        for (_, was), (_, now) in zip(before.documents, after.documents):
            if was is now:
                continue
            is_target = was is doc
            if not _same_but_marks(expected if is_target else was, now, swaps, is_target):
                name = f"{text_of(was.get('kind'))} {text_of(mapping(was.get('metadata')).get('name'))}"
                others.append(f"more of {name}" if is_target else name)
        return others

    # ------------------------------------------------------------------------------------------------ the ways to do it

    def _ways(self, declared: Declared, setting: tuple[str, ...], value: str, before: Rendered) -> Iterator[Way]:
        now = declared.value(setting)
        files = list(self._files(self.chart.top))
        out_of_reach = [*before.missing, *([("global",)] if before.missing else [])]
        name = f"{declared.resource.ids[-1][1]} {declared.container or ''}".lower()

        found: list[tuple[tuple, Optional[_File], list[Edit], str]] = []
        for index, file in enumerate(files):
            places = list(_leaves(file.values))[:MAX_PLACES]
            for path, leaf in places:
                piece = _piece(text_from(leaf), now, value) if now and leaf not in (None, "") and not isinstance(leaf, bool) else None
                if piece:
                    fits = _fits(path, setting)
                    order = (not fits, index, text_from(leaf) != now, -_about(path, name))
                    found.append((order, file, [(file.path, path, piece)], ""))
            if not now:
                for path in _where_resources_go(file.values):
                    found.append(((False, index, False, -_about(path, name)), file, [(file.path, (*path, *setting[1:]), value)], ""))
            if setting == IMAGE:
                found += [((False, index, 2, 0), file, edits, "") for edits in _image_in_parts(file, now, value)]
                for path, tag in _unset_tags(file.values, now, value):
                    note = (
                        f"The chart takes the image's tag from its `appVersion`. This pull request sets the tag itself, in `{_THIS_FILE}`. "
                        "Empty it again with your next release: until then, a newer `appVersion` doesn't reach this app."
                    )
                    found.append(((True, -1, 0, -_about(path, name)), file, [(file.path, path, tag)], note))
        if setting == IMAGE and not self.values_file:
            for part in self._parts(self.chart.top):
                piece = _piece(part.about["AppVersion"], now, value) if part.about["AppVersion"] else None
                if piece and self._is_ours(part):
                    found.append(((False, len(files), 3, 0), None, [(posixpath.join(part.folder, CHART), ("appVersion",), piece)], ""))

        done: list[list[Edit]] = []
        for _, file, edits, note in sorted(found, key=lambda way: way[0]):
            if file and any((*file.prefix, *edits[0][1])[: len(p)] == p for p in out_of_reach):
                continue  # it also reaches a chart that isn't in the repository
            # The values of one chart are there twice when it is used under two names.
            if edits not in done and (file is None or (file.ours and (not self.values_file or file.path == self.values_file))):
                done.append(edits)
                yield from self._edited_all(edits, note)
            if file:
                yield from self._added(file, files, edits, note, setting)
        if not self.values_file:
            yield from self._in_templates(setting, now, value)

    def _edited_all(self, edits: list[Edit], note: str) -> Iterator[Way]:
        changes: dict[str, str] = {}
        try:
            for path, place, text in edits:
                if "\ufffd" in path:  # its real name isn't UTF-8, so it can't be written back under it
                    return
                changes[path] = set_value(changes.get(path, self.files.text(path) or ""), 0, place, text)
        except CannotEdit:
            return
        yield changes, note.replace(_THIS_FILE, edits[0][0])

    def _added(self, file: _File, files: list[_File], edits: list[Edit], note: str, setting: tuple[str, ...]) -> Iterator[Way]:
        """The same values, set in the file that wins over this one: that of the environment, or of the chart around it."""
        adder = files[0]
        if file.path == adder.path or not all(isinstance(step, str) for _, place, _ in edits for step in place):
            return
        if setting == IMAGE and not note:
            others = "other environments may use too" if self.values_file else "is part of another chart"
            note = (
                f"The image is set in `{file.path}`, which {others}, so this pull request sets it in `{_THIS_FILE}`. "
                f"Remove that again with your next release: until then, a newer image in `{file.path}` doesn't reach this app."
            )
        yield from self._edited_all([(adder.path, (*file.prefix, *place), text) for _, place, text in edits], note)

    def _files(self, part: Part) -> Iterator[_File]:
        """The files with values, the one that wins over the others first."""
        if part is self.chart.top and self.values_file:
            yield _File(self.values_file, (), self.chart.given, True)
        path = posixpath.join(part.folder, VALUES)
        if path in self.files.paths:
            yield _File(path, part.prefix, part.values, self._is_ours(part))
        for sub in part.parts:
            yield from self._files(sub)

    def _parts(self, part: Part) -> Iterator[Part]:
        yield part
        for sub in part.parts:
            yield from self._parts(sub)

    def _is_ours(self, part: Part) -> bool:
        return part is self.chart.top or not self.folder or part.folder.startswith(f"{self.folder}/")

    def _in_templates(self, setting: tuple[str, ...], now: str, value: str) -> Iterator[Way]:
        """A value that a template says itself, without asking for one of the chart's."""
        if not now:
            return
        key = re.compile(rf"\s*(?:-\s+)?['\"]?{re.escape(setting[-1])}['\"]?:\s")
        pieces = [(now, value)]
        if setting == IMAGE:
            old, new = split_image(now), split_image(value)
            pieces += [(sign + was, sign + becomes) for sign, was, becomes in zip(":@", old[1:], new[1:]) if was and becomes and was != becomes]
        for part in self._parts(self.chart.top):
            for path in part.templates if self._is_ours(part) else ():
                text = self.files.text(path) or ""
                lines = text.split("\n")
                for index, line in enumerate(lines):
                    match = key.match(line)
                    for was, becomes in pieces if match else ():
                        # Only the whole piece: not the 1.9 in 1.99.
                        at = [m.start() for m in re.finditer(rf"{re.escape(was)}(?![\w.-])", line)]
                        if len(at) == 1 and at[0] >= match.end() - 1:  # type: ignore[union-attr]
                            changed = f"{line[: at[0]]}{becomes}{line[at[0] + len(was) :]}"
                            yield {path: "\n".join([*lines[:index], changed, *lines[index + 1 :]])}, ""


# ----------------------------------------------------------------------------------------------------- looking for places


def _leaves(values: Any, path: tuple = ()) -> Iterator[tuple[tuple, Any]]:
    if isinstance(values, dict):
        for key, value in values.items():
            yield from _leaves(value, (*path, key))
    elif isinstance(values, list):
        for index, value in enumerate(values):
            yield from _leaves(value, (*path, index))
    else:
        yield path, values


def _mappings(values: Any, path: tuple = ()) -> Iterator[tuple[tuple, dict[str, Any]]]:
    if isinstance(values, dict):
        yield path, values
    for key, value in values.items() if isinstance(values, dict) else enumerate(values) if isinstance(values, list) else ():
        yield from _mappings(value, (*path, key))


def _fits(path: tuple, setting: tuple[str, ...]) -> bool:
    """Whether a value's name says that it is this setting."""
    keys = [str(key).lower() for key in path if isinstance(key, str)]
    last = keys[-1] if keys else ""
    if setting == IMAGE:
        return last.endswith(_IMAGE_KEYS)
    if setting[0] == "spec":  # the size of a volume
        return last.endswith(_SIZE_KEYS)
    return setting[-1] in last and any(setting[-2] in key or setting[-2][:-1] in key for key in keys)


def _about(path: tuple, name: str) -> int:
    """How much of the workload's and the container's name is in the way to a value."""
    return sum(1 for key in path if isinstance(key, str) and len(key) > 2 and key.lower() in name)


def _where_resources_go(values: dict[str, Any]) -> list[tuple]:
    """Where a chart may take CPU and memory from when nothing is set: what it calls resources, or beside an image."""
    places = [()]
    for path, mapped in _mappings(values):
        places += [(*path, key) for key, value in mapped.items() if str(key).lower().endswith("resources") and (value is None or isinstance(value, dict))]
        places += [(*path, "resources")] if "image" in mapped and "resources" not in mapped else []
    return [p for p in dict.fromkeys([*places, ("resources",)]) if p][: 2 * MAX_TRIES]


def _unset_tags(values: dict[str, Any], now: str, value: str) -> Iterator[tuple[tuple, str]]:
    """The empty tags beside the image's name: the chart then takes its appVersion."""
    (name, _, _), (new_name, tag, digest) = split_image(now), split_image(value)
    for path, mapped in _mappings(values):
        beside = [text_from(v) for k, v in mapped.items() if isinstance(v, str) and str(k).lower() in ("repository", "name", "image")]
        if name == new_name and tag and not digest and not mapped.get("tag") and any(b and name.endswith(b) for b in beside):
            yield (*path, "tag"), tag


def _image_in_parts(file: _File, now: str, value: str) -> Iterator[list[Edit]]:
    """An image whose name, tag and digest are values of their own, when more than one of them changes."""
    parts = {was: becomes for was, becomes in zip(split_image(now), split_image(value)) if was != becomes}
    if len(parts) < 2 or not all(parts) or not all(parts.values()):
        return
    for path, mapped in _mappings(file.values):
        keys = {text_from(v): k for k, v in mapped.items() if isinstance(v, (str, float))}
        if all(was in keys for was in parts):
            yield [(file.path, (*path, keys[was]), becomes) for was, becomes in parts.items()]


def _piece(leaf: str, now: str, value: str) -> Optional[str]:
    """What a value has to become, when the chart makes `now` from it by putting something before or after it: from the tag
    1.99, shop/web:v1.99-alpine."""
    at = now.find(leaf)
    while at >= 0:
        before, after = now[:at], now[at + len(leaf) :]
        begins = not before or before[-1] in ":/@-" or bool(re.search(r"[:@-]v$", before))
        ends = not after or after[0] in ":@-/" or (now[0].isdigit() and after.isalpha())
        if begins and ends and value.startswith(before) and value.endswith(after) and len(value) > len(before) + len(after):
            piece = value[len(before) : len(value) - len(after)]
            return piece if piece != leaf else None
        at = now.find(leaf, at + 1)
    return None


# ----------------------------------------------------------------------------------------------------- comparing


def _same_but_marks(expected: dict[str, Any], now: dict[str, Any], swaps: list[tuple[str, str]], is_target: bool) -> bool:
    """Whether two resources are the same, or differ only in labels and annotations that name the image's version. A
    selector isn't one of those: Kubernetes doesn't let it change."""
    if expected == now:
        return True
    expected = copy.deepcopy(expected)
    for marks, new in zip(_marks(expected), _marks(now)):
        for key in marks.keys() & new.keys():
            was, becomes = text_of(marks[key]), text_of(new[key])
            # A checksum of the values, or of a file that names the version, makes the same pods start anew, which they do anyway.
            if any(was.replace(old, instead) == becomes for old, instead in swaps) or (is_target and str(key).startswith("checksum/")):
                marks[key] = new[key]
    return expected == now


def _marks(doc: dict[str, Any]) -> list[dict[str, Any]]:
    """The labels and annotations of a resource, of its pods, and of the jobs it starts."""
    found = []
    job = mapping(mapping(doc.get("spec")).get("jobTemplate"))
    for holder in (doc, mapping(mapping(doc.get("spec")).get("template")), job, mapping(mapping(job.get("spec")).get("template"))):
        meta = mapping(holder.get("metadata"))
        found += [mapping(meta.get("labels")), mapping(meta.get("annotations"))]
    return found


def _listed(names: list[str]) -> str:
    names = list(dict.fromkeys(names))
    shown = names[:3] if len(names) < 4 else [*names[:2], f"{len(names) - 2} others"]
    return shown[0] if len(shown) == 1 else f"{', '.join(shown[:-1])} and {shown[-1]}"

