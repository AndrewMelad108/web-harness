"""The line between server and browser: code that crosses it leaks secrets, fails the
build, or opens an endpoint that nobody meant to open.

Next.js client components and server actions, SvelteKit's server-only modules, and
public environment variables."""

from __future__ import annotations

import re

from .base import DiffContext, FileChange, Finding, Severity
from .facts import facts
from .tampering import is_test

NAME = "server-client"
SCRIPTS = (".ts", ".tsx", ".js", ".jsx")
DIRECTIVE = r"^\s*['\"]use {}['\"]"
USE_CLIENT = re.compile(DIRECTIVE.format("client"), re.M)
USE_SERVER = re.compile(DIRECTIVE.format("server"), re.M)
IMPORT = re.compile(
    r"""^\s*(?:import|export)\b(?!\s+type\b).*?['"]([^'"]+)['"]|\brequire\(['"]([^'"]+)['"]\)"""
)
SERVER_MODULE = re.compile(
    r"^(?:server-only|next/headers|next/server|(?:node:)?(?:fs|fs/promises|child_process|net|tls|dns)|"
    r"@prisma/client|pg|mysql2?|mongodb|mongoose|ioredis|redis|better-sqlite3|bcrypt|argon2|"
    r"nodemailer|stripe|drizzle-orm/(?!.*(?:zod|core)).+)(?:/|$)"
)
# In a browser this package only has the enums, and its types are gone when the code is built.
PRISMA, PRISMA_CLIENT = "@prisma/client", re.compile(r"\bPrismaClient\b|\*")
# `export const POST = handle(app)`: the routes, and their checks, are in the app.
GIVEN_ON = re.compile(r"=\s*[\w.]+\(\s*[\w.]+\s*\)\s*;?\s*$")
SERVER_FOLDER = re.compile(
    r"(?:^|/)(?:server|dal|data-access)(?:/|$)|/server\.(?:[jt]s)$|\.server$"
)
ENV_READ = re.compile(r"\bprocess\.env\.([A-Z][A-Z0-9_]*)")
PUBLIC_ENV = re.compile(r"^(?:NEXT_PUBLIC_|NODE_ENV$)")
ASYNC_COMPONENT = re.compile(r"^export default async function\s+[A-Z]")
ACTION = re.compile(r"^\s*export\s+(?:async\s+function\s+(\w+)|const\s+(\w+)\s*=\s*async\b)")
ACCESS = re.compile(
    r"\b(?:auth|session|getUser|currentUser|requireUser|verify\w*|assert\w*|can[A-Z]\w*|"
    r"signature|protected\w*|authorize\w*|authenticated\w*|permission\w*|actionClient|withAuth)\b"
)
ROUTE_HANDLER = re.compile(r"(?:^|/)app/(?:.+/)?route\.[jt]s$")
HANDLER = re.compile(r"^\s*export\s+(?:async\s+)?(?:function|const)\s+(POST|PUT|PATCH|DELETE)\b")
PAGE = re.compile(r"(?:^|/)app/(?:.+/)?(?:page|layout)\.[jt]sx?$")
NEXT = re.compile(r'"next"\s*:')
# These have an app/ folder with page.tsx too, but no server components.
OTHER_FRAMEWORK = re.compile(
    r'"(?:@react-router/dev|@remix-run/dev|vite|react-scripts|expo-router|gatsby|@rsbuild/core)"\s*:'
)
HOOKS = re.compile(r"\buse(?:State|Effect|Reducer|LayoutEffect|Ref)\s*[<(]")
SVELTE_BROWSER = re.compile(r"\+(?:page|layout)(?:\.svelte|\.[jt]s)$|\.svelte$")
SVELTE_SERVER = re.compile(r"^(?:\$lib/server(?:/|$)|\$env/(?:static|dynamic)/private$)")


def _finding(
    change: FileChange, severity: Severity, message: str, line: int | None, hint: str
) -> Finding:
    return Finding(
        NAME,
        severity,
        change.path,
        message,
        line=line,
        hint=hint,
        escalate=severity == Severity.CRITICAL,
    )


def _imports(change: FileChange) -> list[tuple[int, str]]:
    found = []
    for number, text in change.added:
        if match := IMPORT.search(text):
            spec = match.group(1) or match.group(2)
            if spec != PRISMA or PRISMA_CLIENT.search(text):
                found.append((number, spec))
    return found


def _client(change: FileChange) -> list[Finding]:
    findings = []
    for number, spec in _imports(change):
        if SERVER_MODULE.search(spec) or SERVER_FOLDER.search(spec):
            findings.append(
                _finding(
                    change,
                    Severity.CRITICAL,
                    f"A client component imports server code ({spec}).",
                    number,
                    "Read the data on the server and pass plain props, or call an action.",
                )
            )
    for number, text in change.added:
        for name in ENV_READ.findall(text):
            if not PUBLIC_ENV.search(name):
                findings.append(
                    _finding(
                        change,
                        Severity.WARNING,
                        f"{name} is empty in the browser.",
                        number,
                        "Read it on the server. Never rename a secret to NEXT_PUBLIC_.",
                    )
                )
        if ASYNC_COMPONENT.search(text):
            findings.append(
                _finding(
                    change,
                    Severity.CRITICAL,
                    "A client component cannot be async.",
                    number,
                    "Load the data in a server component above it.",
                )
            )
    return findings


def _endpoints(change: FileChange, pattern: re.Pattern[str], what: str) -> list[Finding]:
    """New actions or handlers in a file that never looks at who is calling."""
    if ACCESS.search(change.new_text or ""):
        return []
    findings = []
    for number, text in change.added:
        if (match := pattern.search(text)) and not GIVEN_ON.search(text):
            name = next(g for g in match.groups() if g)
            findings.append(
                _finding(
                    change,
                    Severity.WARNING,
                    f"{what} {name} can be called by anyone, and it does not check the user.",
                    number,
                    "Check the user and validate the input, or say why it is public.",
                )
            )
    return findings


def _server_first(ctx: DiffContext, path: str) -> bool:
    """Are pages server components here? The nearest package.json that names a framework tells;
    when none does, yes, as in a workspace that keeps Next.js somewhere else."""
    known = facts(ctx)
    manifests = {p for p in known.files if p.rsplit("/", 1)[-1] == "package.json"}
    folder = path
    while folder:
        folder = folder.rpartition("/")[0]
        manifest = f"{folder}/package.json" if folder else "package.json"
        if manifest not in manifests:
            continue
        text = known.text(manifest)
        if NEXT.search(text):
            return True
        if OTHER_FRAMEWORK.search(text):
            return False
    return True


def detect(ctx: DiffContext) -> list[Finding]:
    findings: list[Finding] = []
    for change in ctx.written:
        if change.status == "D" or change.binary or is_test(change.path):
            continue
        text = change.new_text or ""
        if SVELTE_BROWSER.search(change.path):
            for number, spec in _imports(change):
                if SVELTE_SERVER.search(spec):
                    findings.append(
                        _finding(
                            change,
                            Severity.CRITICAL,
                            f"Code that runs in the browser imports {spec}.",
                            number,
                            "Read it in +page.server.ts and return what the page needs.",
                        )
                    )
        if change.suffix not in SCRIPTS:
            continue
        head = text[:800]
        client = bool(USE_CLIENT.search(head))
        if client:
            findings += _client(change)
        if PAGE.search(change.path) and _server_first(ctx, change.path):
            new_directive = next((n for n, t in change.added if USE_CLIENT.search(t)), None)
            if new_directive:
                findings.append(
                    _finding(
                        change,
                        Severity.WARNING,
                        "A whole page became a client component.",
                        new_directive,
                        "Move the interactive part to its own small component.",
                    )
                )
            hook = next((n for n, t in change.added if HOOKS.search(t)), None)
            if hook and not client:
                findings.append(
                    _finding(
                        change,
                        Severity.CRITICAL,
                        "A server component uses a React hook.",
                        hook,
                        "Move it to a component that starts with 'use client'.",
                    )
                )
        if USE_SERVER.search(head):
            findings += _endpoints(change, ACTION, "The server action")
        elif ROUTE_HANDLER.search(change.path):
            findings += _endpoints(change, HANDLER, "The handler")
    return findings
