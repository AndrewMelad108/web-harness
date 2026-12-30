"""Does the test of a bug fix show the bug? The new and changed tests run on the code from
before the fix. One of them must fail there: a test that passes with the bug and without it
proves nothing about the fix.

Zero tokens. It happens in a temporary copy of the project (see `common.copy_of`).
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..core import snapshot
from ..core.locks import LockBusy
from ..detectors.base import DiffContext, FileChange
from ..detectors.tampering import SNAPSHOT_PATHS, TEST_NAMES, is_test
from ..guard.globs import matches
from .common import TESTABLE, Paths, build_lock, copy_of
from .js import checks as js_checks
from .js import project as js_project
from .python import checks as python_checks
from .python import project as python_project
from .results import Problem

BROWSER = re.compile(r"(?:^|/)(?:e2e|cypress|playwright)/|\.(?:cy|e2e)\.\w+$")
# The old code does not have what the test uses: that says nothing about the bug.
MISSING = re.compile(
    r"is not a (?:function|constructor)|is not defined|has no attribute|cannot import|"
    r"No module named|does not provide an export|Cannot find (?:module|package)|"
    r"unexpected keyword argument|Failed to resolve import",
    re.IGNORECASE,
)
ADVICE = (
    "[bug fix] Write a test that fails with the bug and passes with your fix. Keep the fix. If "
    "no test can show this bug, leave it and say why in the summary."
)


@dataclass
class Proof:
    status: str = "UNKNOWN"  # PROVEN | UNPROVEN | NO_TEST | UNKNOWN
    tests: list[str] = field(default_factory=list)
    failed: list[Problem] = field(default_factory=list)  # on the old code
    why: str = ""  # nothing could be told

    @property
    def message(self) -> str:
        start = "Bug fix:"
        if self.status == "PROVEN":
            return f"{start} its test fails on the old code: {self.failed[0].message[:200]}"
        if self.status == "UNPROVEN":
            names = ", ".join(self.tests[:5])
            return (
                f"{start} its tests pass on the old code too, so they do not show the bug: {names}"
            )
        if self.status == "NO_TEST":
            return f"{start} no test was added or changed, so nothing shows that the bug is gone."
        return f"{start} whether its test shows the bug could not be told: {self.why}"

    def problems(self) -> list[str]:
        """For the Implementer, when nothing shows the bug."""
        if self.status not in ("UNPROVEN", "NO_TEST"):
            return []
        return [self.message.replace("Bug fix:", "[bug fix]", 1), ADVICE]


def _tests(ctx: DiffContext) -> list[str]:
    return [
        change.path
        for change in ctx.changes
        if change.status != "D"
        and change.path.endswith(TESTABLE)
        and matches(change.path, TEST_NAMES)
        and change.name != "conftest.py"
        and not BROWSER.search(change.path)
    ]


def _is_code(change: FileChange) -> bool:
    return change.path.endswith(TESTABLE) and not is_test(change.path)


def _bring_tests(ctx: DiffContext, copy: Path) -> None:
    """The change's tests and what helps them, on top of the old code. The recorded
    snapshots stay old: a new one holds what the fixed code gives."""
    for change in ctx.changes:
        path = copy / change.path
        if change.new_text is None or not is_test(change.path):
            continue
        if matches(change.path, SNAPSHOT_PATHS):
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(change.new_text, encoding="utf-8")


def _run(
    root: Path, copy: Path, tests: list[str], cfg: dict[str, Any], deadline: float
) -> tuple[list[Problem], int]:
    """(the failures, how many groups of tests ran)."""
    problems: list[Problem] = []
    ran = 0

    def left() -> float:
        return max(1.0, deadline - time.monotonic())

    scripts = [path for path in tests if not path.endswith(".py")]
    project = js_project.load(copy) if scripts else None
    if project is not None and not project.pnp and js_checks.node() is not None:
        for package in project.packages:
            mine = [p for p in scripts if project.package_for(p) is package]
            if mine and package.test_runner:
                plan = js_checks.PackagePlan(package, tests=mine)
                result = js_checks.run_tests(plan, project.manager, Paths(copy), left())
                problems += result.problems
                ran += 1
    services = python_project.load(root, cfg) if len(scripts) < len(tests) else []
    for service in services:
        mine = [
            service.inside(path)
            for path in tests
            if path.endswith(".py") and python_project.service_for(services, path) is service
        ]
        if mine and service.python is not None and (service.pytest or service.manage):
            found, _ = python_checks.tests_in_copy(service, copy, mine, cfg, left(), stop=False)
            problems += found
            ran += 1
    return problems, ran


def _has_tests(root: Path, ctx: DiffContext, cfg: dict[str, Any]) -> bool:
    """Whether the code that changed belongs to something that has tests to run."""
    paths = [change.path for change in ctx.changes if _is_code(change)]
    project = js_project.load(root)
    services = python_project.load(root, cfg)
    for path in paths:
        if path.endswith(".py"):
            service = python_project.service_for(services, path)
            if service is not None and (service.pytest or service.manage):
                return True
            continue
        package = project.package_for(path) if project is not None else None
        if package is not None and package.test_runner:
            return True
    return False


def measure(root: Path, ctx: DiffContext, cfg: dict[str, Any], *, minutes: float) -> Proof | None:
    """None when there is nothing to prove: no code changed, or the project has no tests."""
    if not any(_is_code(change) for change in ctx.changes):
        return None
    tests = _tests(ctx)
    if not tests:
        return Proof("NO_TEST") if _has_tests(root, ctx, cfg) else None
    proof = Proof(tests=tests)
    try:
        with (
            copy_of(root, ctx.base) as copy,
            build_lock(f"the proof of a bug fix in {root.name}"),
        ):
            _bring_tests(ctx, copy)
            problems, ran = _run(root, copy, tests, cfg, time.monotonic() + minutes * 60)
    except (OSError, LockBusy, snapshot.GitError) as exc:
        proof.why = f"it could not run: {exc}"
        return proof
    proof.failed = [p for p in problems if p.kind == "test" and not MISSING.search(p.message)]
    if proof.failed:
        proof.status = "PROVEN"
    elif problems:
        proof.why = problems[0].short()[:300]
    elif ran:
        proof.status = "UNPROVEN"
    else:
        return None
    return proof


__all__ = ["Proof", "measure"]
