"""Failures that look like an empty answer.

A request fails, the code returns `[]`, and the page says "no orders yet". Nobody sees the
error: not the user, not the logs, not the tests. An empty `catch` is found by the
test-tampering detector; this one reads what a `catch` gives back instead of the error.
Only server requests count: a default for a broken JSON text or for a missing storage key is
fine.
"""

from __future__ import annotations

import itertools
import re

from .base import JS, DiffContext, FileChange, Finding, Severity
from .tampering import is_test

NAME = "hidden-failure"

REQUEST = re.compile(
    r"\bfetch\w*\s*\(|\$fetch\b|\b(?:axios|ky|got|http|https|api|apiClient|client|\$api|\$http|"
    r"supabase|prisma|db|apollo\w*|graphql|trpc)\b\s*(?:\.|\()|"
    r"\.(?:get|post|put|patch|delete|request|query|mutate|findMany|findUnique|findFirst|"
    r"execute)(?:<[^()]*>)?\(\s*[`'\"]/|\bawait\s+\w*(?:[Ss]ervice|[Rr]epo(?:sitory)?|[Aa]pi|"
    r"[Cc]lient)\w*\.",
)
PY_REQUEST = re.compile(
    r"\b(?:requests|httpx|aiohttp|urllib|urlopen|session|client|http|api|cursor|conn|connection|"
    r"db|redis)\b\s*(?:\.|\()|\.objects\.|\bawait\s"
)
# A function that says it gets something, when its promise is caught on the spot.
GETS = re.compile(r"\b(?:get|fetch|load|list|search|query)[A-Z]\w*\(")
# `return false` is not here: it says that something did not work.
EMPTY = (
    r"(?:\[\s*\]|\(?\{\s*\}\)?|null|undefined|''|\"\"|``|"
    r"\(?\{\s*(?:\w+\s*:\s*(?:\[\s*\]|\{\s*\}|null|0|''|\"\")\s*,?\s*)+\}\)?)"
)
# `=> {}`, `=> null` and `=> undefined` are the empty catch of the test-tampering detector.
CATCH_CALL = re.compile(rf"\.catch\(\s*(?:async\s*)?\(?[^()]*\)?\s*=>\s*(?P<value>{EMPTY})\s*\)")
FOUND_ELSEWHERE = re.compile(r"\{\s*\}|null|undefined")
CATCH = re.compile(r"\bcatch\s*(?:\([^)]*\))?\s*\{")
RETURNS_EMPTY = re.compile(rf"^return\s+{EMPTY}\s*;?$")
LOGS = re.compile(
    r"(?:console|logger|log|Sentry|\$log)\s*\.\s*\w+\s*\((?:[^()]|\([^()]*\))*\)\s*;?"
)
COMMENT = re.compile(r"/\*.*?\*/|(?<!:)//[^\n]*", re.DOTALL)
PARSES = re.compile(r"\.(?:json|text|blob|formData)\(\s*\)\s*$|JSON\.parse\([^)]*\)\s*$")
PY_EXCEPT = re.compile(
    r"^(?P<indent>[ \t]*)except(?P<what>[^:\n]*):[ \t]*(?P<rest>[^\n]*)\n"
    r"(?P<body>(?:(?P=indent)[ \t]+[^\n]*\n|[ \t]*\n)*)",
    re.M,
)
# `except Order.DoesNotExist: return None` is an answer, not a hidden failure.
BROAD = re.compile(
    r"^\s*(?:$|as\b)|\b(?:Base)?Exception\b|\b(?:Request|HTTP|Http|Connection|Timeout|Database|"
    r"Operational|API|Api|Client|Network|URL)\w*(?:Error|Exception|Timeout)?\b"
)
PY_EMPTY = re.compile(r"^return\s+(?:\[\s*\]|\{\s*\}|None|''|\"\"|\(\s*\)|dict\(\)|list\(\))$")
PY_LOG = re.compile(r"^(?:print|log|logger|logging|sentry_sdk)\b[.\w]*\(")

MESSAGE = "A failed request looks like an empty answer: the error is replaced with `{}`."
HINT = "Let the error through, or return a state that the caller can tell from an empty answer."


def _block(text: str, start: int, limit: int = 3000) -> str:
    """The text of a block, after its `{`."""
    depth = 1
    for index in range(start, min(len(text), start + limit)):
        depth += {"{": 1, "}": -1}.get(text[index], 0)
        if not depth:
            return text[start:index]
    return ""


def _try_before(text: str, at: int) -> str:
    """The block that ends right before a `catch`."""
    end = text.rfind("}", max(0, at - 200), at)
    if end < 0 or text[end + 1 : at].strip():
        return ""
    depth = 0
    for index in range(end, max(-1, end - 6000), -1):
        depth += {"}": 1, "{": -1}.get(text[index], 0)
        if not depth:
            return text[index + 1 : end]
    return ""


def _statement(text: str, at: int) -> str:
    """The statement up to this place."""
    start = max(0, at - 800)
    piece = text[start:at]
    cut = max(piece.rfind(";"), piece.rfind("\n\n"), piece.rfind("=> {\n"))
    return piece[cut + 1 :]


def _script(text: str) -> list[tuple[int, int, str]]:
    """(start, end, what is returned) for each place that hides a failure."""
    found = []
    for match in CATCH_CALL.finditer(text):
        before = _statement(text, match.start())
        value = match["value"]
        if FOUND_ELSEWHERE.fullmatch(value) or PARSES.search(before.rstrip()):
            continue
        if REQUEST.search(before) or GETS.search(before):
            found.append((match.start(), match.end(), value))
    for match in itertools.islice(CATCH.finditer(text), 500):
        body = _block(text, match.end())
        rest = LOGS.sub("", COMMENT.sub("", body)).strip()
        if not RETURNS_EMPTY.match(rest):
            continue
        if REQUEST.search(_try_before(text, match.start())):
            value = rest.removeprefix("return").strip(" ;")
            found.append((match.start(), match.end() + len(body), value))
    return found


def _python(text: str) -> list[tuple[int, int, str]]:
    found = []
    for match in PY_EXCEPT.finditer(text if text.endswith("\n") else text + "\n"):
        if not BROAD.search(match["what"]):
            continue
        lines = [match["rest"], *match["body"].splitlines()]
        lines = [line.split("  #")[0].strip() for line in lines]
        lines = [line for line in lines if line and not line.startswith("#")]
        lines = [line for line in lines if not (PY_LOG.match(line) and line.endswith(")"))]
        if len(lines) != 1 or not PY_EMPTY.match(lines[0]):
            continue
        tried = re.split(rf"^{match['indent']}try:", text[: match.start()], flags=re.M)[-1]
        if PY_REQUEST.search(tried):
            found.append((match.start(), match.end(), lines[0].removeprefix("return").strip()))
    return found


def _in_change(change: FileChange, text: str, found: list[tuple[int, int, str]]) -> list[Finding]:
    added = {number for number, _ in change.added}
    findings = []
    for start, end, value in found:
        first = text.count("\n", 0, start) + 1
        last = first + text.count("\n", start, end - 1)
        if not added & set(range(first, last + 1)):
            continue
        findings.append(
            Finding(
                NAME,
                Severity.WARNING,
                change.path,
                MESSAGE.format(re.sub(r"\s+", " ", value)[:40]),
                line=first,
                hint=HINT,
            )
        )
    return findings


def detect(ctx: DiffContext) -> list[Finding]:
    findings: list[Finding] = []
    for change in ctx.changes:
        text = change.new_text
        if not text or not change.added or is_test(change.path):
            continue
        if change.suffix in JS and "catch" in text:
            findings += _in_change(change, text, _script(text))
        elif change.suffix == ".py" and "except" in text:
            findings += _in_change(change, text, _python(text))
    return findings
