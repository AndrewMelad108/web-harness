"""Code that does not wait for what it started, or never stops it.

`list.forEach(async ...)` goes on before the work is done and loses its errors, `filter` with
an async test keeps everything (a promise is always true), and a listener that a component
adds to the window outlives the component. `unwaited` looks for a check that nobody waits for.
"""

from __future__ import annotations

import re

from . import unwaited
from .base import JS, DiffContext, FileChange, Finding, Severity
from .facts import facts
from .follow import Project
from .tampering import is_test

NAME = "async"
CALLBACK = r"\(\s*async\b(?!\s*:)"
LINES = (
    (
        re.compile(rf"\.forEach{CALLBACK}"),
        "`forEach` does not wait for async work, and its errors are lost.",
        "Use `for (const x of list) { await ... }`, or `await Promise.all(list.map(...))`.",
    ),
    (
        re.compile(rf"\.(?P<name>filter|some|every|find|findIndex|findLast){CALLBACK}"),
        "`{name}` gets a promise, which is always true, so the test decides nothing.",
        "Get the answers first with `await Promise.all(...)`, then use them.",
    ),
    (
        re.compile(rf"\bnew Promise(?:<[^()]*>)?{CALLBACK}"),
        "An error in this async function never rejects the promise: whoever waits, waits forever.",
        "Use the async function itself, without `new Promise`.",
    ),
)
# (what starts it, what must stand in the file to stop it, the name for the message)
LASTING = (
    (
        re.compile(
            r"(?<![\w.])(?:(?:window|document|globalThis|self|document\.body|"
            r"window\.visualViewport)\.)?addEventListener\(\s*['\"](?P<name>[\w:-]+)"
        ),
        re.compile(r"removeEventListener\(|\bAbortController\b|\{[^}]*\bsignal\b"),
        "The `{name}` listener is never removed",
    ),
    (
        # `const [interval, setInterval] = useState("day")` has the same name.
        re.compile(
            r"(?<![\w.])(?:window\.)?setInterval\(\s*(?:$|\(|async\b|function\b|[\w$.]+\s*(?:\(.*\)\s*)?,)"
        ),
        re.compile(r"\bclearInterval\("),
        "This `setInterval` is never cleared",
    ),
    (
        re.compile(r"\bnew (?P<name>WebSocket|EventSource|BroadcastChannel)\("),
        re.compile(r"\.close\("),
        "This `{name}` is never closed",
    ),
)
COMPONENT = re.compile(r"\b(?:useEffect|onMounted|onMount|mounted\s*\(|componentDidMount)\b")
TRIES = re.compile(r"\s*try\s*\{")
ONCE = re.compile(r"\bonce\s*:\s*true")


def _lasting(change: FileChange, text: str) -> list[Finding]:
    if change.suffix not in (".vue", ".svelte") and not COMPONENT.search(text):
        return []  # a script of its own may listen as long as the page lives
    lines = text.splitlines()
    findings = []
    for number, added in change.added:
        for starts, stops, message in LASTING:
            match = starts.search(added)
            if match is None or stops.search(text):
                continue
            if ONCE.search(" ".join(lines[number - 1 : number + 8])):
                continue
            what = message.format(**match.groupdict())
            findings.append(
                Finding(
                    NAME,
                    Severity.WARNING,
                    change.path,
                    f"{what}, so it goes on after the component is gone, once more each time.",
                    line=number,
                    hint="Stop it when the component goes: the function that useEffect returns, "
                    "onUnmounted or onDestroy.",
                )
            )
    return findings


def detect(ctx: DiffContext) -> list[Finding]:
    findings: list[Finding] = []
    known = facts(ctx)
    project = Project(known.files, known.text)
    for change in ctx.written:
        text = change.new_text
        if not text or change.suffix not in (".py", *JS) or is_test(change.path):
            continue
        findings += unwaited.found(change, project, NAME)
        if change.suffix == ".py":
            continue
        lines = text.split("\n")
        for number, added in change.added_code():
            # `new Promise(async (resolve, reject) => { try {` hands the error on itself.
            caught = (
                "Promise" in added and lines[number : number + 1] and TRIES.match(lines[number])
            )
            for pattern, message, hint in LINES:
                if not caught and (match := pattern.search(added)):
                    findings.append(
                        Finding(
                            NAME,
                            Severity.WARNING,
                            change.path,
                            message.format(**match.groupdict()),
                            line=number,
                            hint=hint,
                        )
                    )
        findings += _lasting(change, text)
    return findings
