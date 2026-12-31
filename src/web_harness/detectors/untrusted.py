"""What a visitor sends, followed to the place where it does harm.

`web-security` looks at one line, and most holes need two: one line reads the request, and a
later one runs a query, opens a file or sends the visitor on with it. A value that the code
checks, cleans or turns into a number on its way is left alone. The file before the change is
followed too, so an old hole is not told again.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable
from functools import partial

from . import follow_python, follow_script
from .base import JS, DiffContext, FileChange, Finding, Severity, split_lines
from .facts import facts
from .follow import Hole, Project
from .migrations import is_migration
from .tampering import is_test
from .web_rules import A_MAIL

NAME = "untrusted-input"
CRITICAL, WARNING = Severity.CRITICAL, Severity.WARNING
COMES = "comes from the visitor and "
HARMS = {
    "sql": (
        CRITICAL,
        COMES + "becomes a part of an SQL query.",
        "Pass it as a parameter. A name of a column or a table must come from a fixed list.",
    ),
    "value": (
        CRITICAL,
        "is written into the text of an SQL query.",
        "Pass it as a parameter, and leave only a mark for it in the text.",
    ),
    "shell": (
        CRITICAL,
        COMES + "runs in a shell.",
        "Run the program without a shell, with a list of arguments.",
    ),
    "code": (
        CRITICAL,
        COMES + "runs as code.",
        "Parse the data (json, yaml.safe_load), or choose from a fixed list.",
    ),
    "template": (
        CRITICAL,
        COMES + "is read as a template, and a template can run code.",
        "Keep the template in a file, and give it the value as a variable.",
    ),
    "path": (
        WARNING,
        COMES + "chooses a file, so it can leave its folder (../).",
        "Take the file's name only, or check that the full path stays inside the folder.",
    ),
    "address": (
        WARNING,
        COMES + "is an address that the server opens, also inside your network.",
        "Allow only the hosts that it needs.",
    ),
    "redirect": (
        WARNING,
        COMES + "is where the visitor is sent, so a link to your site can lead to a false one.",
        "Allow only paths of this site: one `/` at the start, not two, and no `\\`.",
    ),
    "html": (
        WARNING,
        COMES + "goes into the page as HTML, so it can bring a script.",
        "Use a template that escapes it, or escape it here.",
    ),
    "markup": (
        WARNING,
        "goes into the page as HTML. What a person can write in it can bring a script.",
        "Show it as text. If it must be HTML, clean it first with the project's sanitizer.",
    ),
    "operator": (
        WARNING,
        COMES + 'can be an operator like {"$ne": ""} here, which every record passes.',
        "Turn it into a text first.",
    ),
    "pattern": (
        WARNING,
        COMES + "is used as a regular expression, and some keep the server busy for hours.",
        "Escape it, or search for the plain text.",
    ),
}


# A program that people run on their own computer opens the files and the addresses they name.
OWN_MACHINE = re.compile(r"(?:^|/)(?:cli|bin|scripts?|desktop|electron)/")
OWN_CHOICE = ("path", "address", "redirect", "pattern")
# A linter said the same about this line. `test-tampering` tells who made it silent.
ACCEPTED = re.compile(r"noqa:[\w, ]*\bS(?:308|704)\b|nosec|no-danger|noDangerouslySetInnerHtml")


def _is_accepted(change: FileChange, line: int) -> bool:
    lines = split_lines(change.new_text or "")
    # `// eslint-disable-next-line` stands above the attribute, and `__html` is below that.
    above = 0 if change.suffix == ".py" else 2
    return any(ACCEPTED.search(text) for text in lines[max(0, line - 1 - above) : line])


def _new(change: FileChange, project: Project, old_text: Callable[[], str | None]) -> list[Hole]:
    """The holes that the file did not have before."""
    follow = follow_python if change.suffix == ".py" else follow_script

    def holes(text: str) -> list[Hole]:
        found = follow.holes(text, change.path, project)
        return sorted(found, key=lambda hole: (hole.line, hole.harm, hole.name))

    found = holes(change.new_text or "")
    text = old_text() if found else None
    if not text:
        return found
    before, after = split_lines(text), split_lines(change.new_text or "")

    def key(hole: Hole, lines: list[str]) -> tuple[str, str]:
        return hole.harm, "".join(lines[hole.line - 1].split()) if hole.line <= len(lines) else ""

    old = Counter(key(hole, before) for hole in holes(text))
    new = []
    for hole in found:
        if old[key(hole, after)] > 0:
            old[key(hole, after)] -= 1
        else:
            new.append(hole)
    return new


def detect(ctx: DiffContext) -> list[Finding]:
    findings: list[Finding] = []
    known = facts(ctx)
    project = Project(known.files, known.text)
    for change in ctx.written:
        if change.status == "D" or is_test(change.path) or change.suffix not in (".py", *JS):
            continue
        for hole in _new(change, project, partial(ctx.text_before, change)):
            if hole.harm == "value" and is_migration(change.path):
                continue  # the values are in the migration itself
            if hole.harm in OWN_CHOICE and OWN_MACHINE.search(change.path):
                continue
            if hole.harm == "markup" and (
                A_MAIL.search(change.path) or _is_accepted(change, hole.line)
            ):
                continue
            severity, does, hint = HARMS[hole.harm]
            message = f"`{hole.name}` {does}" if hole.name else f"A value {does}"
            if hole.where:
                message = f"{message[:-1]} ({hole.where})."
            findings.append(
                Finding(NAME, severity, change.path, message, hole.line, hint, escalate=True)
            )
    return findings
