"""A check that nobody waits for.

`if (isAdmin(user))` gets a promise when `isAdmin` is async, and a promise is always true: the
door stands open for everybody. In Python the same is true of a coroutine, and one that stands
alone on its line does not even run.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator

from .base import JS, MARKUP, FileChange, Finding, Severity
from .follow import Project
from .follow_python import dotted, file_of
from .names import WHO, protects
from .script_file import ScriptFile
from .source import python_tree

NAME = r"[A-Za-z_$][\w$]*(?:\??\.[A-Za-z_$][\w$]*)*"
# `if (isAdmin(user))`, `|| !canEdit(user)`: a call where a yes or a no is asked for.
ASKED = re.compile(
    rf"(?P<before>\b(?:if|while)\s*\(|&&|\|\||!|\{{)\s*(?P<no>!*)(?P<name>{NAME})\s*(?P<open>\()"
)
GOES_ON_ASKING = re.compile(r"\s*(?:&&|\|\||\?(?![.?]))")
A_TEST = re.compile(r"\b(?:if|while)\s*\(")
ALONE = re.compile(rf"^\s*(?P<name>{NAME})\s*(?P<open>\().*\)\s*;?\s*$")
A_GUARD = re.compile(r"_*(?:require|ensure|assert|enforce|authorize|check|verify|validate)", re.I)
GOES_ON = re.compile(r"(?:[(\[,=?:+]|=>|&&|\|\||\b(?:await|return|void|yield))\s*$")
KEPT = re.compile(
    rf"\b(?:const|let|var)\s+(?P<value>[\w$]+)\s*(?::[^=]+)?=\s*(?P<name>{NAME})\s*(?P<open>\()"
)
COMMENT = re.compile(r"\s//[^'\"`]*$")
SOON = 12  # lines
# Functions of packages that answer later, by the package.
LATER = {
    "compare": re.compile(r"bcrypt"),
    "verify": re.compile(r"argon2|node-rs/bcrypt|oslo/password"),
    "auth": re.compile(r"(?:^|/)auth$|@clerk/nextjs|next-auth"),
    "getServerSession": re.compile(r"next-auth"),
    "currentUser": re.compile(r"@clerk"),
}
ABOUT_LOGIN = re.compile(r"session|user|auth|login|member|owner", re.I)


def _closing(text: str, at: int) -> int:
    """The index after the bracket that ends the one at `at`; -1 when it is on another line."""
    deep = 0
    for index in range(at, len(text)):
        deep += (text[index] == "(") - (text[index] == ")")
        if deep == 0:
            return index + 1
    return -1


def _answers_later(file: ScriptFile, name: str) -> bool:
    """Whether the function behind this name is async."""
    name = name.replace("?.", ".")
    head, _, last = name.rpartition(".")
    if last in LATER:
        start = head or last
        module, there = file.imports.get(start, ("", ""))
        if LATER[last].search(module) and (head or there == last):
            return True
    if head == "this":
        own = [one for (_, method), one in file.functions.items() if method == last]
        return bool(own) and all(one.later for one in own)
    found = file.function(name, "")
    return found is not None and found[1].later


def _script(change: FileChange, project: Project) -> Iterator[tuple[int, str, str]]:
    """(line, function, what is wrong)"""
    file: ScriptFile | None = None
    text = change.new_text or ""
    lines = text.split("\n")

    def later(name: str) -> bool:
        nonlocal file
        if name.split(".")[0] in ("if", "for", "while", "switch", "catch", "function", "return"):
            return False
        file = file or ScriptFile.of(text, change.path, project)
        return _answers_later(file, name)

    for number, line in change.added_code():
        line = COMMENT.sub("", line)
        for match in ASKED.finditer(line):
            end = _closing(line, match.start("open"))
            if end > 0 and _is_test(line, match, end) and later(match["name"]):
                yield number, match["name"], "asked"
        match = ALONE.match(line)
        if match and _is_alone(change, lines, number, match) and later(match["name"]):
            yield number, match["name"], "alone"
        if (match := KEPT.search(line)) and _is_asked(
            lines[number : number + SOON], match["value"]
        ):
            end = _closing(line, match.start("open"))
            if end > 0 and re.match(r"\s*;?\s*$", line[end:]) and later(match["name"]):
                yield number, match["name"], match["value"]


def _is_test(line: str, match: re.Match[str], end: int) -> bool:
    """Whether the call answers yes or no here. In `cached || load(id)` it gives a value."""
    after = line[end:].lstrip()
    if after.startswith((".", "?.", "[")):
        return False  # `isAdmin(user).then(open)`
    if match["no"] or match["before"] == "!" or GOES_ON_ASKING.match(after):
        return True
    test = A_TEST.search(line)
    if test is None or test.start() > match.start() or not after.startswith(")"):
        return False
    return not 0 < _closing(line, test.end() - 1) <= match.start()


def _is_alone(change: FileChange, lines: list[str], number: int, match: re.Match[str]) -> bool:
    """Whether the line is nothing but a call that should stop somebody."""
    guards = protects(match["name"])
    if not guards or not A_GUARD.match(match["name"].rpartition(".")[2]):
        return False
    if guards != WHO and change.suffix in MARKUP:
        return False  # a form that looks at its fields while the user types
    call = match.string.rstrip().rstrip(";")
    before = next((line for line in reversed(lines[: number - 1]) if line.strip()), "")
    after = next((line for line in lines[number:] if line.strip()), "")
    return (
        _closing(call, match.start("open")) >= len(call)
        and not GOES_ON.search(before)
        and not after.lstrip().startswith((".", "?"))
    )


def _is_asked(lines: list[str], value: str) -> bool:
    """`if (!session)` before anybody waits for the session."""
    name = re.escape(value)
    for line in lines:
        if re.search(rf"\bif\s*\(\s*!?{name}\s*(?:\)|&&|\|\|)|!{name}\s*(?:\)|&&|\|\|)", line):
            return True
        if re.search(rf"(?<![\w$.]){name}\b", line):
            return False
    return False


def _python(change: FileChange, project: Project) -> Iterator[tuple[int, str, str]]:
    text = change.new_text or ""
    if "async def" not in text or (tree := python_tree(text)) is None:
        return
    file = file_of(text, change.path, project)
    added = {number for number, _ in change.added}
    if file is None:
        return

    def later(call: ast.Call, owner: str) -> str:
        if call.lineno not in added:
            return ""
        name = dotted(call.func)
        found = file.function(name, owner) if name else None
        return name if found and isinstance(found[1], ast.AsyncFunctionDef) else ""

    def asked(test: ast.AST) -> Iterator[ast.Call]:
        if isinstance(test, ast.BoolOp):
            for value in test.values:
                yield from asked(value)
        elif isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
            yield from asked(test.operand)
        elif isinstance(test, ast.Call):
            yield test

    def look(node: ast.AST, owner: str) -> Iterator[tuple[int, str, str]]:
        for child in ast.iter_child_nodes(node):
            inside = child.name if isinstance(child, ast.ClassDef) else owner
            if isinstance(child, (ast.If, ast.While, ast.Assert, ast.IfExp)):
                for call in asked(child.test):
                    if name := later(call, owner):
                        yield call.lineno, name, "asked"
            elif (
                isinstance(child, ast.Expr)
                and isinstance(child.value, ast.Call)
                and (name := later(child.value, owner))
            ):
                yield child.lineno, name, "never"
            yield from look(child, inside)

    yield from look(tree, "")


def found(change: FileChange, project: Project, detector: str) -> list[Finding]:
    """The checks in a changed file that nobody waits for."""
    if change.suffix == ".py":
        told = _python(change, project)
    elif change.suffix in JS:
        told = _script(change, project)
    else:
        return []
    findings = []
    for number, name, what in told:
        last = name.rpartition(".")[2]
        if what == "asked":
            says = f"`{last}` is async, and without `await` its answer is always true."
        elif what == "alone":
            says = f"Nobody waits for `{last}`, so the code goes on before it has checked anything."
        elif what == "never":
            says = f"`{last}` is async and nobody waits for it, so it never runs."
        else:
            says = f"`{what}` is a promise, which is always true: nobody waits for `{last}`."
        guards = protects(name) or last in LATER or ABOUT_LOGIN.search(last)
        severity = Severity.CRITICAL if guards else Severity.WARNING
        hint = f"Write `await {name}(...)`."
        findings.append(Finding(detector, severity, change.path, says, number, hint, escalate=True))
    return findings
