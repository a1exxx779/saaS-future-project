"""Regular expressions as Go has them, for the templates of a Helm chart.

A pattern and the text it runs on come from an organization's own repository. Python's `re` can take forever on some
patterns; Go's never does. So this does what Go does: it follows every way a pattern can match, but looks at each step of
the pattern only once for each place in the text. The work is then never more than the one times the other, and limited.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Iterator, Optional

MAX_PATTERN = 1000
MAX_STEPS = 5000
MAX_WORK = 3_000_000
MAX_NESTED = 40

Is = Callable[[str], bool]
Found = tuple[int, ...]  # where each group starts and ends, the whole match first; -1 when a group isn't in it

_DIGIT = frozenset("0123456789")
_SPACE = frozenset("\t\n\f\r ")
_WORD = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_")
_SETS = {"d": _DIGIT, "s": _SPACE, "w": _WORD}
_NAMED = {
    "alpha": "[a-zA-Z]", "digit": "[0-9]", "alnum": "[a-zA-Z0-9]", "lower": "[a-z]", "upper": "[A-Z]", "space": r"[\t\n\v\f\r ]",
    "punct": r"[!-/:-@\[-`{-~]", "word": "[a-zA-Z0-9_]", "xdigit": "[0-9a-fA-F]", "blank": r"[\t ]",
}
_CHARACTERS = {"t": "\t", "n": "\n", "r": "\r", "f": "\f", "v": "\v", "a": "\a"}


class PatternProblem(ValueError):
    """The pattern isn't one of Go's, or uses something that isn't followed here."""


@dataclass
class _Flags:
    ignore_case: bool = False
    lines: bool = False
    dot_all: bool = False


class Pattern:
    """A pattern as steps: ("one", which character), ("either", step, step), ("jump", step), ("keep", place), ("at", where)
    and ("done",)."""

    def __init__(self, pattern: str):
        if len(pattern) > MAX_PATTERN:
            raise PatternProblem("too long")
        self.pattern = pattern
        self.at = 0
        self.groups = 0
        self.names: dict[str, int] = {}  # the number of each group that has a name
        self.nested = 0
        self.steps: list[tuple] = []
        self._emit(self._alternatives(_Flags()))
        if self.at < len(pattern):
            raise PatternProblem("a ) without a (")
        self.steps.append(("done",))

    # ------------------------------------------------------------------------------------------------ reading it
    # A node is a tuple: ("one", is), ("at", where), ("row", nodes), ("any", nodes), ("group", number, node) or
    # ("repeat", node, least, most, greedy).

    def _peek(self) -> str:
        return self.pattern[self.at : self.at + 1]

    def _take(self) -> str:
        character = self._peek()
        if not character:
            raise PatternProblem("it ends too early")
        self.at += 1
        return character

    def _alternatives(self, flags: _Flags) -> tuple:
        self.nested += 1
        if self.nested > MAX_NESTED:
            raise PatternProblem("nested too deeply")
        flags = _Flags(flags.ignore_case, flags.lines, flags.dot_all)  # flags set inside a group end with it
        rows = [self._row(flags)]
        while self._peek() == "|":
            self.at += 1
            rows.append(self._row(flags))
        self.nested -= 1
        return rows[0] if len(rows) == 1 else ("any", rows)

    def _row(self, flags: _Flags) -> tuple:
        nodes: list[tuple] = []
        while self._peek() and self._peek() not in "|)":
            node = self._piece(flags)
            if node is not None:
                nodes.append(self._repeated(node))
        return ("row", nodes)

    def _repeated(self, node: tuple) -> tuple:
        character = self._peek()
        counts = re.compile(r"\{(\d{1,4})(?:(,)(\d{1,4})?)?\}", re.ASCII).match(self.pattern, self.at)
        if character and character in "*+?":
            least, most = {"*": (0, None), "+": (1, None), "?": (0, 1)}[character]
            self.at += 1
        elif counts:
            least = int(counts[1])
            most = least if not counts[2] else int(counts[3]) if counts[3] else None
            self.at = counts.end()
            if least > 1000 or (most is not None and (most > 1000 or most < least)):
                raise PatternProblem("a repetition that Go doesn't have")
        else:
            return node
        greedy = self._peek() != "?"
        self.at += 0 if greedy else 1
        if (self._peek() and self._peek() in "*+?") or re.compile(r"\{\d+(,\d*)?\}", re.ASCII).match(self.pattern, self.at):
            raise PatternProblem("a repetition of a repetition")
        return ("repeat", node, least, most, greedy)

    def _piece(self, flags: _Flags) -> Optional[tuple]:
        character = self._take()
        if character == "(":
            return self._group(flags)
        if character == "[":
            return ("one", self._class(flags))
        if character == ".":
            return ("one", (lambda c: True) if flags.dot_all else (lambda c: c != "\n"))
        if character in "^$":
            return ("at", {"^": "line start", "$": "line end"}[character] if flags.lines else {"^": "start", "$": "end"}[character])
        if character in "*+?":
            raise PatternProblem("a repetition of nothing")
        if character == "\\":
            escaped = self._take()
            if escaped in "AzbB":
                return ("at", {"A": "start", "z": "end", "b": "word edge", "B": "no word edge"}[escaped])
            if escaped.lower() in _SETS:
                return ("one", _in(_SETS[escaped.lower()], escaped.isupper()))
            character = self._escaped(escaped)
        return ("one", _is(character, flags.ignore_case))

    def _escaped(self, character: str) -> str:
        if character == "x":
            code = re.compile(r"([0-9a-fA-F]{2})|\{([0-9a-fA-F]{1,6})\}").match(self.pattern, self.at)
            if code is None or int(code[1] or code[2], 16) > 0x10FFFF:
                raise PatternProblem("an escape that Go doesn't have")
            self.at = code.end()
            return chr(int(code[1] or code[2], 16))
        if character in _CHARACTERS:
            return _CHARACTERS[character]
        if character.isalnum():
            raise PatternProblem(f"\\{character}")
        return character

    def _group(self, flags: _Flags) -> Optional[tuple]:
        number = 0
        if self._peek() != "?":
            self.groups += 1
            number = self.groups
        else:
            special = re.compile(r"\?(?:P?<(\w+)>|([ims]*)(?:-([ims]+))?([:)]))", re.ASCII).match(self.pattern, self.at)
            if special is None:
                raise PatternProblem("a kind of group that isn't followed")
            self.at = special.end()
            if special[1]:
                self.groups += 1
                number = self.names[special[1]] = self.groups
            else:
                inner = flags if special[4] == ")" else _Flags(flags.ignore_case, flags.lines, flags.dot_all)
                for letters, on in ((special[2], True), (special[3] or "", False)):
                    inner.ignore_case = on if "i" in letters else inner.ignore_case
                    inner.lines = on if "m" in letters else inner.lines
                    inner.dot_all = on if "s" in letters else inner.dot_all
                if special[4] == ")":
                    return None
                flags = inner
        node = self._alternatives(flags)
        if self._take() != ")":
            raise PatternProblem("a ( without a )")
        return ("group", number, node) if number else node

    def _class(self, flags: _Flags) -> Is:
        but = self._peek() == "^"
        self.at += 1 if but else 0
        tests: list[Is] = []
        first = True
        while self._peek() != "]" or first:
            first = False
            named = re.compile(r"\[:(\^?)(\w+):\]", re.ASCII).match(self.pattern, self.at)
            if named:
                if named[2] not in _NAMED:
                    raise PatternProblem("a class that Go doesn't have")
                inside = re.compile(_NAMED[named[2]]).fullmatch
                tests.append((lambda c, i=inside: i(c) is None) if named[1] else (lambda c, i=inside: i(c) is not None))
                self.at = named.end()
                continue
            low = self._take()
            if low == "\\":
                low = self._take()
                if low.lower() in _SETS:
                    tests.append(_in(_SETS[low.lower()], low.isupper()))
                    continue
                low = self._escaped(low)
            high = low
            if self._peek() == "-" and self.pattern[self.at + 1 : self.at + 2] not in ("]", ""):
                self.at += 1
                high = self._take()
                high = self._escaped(self._take()) if high == "\\" else high
                if high < low:
                    raise PatternProblem("a range that ends before it starts")
            tests.append(_between(low, high, flags.ignore_case))
        self.at += 1
        return (lambda c: not any(t(c) for t in tests)) if but else (lambda c: any(t(c) for t in tests))

    # ------------------------------------------------------------------------------------------------ as steps

    def _emit(self, node: tuple) -> None:
        if len(self.steps) > MAX_STEPS:
            raise PatternProblem("too long")
        kind = node[0]
        if kind == "row":
            for inner in node[1]:
                self._emit(inner)
        elif kind == "any":
            ends = []
            for index, inner in enumerate(node[1]):
                if index < len(node[1]) - 1:
                    choice = self._step()
                    self._emit(inner)
                    ends.append(self._step())
                    self.steps[choice] = ("either", choice + 1, len(self.steps))
                else:
                    self._emit(inner)
            for end in ends:
                self.steps[end] = ("jump", len(self.steps))
        elif kind == "group":
            self.steps.append(("keep", 2 * node[1]))
            self._emit(node[2])
            self.steps.append(("keep", 2 * node[1] + 1))
        elif kind == "repeat":
            _, inner, least, most, greedy = node
            for _ in range(least):
                self._emit(inner)
            if most is None:
                choice = self._step()
                self._emit(inner)
                self.steps.append(("jump", choice))
                self._choose(choice, greedy)
            else:
                choices = []
                for _ in range(most - least):
                    choices.append(self._step())
                    self._emit(inner)
                for choice in choices:
                    self._choose(choice, greedy)
        else:
            self.steps.append(node)

    def _step(self) -> int:
        self.steps.append(("jump", 0))
        return len(self.steps) - 1

    def _choose(self, choice: int, greedy: bool) -> None:
        """Either what follows this step, or what comes after all steps so far."""
        ways = (choice + 1, len(self.steps))
        self.steps[choice] = ("either", *(ways if greedy else ways[::-1]))

    # ------------------------------------------------------------------------------------------------ looking for it

    def first(self, text: str, start: int = 0) -> Optional[Found]:
        """The first match from `start` on, the one Go chooses: the leftmost, and of those the first way that matches."""
        if (len(text) - start + 1) * len(self.steps) > MAX_WORK:
            raise PatternProblem("the text is too long")
        seen: set[tuple[int, int]] = set()
        nothing = (-1,) * (2 * self.groups + 2)
        for begin in range(start, len(text) + 1):
            left = [(0, begin, (begin, *nothing[1:]))]
            while left:
                step, at, kept = left.pop()
                if (step, at) in seen:
                    continue
                seen.add((step, at))
                what = self.steps[step]
                kind = what[0]
                if kind == "one":
                    if at < len(text) and what[1](text[at]):
                        left.append((step + 1, at + 1, kept))
                elif kind == "either":
                    left.append((what[2], at, kept))
                    left.append((what[1], at, kept))
                elif kind == "jump":
                    left.append((what[1], at, kept))
                elif kind == "keep":
                    left.append((step + 1, at, (*kept[: what[1]], at, *kept[what[1] + 1 :])))
                elif kind == "at":
                    if _is_at(what[1], text, at):
                        left.append((step + 1, at, kept))
                else:
                    return (kept[0], at, *kept[2:])
        return None

    def all(self, text: str, most: int = -1) -> Iterator[Found]:
        """All matches one after the other, without an empty one right after another."""
        at, last_end, given = 0, -1, 0
        while at <= len(text) and given != most:
            found = self.first(text, at)
            if found is None:
                return
            start, end = found[0], found[1]
            at = at + 1 if end == at else end
            if start != end or start != last_end:
                given += 1
                yield found
            last_end = end

    def replace(self, text: str, new: Callable[[Found], str]) -> str:
        out: list[str] = []
        at = last_end = 0
        while at <= len(text):
            found = self.first(text, at)
            if found is None:
                break
            start, end = found[0], found[1]
            out.append(text[last_end:start])
            if end > last_end or start == 0:
                out.append(new(found))
            last_end = end
            at = max(at + 1, end)
        return "".join(out) + text[last_end:]

    def split(self, text: str, most: int) -> list[str]:
        if most == 0:
            return []
        if self.pattern and not text:
            return [""]
        parts: list[str] = []
        begin = end = 0
        for found in self.all(text, most):
            if most > 0 and len(parts) == most - 1:
                break
            end = found[0]
            if found[1] != 0:
                parts.append(text[begin:end])
            begin = found[1]
        return [*parts, text[begin:]] if end != len(text) else parts


def _is(character: str, ignore_case: bool) -> Is:
    both = {character, character.lower(), character.upper()} if ignore_case else {character}
    return lambda c: c in both


def _in(characters: frozenset[str], but: bool) -> Is:
    return (lambda c: c not in characters) if but else (lambda c: c in characters)


def _between(low: str, high: str, ignore_case: bool) -> Is:
    if ignore_case:
        return lambda c: low <= c <= high or low <= c.lower() <= high or low <= c.upper() <= high
    return lambda c: low <= c <= high


def _is_at(where: str, text: str, at: int) -> bool:
    if where == "start":
        return at == 0
    if where == "end":
        return at == len(text)
    if where == "line start":
        return at == 0 or text[at - 1] == "\n"
    if where == "line end":
        return at == len(text) or text[at] == "\n"
    edge = (at > 0 and text[at - 1] in _WORD) != (at < len(text) and text[at] in _WORD)
    return edge == (where == "word edge")
