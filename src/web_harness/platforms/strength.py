"""Do the tests notice a mistake? The checks prove that the tests pass; this one makes
deliberate mistakes in the lines the change added (see `mutants.py`), one at a time, and
runs the tests that reach them. A mistake that no test notices is a hole in the tests.

Zero tokens. Everything happens in a temporary copy of the project: your files are never
touched, not even for a moment. What git ignores (node_modules, .venv, .env...) is linked
into the copy, so nothing is installed again.
"""

from __future__ import annotations

import ast
import os
import tempfile
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..config.schema import DEFAULT_GENERATED
from ..core import snapshot
from ..core.locks import LockBusy, file_lock
from ..detectors.base import DiffContext
from ..guard.globs import matches
from ..paths import global_state_dir
from ..sources import SourceFile
from .common import Paths, added_lines
from .js import checks as js_checks
from .js import project as js_project
from .mutants import Mutant, mutants
from .python import checks as python_checks
from .python import project as python_project
from .python.graph import PyGraph
from .results import Problem

MAX_MUTANTS = 24
SUFFIXES = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts", ".vue", ".svelte", ".py")
SETUP = ("settings", "manage.py", "setup.py", "asgi.py", "wsgi.py")
STOP = {True: 'raise RuntimeError("web-harness")\n', False: 'throw new Error("web-harness");\n'}
ADVICE = (
    "[weak test] For each of these, add or sharpen a test that fails with the mistake. Do not "
    "change the code for it. If both always behave the same, leave it and say so in the summary."
)
# Runs tests in the copy: (problems, whether the time ran out).
Runner = Callable[[float], tuple[list[Problem], bool]]


@dataclass
class Strength:
    status: str = "SKIPPED"  # PASS | WEAK | SKIPPED
    caught: int = 0
    planned: int = 0
    survived: list[Mutant] = field(default_factory=list)
    untested: list[str] = field(default_factory=list)  # no test loads these files
    notes: list[str] = field(default_factory=list)
    duration_s: float = 0.0

    @property
    def message(self) -> str:
        tried = self.caught + len(self.survived)
        lines = []
        if tried:
            lines.append(
                f"Test strength: the tests noticed {self.caught} of {tried} deliberate "
                f"mistakes ({self.duration_s:.0f} s)."
            )
            lines += [f"  Not noticed: {m.short()}" for m in self.survived]
        elif not self.untested:
            lines.append("Test strength: not measured.")
        if self.untested:
            lines.append(f"Test strength: no test reaches {', '.join(self.untested)}.")
        return "\n".join([*lines, *(f"  Note: {note}" for note in self.notes)])

    def problems(self) -> list[str]:
        """For the Implementer, when a mistake went unnoticed."""
        found = [f"[weak test] No test notices this mistake: {m.short()}" for m in self.survived]
        return [*found, ADVICE] if found else []


@dataclass
class Group:
    """Files whose tests run in the same way: one package, or one Python service."""

    run: Runner
    files: dict[str, Runner] = field(default_factory=dict)  # each file, with its own tests


@contextmanager
def copy_of(root: Path, tree: str) -> Iterator[Path]:
    """The snapshot `tree` in a temporary folder, with links to what git ignores."""
    with tempfile.TemporaryDirectory(prefix="wh-strength-", ignore_cleanup_errors=True) as tmp:
        copy = Path(tmp).resolve() / (root.name or "app")
        copy.mkdir()
        env = {"GIT_INDEX_FILE": str(Path(tmp) / "index")}
        snapshot.git(root, "read-tree", tree, env=env)
        snapshot.git(root, "checkout-index", "-a", "-q", f"--prefix={copy}{os.sep}", env=env)
        listed = snapshot.git(
            root, "ls-files", "--others", "--ignored", "--exclude-standard", "--directory", "-z"
        ).stdout
        for name in (n.rstrip("/") for n in listed.split("\0") if n):
            if name.startswith(".web-harness") or name.endswith(("__pycache__", ".pyc")):
                continue
            link = copy / name
            if not link.exists():
                link.parent.mkdir(parents=True, exist_ok=True)
                link.symlink_to((root / name).resolve(), (root / name).is_dir())
        yield copy


def _candidates(ctx: DiffContext, copy: Path, cfg: dict[str, Any]) -> dict[str, list[Mutant]]:
    generated = cfg.get("paths", {}).get("generated") or DEFAULT_GENERATED
    found = {}
    for path, lines in added_lines(ctx).items():
        source = SourceFile(path, "")
        if (
            not path.endswith(SUFFIXES)
            or source.is_test
            or source.is_generated
            or ".config." in source.name
            or source.name.startswith(SETUP)
            or "/settings/" in f"/{path}"
            or matches(path, generated)
            or not (copy / path).is_file()
        ):
            continue
        try:
            text = _read(copy / path)
        except UnicodeDecodeError:
            continue
        if mistakes := mutants(path, text, lines):
            found[path] = mistakes
    return found


def _read(path: Path) -> str:
    with path.open(encoding="utf-8", newline="") as file:
        return file.read()


def _write(path: Path, text: str) -> None:
    with path.open("w", encoding="utf-8", newline="") as file:
        file.write(text)


def _parses(text: str) -> bool:
    try:
        ast.parse(text)
    except (SyntaxError, ValueError):
        return False
    return True


def _js_groups(copy: Path, files: list[str]) -> list[Group]:
    project = js_project.load(copy)
    if project is None or project.pnp or js_checks.node() is None:
        return []
    paths, manager = Paths(copy), project.manager
    owned: dict[str, list[str]] = {}
    for path in files:
        package = project.package_for(path)
        if package is not None and package.test_runner:
            owned.setdefault(package.rel, []).append(path)

    def runner(package: Any, tests: list[str]) -> Runner:
        def run(timeout_s: float) -> tuple[list[Problem], bool]:
            plan = js_checks.PackagePlan(package, tests=tests)
            result = js_checks.run_tests(plan, manager, paths, timeout_s)
            return result.problems, result.timed_out

        return run

    return [
        Group(runner(package, owned[package.rel]), {p: runner(package, [p]) for p in mine})
        for package in project.packages
        if (mine := owned.get(package.rel))
    ]


def _python_groups(root: Path, copy: Path, files: list[str], cfg: dict[str, Any]) -> list[Group]:
    groups = []
    services = python_project.load(root, cfg)
    for service in services:
        mine = [p for p in files if python_project.service_for(services, p) is service]
        if not mine or service.python is None or not (service.pytest or service.manage):
            continue
        graph = PyGraph(service.dir)

        def runner(tests: list[str], service: Any = service) -> Runner:
            if not tests:
                return lambda timeout_s: ([], False)  # no test reaches it
            return lambda timeout_s: python_checks.tests_in_copy(
                service, copy, tests, cfg, timeout_s
            )

        def reach(paths: list[str], graph: PyGraph = graph, service: Any = service) -> list[str]:
            inside = [p[len(service.rel) + 1 :] if service.rel else p for p in paths]
            return graph.tests_for(inside)[: python_checks.MAX_TEST_FILES]

        groups.append(Group(runner(reach(mine)), {p: runner(reach([p])) for p in mine}))
    return groups


def _spread(found: list[Mutant]) -> list[Mutant]:
    """At most MAX_MUTANTS, from all over the change. When the time runs out in the middle,
    the ones already tried come from all over it too."""
    count = min(len(found), MAX_MUTANTS)
    chosen = [found[i * len(found) // count] for i in range(count)]
    return [mutant for start in range(4) for mutant in chosen[start::4]]


def _limit(took: float) -> float:
    """How long the tests may take with a mistake in the code, before it is an endless loop."""
    return took * 3 + 30


def _try(copy: Path, mutant: Mutant, run: Runner, timeout_s: float) -> bool | None:
    """True: a test noticed. False: every test passed. None: it says nothing."""
    path = copy / mutant.file
    text = _read(path)
    if mutant.file.endswith(".py") and _parses(text) and not _parses(mutant.apply(text)):
        return None
    try:
        _write(path, mutant.apply(text))
        problems, timed_out = run(timeout_s)
    finally:
        _write(path, text)
    if timed_out:
        return True  # the mistake made an endless loop: nobody would miss that
    if not problems:
        return False
    kinds = {p.kind for p in problems}
    if "environment" in kinds or (kinds == {"compile"} and not mutant.file.endswith(".py")):
        return None  # the mistake did not even compile, so no test had to notice it
    return True


def measure(
    root: Path, tree: str, ctx: DiffContext, cfg: dict[str, Any], *, minutes: float
) -> Strength | None:
    """None when the change has no line to make a mistake in."""
    lock = global_state_dir() / "locks" / "build.lock"
    result = Strength()
    start = time.monotonic()
    try:
        with (
            copy_of(root, tree) as copy,
            file_lock(lock, f"test strength in {root.name}", timeout_s=30 * 60, poll_s=2),
        ):
            found = _candidates(ctx, copy, cfg)
            if not found:
                return None
            start = time.monotonic()
            _measure(root, copy, found, cfg, result, start + minutes * 60)
    except (OSError, LockBusy, snapshot.GitError) as exc:
        result.notes.append(f"it could not run: {exc}")
    result.duration_s = time.monotonic() - start
    if result.caught or result.survived:
        result.status = "WEAK" if result.survived else "PASS"
    result.survived.sort(key=lambda m: (m.file, m.line, m.start))
    return result


def _measure(
    root: Path,
    copy: Path,
    found: dict[str, list[Mutant]],
    cfg: dict[str, Any],
    result: Strength,
    deadline: float,
) -> None:
    scripts = [p for p in found if not p.endswith(".py")]
    services = [p for p in found if p.endswith(".py")]
    groups = _js_groups(copy, scripts) if scripts else []
    groups += _python_groups(root, copy, services, cfg) if services else []
    runners: dict[str, Runner] = {}
    limits: dict[str, float] = {}
    if not groups:
        result.notes.append("the project has no tests that can run here")
    for group in groups:
        began = time.monotonic()
        problems, timed_out = group.run(max(1.0, deadline - began))
        took = time.monotonic() - began
        if timed_out or took * 4 > deadline - began:
            result.notes.append(
                f"the tests take {took:.0f} s each time, too long to repeat for every mistake "
                "(checks.mutation_minutes)"
            )
            continue
        if problems:
            result.notes.append(
                f"the tests do not pass in a copy of the project: {problems[0].short()[:300]}"
            )
            continue
        for path, run in group.files.items():
            if time.monotonic() + took > deadline:
                break
            text = _read(copy / path)
            try:  # with a file that stops at its first line, some test must fail
                _write(copy / path, STOP[path.endswith(".py")] + text)
                problems, _ = run(_limit(took))
            finally:
                _write(copy / path, text)
            if problems:
                runners[path], limits[path] = run, _limit(took)
            else:
                result.untested.append(path)
    chosen = _spread([m for path in runners for m in found[path]]) if runners else []
    result.planned = len(chosen)
    longest = 0.0
    for tried, mutant in enumerate(chosen):
        began = time.monotonic()
        if began + longest > deadline:
            result.notes.append(
                f"the time ran out: {tried} of {len(chosen)} mistakes tried "
                "(checks.mutation_minutes)"
            )
            break
        noticed = _try(copy, mutant, runners[mutant.file], limits[mutant.file])
        longest = max(longest, time.monotonic() - began)
        if noticed:
            result.caught += 1
        elif noticed is False:
            result.survived.append(mutant)


__all__ = ["Strength", "copy_of", "measure"]
