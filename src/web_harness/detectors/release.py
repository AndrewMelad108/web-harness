"""Release impact: changes that reach further than the code they are in. New packages,
a lock file left behind, supported browsers and Node versions, environment variables that
the servers do not have yet, redirects, search engines, CI and deployment files."""

from __future__ import annotations

import re

from ..platforms.js.project import LOCK_NAMES
from .base import DiffContext, FileChange, Finding, Severity, json_object
from .facts import facts
from .tampering import is_test

NAME = "release-impact"
DEP_GROUPS = ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies")
JS_LOCKS = frozenset(LOCK_NAMES)
PY_LOCKS = {"poetry.lock": "[tool.poetry", "uv.lock": "[project]", "Pipfile.lock": "[packages]"}
REQUIREMENT = re.compile(r"^\s*([A-Za-z][\w.-]*)(?:\[[\w,-]+\])?\s*(?:[=<>~!]=?|@|;|$)")
ENV_READS = (
    re.compile(r"\bprocess\.env\.([A-Z][A-Z0-9_]{2,})"),
    re.compile(r"\bprocess\.env\[['\"]([A-Z][A-Z0-9_]{2,})['\"]\]"),
    re.compile(r"\bimport\.meta\.env\.([A-Z][A-Z0-9_]{2,})"),
    re.compile(r"\bos\.(?:environ(?:\.get)?|getenv)\s*[\[(]\s*['\"]([A-Z][A-Z0-9_]{2,})['\"]"),
    re.compile(r"\b(?:env|config)(?:\.\w+)?\(\s*['\"]([A-Z][A-Z0-9_]{2,})['\"]"),
)
ENV_GIVEN = {"NODE_ENV", "PORT", "HOST", "CI", "MODE", "DEV", "PROD", "SSR", "BASE_URL", "HOME"}
ENV_GIVEN |= {"PATH", "VERCEL", "VERCEL_ENV", "VERCEL_URL", "NETLIFY", "TZ", "DEBUG", "PWD"}
ENV_EXAMPLE = re.compile(r"(?:^|/)\.env\.(?:example|sample|template|dist|defaults)$")
WATCHED = (
    (
        re.compile(r"(?:^|/)(?:middleware|proxy)\.[jt]s$"),
        "The middleware changed: it runs on every matching request.",
        "Check the pages it matches, signed in and signed out.",
    ),
    (
        re.compile(
            r"(?:^|/)(?:_redirects|_headers|vercel\.json|netlify\.toml|nginx[\w.-]*\.conf)$"
        ),
        "Redirects, headers or hosting settings changed.",
        "It takes effect for everyone at the next deploy.",
    ),
    (
        re.compile(r"(?:^|/)(?:robots\.(?:txt|ts)|sitemap\.(?:xml|ts))$"),
        "What search engines may read changed.",
        "",
    ),
    (
        re.compile(
            r"^\.github/workflows/|^\.gitlab-ci\.yml$|^\.circleci/|(?:^|/)Jenkinsfile$|"
            r"(?:^|/)(?:Dockerfile[\w.-]*|docker-compose[\w.-]*\.ya?ml|compose[\w.-]*\.ya?ml)$|"
            r"\.tf$|(?:^|/)wrangler\.\w+$|(?:^|/)fly\.toml$"
        ),
        "The CI, a container or the deployment changed.",
        "It is not covered by the harness's checks.",
    ),
    (
        re.compile(r"(?:^|/)(?:service-?worker|sw)\.[jt]s$"),
        "The service worker changed: old versions stay in browsers until it updates.",
        "Check that visitors get the new version.",
    ),
)
INSTALL_SCRIPTS = ("preinstall", "install", "postinstall", "prepare")
# What projects usually do there: git hooks, generated clients, patches.
USUAL_SCRIPT = re.compile(
    r"^(?:(?:npx |pnpm (?:exec )?|yarn )?(?:husky(?: install)?|lefthook install|simple-git-hooks|"
    r"patch-package|prisma generate|nuxt(?:i)? prepare|svelte-kit sync|only-allow \w+|"
    r"electron-builder install-app-deps)(?:\s*(?:&&|\|\|\s*(?:true|echo ''|echo \"\"))\s*|$))+$"
)
NOINDEX = re.compile(r"noindex|index\s*:\s*false|Disallow:\s*/\s*$")


def _finding(
    path: str, message: str, line: int | None = None, hint: str = "",
    severity: Severity = Severity.WARNING,
) -> Finding:  # fmt: skip
    return Finding(NAME, severity, path, message, line=line, hint=hint, escalate=True)


def _deps(data: dict) -> dict[str, str]:
    return {
        str(name): str(version)
        for group in DEP_GROUPS
        for name, version in (data.get(group) or {}).items()
    }


def _line_of(change: FileChange, needle: str) -> int | None:
    return next((n for n, text in change.added if needle in text), None)


def _package_json(ctx: DiffContext, change: FileChange) -> list[Finding]:
    old, new = json_object(change.old_text), json_object(change.new_text)
    before, after = _deps(old), _deps(new)
    findings = [
        _finding(
            change.path,
            f"New dependency: {name} {after[name]}.",
            _line_of(change, f'"{name}"'),
            "Check its license, size and upkeep, and whether the project already has one for this.",
        )
        for name in after
        if name not in before and not after[name].startswith(("workspace:", "file:", "link:"))
    ]
    for name in sorted(set(before) & set(after)):
        was, now = (re.search(r"\d+", v) for v in (before[name], after[name]))
        if was and now and was.group(0) != now.group(0):
            findings.append(
                _finding(
                    change.path,
                    f"{name} moves from {before[name]} to {after[name]}, a new major version.",
                    _line_of(change, f'"{name}"'),
                    "Read its upgrade guide.",
                )
            )
    if before != after:
        locks = [p for p in facts(ctx).files if p.rsplit("/", 1)[-1] in JS_LOCKS]
        if locks and not any(c.path in locks for c in ctx.changes):
            findings.append(
                _finding(
                    change.path,
                    f"The dependencies changed, but {locks[0]} did not.",
                    hint="Install with the project's package manager, so the CI can install too.",
                    severity=Severity.CRITICAL,
                )
            )
    scripts = [d.get("scripts") if isinstance(d.get("scripts"), dict) else {} for d in (old, new)]
    for name in INSTALL_SCRIPTS:
        script = scripts[1].get(name)
        if script and script != scripts[0].get(name) and not USUAL_SCRIPT.match(str(script)):
            findings.append(
                _finding(
                    change.path,
                    f"`{name}` runs by itself on every computer that installs: {script}",
                    _line_of(change, f'"{name}"'),
                    "Harmful packages start this way. Check what it runs.",
                )
            )
    for key, label in (("engines", "Node version"), ("browserslist", "supported browsers")):
        if old.get(key) != new.get(key) and change.status == "M":
            findings.append(
                _finding(
                    change.path,
                    f"The {label} changed ({key}).",
                    _line_of(change, f'"{key}"'),
                    "Some visitors or servers may stop working.",
                )
            )
    return findings


def _python_deps(ctx: DiffContext, change: FileChange) -> list[Finding]:
    removed = {m.group(1).lower() for _, t in change.removed if (m := REQUIREMENT.match(t))}
    findings = []
    if change.suffix in (".txt", ".in"):
        for number, text in change.added:
            match = REQUIREMENT.match(text)
            if match and match.group(1).lower() not in removed and not text.startswith("#"):
                findings.append(
                    _finding(
                        change.path,
                        f"New dependency: {match.group(1)}.",
                        number,
                        "Check its license and upkeep, and whether the project already has one.",
                    )
                )
        return findings
    if "dependencies" not in f"{change.new_text}" or change.status != "M":
        return []
    names = re.compile(r"^\s*[\"']([A-Za-z][\w.-]*)(?:\[[\w,-]+\])?\s*(?:[=<>~!@;].*)?[\"'],?\s*$")
    old = {m.group(1).lower() for _, t in change.removed if (m := names.match(t))}
    for number, text in change.added:
        if (match := names.match(text)) and match.group(1).lower() not in old:
            findings.append(_finding(change.path, f"New dependency: {match.group(1)}.", number))
    folder = change.path.rsplit("/", 1)[0] + "/" if "/" in change.path else ""
    for lock in PY_LOCKS:
        path = folder + lock
        if findings and path in ctx.base_files and not any(c.path == path for c in ctx.changes):
            findings.append(
                _finding(
                    change.path,
                    f"The dependencies changed, but {path} did not.",
                    hint="Lock again with the project's tool.",
                    severity=Severity.CRITICAL,
                )
            )
    return findings


def _env(ctx: DiffContext) -> list[Finding]:
    """A variable the code reads for the first time, which no example file names."""
    examples = [p for p in facts(ctx).files if ENV_EXAMPLE.search(p)]
    known = "\n".join(facts(ctx).text(p) for p in examples)
    findings: list[Finding] = []
    seen: set[str] = set()
    for change in ctx.changes:
        if change.status == "D" or change.binary or is_test(change.path):
            continue
        if change.suffix not in (
            ".ts",
            ".tsx",
            ".js",
            ".jsx",
            ".mjs",
            ".py",
            ".vue",
            ".svelte",
            ".astro",
        ):
            continue
        old = change.old_text or ""
        for number, text in change.added:
            for name in (n for pattern in ENV_READS for n in pattern.findall(text)):
                if name in seen or name in ENV_GIVEN or name in old:
                    continue
                seen.add(name)
                if re.search(rf"\b{name}\b", known):
                    continue
                where = f"add it to {examples[0]}, and" if examples else ""
                findings.append(
                    _finding(
                        change.path,
                        f"New environment variable: {name}.",
                        number,
                        f"Before the release, {where} set it on every server.".replace("  ", " "),
                    )
                )
    return findings


def detect(ctx: DiffContext) -> list[Finding]:
    findings: list[Finding] = []
    for change in ctx.changes:
        if change.binary:
            continue
        name = change.name
        for pattern, message, hint in WATCHED:
            if pattern.search(change.path):
                line = change.added[0][0] if change.added else None
                findings.append(_finding(change.path, message, line, hint))
                break
        if change.status == "D":
            continue
        if name == "package.json":
            findings += _package_json(ctx, change)
        elif (
            name == "pyproject.toml"
            or re.match(r"requirements[\w.-]*\.(?:txt|in)$", name)
            or ("requirements/" in change.path and change.suffix in (".txt", ".in"))
        ):
            findings += _python_deps(ctx, change)
        elif name in (
            ".browserslistrc",
            ".nvmrc",
            ".node-version",
            ".python-version",
            "runtime.txt",
        ):
            findings.append(
                _finding(change.path, "The supported browsers or the runtime version changed.")
            )
        if not is_test(change.path) and change.suffix in (
            ".ts",
            ".tsx",
            ".js",
            ".html",
            ".txt",
            ".vue",
        ):
            for number, text in change.added:
                if NOINDEX.search(text) and re.search(r"robots|Disallow|index\s*:", text):
                    findings.append(
                        _finding(
                            change.path,
                            "Search engines are told to leave a page out.",
                            number,
                            "Check that this is meant for production.",
                        )
                    )
    return findings + _env(ctx)
