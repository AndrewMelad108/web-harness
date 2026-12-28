"""The production build: what only `next build` or `vite build` catches (a server-only
module in a client component, a page that cannot be prerendered, a missing export).

It is slow, so by default (`web.build = "auto"`) it runs only when the change can break it:
a dependency, a build configuration, a route, or a "use client" / "use server" boundary.
It runs the package's own `build` script, and only when that script does not deploy and
its output is ignored by git, so it never leaves files in your change. After a build the
size of the JavaScript sent to browsers is measured and compared with the last one.
"""

from __future__ import annotations

import contextlib
import gzip
import hashlib
import json
import re
import shutil
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

from ... import proc
from ...core.snapshot import git
from ...paths import global_state_dir
from ..common import Paths, plain, tail
from ..quiet import ENV
from ..results import Problem
from .project import BUILD_CONFIGS, LOCKS, TSCONFIG, JsPackage

MODES = ("auto", "always", "never")
ROUTES = re.compile(
    r"(?:^|/)(?:app/(?:.+/)?(?:page|layout|route|loading|error|not-found|template|default)|"
    r"src/routes/.+|app/routes(?:/.+|)|pages/.+|middleware|proxy|instrumentation)"
    r"\.(?:[cm]?[jt]sx?|vue|svelte|astro|mdx?)$"
)
DEPLOYS = re.compile(
    r"\b(?:deploy|publish|release|migrate|push|vercel|netlify|wrangler|firebase|sst|"
    r"docker|kubectl|aws|gcloud|gh-pages|rsync|scp|ssh|eas)\b"
)
# (dependency, output folders, folders with the JavaScript that browsers download)
OUTPUTS = (
    ("next", (".next",), (".next/static",)),
    ("nuxt", (".nuxt", ".output"), (".output/public",)),
    ("@sveltejs/kit", (".svelte-kit",), (".svelte-kit/output/client",)),
    ("@react-router/dev", ("build",), ("build/client",)),
    ("@remix-run/dev", ("build",), ("build/client",)),
    ("astro", ("dist",), ("dist",)),
    ("@angular/core", ("dist",), ("dist",)),
    ("gatsby", ("public", ".cache"), ("public",)),
    ("react-scripts", ("build",), ("build/static",)),
    ("@nestjs/core", ("dist",), ()),
    ("vite", ("dist",), ("dist",)),
)
# Failures that are the machine's or the network's, not the change's.
OUTSIDE = re.compile(
    r"Failed to fetch|ENOTFOUND|EAI_AGAIN|ECONNREFUSED|ETIMEDOUT|getaddrinfo|"
    r"No space left on device|heap out of memory|"
    r"(?:Missing|Invalid|required) (?:required )?environment variables?|"
    r"[A-Z][A-Z0-9_]{3,} (?:is not (?:set|defined)|environment variable)",
    re.I,
)
PLACE = re.compile(
    r"(?:^|\s|\()(?:\./)?(?P<file>[\w@.()\[\]/ -]+\.(?:[cm]?[jt]sx?|vue|svelte|astro|css|scss))"
    r"(?::(?P<line>\d+)(?::\d+)?|\s\((?P<line2>\d+):\d+\))",
)
ERROR = re.compile(
    r"\berror\b|Module not found|cannot be|can only be|Failed to|You're importing", re.I
)
SIZE_STEP = 5 * 1024  # a smaller change in size is not worth a line


@dataclass
class Built:
    problems: list[Problem] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    tail: str = ""


def why(package: JsPackage, changes: list[tuple[str, str]], mode: str) -> str:
    """Why the production build should run for this change, "" when it should not."""
    if mode == "never" or not changes or not package.scripts.get("build") or package.native:
        return ""  # a phone app's build script often starts a build in the cloud
    if mode == "always":
        return "web.build is always"
    if not package.framework[1] and "vite" not in package.deps:
        return ""  # a library: its types and tests are enough
    setup = {"package.json", TSCONFIG, *(lock for lock, _ in LOCKS), *BUILD_CONFIGS}
    for path, status in changes:
        inside = path[len(package.rel) + 1 :] if package.rel else path
        if inside.rsplit("/", 1)[-1] in setup:
            return f"{inside} changed"
        if ROUTES.search(inside) and status in ("A", "D"):
            return f"a route was {'added' if status == 'A' else 'removed'}"
        if package.framework[1] == "next" and ROUTES.search(inside):
            return "a route changed"
        if status != "D" and _boundary(package.root / path):
            return "a client or server file changed"
    return ""


def _boundary(path: Path) -> bool:
    if path.suffix not in (".ts", ".tsx", ".js", ".jsx"):
        return False
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            head = handle.read(600)
    except OSError:
        return False
    return bool(re.search(r"^\s*['\"]use (?:client|server)['\"]", head, re.M))


def outputs(package: JsPackage) -> tuple[tuple[str, ...], tuple[str, ...]]:
    for dependency, folders, browser in OUTPUTS:
        if dependency in package.deps:
            return folders, browser
    return ("dist",), ()


def refuse(package: JsPackage) -> str:
    """Why this package's build script is not run, "" when it is safe to run."""
    script = package.scripts.get("build", "")
    if match := DEPLOYS.search(script):
        return f"its build script also does more than build ({match.group(0)})"
    folders, _ = outputs(package)
    for folder in folders:
        if not git(package.dir, "check-ignore", "-q", f"{folder}/x", check=False).ok:
            return f"its output folder {package.path(folder)}/ is not ignored by git"
    return ""


@contextlib.contextmanager
def _kept(file: Path) -> Iterator[None]:
    """Next.js writes this file again in every build. In a project that commits it, that would
    look like an edit from outside the team."""
    before = file.read_bytes() if file.is_file() else None
    try:
        yield
    finally:
        if before is not None and (not file.is_file() or file.read_bytes() != before):
            file.write_bytes(before)


def run(
    package: JsPackage, manager: str, paths: Paths, timeout_s: float, budget_kb: int = 0
) -> Built:
    built = Built()
    if reason := refuse(package):
        built.notes.append(f"{package.name}: the production build did not run: {reason}.")
        return built
    command = shutil.which(manager)
    if command is None:
        built.notes.append(f"The production build did not run: {manager} was not found.")
        return built
    env = {**ENV, "CI": "1", "NO_COLOR": "1", "FORCE_COLOR": "0", "NODE_ENV": "production"}
    with _kept(package.dir / "next-env.d.ts"):
        out = proc.run([command, "run", "build"], cwd=package.dir, env=env, timeout=timeout_s)
    if out.timed_out:
        minutes = f"{timeout_s // 60:.0f}"
        built.problems.append(
            Problem("environment", f"The production build did not finish in {minutes} min.")
        )
        return built
    text = plain(out.stdout + "\n" + out.stderr)
    if not out.ok:
        found = parse_failure(text, paths, package)
        outside = OUTSIDE.search(text)
        if outside and not any(p.file for p in found):
            built.notes.append(
                f"{package.name}: the production build could not finish here "
                f"({outside.group(0)}), so it was not checked."
            )
            return built
        built.problems += found
        built.tail = tail(out)
        return built
    _sizes(package, built, budget_kb)
    return built


def parse_failure(text: str, paths: Paths, package: JsPackage) -> list[Problem]:
    """The errors of a failed build, with their place when the tool printed one."""
    lines = [line.rstrip() for line in text.splitlines()]
    problems: list[Problem] = []
    for number, line in enumerate(lines):
        match = PLACE.search(line)
        if match is None:
            continue
        file = paths.relative(match["file"].strip(), package.rel)
        if not (package.root / file).is_file() or "node_modules" in file:
            continue
        around = [
            line,
            *lines[number + 1 : number + 4],
            *reversed(lines[max(0, number - 2) : number]),
        ]
        message = next((t.strip() for t in around if ERROR.search(t)), "")
        if not message:
            continue
        where = int(match["line"] or match["line2"])
        if not any(p.file == file and p.line == where for p in problems):
            problems.append(Problem("build", message[:300], file, where))
    if problems:
        return problems[:10]
    first = next((line.strip() for line in lines if ERROR.search(line)), "see its output")
    return [Problem("build", f"{package.name}: the production build failed: {first}"[:400])]


def browser_js_size(package: JsPackage) -> int | None:
    """Bytes (gzip) of the JavaScript the build made for browsers."""
    _, folders = outputs(package)
    total, seen = 0, False
    for folder in folders:
        for file in (package.dir / folder).rglob("*.js"):
            if not file.is_file():  # Next.js names a folder after a route like /theme.js
                continue
            seen = True
            total += len(gzip.compress(file.read_bytes(), 6))
    return total if seen else None


def _state(package: JsPackage) -> Path:
    key = hashlib.sha1(str(package.dir.resolve()).encode()).hexdigest()[:12]
    return global_state_dir() / "bundle-size" / f"{key}.json"


def _sizes(package: JsPackage, built: Built, budget_kb: int) -> None:
    size = browser_js_size(package)
    if size is None:
        return
    path = _state(package)
    try:
        before = int(json.loads(path.read_text(encoding="utf-8"))["bytes"])
    except (OSError, ValueError, KeyError, TypeError):
        before = None
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"bytes": size}), encoding="utf-8")
    line = f"{package.name}: the build sends {size / 1024:.0f} kB of JavaScript (gzip)"
    if before is not None and abs(size - before) >= SIZE_STEP:
        line += f", {(size - before) / 1024:+.0f} kB since the last build the harness made"
    built.notes.append(line + ".")
    if budget_kb and size > budget_kb * 1024:
        built.problems.append(
            Problem(
                "size",
                f"{size / 1024:.0f} kB of JavaScript (gzip) is over the project's budget of "
                f"{budget_kb} kB (web.bundle_budget_kb). Load the new code on demand, or use "
                "something smaller.",
            )
        )
