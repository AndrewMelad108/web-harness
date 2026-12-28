"""Zero-token Python gates, run by the harness with the project's own environment
(its virtualenv), never the harness's. Each runs only when the project has set the tool up.

1. Syntax of every changed file, then Ruff or Flake8: a problem counts on a line the
   change added.
2. Formatting (Ruff, Black, isort): a file that was formatted before must stay formatted.
3. mypy on the changed files, on added lines.
4. Django: `manage.py check`, and `makemigrations --check` when a model changed.
5. The tests that reach the change (pytest, or Django's own runner).

Nothing here installs packages, runs migrations or touches your database: a test run
uses the test database that the project's own settings create.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import time
import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from ... import proc
from ...config.schema import DEFAULT_DONE
from ...core import snapshot
from ...core.locks import file_lock
from ...detectors.base import DiffContext
from ...paths import global_state_dir
from ..common import Paths, added_lines, is_added, last_line, overall, plain, safe, tail
from ..results import CheckResult, Problem
from .graph import PyGraph, is_test
from .project import REQUIREMENTS, PyService, load, service_for

NAME = "Python"
ENV = {"PYTHONDONTWRITEBYTECODE": "1", "NO_COLOR": "1", "PY_COLORS": "0"}
SETUP = {"pyproject.toml", "setup.cfg", "setup.py", "tox.ini", "pytest.ini", "uv.lock"}
SETUP |= {"poetry.lock", "Pipfile", "Pipfile.lock"}
MAX_FILES = 200
MAX_TEST_FILES = 40  # the nearest test files to the change; the rest is the CI's job
MODULES = ("ruff", "flake8", "isort", "black", "mypy", "pytest", "django")
FLAKE_LINE = re.compile(r"^(?P<file>.+?):(?P<line>\d+):(?P<col>\d+): (?P<text>[A-Z]+\d+ .*)$")
MYPY_LINE = re.compile(r"^(?P<file>.+?):(?P<line>\d+)(?::\d+)?: error: (?P<text>.*)$")
ENVIRONMENT = re.compile(
    r"ModuleNotFoundError: No module named '[^']+'|connection refused|Connection refused|"
    r"could not connect to server|could not translate host name|"
    r"Can't connect to (?:local )?(?:MySQL )?server|ImproperlyConfigured: [^\n]*(?:environment|"
    r"must not be empty)|FATAL: +[^\n]*(?:password|role|database)[^\n]*|"
    r"No space left on device"
)
SYNTAX = """
import sys
bad = 0
for name in sys.argv[1:]:
    try:
        with open(name, "rb") as handle:
            compile(handle.read(), name, "exec", dont_inherit=True)
    except (SyntaxError, ValueError) as exc:
        bad = 1
        print(f"{name}:{getattr(exc, 'lineno', None) or 1}:1: E999 {type(exc).__name__}: "
              f"{getattr(exc, 'msg', exc)}")
sys.exit(bad)
"""
FIND = (
    "import importlib.util, json, sys; "
    "print(json.dumps([n for n in sys.argv[1:] if importlib.util.find_spec(n)]))"
)


@dataclass
class ServicePlan:
    service: PyService
    files: list[str] = field(default_factory=list)  # changed .py files, from the service
    models: bool = False
    tests: list[str] | None = None  # None: no tests; []: all; else these files
    setup: bool = False
    more_tests: int = 0  # test files that reach the change and were left out

    @property
    def tasks(self) -> list[str]:
        steps = []
        if self.files:
            steps.append(f"syntax, lint and formatting: {len(self.files)} file(s)")
        if self.service.manage and (self.files or self.setup):
            steps.append("manage.py check")
        if self.models:
            steps.append("makemigrations --check")
        if self.tests is not None:
            count = f"{len(self.tests)} file(s)" if self.tests else "all"
            steps.append(f"tests: {count}")
        prefix = f"{self.service.rel}: " if self.service.rel else ""
        return [prefix + step for step in steps]


@dataclass
class PyPlan:
    services: list[ServicePlan] = field(default_factory=list)
    lint: bool = True
    style: bool = True
    types: bool = True

    @property
    def tasks(self) -> list[str]:
        return [t for s in self.services for t in s.tasks]


def plan_checks(
    services: list[PyService], changes: list[tuple[str, str]], cfg: dict[str, Any] | None = None
) -> PyPlan:
    done = (cfg or {}).get("checks", {}).get("definition_of_done", list(DEFAULT_DONE))
    plan = PyPlan(lint="lint" in done, style="style" in done, types="compile" in done)
    by_service: dict[str, ServicePlan] = {}
    touched: dict[str, list[str]] = {}
    for path, status in changes:
        name = path.rsplit("/", 1)[-1]
        setup = name in SETUP or bool(REQUIREMENTS.match(name)) or name == "conftest.py"
        if not (path.endswith((".py", ".pyi")) or setup):
            continue
        service = service_for(services, path)
        if service is None:
            continue
        item = by_service.setdefault(service.rel, ServicePlan(service))
        inside = path[len(service.rel) + 1 :] if service.rel and service.owns(path) else path
        item.setup = item.setup or (setup and name != "conftest.py")
        if path.endswith(".py") and service.owns(path):
            touched.setdefault(service.rel, []).append(inside)
            if status != "D":
                item.files.append(inside)
            if service.manage and re.search(r"(?:^|/)models(?:\.py$|/)", inside):
                item.models = "compile" in done
    for item in by_service.values():
        item.files = item.files[:MAX_FILES]
        if "impacted_tests" not in done or not (item.service.pytest or item.service.manage):
            continue
        if item.setup and not touched.get(item.service.rel):
            item.tests = []
            continue
        found = PyGraph(item.service.dir).tests_for(touched.get(item.service.rel, []))
        if found:
            item.tests, item.more_tests = found[:MAX_TEST_FILES], len(found[MAX_TEST_FILES:])
    plan.services = [by_service[s.rel] for s in services if s.rel in by_service]
    return plan


# ---- running -----------------------------------------------------------------------------


@dataclass
class _Run:
    """One service's checks: its interpreter, and what it has installed."""

    item: ServicePlan
    python: str
    paths: Paths
    timeout_s: float
    installed: set[str] = field(default_factory=set)
    problems: list[Problem] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    tail: str = ""
    timed_out: bool = False
    env: dict[str, str] = field(default_factory=lambda: dict(ENV))

    @property
    def service(self) -> PyService:
        return self.item.service

    def run(
        self,
        *args: str,
        timeout: float = 600,
        text: str | None = None,
        tree: bool = False,
        cwd: Path | None = None,
    ) -> proc.Result:
        return proc.run(
            [self.python, *args],
            cwd=cwd or self.service.dir,
            env=self.env,
            timeout=timeout,
            input_text=text,
            tree=tree,
        )

    def path(self, name: str) -> str:
        return self.paths.relative(name, self.service.rel)

    def missing(self, tool: str) -> None:
        self.notes.append(
            f"{tool} is set up but not installed in {self.python}, so it did not run."
        )


def _syntax(run: _Run, files: list[str]) -> None:
    out = run.run("-c", SYNTAX, *files)
    if not out.ok and not FLAKE_LINE.search(out.stdout.splitlines()[0] if out.stdout else ""):
        run.notes.append(f"The syntax check could not run: {last_line(out)}")
    for line in out.stdout.splitlines():
        if match := FLAKE_LINE.match(line):
            text = match["text"].removeprefix("E999 ")
            run.problems.append(
                Problem("compile", text, run.path(match["file"]), int(match["line"]))
            )


def _lint(run: _Run, files: list[str], added: dict[str, set[int] | None]) -> None:
    service = run.service
    if service.ruff:
        if "ruff" not in run.installed:
            return run.missing("Ruff")
        out = run.run(
            "-m",
            "ruff",
            "check",
            "--output-format",
            "json",
            "--no-fix",
            "--force-exclude",
            "--no-cache",
            *files,
        )
        try:
            report = json.loads(out.stdout or "[]")
        except ValueError:
            run.notes.append(f"Ruff could not run, so lint was not checked: {last_line(out)}")
            return None
        for item in report:
            line = (item.get("location") or {}).get("row") or 1
            file = run.path(str(item.get("filename", "")))
            if is_added(added, file, line):
                text = f"{item.get('message', '')} ({item.get('code') or 'ruff'})"
                run.problems.append(Problem("lint", text[:300], file, line))
    elif service.flake8:
        if "flake8" not in run.installed:
            return run.missing("Flake8")
        out, found = _flake8(run, files)
        if not out.ok and not found:
            run.notes.append(f"Flake8 could not run, so lint was not checked: {last_line(out)}")
        new = [p for p in found if is_added(added, p.file or "", p.line)]
        # Named one by one, files escape an excluded folder (`exclude = */migrations/`), so
        # what was found must also show when Flake8 walks their folder, as the project runs it.
        if folders := sorted({n.rpartition("/")[0] for n in files if "/" in n} if new else ()):
            again, seen = _flake8(run, folders)
            if again.ok or seen:
                kept = {(p.file, p.line, p.message) for p in seen}
                top = {run.path(n) for n in files if "/" not in n}
                new = [p for p in new if p.file in top or (p.file, p.line, p.message) in kept]
        run.problems += new
    return None


def _flake8(run: _Run, names: list[str]) -> tuple[proc.Result, list[Problem]]:
    out = run.run("-m", "flake8", "--format=%(path)s:%(row)d:%(col)d: %(code)s %(text)s", *names)
    found = [m for line in out.stdout.splitlines() if (m := FLAKE_LINE.match(line))]
    return out, [
        Problem("lint", m["text"][:300], run.path(m["file"].removeprefix("./")), int(m["line"]))
        for m in found
    ]


def _formatters(run: _Run) -> list[tuple[str, list[str], str]]:
    """(label, command that formats stdin, how to fix a file)."""
    service, found = run.service, []
    if service.ruff_format and "ruff" in run.installed:
        found.append(
            (
                "Ruff",
                ["-m", "ruff", "format", "--no-cache", "--force-exclude", "--stdin-filename"],
                "ruff format",
            )
        )
    elif service.black and "black" in run.installed:
        found.append(("Black", ["-m", "black", "-q", "-", "--stdin-filename"], "black"))
    if service.isort and "isort" in run.installed:
        found.append(("isort", ["-m", "isort", "-q", "-", "--filename"], "isort"))
    return found


def _format(run: _Run, files: list[str], ctx: DiffContext) -> None:
    changes = {c.path: c for c in ctx.changes}
    for label, command, fix in _formatters(run):

        def formatted(name: str, text: str, command: list[str] = command) -> bool:
            out = run.run(*command, name, timeout=120, text=text)
            return not out.ok or out.stdout == text

        for name in files:
            path = run.path(name)
            change = changes.get(path)
            if change is None or change.new_text is None or formatted(name, change.new_text):
                continue
            if change.status == "A" and "/migrations/" in f"/{path}":
                continue  # Django writes these
            if change.status != "A":
                old = change.old_text
                if old is None or not formatted(name, old):
                    continue  # it was not formatted before either
            run.problems.append(Problem("style", f"{label}: run `{fix} {name}`", path))


def _types(run: _Run, files: list[str], added: dict[str, set[int] | None]) -> None:
    if not run.service.mypy:
        return
    if "mypy" not in run.installed:
        return run.missing("mypy")
    with tempfile.TemporaryDirectory(prefix="wh-mypy-") as cache:
        out = run.run(
            "-m",
            "mypy",
            "--no-error-summary",
            "--show-error-codes",
            "--no-color-output",
            "--cache-dir",
            cache,
            *files,
            timeout=run.timeout_s,
        )
    located = [m for line in out.stdout.splitlines() if (m := MYPY_LINE.match(line))]
    if not out.ok and not located:
        run.notes.append(f"mypy could not run, so types were not checked: {last_line(out)}")
    before = 0
    for match in located:
        file, line = run.path(match["file"]), int(match["line"])
        if is_added(added, file, line):
            run.problems.append(Problem("compile", match["text"][:300], file, line))
        else:
            before += 1
    if before:
        run.notes.append(f"mypy: {before} error(s) outside the lines this change added.")


def _drift(text: str) -> dict[tuple[str, str], str]:
    """What `makemigrations --dry-run` would write: (app, change) and the file it goes to."""
    found: dict[tuple[str, str], str] = {}
    app = file = ""
    for line in text.splitlines():
        if match := re.match(r"Migrations for '(\w+)':", line):
            app = match[1]
        elif match := re.match(r"\s+(\S+\.py)$", line):
            file = match[1]
            found[app, ""] = file
        elif app and file and line.strip():
            found[app, line.strip()] = file
    return found


def _drift_before(run: _Run, ctx: DiffContext) -> dict[tuple[str, str], str]:
    """The same for the project as it was before the change: other people's missing
    migrations, or another version of a package. Empty when it cannot be told."""
    from ..strength import copy_of  # it imports this module

    try:
        with copy_of(ctx.root, ctx.base) as copy:
            folder = copy / run.service.rel if run.service.rel else copy
            if not (folder / "manage.py").is_file():
                return {}
            args = ("manage.py", "makemigrations", "--check", "--dry-run")
            out = run.run(*args, timeout=300, cwd=folder)
    except (OSError, snapshot.GitError):
        return {}
    text = plain(out.stdout + "\n" + out.stderr)
    return {} if out.ok or "Traceback" in text else _drift(text)


def _django(run: _Run, ctx: DiffContext) -> None:
    if run.service.manage is None or "django" not in run.installed:
        return
    out = run.run("manage.py", "check", timeout=300)
    if not out.ok:
        text = plain(out.stdout + "\n" + out.stderr)
        if match := ENVIRONMENT.search(text):
            run.problems.append(Problem("environment", f"manage.py check: {match.group(0)[:300]}"))
            return
        found = re.findall(r"^\S+: \((\w+\.\w+)\) (.+)$", text, re.M)
        if found:
            run.problems += [
                Problem("compile", f"manage.py check: {message} ({code})"[:300])
                for code, message in found[:10]
            ]
        else:
            run.problems.append(_traceback(text, run, "manage.py check"))
        return
    if run.item.models:
        out = run.run("manage.py", "makemigrations", "--check", "--dry-run", timeout=300)
        if not out.ok:
            text = plain(out.stdout + "\n" + out.stderr)
            if "Traceback" in text:
                run.notes.append(f"makemigrations --check could not run: {last_line(out)}")
                return
            drift, before = _drift(text), _drift_before(run, ctx)
            old = {app for app, _ in drift.keys() & before.keys()}
            mine = {key: file for key, file in drift.items() if key not in before}
            if old:
                run.notes.append(
                    "Models without a migration, from before this change: "
                    f"{', '.join(sorted(old))}. They need their own fix."
                )
            if drift and not mine:
                return
            files = sorted(set(mine.values()))
            shown = f" ({', '.join(files[:3])})" if files else ""
            run.problems.append(
                Problem(
                    "compile",
                    f"a model changed without its migration{shown}: run "
                    "`python manage.py makemigrations` and add the file to the change",
                )
            )


def _traceback(text: str, run: _Run, what: str) -> Problem:
    """The last frame in the project's own code, and the error."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    message = lines[-1] if lines else "failed"
    for file, line in reversed(re.findall(r'File "([^"]+)", line (\d+)', text)):
        path = run.path(file)
        if not path.startswith("/") and "site-packages" not in path:
            return Problem("compile", f"{what}: {message}"[:300], path, int(line))
    return Problem("compile", f"{what}: {message}"[:300])


def _tests(run: _Run, extra: list[str]) -> None:
    item = run.item
    files = [name for name in item.tests or [] if safe(name)]
    if run.service.pytest and "pytest" in run.installed:
        with tempfile.TemporaryDirectory(prefix="wh-pytest-") as folder:
            report = Path(folder) / "junit.xml"
            out = run.run(
                "-m",
                "pytest",
                "-q",
                "-p",
                "no:cacheprovider",
                f"--junitxml={report}",
                *extra,
                *files,
                timeout=run.timeout_s,
                tree=True,
            )
            failures = parse_junit(report, run)
    elif run.service.manage is not None:
        labels = [name.removesuffix(".py").replace("/", ".") for name in files]
        argv = ["manage.py", "test", "--noinput", *extra, *labels]
        out = run.run(*argv, timeout=run.timeout_s, tree=True)
        failures = [
            Problem("test", f"{name} failed")
            for name in re.findall(r"^(?:FAIL|ERROR): (.+)$", plain(out.stderr), re.M)
        ]
    else:
        run.missing("pytest")
        return
    run.tail = tail(out)
    if out.timed_out:
        run.timed_out = True
        minutes = f"{run.timeout_s // 60:.0f}"
        run.problems.append(Problem("environment", f"the tests did not finish in {minutes} min."))
        return
    if out.ok or (out.returncode == 5 and not failures):  # 5: pytest collected no test
        return
    if not failures:
        text = plain(out.stdout + "\n" + out.stderr)
        if match := ENVIRONMENT.search(text):
            failures = [
                Problem("environment", f"the tests could not start: {match.group(0)[:300]}")
            ]
        else:
            failures = [Problem("test", f"the tests could not run: {last_line(out)}")]
    run.problems += failures[:30]


def parse_junit(report: Path, run: _Run) -> list[Problem]:
    """Failures of a pytest run, with the line of the test that failed."""
    try:
        tree = ElementTree.parse(report)  # pytest wrote it a moment ago
    except (OSError, ElementTree.ParseError):
        return []
    problems = []
    for case in tree.iter("testcase"):
        for tag in ("failure", "error"):
            node = case.find(tag)
            if node is None:
                continue
            body = node.text or ""
            message = node.get("message") or body.strip().splitlines()[-1:] or [""]
            text = message if isinstance(message, str) else message[0]
            name = case.get("name") or "a test"
            outside = ENVIRONMENT.search(f"{text}\n{body}")
            if tag == "error" and outside and "No module named" not in outside.group(0):
                return [Problem("environment", f"the tests need: {outside.group(0)[:300]}")]
            place = re.search(r"^([^\s:]+\.py):(\d+): ", body, re.M)
            file = run.path(place.group(1)) if place else None
            line = int(place.group(2)) if place else None
            short = " / ".join(t.strip() for t in text.splitlines() if t.strip())[:300]
            kind = "test" if tag == "failure" else "compile"
            problems.append(Problem(kind, f"{name} failed: {short}", file, line))
    return problems


def _find_installed(run: _Run) -> bool:
    out = run.run("-c", FIND, *MODULES, timeout=60)
    try:
        run.installed = set(json.loads(out.stdout))
    except ValueError:
        text = f"{run.python} could not run: {last_line(out)}"
        run.problems.append(Problem("environment", text))
        return False
    return True


def tests_in_copy(
    service: PyService,
    copy: Path,
    tests: list[str],
    cfg: dict[str, Any],
    timeout_s: float,
    *,
    stop: bool = True,
    env: dict[str, str] | None = None,
) -> tuple[list[Problem], bool]:
    """Run test files in a copy of the project, with the project's own interpreter, and
    `stop` at the first failure. Returns the problems, and whether the time ran out."""
    there = replace(service, root=copy)
    run = _Run(ServicePlan(there, tests=tests), str(service.python), Paths(copy), timeout_s)
    run.env.update(env or {})
    source = there.dir / "src"  # the copy's code comes before an editable install's
    if source.is_dir() and not any(source.glob("*.py")):
        old = os.environ.get("PYTHONPATH")
        run.env["PYTHONPATH"] = os.pathsep.join([str(source), *([old] if old else [])])
    if _find_installed(run):
        first = "-x" if service.pytest and "pytest" in run.installed else "--failfast"
        extra = [str(a) for a in cfg.get("python", {}).get("test_args") or []]
        _tests(run, [*extra, first] if stop else extra)
    if not run.problems and run.notes:  # pytest is set up but not installed
        run.problems = [Problem("environment", run.notes[0])]
    return run.problems, run.timed_out


def run_service(
    item: ServicePlan, plan: PyPlan, ctx: DiffContext, cfg: dict[str, Any], timeout_s: float
) -> _Run:
    python = item.service.python
    run = _Run(item, str(python), Paths(ctx.root), timeout_s)
    if python is None:
        where = item.service.rel or "the project"
        run.problems.append(
            Problem(
                "environment",
                f"No virtual environment was found for {where}: create one (.venv) with its "
                "packages, or set python.interpreter in .web-harness/project.toml.",
            )
        )
        return run
    if not _find_installed(run):
        return run
    files = [f for f in item.files if safe(f) and (item.service.dir / f).is_file()]
    added = added_lines(ctx)
    if files:
        _syntax(run, files)
        if run.problems:
            return run  # nothing else can read the file
        if plan.lint:
            _lint(run, files, added)
        if plan.style:
            _format(run, files, ctx)
        if plan.types:
            _types(run, files, added)
    if plan.types:
        _django(run, ctx)
    if item.tests is not None and not any(p.kind == "compile" for p in run.problems):
        extra = [str(a) for a in cfg.get("python", {}).get("test_args") or []]
        _tests(run, extra)
        if item.more_tests:
            run.notes.append(
                f"{item.more_tests} more test file(s) also reach this change; the CI runs them."
            )
    return run


def check(
    root: Path,
    ctx: DiffContext,
    cfg: dict[str, Any],
    *,
    timeout_s: float,
    wait_for_lock_s: float = 30 * 60,
) -> CheckResult | None:
    """All Python gates for a change, or None when the project has no Python service."""
    services = load(root, cfg)
    if not services:
        return None
    plan = plan_checks(services, [(c.path, c.status) for c in ctx.changes], cfg)
    if not plan.tasks:
        return CheckResult("SKIPPED", plan, [], 0.0)
    start = time.monotonic()
    lock = global_state_dir() / "locks" / "build.lock"
    with file_lock(lock, f"Python checks in {root.name}", timeout_s=wait_for_lock_s, poll_s=2):
        runs = [run_service(item, plan, ctx, cfg, timeout_s) for item in plan.services]
    problems = [p for run in runs for p in run.problems]
    notes = [n for run in runs for n in run.notes]
    output = next((run.tail for run in runs if run.problems and run.tail), "")
    status = overall(problems, any(run.timed_out for run in runs))
    return CheckResult(status, plan, problems, time.monotonic() - start, output, notes)


__all__ = ["check", "is_test", "plan_checks", "tests_in_copy"]
