"""Changes one value in a YAML file and leaves everything else as it was written: comments, order, quotes, line endings.

The YAML parser says where each value is in the text, and only that piece of the text is replaced, or lines are added
after what is there. The result is then read back: when it says anything but what the file said before with that one
value changed, the edit is refused. So a file that is written in a way not foreseen here is never changed wrongly.
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from typing import Any, Callable, Optional, Union

import yaml

from app.services.manifest_yaml import _LOADER, load_documents

DEFAULT_INDENT = 2


class CannotEdit(ValueError):
    """The file is written in a way that can't be changed safely."""


@dataclass(frozen=True)
class Named:
    """In a path: the entry of a list with this `name`, as Kubernetes finds a container."""

    name: str


Step = Union[str, int, Named]


def set_value(text: str, document: int, path: tuple[Step, ...], value: str) -> str:
    """The text with `value` at `path` of its nth document. Mappings that are missing on the way are added."""

    def expected(doc: Any) -> None:
        for step, after in zip(path, path[1:]):
            if isinstance(step, str) and isinstance(after, str) and doc.get(step) is None:
                doc[step] = {}
            doc = doc[_index(doc, step)]
        doc[_index(doc, path[-1])] = value

    return _checked(text, document, expected, lambda t, root: _with_value(t, root, path, value))


def add_entry(text: str, key: str, entry: dict[str, str]) -> str:
    """The text with `entry` added at the end of the list `key` of its first document, a list that may not exist yet."""

    def expected(doc: Any) -> None:
        doc[key] = [*(doc.get(key) or []), entry]

    return _checked(text, 0, expected, lambda t, root: _with_entry(t, root, key, entry))


def _checked(text: str, document: int, change: Callable[[Any], None], edit: Callable[[str, yaml.Node], str]) -> str:
    if "\ufffd" in text:
        raise CannotEdit("it isn't UTF-8 text")
    # A byte order mark isn't counted in the positions of the parser.
    mark, body = ("\ufeff", text[1:]) if text.startswith("\ufeff") else ("", text)
    try:
        before = load_documents(body)
        root = list(yaml.compose_all(body, Loader=_LOADER))[document]
        if _shares_nodes(root):
            raise CannotEdit("it uses YAML anchors")
        wanted = copy.deepcopy(before)
        change(wanted[document])
        edited = edit(body, root)
        if load_documents(edited) != wanted:
            raise CannotEdit("it is written in a way that ZELQORA can't change safely")
    except (yaml.YAMLError, KeyError, IndexError, TypeError, AttributeError) as exc:
        raise CannotEdit("it is written in a way that ZELQORA can't change safely") from exc
    return mark + edited


def _index(doc: Any, step: Step) -> Union[str, int]:
    if not isinstance(step, Named):
        return step
    return next(i for i, entry in enumerate(doc) if isinstance(entry, dict) and entry.get("name") == step.name)


def _shares_nodes(root: yaml.Node) -> bool:
    """Whether an alias (`*name`) repeats part of the document: one change would then be made in several places."""
    seen, left = set(), [root]
    while left:
        node = left.pop()
        if id(node) in seen:
            return True
        seen.add(id(node))
        if isinstance(node, yaml.MappingNode):
            left += [part for pair in node.value for part in pair]
        elif isinstance(node, yaml.SequenceNode):
            left += node.value
    return False


def _pair(node: yaml.Node, key: str) -> Optional[tuple[yaml.Node, yaml.Node]]:
    if not isinstance(node, yaml.MappingNode):
        raise CannotEdit("it is written in a way that ZELQORA can't change safely")
    return next((pair for pair in node.value if isinstance(pair[0], yaml.ScalarNode) and pair[0].value == key), None)


def _entry(node: yaml.Node, step: Union[int, Named]) -> yaml.Node:
    if isinstance(step, int):
        return node.value[step]
    for entry in node.value:
        name = _pair(entry, "name") if isinstance(entry, yaml.MappingNode) else None
        if name and name[1].value == step.name:
            return entry
    raise IndexError(step.name)


def _is_nothing(node: yaml.Node) -> bool:
    """`key:` with nothing after it, or an empty mapping or list."""
    if isinstance(node, yaml.ScalarNode):
        return node.tag == "tag:yaml.org,2002:null"
    return not node.value


def _with_value(text: str, root: yaml.Node, path: tuple[Step, ...], value: str) -> str:
    node, indent = root, DEFAULT_INDENT
    for depth, step in enumerate(path):
        if not isinstance(step, str):
            node = _entry(node, step)
            continue
        pair = _pair(node, step)
        missing = [s for s in path[depth:] if isinstance(s, str)]
        if pair is None:
            return _add_to_mapping(text, node, missing, value, indent)
        key, found = pair
        if depth == len(path) - 1:
            return _replace_scalar(text, found, value)
        if _is_nothing(found):
            return _fill(text, node, key, found, _nested(missing[1:], value, indent), f"{{{_inline(missing[1:], value)}}}", indent)
        if _is_block(node) and _is_block(found) and isinstance(found, yaml.MappingNode):
            indent = max(1, found.start_mark.column - key.start_mark.column)
        node = found
    raise CannotEdit("it is written in a way that ZELQORA can't change safely")


def _written(value: str) -> str:
    """A text as YAML: in quotes where it would be read as a number, a date or a truth value. An image's tag can be 1.10,
    or a commit such as 12e4567, which some readers take for a number and others don't."""
    for number in (float, lambda v: int(v, 0)):
        try:
            number(value)
            return json.dumps(value)
        except ValueError:
            pass
    return value if yaml.load(value, Loader=_LOADER) == value else json.dumps(value)


def _replace_scalar(text: str, node: yaml.Node, value: str) -> str:
    start, end = node.start_mark.index, node.end_mark.index
    quote = node.style if isinstance(node, yaml.ScalarNode) and node.style in ("'", '"') else ""
    # Anything else at that place, such as an anchor or a tag, is not simply replaced.
    if not isinstance(node, yaml.ScalarNode) or text[start:end] != f"{quote}{node.value}{quote}" or start == end:
        raise CannotEdit("it is written in a way that ZELQORA can't change safely")
    return f"{text[:start]}{f'{quote}{value}{quote}' if quote else _written(value)}{text[end:]}"


def _is_block(node: yaml.Node) -> bool:
    return not getattr(node, "flow_style", None)


def _nested(keys: list[str], value: str, indent: int) -> list[str]:
    """`a: b: value` as the lines of nested mappings."""
    return [f"{' ' * indent * i}{key}:{f' {_written(value)}' if i == len(keys) - 1 else ''}" for i, key in enumerate(keys)]


def _inline(keys: list[str], value: str) -> str:
    return f"{keys[0]}: {_written(value)}" if len(keys) == 1 else f"{keys[0]}: {{{_inline(keys[1:], value)}}}"


def _add_to_mapping(text: str, node: yaml.Node, keys: list[str], value: str, indent: int) -> str:
    if not isinstance(node, yaml.MappingNode) or not node.value:
        raise CannotEdit("it is written in a way that ZELQORA can't change safely")
    if _is_block(node):
        return _add_lines(text, node, node.value[0][0].start_mark.column, _nested(keys, value, indent))
    end = node.value[-1][1].end_mark.index
    return f"{text[:end]}, {_inline(keys, value)}{text[end:]}"


def _fill(text: str, parent: yaml.Node, key: yaml.Node, empty: yaml.Node, lines: list[str], inline: str, indent: int) -> str:
    """Puts something where `key:` has nothing."""
    colon = text.index(":", key.end_mark.index) + 1
    end = max(colon, empty.end_mark.index if text[empty.start_mark.index : empty.end_mark.index].strip() else colon)
    if not _is_block(parent):
        return f"{text[:colon]} {inline}{text[end:]}"
    margin = _line_break(text) + " " * (key.start_mark.column + indent)
    return text[:colon] + "".join(margin + line for line in lines) + text[end:]


def _line_break(text: str) -> str:
    return "\r\n" if "\r\n" in text else "\n"


def _end(node: yaml.Node) -> yaml.Mark:
    """Where the last thing written in a node ends. A block itself ends only where the next thing begins."""
    while isinstance(node, (yaml.MappingNode, yaml.SequenceNode)) and _is_block(node) and node.value:
        last = node.value[-1]
        node = last[1] if isinstance(node, yaml.MappingNode) else last
    return node.end_mark


def _add_lines(text: str, after: yaml.Node, column: int, lines: list[str]) -> str:
    """Adds lines after the last line of a block, before anything that follows it."""
    end, line_break = _end(after), _line_break(text)
    at = end.index
    if end.column > 0:  # a block of text (`|`) ends at the start of the next line already
        next_line = text.find("\n", at)
        if next_line < 0:
            text, at = text + line_break, len(text + line_break)
        else:
            at = next_line + 1
    return text[:at] + "".join(f"{' ' * column}{line}{line_break}" for line in lines) + text[at:]


def _with_entry(text: str, root: yaml.Node, key: str, entry: dict[str, str]) -> str:
    lines = [f"{'- ' if i == 0 else '  '}{k}: {_written(v)}" for i, (k, v) in enumerate(entry.items())]
    if not isinstance(root, yaml.MappingNode) or not _is_block(root) or not root.value:
        raise CannotEdit("it is written in a way that ZELQORA can't change safely")
    margin = root.value[0][0].start_mark.column
    # Lists are written with or without an indent: as the file's other lists are.
    others = [v for _, v in root.value if isinstance(v, yaml.SequenceNode) and _is_block(v) and v.value]
    indent = others[0].start_mark.column - margin if others else DEFAULT_INDENT
    pair = _pair(root, key)
    if pair is None:
        return _add_lines(text, root, margin, [f"{key}:", *(" " * indent + line for line in lines)])
    if _is_nothing(pair[1]):
        return _fill(text, root, pair[0], pair[1], lines, "", indent)
    if not _is_block(pair[1]):
        raise CannotEdit("it is written in a way that ZELQORA can't change safely")
    return _add_lines(text, pair[1], pair[1].start_mark.column, lines)
