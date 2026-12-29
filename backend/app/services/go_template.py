"""Runs Go templates, the language of Helm charts, in Python.

A chart comes from an organization's own repository, so nothing in it is trusted: a template only ever sees texts, numbers,
lists and mappings, never a Python object; there is no network and no file access; and the steps, the time, the depth and
the size of what it makes are limited. What isn't supported raises TemplateProblem, so that nothing is guessed.

`app.services.helm_functions` has the functions a chart can use, and `app.services.helm_chart` puts a chart together.
"""

from __future__ import annotations

import ast
import re
import time
from typing import Any, Callable, Iterable, Iterator

MAX_STEPS = 400_000
MAX_DEPTH = 100
MAX_TEXT = 1024 * 1024
MAX_ENTRIES = 50_000


class TemplateProblem(Exception):
    """Why a template can't be followed, in words that fit after the name of its file."""


class Budget:
    """What rendering may still cost: steps and time."""

    def __init__(self, seconds: float, steps: int = MAX_STEPS):
        self.steps = steps if seconds > 0 else 0
        self.deadline = time.monotonic() + seconds
        self._look = 0

    def spend(self, steps: int = 1) -> None:
        self.steps -= steps
        self._look += steps
        if self._look > 500:
            self._look = 0
            if time.monotonic() > self.deadline:
                raise TemplateProblem("rendering it takes too long")
        if self.steps < 0:
            raise TemplateProblem("rendering it takes too long")

    def spend_on(self, value: Any) -> Any:
        """Counts everything in a value before it is copied or written: a list can hold the same list many times over,
        or itself."""
        left = [value]
        while left:
            one = left.pop()
            self.spend()
            if isinstance(one, dict):
                left += one.values()
            elif isinstance(one, list):
                left += one
            elif callable(one):
                raise TemplateProblem("it prints something that ZELQORA can't follow")
        return value


class Int64(int):
    """What Go calls int64, the result of its arithmetic. Only `kindOf` tells it from an int."""


class Methods(dict):
    """Something with functions of its own, like .Files.Get."""


class FileSet(Methods):
    """Some files of a chart. A template can go through them, by name."""

    def __init__(self, names: Iterable[str], text: Callable[[str], str], **functions: Any):
        super().__init__(Get=text, **functions)
        self.names, self.text = sorted(names), text


# ----------------------------------------------------------------------------------------------------- reading

_TOKEN = re.compile(
    r"""(?P<space>\s+)
    |(?P<string>"(?:[^"\\\n]|\\.)*")
    |(?P<raw>`[^`]*`)
    |(?P<char>'(?:[^'\\\n]|\\.)+')
    |(?P<number>[+-]?(?:0[xX][0-9a-fA-F_]+|0[bB][01_]+|0[oO][0-7_]+|(?:\d[\d_]*(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?))
    |(?P<field>\.[^\W\d]\w*)
    |(?P<variable>\$\w*)
    |(?P<word>[^\W\d]\w*)
    |(?P<dot>\.)
    |(?P<declare>:=)
    |(?P<sign>[=|,()])""",
    re.VERBOSE,
)
_TRIMMED_START = re.compile(r"-[ \t\r\n]")
_CLOSED = re.compile(r"(\s+-)?\}\}")
_COMMENT_CLOSED = re.compile(r"(\s-)?\}\}")
_ESCAPE = re.compile(r"""\\(?:x[0-9a-fA-F]{2}|u[0-9a-fA-F]{4}|U[0-9a-fA-F]{8}|[0-7]{3}|[abfnrtv\\'"])""")
_CONTROLS = ("if", "with", "range", "define", "block", "template", "end", "else", "break", "continue")
_NOT_WRITTEN_RIGHT = "it isn't written the way a Helm template must be"


def _unquoted(literal: str) -> str:
    """The text of a "…" literal."""
    body = literal[1:-1]
    if "\\" not in body:
        return body
    if len(_ESCAPE.sub("", body).split("\\")) > 1:
        raise TemplateProblem(_NOT_WRITTEN_RIGHT)
    # Go's and Python's escapes that are left are the same.
    return _ESCAPE.sub(lambda m: ast.literal_eval(f'"{m[0]}"'), body)


def _number(text: str) -> Any:
    digits = text.replace("_", "")
    if re.fullmatch(r"[+-]?0[0-7]+", digits):
        return int(digits, 8)
    try:
        return int(digits, 0)
    except ValueError:
        return float(digits)


def _pieces(text: str) -> Iterator[tuple[str, Any]]:
    """The text between the actions, trimmed where an action says so, and the tokens of each action."""
    at, trim = 0, False
    while True:
        start = text.find("{{", at)
        plain = text[at:] if start < 0 else text[at:start]
        if trim:
            plain = plain.lstrip(" \t\r\n")
        if start < 0:
            yield "text", plain
            return
        at = start + 2
        if _TRIMMED_START.match(text, at):
            plain = plain.rstrip(" \t\r\n")
            at += 2
        yield "text", plain
        if text.startswith("/*", at):
            end = text.find("*/", at + 2)
            closing = _COMMENT_CLOSED.match(text, end + 2) if end >= 0 else None
            if closing is None:
                raise TemplateProblem(_NOT_WRITTEN_RIGHT)
            at, trim = closing.end(), bool(closing[1])
            continue
        tokens = []
        spaced = True
        while True:
            closing = _CLOSED.match(text, at)
            if closing:
                at, trim = closing.end(), bool(closing[1])
                break
            token = _TOKEN.match(text, at)
            if token is None:
                raise TemplateProblem(_NOT_WRITTEN_RIGHT)
            at = token.end()
            if token.lastgroup == "space":
                spaced = True
                continue
            tokens.append((token.lastgroup, token[0], spaced))
            spaced = False
        yield "action", tokens


class _Tokens:
    """The tokens of one action, read one after the other."""

    def __init__(self, tokens: list[tuple[Any, str, bool]]):
        self.tokens = tokens
        self.at = 0
        self.depth = 0

    def peek(self, ahead: int = 0) -> tuple[Any, str, bool]:
        return self.tokens[self.at + ahead] if self.at + ahead < len(self.tokens) else ("end", "", True)

    def take(self) -> tuple[Any, str, bool]:
        token = self.peek()
        self.at += 1
        return token

    def ended(self) -> None:
        if self.peek()[0] != "end":
            raise TemplateProblem(_NOT_WRITTEN_RIGHT)

    # A pipeline is (the variables it sets, whether they exist already, its commands). A command is a list of operands.
    def pipeline(self, in_range: bool = False) -> tuple:
        names: list[str] = []
        exists = False
        if self.peek()[0] == "variable" and (
            self.peek(1)[1] in (":=", "=") or (in_range and self.peek(1)[1] == "," and self.peek(2)[0] == "variable")
        ):
            names.append(self.take()[1])
            if self.peek()[1] == ",":
                self.take()
                names.append(self.take()[1])
            sign = self.take()[1]
            if sign not in (":=", "="):
                raise TemplateProblem(_NOT_WRITTEN_RIGHT)
            exists = sign == "="
        commands = [self.command()]
        while self.peek()[1] == "|" and self.peek()[0] == "sign":
            self.take()
            commands.append(self.command())
        return tuple(names), exists, tuple(commands)

    def command(self) -> tuple:
        operands = []
        while not (self.peek()[0] == "end" or (self.peek()[0] == "sign" and self.peek()[1] in "|)")):
            operands.append(self.operand())
        if not operands:
            raise TemplateProblem(_NOT_WRITTEN_RIGHT)
        return tuple(operands)

    def operand(self) -> tuple:
        kind, text, _ = self.take()
        made: tuple
        if kind == "string":
            made = ("value", _unquoted(text))
        elif kind == "raw":
            made = ("value", text[1:-1].replace("\r", ""))
        elif kind == "char":
            character = _unquoted('"' + text[1:-1].replace('"', '\\"') + '"')
            if len(character) != 1:
                raise TemplateProblem(_NOT_WRITTEN_RIGHT)
            made = ("value", ord(character))
        elif kind == "number":
            made = ("value", _number(text))
        elif kind == "word" and text in ("true", "false", "nil"):
            made = ("value", {"true": True, "false": False, "nil": None}[text])
        elif kind == "word" and text not in _CONTROLS:
            made = ("function", text)
        elif kind == "field":
            made = ("dot", (text[1:],))
        elif kind == "dot":
            made = ("dot", ())
        elif kind == "variable":
            made = ("variable", text, ())
        elif text == "(":
            self.depth += 1
            if self.depth > MAX_DEPTH:
                raise TemplateProblem("it is nested too deeply")
            made = ("inner", self.pipeline(), ())
            if self.take()[1] != ")":
                raise TemplateProblem(_NOT_WRITTEN_RIGHT)
            self.depth -= 1
        else:
            raise TemplateProblem(_NOT_WRITTEN_RIGHT)
        names = []
        while self.peek()[0] == "field" and not self.peek()[2]:
            names.append(self.take()[1][1:])
        if names:
            if made[0] in ("value", "function"):
                raise TemplateProblem(_NOT_WRITTEN_RIGHT)
            made = (*made[:-1], (*made[-1], *names))
        return made


class _Reader:
    """Puts the pieces of one file together into a tree, and keeps the templates it defines."""

    def __init__(self, text: str):
        self.pieces = _pieces(text)
        self.defined: dict[str, tuple] = {}
        self.depth = 0

    def body(self, closes: tuple[str, ...]) -> tuple[tuple, str, _Tokens]:
        """The nodes up to an action that closes them: (nodes, `end` or `else`, the rest of that action)."""
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise TemplateProblem("it is nested too deeply")
        nodes: list[tuple] = []
        for kind, content in self.pieces:
            if kind == "text":
                if content:
                    nodes.append(("text", content))
                continue
            tokens = _Tokens(content)
            word = tokens.peek()[1] if tokens.peek()[0] == "word" else ""
            if word in ("end", "else"):
                tokens.take()
                if word not in closes:
                    raise TemplateProblem(_NOT_WRITTEN_RIGHT)
                self.depth -= 1
                return tuple(nodes), word, tokens
            nodes += self.action(word, tokens)
        if "" not in closes:
            raise TemplateProblem(_NOT_WRITTEN_RIGHT)
        return tuple(nodes), "", _Tokens([])

    def action(self, word: str, tokens: _Tokens) -> list[tuple]:
        if word not in _CONTROLS:
            node = ("print", tokens.pipeline())
            tokens.ended()
            return [node]
        tokens.take()
        if word in ("break", "continue"):
            tokens.ended()
            return [(word,)]
        if word in ("if", "with", "range"):
            return [self.block(word, tokens)]
        name = tokens.take()
        if name[0] not in ("string", "raw"):
            raise TemplateProblem(_NOT_WRITTEN_RIGHT)
        called = _unquoted(name[1]) if name[0] == "string" else name[1][1:-1]
        given = tokens.pipeline() if tokens.peek()[0] != "end" else None
        tokens.ended()
        if word != "template":
            nodes, _, rest = self.body(("end",))
            rest.ended()
            if not _is_empty(nodes) or called not in self.defined:
                if not _is_empty(self.defined.get(called, ())):
                    raise TemplateProblem(f"it defines \"{called[:100]}\" twice")
                self.defined[called] = nodes
        return [] if word == "define" else [("template", called, given)]

    def block(self, word: str, tokens: _Tokens) -> tuple:
        pipeline = tokens.pipeline(in_range=word == "range")
        tokens.ended()
        nodes, closed_by, rest = self.body(("end", "else"))
        otherwise: tuple = ()
        if closed_by == "else":
            again = rest.peek()[1]
            if again in ("if", "with") and word != "range":
                rest.take()
                self.depth += 1
                otherwise = (self.block(again, rest),)
                self.depth -= 1
                return word, pipeline, nodes, otherwise
            rest.ended()
            otherwise, _, rest = self.body(("end",))
        rest.ended()
        return word, pipeline, nodes, otherwise


def _is_empty(nodes: tuple) -> bool:
    return all(node[0] == "text" and not node[1].strip() for node in nodes)


def read(text: str) -> tuple[tuple, dict[str, tuple]]:
    """The tree of a template file, and those of the templates it defines by name."""
    try:
        reader = _Reader(text)
        return reader.body(("",))[0], reader.defined
    except RecursionError as exc:
        raise TemplateProblem("it is nested too deeply") from exc


# ----------------------------------------------------------------------------------------------------- writing values


def float_text(value: float) -> str:
    """A number as Go's %v prints it: 1e+06 for a million, 100000 for less."""
    if value != value or value in (float("inf"), float("-inf")):
        return "NaN" if value != value else "+Inf" if value > 0 else "-Inf"
    if value == 0:
        return "-0" if str(value).startswith("-") else "0"
    digits, _, exponent = f"{value:.16e}".partition("e")
    for precision in range(17):  # the fewest digits that still say the same number
        text = f"{value:.{precision}e}"
        if float(text) == value:
            digits, _, exponent = text.partition("e")
            break
    power = int(exponent)
    if power < -4 or power >= 6:
        return f"{digits}e{'-' if power < 0 else '+'}{abs(power):02d}"
    return f"{value:.{max(0, len(digits.lstrip('-').replace('.', '')) - 1 - power)}f}"


def text_from(value: Any) -> str:
    """A value as Go's %v prints it."""
    if isinstance(value, str):
        return value
    if value is None:
        return "<nil>"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(int(value))
    if isinstance(value, float):
        return float_text(value)
    if isinstance(value, dict) and not isinstance(value, Methods):
        return "map[" + " ".join(f"{key}:{text_from(value[key])}" for key in sorted(value)) + "]"
    if isinstance(value, list):
        return "[" + " ".join(map(text_from, value)) + "]"
    raise TemplateProblem("it prints something that ZELQORA can't follow")


def is_true(value: Any) -> bool:
    return bool(value.names if isinstance(value, FileSet) else value)


# ----------------------------------------------------------------------------------------------------- running


class _Break(Exception):
    pass


class _Continue(Exception):
    pass


Function = Callable[..., Any]


class Run:
    """One run of a chart's templates, which can use each other's definitions."""

    def __init__(self, defined: dict[str, tuple], functions: dict[str, Function], budget: Budget):
        self.defined = defined
        self.functions = functions
        self.budget = budget
        self.depth = 0
        self.written = 0

    def file(self, nodes: tuple, data: Any) -> str:
        """What a file's template makes of the data."""
        try:
            return self._made(nodes, data)
        except RecursionError as exc:
            raise TemplateProblem("it is nested too deeply") from exc

    def named(self, name: str, data: Any) -> str:
        """What the template defined under this name makes of the data."""
        if not isinstance(name, str) or name not in self.defined:
            raise TemplateProblem(f'it uses the template "{str(name)[:100]}", which isn\'t in this chart')
        return self._made(self.defined[name], data)

    def text(self, template: str, data: Any) -> str:
        """What a text that is a template itself makes of the data. What it defines ends with it."""
        nodes, defined = read(template)
        before = self.defined
        self.defined = {**before, **{name: body for name, body in defined.items() if not _is_empty(body) or name not in before}}
        try:
            return self._made(nodes, data)
        finally:
            self.defined = before

    def _made(self, nodes: tuple, data: Any) -> str:
        out: list[str] = []
        try:
            self._walk(nodes, data, [["$", data]], out)
        except (_Break, _Continue) as exc:
            raise TemplateProblem(_NOT_WRITTEN_RIGHT) from exc
        # What Go prints for a value that isn't set. Helm removes it.
        return "".join(out).replace("<no value>", "")

    def _write(self, text: str, out: list[str]) -> None:
        self.written += len(text)
        if self.written > 8 * MAX_TEXT:
            raise TemplateProblem("it renders more than ZELQORA reads")
        out.append(text)

    def _walk(self, nodes: tuple, dot: Any, names: list[list], out: list[str]) -> None:
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise TemplateProblem("its templates use each other too deeply")
        try:
            for node in nodes:
                self.budget.spend()
                kind = node[0]
                if kind == "text":
                    self._write(node[1], out)
                elif kind == "print":
                    value = self._pipeline(node[1], dot, names)
                    if not node[1][0]:  # one that sets a variable prints nothing
                        if isinstance(value, (dict, list)):
                            self.budget.spend_on(value)
                        self._write("" if value is None else text_from(value), out)
                elif kind in ("if", "with"):
                    mark = len(names)
                    value = self._pipeline(node[1], dot, names)
                    if is_true(value):
                        self._walk(node[2], value if kind == "with" else dot, names, out)
                    elif node[3]:
                        self._walk(node[3], dot, names, out)
                    del names[mark:]
                elif kind == "range":
                    self._range(node, dot, names, out)
                elif kind == "template":
                    self._write(self.named(node[1], self._pipeline(node[2], dot, names) if node[2] else None), out)
                else:
                    raise _Break if kind == "break" else _Continue
        finally:
            self.depth -= 1

    def _range(self, node: tuple, dot: Any, names: list[list], out: list[str]) -> None:
        _, (variables, exists, commands), body, otherwise = node
        over = self._pipeline(((), False, commands), dot, names)
        entries: Any
        if over is None:
            entries = []
        elif isinstance(over, FileSet):
            entries = [(name, over.text(name)) for name in over.names]
        elif isinstance(over, dict) and not isinstance(over, Methods):
            entries = [(key, over[key]) for key in sorted(over)]
        elif isinstance(over, list):
            entries = list(enumerate(over))
        elif isinstance(over, int) and not isinstance(over, bool) and len(variables) < 2 and over <= MAX_ENTRIES:
            entries = [(None, number) for number in range(over)]
        else:
            raise TemplateProblem("it repeats something for a value that isn't a list")
        mark = len(names)
        try:
            for key, entry in entries:
                self.budget.spend()
                given = [entry] if len(variables) == 1 else [key, entry]
                for name, value in zip(variables, given):
                    if exists:
                        self._variable(names, name)[1] = value
                    else:
                        names.append([name, value])
                try:
                    self._walk(body, entry, names, out)
                except _Continue:
                    pass
                del names[mark:]
        except _Break:
            pass
        del names[mark:]
        if not entries and otherwise:
            self._walk(otherwise, dot, names, out)

    @staticmethod
    def _variable(names: list[list], name: str) -> list:
        for known in reversed(names):
            if known[0] == name:
                return known
        raise TemplateProblem(f"it uses the variable {name[:100]}, which isn't set there")

    def _pipeline(self, pipeline: tuple, dot: Any, names: list[list]) -> Any:
        variables, exists, commands = pipeline
        value: tuple = ()
        for command in commands:
            value = (self._command(command, dot, names, value),)
        for name in variables:
            if exists:
                self._variable(names, name)[1] = value[0]
            else:
                names.append([name, value[0]])
        return value[0]

    def _command(self, command: tuple, dot: Any, names: list[list], piped: tuple) -> Any:
        first, given = command[0], command[1:]
        self.budget.spend()
        if first[0] == "function":
            if first[1] in ("and", "or"):  # these stop at the first value that decides
                value: Any = None
                for operand in (*given, *(("value", p) for p in piped)):
                    value = self._operand(operand, dot, names)
                    if is_true(value) == (first[1] == "or"):
                        break
                return value
            return self._call(first[1], [*(self._operand(o, dot, names) for o in given), *piped])
        if first == ("value", None):
            raise TemplateProblem(_NOT_WRITTEN_RIGHT)
        value = self._operand(first, dot, names, called=False)
        if callable(value):
            return self._checked(f".{first[-1][-1]}", value, [*(self._operand(o, dot, names) for o in given), *piped])
        if given or piped:
            raise TemplateProblem("it gives something to a value as if it were a function")
        return value

    def _call(self, name: str, given: list[Any]) -> Any:
        function = self.functions.get(name)
        if function is None:
            raise TemplateProblem(f"it uses the function {name[:100]}, which ZELQORA can't follow")
        return self._checked(name, function, given)

    def _checked(self, name: str, function: Function, given: list[Any]) -> Any:
        try:
            value = function(*given)
        except (TypeError, ValueError, LookupError, AttributeError, ArithmeticError) as exc:
            raise TemplateProblem(f"{name} gets a value there that it can't use") from exc
        if isinstance(value, str) and len(value) > MAX_TEXT or isinstance(value, (list, dict)) and len(value) > MAX_ENTRIES:
            raise TemplateProblem("it renders more than ZELQORA reads")
        if isinstance(value, (str, list, dict)):
            self.budget.spend(len(value) // (1000 if isinstance(value, str) else 10))
        return value

    def _operand(self, operand: tuple, dot: Any, names: list[list], called: bool = True) -> Any:
        kind = operand[0]
        if kind == "value":
            return operand[1]
        if kind == "function":
            return self._command((operand,), dot, names, ())
        if kind == "dot":
            value, path = dot, operand[1]
        elif kind == "variable":
            value, path = self._variable(names, operand[1])[1], operand[2]
        else:
            mark = len(names)
            value, path = self._pipeline(operand[1], dot, names), operand[2]
            del names[mark:]
        if value is None:  # as in ((.Values.a).b).c, which charts write to look into something that may not be set
            return None
        for index, name in enumerate(path):
            if not isinstance(value, dict):
                what = ("." if kind == "dot" else "") + ".".join(path[: index + 1])
                problem = "isn't set" if value is None else "isn't a group of values"
                raise TemplateProblem(f"it needs {what[:200]}, but what that is part of {problem}")
            value = value.get(name)
        return self._checked(f".{path[-1]}", value, []) if called and callable(value) else value
