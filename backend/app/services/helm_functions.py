"""The functions a Helm chart's templates can use, as Helm gives them: Go's own, those of the Sprig library and Helm's.

They follow the real ones, also where those are surprising: `default` replaces 0 and false too. `tests/helm_answers.json`
holds what the real program answers. A function that isn't here makes the template unreadable, and it is named.

A certificate, a random text or the time is different at each run, so it can't be known here. They give the same text
every time, so that a chart can be compared with itself before and after a change.
"""

from __future__ import annotations

import base64
import binascii
import copy
import hashlib
import json
import math
import posixpath
import re
import zlib
from typing import Any, Callable, Optional

import yaml

from app.services.go_pattern import Pattern, PatternProblem
from app.services.go_template import MAX_ENTRIES, MAX_TEXT, Budget, Function, Int64, Methods, Run, TemplateProblem, float_text, is_true, text_from
from app.services.manifest_yaml import _LOADER, checked_yaml

MADE_ANEW = "made-anew-at-each-run"
UNREADABLE = "the text can't be read"

# ----------------------------------------------------------------------------------------------------- YAML and JSON

_YES = ("y", "Y", "yes", "Yes", "YES", "true", "True", "TRUE", "on", "On", "ON")
_WORDS = {
    **dict.fromkeys((*_YES, "n", "N", "no", "No", "NO", "false", "False", "FALSE", "off", "Off", "OFF"), "bool"),
    **dict.fromkeys(("", "~", "null", "Null", "NULL"), "null"),
    "<<": "merge",
}
_WHOLE = re.compile(r"[-+]?(?:0[xX][0-9a-fA-F]+|0[bB][01]+|0[oO]?[0-7]+|0|[1-9][0-9]*)")
_FRACTION = re.compile(r"[-+]?(?:\.[0-9]+|[0-9]+(?:\.[0-9]*)?)(?:[eE][-+]?[0-9]+)?")
_DAY_OR_TIME = re.compile(r"[-+]?[0-9][0-9_]*(?::[0-5]?[0-9])+(?:\.[0-9_]*)?|[0-9]{4}-[0-9]{1,2}-[0-9]{1,2}.*")
_NOT_FINITE = re.compile(r"[-+]?\.(?:inf|Inf|INF)|\.(?:nan|NaN|NAN)")


def _meaning(text: str) -> str:
    """What Helm takes an unquoted text in a YAML file for."""
    if text in _WORDS:
        return _WORDS[text]
    number = text.replace("_", "") if text[:1] in "+-.0123456789" else ""
    if number and _WHOLE.fullmatch(number):
        return "int"
    return "float" if number and (_FRACTION.fullmatch(number) or _NOT_FINITE.fullmatch(text)) else "str"


class _HelmLoader(_LOADER):  # type: ignore[misc, valid-type]
    """Reads YAML as Helm does: every number is a float, a date is a text, and `y` is true."""

    def resolve(self, kind: Any, value: Any, implicit: Any) -> str:
        if kind is yaml.ScalarNode and implicit[0]:
            return f"tag:yaml.org,2002:{_meaning(value)}"
        return str(super().resolve(kind, value, implicit))


def _number_of(text: str) -> float:
    number = text.replace("_", "")
    if _WHOLE.fullmatch(number):
        digits = number.lstrip("+-")
        octal = digits.startswith("0") and digits.isdigit() and len(digits) > 1
        return float(int(digits, 8 if octal else 0) * (-1 if number[0] == "-" else 1))
    return float(number.lower().replace(".inf", "inf").replace(".nan", "nan"))


_HelmLoader.add_constructor("tag:yaml.org,2002:bool", lambda loader, node: node.value in _YES)
_HelmLoader.add_constructor("tag:yaml.org,2002:float", lambda loader, node: _number_of(node.value))
_HelmLoader.add_constructor("tag:yaml.org,2002:int", lambda loader, node: _number_of(node.value))


def helm_yaml(text: str) -> Any:
    """A YAML document as Helm's templates see it, with texts as keys. ValueError when it can't be read."""
    try:
        return _own(yaml.load(checked_yaml(text), Loader=_HelmLoader), [MAX_ENTRIES])
    except (yaml.YAMLError, RecursionError) as exc:
        raise ValueError("not readable as YAML") from exc


def _own(value: Any, left: list[int]) -> Any:
    """A copy in which nothing is shared, as Go's has it: an anchor is copied to each place that uses it."""
    left[0] -= 1
    if left[0] < 0:
        raise ValueError("too large")
    if isinstance(value, dict):
        return {key if isinstance(key, str) else text_from(key): _own(v, left) for key, v in value.items()}
    if isinstance(value, list):
        return [_own(v, left) for v in value]
    if value is None or isinstance(value, (str, bool, int, float)):
        return value
    raise ValueError("a kind of value that YAML for Kubernetes doesn't have")


class _HelmDumper(getattr(yaml, "CSafeDumper", yaml.SafeDumper)):  # type: ignore[misc]
    """Writes a text in quotes when either way of reading YAML would take it for something else."""

    def resolve(self, kind: Any, value: Any, implicit: Any) -> str:
        if kind is yaml.ScalarNode and implicit[0] and _meaning(value) != "str":
            return f"tag:yaml.org,2002:{_meaning(value)}"
        return str(super().resolve(kind, value, implicit))

    def ignore_aliases(self, data: Any) -> bool:
        return True


def _write_text(dumper: Any, value: str) -> Any:
    style = "|" if "\n" in value else '"' if _meaning(value) != "str" or _DAY_OR_TIME.fullmatch(value) else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", value, style=style)


_HelmDumper.add_representer(str, _write_text)
_HelmDumper.add_representer(Int64, lambda dumper, value: dumper.represent_int(int(value)))
_HelmDumper.add_representer(float, lambda dumper, value: dumper.represent_int(int(value)) if _is_whole(value) else dumper.represent_float(value))


def _is_whole(value: float) -> bool:
    return value == value and abs(value) < 1e21 and value == int(value)


def to_yaml(value: Any) -> str:
    text = yaml.dump(value, Dumper=_HelmDumper, sort_keys=True, default_flow_style=False, allow_unicode=True, width=MAX_TEXT)
    return text.removesuffix("\n").removesuffix("\n...")


def _whole_numbers(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _whole_numbers(v) for key, v in value.items()}
    if isinstance(value, list):
        return [_whole_numbers(v) for v in value]
    return int(value) if isinstance(value, float) and _is_whole(value) else value


def _to_json(value: Any, indent: Optional[int] = None, escaped: bool = True) -> str:
    separators = (",", ": " if indent else ":")
    text = json.dumps(_whole_numbers(value), ensure_ascii=False, sort_keys=True, indent=indent, separators=separators, allow_nan=False)
    for character in "<>&" if escaped else "":
        text = text.replace(character, f"\\u{ord(character):04x}")
    return text


def _from_json(text: str) -> Any:
    return _own(json.loads(_text(text), parse_int=float), [MAX_ENTRIES])


# ----------------------------------------------------------------------------------------------------- what they get


def _text(value: Any) -> str:
    if not isinstance(value, str):
        raise TypeError("not a text")
    return value


def _whole(value: Any) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise TypeError("not a whole number")
    return int(value)


def _dict(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict) or isinstance(value, Methods):
        raise TypeError("not a mapping")
    return value


def _list(value: Any) -> list[Any]:
    if not isinstance(value, list):
        raise TypeError("not a list")
    return value


def _texts(value: Any) -> list[str]:
    if isinstance(value, list):
        return [text_from(v) for v in value if v is not None]
    return [] if value is None else [text_from(value)]


def _to_int(value: Any) -> int:
    if isinstance(value, str):
        text = re.sub(r"\.0*$", "", value.strip())
        try:
            return int(text, 8 if re.fullmatch(r"[+-]?0[0-7]+", text) else 0)
        except ValueError:
            return 0
    if isinstance(value, float):
        return int(value) if math.isfinite(value) and abs(value) < 2**63 else 0
    return int(value) if isinstance(value, int) else 0


def _to_float(value: Any) -> float:
    try:
        return float(value) if isinstance(value, (str, int, float)) else 0.0
    except ValueError:
        return 0.0


def _in_quotes(text: str) -> str:
    """As Go's %q writes it."""
    out = []
    short = {'"': '\\"', "\\": "\\\\", "\a": "\\a", "\b": "\\b", "\f": "\\f", "\n": "\\n", "\r": "\\r", "\t": "\\t", "\v": "\\v"}
    for character in text:
        if character in short:
            out.append(short[character])
        elif character == " " or character.isprintable():
            out.append(character)
        else:
            code = ord(character)
            out.append(f"\\x{code:02x}" if code < 0x80 else f"\\u{code:04x}" if code < 0x10000 else f"\\U{code:08x}")
    return f'"{"".join(out)}"'


def _limited(count: int, size: int = 1) -> int:
    """How often something of this size may be repeated."""
    if count * max(1, size) > MAX_TEXT:
        raise TemplateProblem("it renders more than ZELQORA reads")
    return max(0, count)


# ----------------------------------------------------------------------------------------------------- printf

_VERB = re.compile(r"%([-+# 0]*)(\d+)?(?:\.(\d+)?)?([a-zA-Z%])", re.ASCII)


def _go_type(value: Any) -> str:
    if value is None:
        return "<nil>"
    for kind, name in (
        (bool, "bool"), (Int64, "int64"), (int, "int"), (float, "float64"), (str, "string"), (list, "[]interface {}"), (dict, "map[string]interface {}"),
    ):
        if isinstance(value, kind):
            return name
    raise TemplateProblem("it uses a value that ZELQORA can't follow")


def _printf(form: str, *given: Any) -> str:
    left = list(given)

    def one(match: re.Match[str]) -> str:
        flags, width, precision, verb = match.groups()
        if verb == "%":
            return "%"
        if not left:
            return f"%!{verb}(MISSING)"
        value = left.pop(0)
        text = _formatted(verb, flags, precision if "." in match[0] else None, value)
        room = _limited(int(width or 0))
        if len(text) >= room:
            return text
        if "-" in flags:
            return text.ljust(room)
        if "0" not in flags or text.startswith("%!"):
            return text.rjust(room)
        sign = text[:1] if text[:1] in ("-", "+") and verb not in "sqv" else ""
        return sign + text[len(sign) :].rjust(room - len(sign), "0")

    text = _VERB.sub(one, _text(form))
    if left:
        text += "%!(EXTRA " + ", ".join(f"{_go_type(v)}={text_from(v)}" if v is not None else "<nil>" for v in left) + ")"
    return text


def _formatted(verb: str, flags: str, precision: Optional[str], value: Any) -> str:
    if "#" in flags:
        raise TemplateProblem("it uses a form of printf that ZELQORA can't follow")
    digits = None if precision is None else int(precision or 0)
    sign = "+" if "+" in flags and isinstance(value, (int, float)) and value >= 0 else ""
    if verb == "v" and digits is None:
        return sign + text_from(value)
    if verb in "sq" and isinstance(value, str):
        text = value if digits is None else value[:digits]
        return text if verb == "s" else _in_quotes(text)
    if verb in "sq" and isinstance(value, list) and digits is None:
        return "[" + " ".join(_formatted(verb, flags, None, v) for v in value) + "]"
    if verb == "t" and isinstance(value, bool):
        return text_from(value)
    if verb in "dxXo" and isinstance(value, int) and not isinstance(value, bool):
        return sign + format(int(value), verb)
    if verb in "fFeEgG" and isinstance(value, float) and math.isfinite(value):
        if verb in "gG" and digits is None:
            return sign + float_text(value)
        if verb in "gG" or _limited(digits or 0) > 100:
            raise TemplateProblem("it uses a form of printf that ZELQORA can't follow")
        return sign + format(value, f".{6 if digits is None else digits}{verb}")
    if value is None:
        return f"%!{verb}(<nil>)"
    if isinstance(value, (list, dict)) or verb in "xXcUp" and not isinstance(value, bool):
        raise TemplateProblem("it uses a form of printf that ZELQORA can't follow")
    return f"%!{verb}({_go_type(value)}={text_from(value)})"


def _print(*given: Any) -> str:
    """Go's print puts a space between two values when neither is a text."""
    out = ""
    for index, value in enumerate(given):
        if index and not isinstance(value, str) and not isinstance(given[index - 1], str):
            out += " "
        out += text_from(value)
    return out


# ----------------------------------------------------------------------------------------------------- comparing


def _kind(value: Any) -> str:
    if value is None:
        return "invalid"
    for kind, name in ((bool, "bool"), (Int64, "int64"), (int, "int"), (float, "float64"), (str, "string"), (list, "slice"), (dict, "map")):
        if isinstance(value, kind):
            return name
    raise TypeError("unknown kind")


def _group(value: Any) -> str:
    return _kind(value).removesuffix("64")


def _equals(first: Any, *others: Any) -> bool:
    if not others:
        raise TypeError("nothing to compare with")
    for other in others:
        if first is not None and other is not None and (_group(first) != _group(other) or isinstance(first, (list, dict))):
            raise TypeError("two values that can't be compared")
    return any(first == other and _group(first) == _group(other) for other in others)


def _less(first: Any, second: Any) -> bool:
    if _group(first) != _group(second) or _group(first) not in ("int", "float", "string"):
        raise TypeError("two values that can't be compared")
    if isinstance(first, str):
        return first.encode() < second.encode()
    return bool(first < second)


def _same(first: Any, second: Any) -> bool:
    """Whether two values are the same, inside too, and of the same kind."""
    if _kind(first) != _kind(second):
        return False
    if isinstance(first, dict):
        return first.keys() == second.keys() and all(_same(v, second[k]) for k, v in first.items())
    if isinstance(first, list):
        return len(first) == len(second) and all(map(_same, first, second))
    return bool(first == second)


# ----------------------------------------------------------------------------------------------------- patterns

def _pattern(pattern: str) -> Pattern:
    try:
        return Pattern(_text(pattern))
    except PatternProblem as exc:
        raise TemplateProblem("it uses a pattern that ZELQORA can't follow") from exc


def _found(pattern: str, text: str, most: int = -1) -> list[str]:
    return [text[found[0] : found[1]] for found in _pattern(pattern).all(_text(text), most)]


_REFERENCE = re.compile(r"\$\$|\$\{(\w+)\}|\$(\w+)", re.ASCII)


def _replaced(pattern: str, text: str, by: str) -> str:
    compiled = _pattern(pattern)
    _text(by)

    def new(found: tuple[int, ...]) -> str:
        def group(reference: re.Match[str]) -> str:
            name = reference[1] or reference[2] or ""
            if not name:
                return "$"
            number = int(name) if name.isdigit() else compiled.names.get(name, len(found))
            start, end = found[2 * number :][:2] or (-1, -1)
            return text[start:end] if start >= 0 else ""

        return _REFERENCE.sub(group, by)

    return compiled.replace(_text(text), new)


# ----------------------------------------------------------------------------------------------------- versions

_VERSION = re.compile(r"v?(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:-([0-9A-Za-z.-]+))?(?:\+([0-9A-Za-z.-]+))?", re.ASCII)
_X = r"(?:\.(\d+|[xX*]))?"
_CONDITION = re.compile(rf"(=>|=<|>=|<=|!=|~>|=|>|<|~|\^)?\s*v?(\d+|[xX*]){_X}{_X}(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?", re.ASCII)


def _version(text: str) -> tuple[tuple[int, int, int], str]:
    match = _VERSION.fullmatch(_text(text))
    if match is None:
        raise ValueError("not a version")
    return (int(match[1]), int(match[2] or 0), int(match[3] or 0)), match[4] or ""


def _order(version: tuple[tuple[int, int, int], str]) -> tuple:
    """For sorting: a version before its release comes before it."""
    numbers, before = version
    parts = [(0, int(p), "") if p.isdigit() else (1, 0, p) for p in before.split(".")] if before else []
    return numbers, not before, parts


def _semver(text: str) -> dict[str, Any]:
    (major, minor, patch), before = _version(text)
    match = _VERSION.fullmatch(text)
    return Methods(
        Major=major, Minor=minor, Patch=patch, Prerelease=before, Metadata=(match and match[5]) or "", Original=text,
        Compare=lambda other: _compared(text, other["Original"]),
    )


def _compared(first: str, second: str) -> int:
    a, b = _order(_version(first)), _order(_version(second))
    return (a > b) - (a < b)


def _satisfies(version: tuple[tuple[int, int, int], str], condition: re.Match[str]) -> bool:
    sign, major, minor, patch, before = condition.groups()
    any_major, any_minor = major in ("x", "X", "*"), minor in (None, "x", "X", "*")
    any_patch = any_minor or patch in (None, "x", "X", "*")
    wanted = (
        (0, 0, 0) if any_major else (int(major), 0 if any_minor else int(minor), 0 if any_patch else int(patch)),
        before or "",
    )
    if version[1] and not before:
        return False  # one before a release only fits a condition that names one too
    (a, b, c), (x, y, z) = version[0], wanted[0]
    now, limit = _order(version), _order(wanted)
    partial = any_major or any_patch
    if sign in ("~", "~>") or (sign in (None, "=") and partial):
        return any_major or (now >= limit and a == x and (any_minor or b == y))
    if sign in (None, "="):
        return now == limit
    if sign == "!=":
        return now != limit if not partial else not any_major and not (a == x and (any_minor or b == y))
    if sign == ">":
        return now > limit if not partial else a > x or (a == x and not any_minor and b > y)
    if sign == "<":
        return now < limit
    if sign in (">=", "=>"):
        return now >= limit
    if sign in ("<=", "=<"):
        return now <= limit if not partial else a < x or (a == x and (any_minor or b <= y))
    if any_major or now < limit:  # ^
        return any_major
    if x > 0 or any_minor:
        return a == x
    if a > 0:
        return False
    if y > 0 or any_patch:
        return b == y
    return b == 0 and c == z


def _semver_compare(conditions: str, text: str) -> bool:
    version = _version(text)
    for alternative in _text(conditions).split("||"):
        alternative = re.sub(r"(\S+)\s+-\s+(\S+)", r">=\1 <=\2", alternative)
        found = list(_CONDITION.finditer(alternative))
        if not found or re.sub(r"[\s,]+", "", _CONDITION.sub("", alternative)):
            raise ValueError("not a condition")
        if all(_satisfies(version, condition) for condition in found):
            return True
    return False


# ----------------------------------------------------------------------------------------------------- texts


def _trunc(length: int, text: str) -> str:
    data, length = _text(text).encode(), _whole(length)
    if length < 0 < len(data) + length:
        data = data[length:]
    elif 0 <= length < len(data):
        data = data[:length]
    return data.decode(errors="replace")


def _substr(start: int, end: int, text: str) -> str:
    if start < 0:
        return text[:end]
    return text[start:] if end < 0 or end > len(text) else text[start:end]


def _title(text: str) -> str:
    return re.sub(r"(^|\W)(\w)", lambda m: m[1] + m[2].upper(), _text(text))


def _indent(spaces: int, text: str) -> str:
    pad = " " * _limited(_whole(spaces), text.count("\n") + 1)
    return pad + text.replace("\n", "\n" + pad)


def _split(separator: str, text: str) -> list[str]:
    return _text(text).split(_text(separator)) if separator else list(text)


def _numbered(parts: list[str]) -> dict[str, Any]:
    return {f"_{index}": part for index, part in enumerate(parts)}


def _clean(path: str) -> str:
    return re.sub(r"^/+", "/", posixpath.normpath(_text(path) or "."))


def _abbrev(width: int, text: str) -> str:
    return text if width < 4 or len(text) <= width else f"{text[: width - 3]}..."


# ----------------------------------------------------------------------------------------------------- lists and mappings


def _pairs(*given: Any) -> dict[str, Any]:
    keys = [text_from(key) for key in given[::2]]
    return dict(zip(keys, [*given[1::2], *([""] if len(given) % 2 else [])]))


def _set(where: dict[str, Any], key: str, value: Any) -> dict[str, Any]:
    _dict(where)[_text(key)] = value
    return where


def _unset(where: dict[str, Any], key: str) -> dict[str, Any]:
    _dict(where).pop(_text(key), None)
    return where


def _merge(where: dict[str, Any], others: tuple[Any, ...], overwrite: bool, depth: int = 0) -> dict[str, Any]:
    if depth > 50:
        raise TemplateProblem("it is nested too deeply")
    for other in others:
        for key, value in _dict(other).items() if other is not None else ():
            now = _dict(where).get(key)
            if isinstance(now, dict) and isinstance(value, dict):
                _merge(now, (value,), overwrite, depth + 1)
            elif overwrite or not is_true(now):
                where[key] = value
    return where


def _dig(*given: Any) -> Any:
    *path, otherwise, value = given
    for index, key in enumerate(path):
        if _text(key) not in _dict(value):
            return otherwise
        value = value[key]
        if index == len(path) - 1:
            return value
    return otherwise


def _part(value: Any, *path: Any) -> Any:
    for step in path:
        if isinstance(value, dict) and not isinstance(value, Methods):
            value = value.get(_text(step))
        elif isinstance(value, list):
            value = value[_whole(step) if _whole(step) >= 0 else len(value)]
        else:
            raise TypeError("nothing to look in")
    return value


def _sliced(value: Any, *ends: int) -> Any:
    start, end = (*map(_whole, ends), *(0, len(_list(value)))[len(ends) :]) if len(ends) < 3 else (-1, 0)
    if not 0 <= start <= end <= len(value):
        raise IndexError("outside the list")
    return value[start:end]


def _until(start: int, stop: int, step: int) -> list[Any]:
    numbers = range(_whole(start), _whole(stop), _whole(step)) if step and (stop > start) == (step > 0) else range(0)
    _limited(len(numbers), MAX_TEXT // MAX_ENTRIES)
    return list(numbers)


def _seq(*given: int) -> str:
    if len(given) == 1:
        start, step, stop = 1, 1 if given[0] >= 1 else -1, given[0]
    elif len(given) == 2:
        start, step, stop = given[0], 1 if given[1] >= given[0] else -1, given[1]
    else:
        start, step, stop = given
    numbers = range(_whole(start), _whole(stop) + (1 if step > 0 else -1), _whole(step))
    _limited(len(numbers), 8)
    return " ".join(map(str, numbers))


def _fail(message: str) -> Any:
    raise TemplateProblem(f"the chart stops there itself: {_text(message)[:300]}")


def _required(message: str, value: Any) -> Any:
    return _fail(message) if value is None or value == "" else value


def _round(value: Any, digits: int, half: float = 0.5) -> float:
    power = 10.0 ** _whole(digits)
    scaled = _to_float(value) * power
    rest = math.fmod(scaled, 1)
    return (math.ceil(scaled) if rest >= half else math.floor(scaled)) / power


def _divided(a: int, b: int) -> int:
    return int(math.copysign(1, a) * math.copysign(1, b)) * (abs(a) // abs(b))


def functions(run_of: Callable[[], Run], budget: Budget) -> dict[str, Function]:
    """The functions by name. `run_of` gives the run that uses them, for those that run templates themselves."""
    whole = budget.spend_on  # everything in a value is counted before it is copied, compared or written

    def math_on(operation: Callable[[int, int], int]) -> Function:
        def result(first: Any, *others: Any) -> int:
            total = _to_int(first)
            for other in others:
                total = operation(total, _to_int(other))
            if abs(total) >= 2**63:
                raise OverflowError
            return Int64(total)

        return result

    def math_on_floats(operation: Callable[[float, float], float]) -> Function:
        def result(first: Any, *others: Any) -> float:
            total = _to_float(first)
            for other in others:
                total = operation(total, _to_float(other))
            return float(total)

        return result

    def without(values: list[Any], *unwanted: Any) -> list[Any]:
        whole([values, list(unwanted)] * max(1, len(unwanted)))
        return [v for v in _list(values) if not any(_same(v, u) for u in unwanted)]

    def unique(values: list[Any]) -> list[Any]:
        kept: list[Any] = []
        for value in _list(values):
            whole(kept)
            if not any(_same(value, k) for k in kept):
                kept.append(value)
        return kept

    def has(needle: Any, values: Any) -> bool:
        return values is not None and any(_same(needle, v) for v in whole(_list(values)))

    def quoted(form: Callable[[str], str]) -> Function:
        return lambda *given: " ".join(form(text_from(v)) for v in whole(list(given)) if v is not None)

    def merged(overwrite: bool, copied: bool = False) -> Function:
        def result(where: Any, *others: Any) -> Any:
            whole([where, *others])
            return _merge(copy.deepcopy(where) if copied else where, others, overwrite)

        return result

    def found_in(values: Any) -> list[Any]:
        return _list(whole(values))

    def files_text(name: Any, data: Any = None) -> str:
        return run_of().named(name, data)

    def decoded(text: str) -> str:
        try:
            return base64.b64decode(_text(text), validate=True).decode(errors="replace")
        except (binascii.Error, ValueError):
            raise TemplateProblem("it decodes something that isn't base64") from None

    def nothing(*given: Any) -> dict[str, Any]:
        return {}

    def first_of(*given: Any) -> Any:
        return next((v for v in given if is_true(v)), None)

    def default(otherwise: Any, *given: Any) -> Any:
        return given[0] if given and is_true(given[0]) else otherwise

    def ternary(yes: Any, no: Any, which: Any) -> Any:
        if not isinstance(which, bool):
            raise TypeError("not true or false")
        return yes if which else no

    def joined(separator: str, values: Any) -> str:
        return _text(separator).join(_texts(whole(values)))

    def fixed(*given: Any) -> str:
        return MADE_ANEW

    def random_text(length: int) -> str:
        return "x" * _limited(_whole(length))

    def certificate(*given: Any) -> dict[str, Any]:
        return {"Cert": MADE_ANEW, "Key": MADE_ANEW}

    def read_as(kind: type, reading: Callable[[str], Any]) -> Function:
        """For a text that isn't what it should be, Helm gives what is wrong instead of an error."""

        def result(text: str) -> Any:
            try:
                value = reading(_text(text))
            except ValueError:
                value = ()
            if value is None:
                return kind()
            return value if isinstance(value, kind) else {"Error": UNREADABLE} if kind is dict else [UNREADABLE]

        return result

    table: dict[str, Function] = {
        # Go's own
        "not": lambda v: not is_true(v),
        "eq": _equals,
        "ne": lambda a, b: not _equals(a, b),
        "lt": _less,
        "le": lambda a, b: not _less(b, a),
        "gt": lambda a, b: _less(b, a),
        "ge": lambda a, b: not _less(a, b),
        "len": lambda v: len(v.encode()) if isinstance(v, str) else len(v if isinstance(v, list) else _dict(v)),
        "index": _part,
        "print": lambda *given: _print(*whole(list(given))),
        "println": lambda *given: " ".join(map(text_from, whole(list(given)))) + "\n",
        "printf": lambda form, *given: _printf(form, *whole(list(given))),
        # Templates
        "include": files_text,
        "tpl": lambda text, data: run_of().text(_text(text), data) if "{{" in text else text,
        "required": _required,
        "fail": _fail,
        "lookup": nothing,
        # YAML, JSON and other forms
        "toYaml": lambda v: to_yaml(whole(v)),
        "mustToYaml": lambda v: to_yaml(whole(v)),
        "toJson": lambda v: _to_json(whole(v)),
        "mustToJson": lambda v: _to_json(whole(v)),
        "toRawJson": lambda v: _to_json(whole(v), escaped=False),
        "mustToRawJson": lambda v: _to_json(whole(v), escaped=False),
        "toPrettyJson": lambda v: _to_json(whole(v), indent=2),
        "mustToPrettyJson": lambda v: _to_json(whole(v), indent=2),
        "fromYaml": read_as(dict, helm_yaml),
        "fromYamlArray": read_as(list, helm_yaml),
        "fromJson": read_as(dict, _from_json),
        "fromJsonArray": read_as(list, _from_json),
        "mustFromJson": _from_json,
        "b64enc": lambda v: base64.b64encode(_text(v).encode()).decode(),
        "b64dec": decoded,
        "sha256sum": lambda v: hashlib.sha256(_text(v).encode()).hexdigest(),
        "sha512sum": lambda v: hashlib.sha512(_text(v).encode()).hexdigest(),
        "sha1sum": lambda v: hashlib.sha1(_text(v).encode(), usedforsecurity=False).hexdigest(),
        "adler32sum": lambda v: str(zlib.adler32(_text(v).encode())),
        # Choosing
        "default": default,
        "empty": lambda v: not is_true(v),
        "coalesce": first_of,
        "ternary": ternary,
        "all": lambda *given: all(map(is_true, given)),
        "any": lambda *given: any(map(is_true, given)),
        # Kinds
        "kindOf": _kind,
        "kindIs": lambda kind, v: _text(kind) == _kind(v),
        "typeOf": _go_type,
        "typeIs": lambda kind, v: _text(kind) == _go_type(v),
        "typeIsLike": lambda kind, v: _go_type(v) in (_text(kind), f"*{kind}"),
        "deepEqual": lambda a, b: _same(*whole([a, b])),
        "toString": lambda v: text_from(whole(v)),
        "toStrings": lambda v: _texts(whole(v)),
        # Texts
        "quote": quoted(_in_quotes),
        "squote": quoted(lambda text: f"'{text}'"),
        "trim": lambda v: _text(v).strip(),
        "trimAll": lambda cut, v: _text(v).strip(_text(cut)) if cut else _text(v),
        "trimPrefix": lambda cut, v: _text(v).removeprefix(_text(cut)),
        "trimSuffix": lambda cut, v: _text(v).removesuffix(_text(cut)),
        "upper": lambda v: _text(v).upper(),
        "lower": lambda v: _text(v).lower(),
        "title": _title,
        "untitle": lambda v: re.sub(r"(^|\s)(\w)", lambda m: m[1] + m[2].lower(), _text(v)),
        "nospace": lambda v: re.sub(r"\s", "", _text(v)),
        "contains": lambda part, v: _text(part) in _text(v),
        "hasPrefix": lambda part, v: _text(v).startswith(_text(part)),
        "hasSuffix": lambda part, v: _text(v).endswith(_text(part)),
        "replace": lambda old, new, v: _text(v).replace(_text(old), _text(new)) if len(v) * len(new) < 64 * MAX_TEXT else _limited(MAX_TEXT + 1),
        "repeat": lambda count, v: _text(v) * _limited(_whole(count), len(v)),
        "substr": lambda start, end, v: _substr(_whole(start), _whole(end), _text(v)),
        "trunc": _trunc,
        "abbrev": lambda width, v: _abbrev(_whole(width), _text(v)),
        "indent": _indent,
        "nindent": lambda spaces, v: "\n" + _indent(spaces, _text(v)),
        "cat": lambda *given: " ".join(text_from(v) for v in whole(list(given)) if v is not None),
        "plural": lambda one, many, count: one if _whole(count) == 1 else many,
        "split": lambda separator, v: _numbered(_split(separator, v)),
        "splitn": lambda separator, count, v: _numbered(_text(v).split(_text(separator), _whole(count) - 1)),
        "splitList": _split,
        "regexSplit": lambda pattern, v, count: _pattern(pattern).split(_text(v), _whole(count)),
        "join": joined,
        "sortAlpha": lambda v: sorted(_texts(whole(v)), key=str.encode),
        "regexMatch": lambda pattern, v: _pattern(pattern).first(_text(v)) is not None,
        "regexFind": lambda pattern, v: next(iter(_found(pattern, v, 1)), ""),
        "regexFindAll": lambda pattern, v, count: _found(pattern, v, _whole(count)),
        "regexReplaceAll": _replaced,
        "regexReplaceAllLiteral": lambda pattern, v, by: _pattern(pattern).replace(_text(v), lambda found: _text(by)),
        # Paths
        "base": lambda v: posixpath.basename(_text(v).rstrip("/")) or ("/" if v else "."),
        "dir": lambda v: _clean(posixpath.dirname(_text(v))),
        "ext": lambda v: (re.search(r"\.[^./]*$", _text(v)) or [""])[0],
        "clean": _clean,
        "isAbs": lambda v: _text(v).startswith("/"),
        # Lists
        "list": lambda *given: list(given),
        "tuple": lambda *given: list(given),
        "first": lambda v: _list(v)[0] if v else None,
        "last": lambda v: _list(v)[-1] if v else None,
        "rest": lambda v: _list(v)[1:],
        "initial": lambda v: _list(v)[:-1],
        "append": lambda v, more: [*_list(v), more],
        "push": lambda v, more: [*_list(v), more],
        "prepend": lambda v, more: [more, *_list(v)],
        "concat": lambda *given: [entry for v in given for entry in _list(v)],
        "reverse": lambda v: _list(v)[::-1],
        "shuffle": lambda v: "".join(sorted(_text(v))),
        "uniq": unique,
        "without": without,
        "has": has,
        "compact": lambda v: [entry for entry in found_in(v) if is_true(entry)],
        "slice": _sliced,
        "chunk": lambda size, v: [_list(v)[i : i + _whole(size)] for i in range(0, len(v), size)],
        "until": lambda count: _until(0, _whole(count), 1 if count >= 0 else -1),
        "untilStep": _until,
        "seq": _seq,
        # Mappings
        "dict": _pairs,
        "get": lambda where, key: _dict(where).get(_text(key), ""),
        "set": _set,
        "unset": _unset,
        "hasKey": lambda where, key: _text(key) in _dict(where),
        "pluck": lambda key, *given: [where[key] for where in given if _text(key) in _dict(where)],
        "keys": lambda *given: [key for where in given for key in sorted(_dict(where))],
        "values": lambda where: [_dict(where)[key] for key in sorted(where)],
        "pick": lambda where, *keys: {key: _dict(where)[key] for key in keys if key in where},
        "omit": lambda where, *keys: {key: value for key, value in _dict(where).items() if key not in keys},
        "merge": merged(False),
        "mustMerge": merged(False),
        "mergeOverwrite": merged(True),
        "mustMergeOverwrite": merged(True),
        "deepCopy": lambda v: copy.deepcopy(whole(v)),
        "mustDeepCopy": lambda v: copy.deepcopy(whole(v)),
        "dig": _dig,
        # Numbers
        "int": _to_int,
        "int64": lambda v: Int64(_to_int(v)),
        "float64": _to_float,
        "atoi": lambda v: _to_int(v) if re.fullmatch(r"[+-]?[1-9]\d*|0", _text(v)) else int(v) if re.fullmatch(r"[+-]?\d+", v) else 0,
        "add": math_on(lambda a, b: a + b),
        "add1": lambda v: Int64(_to_int(v) + 1),
        "sub": math_on(lambda a, b: a - b),
        "mul": math_on(lambda a, b: a * b),
        "div": math_on(_divided),
        "mod": math_on(lambda a, b: a - b * _divided(a, b)),
        "max": math_on(max),
        "biggest": math_on(max),
        "min": math_on(min),
        "addf": math_on_floats(lambda a, b: a + b),
        "subf": math_on_floats(lambda a, b: a - b),
        "mulf": math_on_floats(lambda a, b: a * b),
        "divf": math_on_floats(lambda a, b: a / b),
        "maxf": math_on_floats(max),
        "minf": math_on_floats(min),
        "ceil": lambda v: float(math.ceil(_to_float(v))),
        "floor": lambda v: float(math.floor(_to_float(v))),
        "round": _round,
        # Versions
        "semver": _semver,
        "semverCompare": _semver_compare,
        # Different at each run
        "uuidv4": fixed,
        "now": fixed,
        "date": fixed,
        "dateInZone": fixed,
        "htmlDate": fixed,
        "unixEpoch": fixed,
        "randAlphaNum": random_text,
        "randAlpha": random_text,
        "randNumeric": lambda length: "1" * _limited(_whole(length)),
        "randAscii": random_text,
        "genPrivateKey": fixed,
        "genCA": certificate,
        "genSelfSignedCert": certificate,
        "genSignedCert": certificate,
        "genCAWithKey": certificate,
        "genSelfSignedCertWithKey": certificate,
        "genSignedCertWithKey": certificate,
        "derivePassword": fixed,
        "bcrypt": fixed,
        "htpasswd": fixed,
    }
    # Those that end the run on an error instead of giving nothing. Here each error does that.
    for name in (
        "regexMatch", "regexSplit", "regexFind", "regexFindAll", "regexReplaceAll", "regexReplaceAllLiteral", "first", "last", "rest", "initial",
        "append", "push", "prepend", "reverse", "uniq", "without", "has", "compact", "slice", "chunk",
    ):
        table[f"must{name[0].upper()}{name[1:]}"] = table[name]
    return table
