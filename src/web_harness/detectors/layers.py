"""Architecture gate: new imports that cross a layer the wrong way.

Only lines the change adds are read, so old code that already breaks a rule is left
alone (the existing code is the baseline). A component that talks to the database or the
network by itself, a service that knows about HTTP, and a feature that reaches into
another one are mistakes that agents make often and reviewers miss. Each one is a plain
import check: it costs no tokens and gives the same answer every time.

A finding is critical when the user picked a named architecture profile for that
platform (`architecture.<platform>` in the config), and a warning otherwise.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..architecture.profiles import EXISTING
from .base import DiffContext, FileChange, Finding, Severity
from .tampering import is_test

NAME = "architecture"

UI_DIRS = frozenset({"ui", "components", "views", "widgets", "templates"})
DOMAIN_DIRS = frozenset({"domain", "usecases", "use-cases", "entities"})


@dataclass(frozen=True)
class Rule:
    suffixes: tuple[str, ...]
    platforms: tuple[str, ...]  # whose profile makes this rule strict
    layer: str  # "ui" or "domain"
    pattern: re.Pattern[str]
    message: str
    hint: str
    skip: re.Pattern[str] | None = None  # allowed even though the pattern matches


JS = (".ts", ".tsx", ".js", ".jsx", ".vue", ".svelte")
JS_SERVER_DATA = re.compile(
    r"""(?:from\s+|require\(\s*)['"](@prisma/client|drizzle-orm(?:/[\w-]+)?|typeorm|mongoose|pg|"""
    r"""mysql2?|knex|sequelize|ioredis|redis|better-sqlite3|mongodb)(?:/[^'"]*)?['"]"""
)
JS_HTTP = re.compile(
    r"""(?:from\s+|require\(\s*)['"](axios|ky|got|superagent)['"]|(?<![\w.])(fetch)\("""
)
JS_FRAMEWORK = re.compile(
    r"""(?:from\s+|require\(\s*)['"](react(?:-dom)?|next/[\w-]+|vue|svelte|express|fastify|"""
    r"""@nestjs/[\w-]+|@angular/[\w-]+)['"]"""
)
FEATURE = re.compile(r"(?:^|/)features/([\w-]+)/")
FEATURE_IMPORT = re.compile(r"""['"](?:[@~#]/|\.\./)[^'"]*?features/([\w-]+)/([^'"]+)['"]""")
PY = (".py",)
PY_VIEW_QUERY = re.compile(r"\bcursor\(\)|\.raw\(|\bconnection\.execute\(")
PY_WEB = re.compile(
    r"^\s*(?:from|import)\s+(django\.http|django\.shortcuts|rest_framework(?:\.(?:views|response))?|"
    r"fastapi|flask|starlette)\b"
)

UI_MESSAGE = "A component talks to the server or the database directly ({what})."
UI_HINT = "Go through the feature's API client, hook or loader, as the existing components do."
DOMAIN_MESSAGE = "The domain layer now depends on a framework ({what})."
DOMAIN_HINT = "Keep domain code plain; put this in the route or component and pass the result in."
SERVICE_MESSAGE = "A service now depends on the web layer ({what})."
SERVICE_HINT = "Return data or raise your own error, and let the view turn it into a response."
VIEW_MESSAGE = "A view runs SQL by itself ({what})."
VIEW_HINT = "Put the query where the project keeps its queries (a manager, selector or service)."
FRONT = ("next", "react", "vue", "svelte", "angular")

RULES = (
    Rule(JS, FRONT, "ui", JS_SERVER_DATA, UI_MESSAGE, UI_HINT),
    Rule(JS, FRONT, "ui", JS_HTTP, UI_MESSAGE, UI_HINT),
    Rule(JS, (*FRONT, "node"), "domain", JS_FRAMEWORK, DOMAIN_MESSAGE, DOMAIN_HINT),
    Rule(PY, ("python",), "service", PY_WEB, SERVICE_MESSAGE, SERVICE_HINT),
    Rule(PY, ("python",), "view", PY_VIEW_QUERY, VIEW_MESSAGE, VIEW_HINT),
)


def layer(path: str) -> str | None:
    """The layer a file belongs to, from its folders and its name, or None."""
    parts = [p.lower() for p in path.split("/")[:-1]]
    name = path.rsplit("/", 1)[-1].lower()
    if name.endswith(".py"):
        if name in ("services.py", "selectors.py") or {"services", "selectors"} & set(parts):
            return "service"
        if name in ("views.py", "apis.py", "viewsets.py") or {"views", "viewsets"} & set(parts):
            return "view"
        return None
    if DOMAIN_DIRS & set(parts):
        return "domain"
    return "ui" if UI_DIRS & set(parts) else None


def strict_platforms(picks: dict[str, str]) -> set[str]:
    """Platforms where the user picked a named profile, so a broken rule blocks."""
    return {platform for platform, value in picks.items() if value and value != EXISTING}


def _what(match: re.Match[str]) -> str:
    found = next((g for g in match.groups() if g), match.group(0))
    return found.strip().rstrip(".")


def _check(change: FileChange, where: str, strict: set[str]) -> list[Finding]:
    findings = []
    for rule in RULES:
        if rule.layer != where or change.suffix not in rule.suffixes:
            continue
        severity = Severity.CRITICAL if strict & set(rule.platforms) else Severity.WARNING
        for number, text in change.added:
            match = rule.pattern.search(text)
            if match is None or (rule.skip is not None and rule.skip.search(text)):
                continue
            findings.append(
                Finding(
                    NAME,
                    severity,
                    change.path,
                    rule.message.format(what=_what(match)),
                    line=number,
                    hint=rule.hint,
                )
            )
    return findings


def _other_features(change: FileChange, strict: set[str]) -> list[Finding]:
    """A feature that reaches into another feature's files."""
    own = FEATURE.search(change.path)
    if own is None or change.suffix not in JS:
        return []
    found = []
    for number, text in change.added:
        match = FEATURE_IMPORT.search(text)
        if match and match.group(1) != own.group(1):
            found.append(
                Finding(
                    NAME,
                    Severity.CRITICAL if strict & {"next", "react"} else Severity.WARNING,
                    change.path,
                    f"The {own.group(1)} feature uses the inside of {match.group(1)}.",
                    line=number,
                    hint="Move what both need to the shared code, or join them in the page.",
                )
            )
    return found


def detect(ctx: DiffContext, picks: dict[str, str] | None = None) -> list[Finding]:
    strict = strict_platforms(picks or {})
    findings: list[Finding] = []
    for change in ctx.changes:
        if change.status == "D" or change.binary or is_test(change.path):
            continue
        findings += _other_features(change, strict)
        where = layer(change.path)
        if where is not None:
            findings += _check(change, where, strict)
    return findings
