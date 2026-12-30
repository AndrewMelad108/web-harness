"""Small helpers that the JavaScript and Python checks and the doctor share."""

from __future__ import annotations

import os
import posixpath
import re
import tempfile
from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote, urlparse

from .. import proc
from ..core import snapshot
from ..core.locks import file_lock
from ..detectors.base import SCRIPTS, DiffContext
from ..paths import global_state_dir
from .results import Problem

ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
SAFE_ARG = re.compile(r"^[\w@./+()\[\] ~$,-]+$")


# Files whose tests can be run on them.
TESTABLE = (*SCRIPTS, ".vue", ".svelte", ".py")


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


@dataclass
class Check:
    """One line of `web-harness doctor`."""

    name: str
    ok: bool | None  # None means "works, but look at this"
    detail: str
    fix: str = ""


class Paths:
    """Turns the paths tools print into paths from the repository root."""

    def __init__(self, root: Path) -> None:
        self.roots = sorted(
            {str(root).replace("\\", "/"), str(root.resolve()).replace("\\", "/")},
            key=len,
            reverse=True,
        )

    def relative(self, path: str, base: str = "") -> str:
        if path.startswith("file:"):
            path = unquote(urlparse(path).path)
            if re.match(r"^/[A-Za-z]:", path):  # file:///C:/...
                path = path[1:]
        path = path.replace("\\", "/")
        for root in self.roots:
            if path.lower().startswith(root.lower() + "/"):
                return path[len(root) + 1 :]
        if path.startswith("/") or re.match(r"^[A-Za-z]:", path):
            return path
        return posixpath.normpath(f"{base}/{path}") if base else posixpath.normpath(path)


def build_lock(what: str, timeout_s: float = 30 * 60) -> AbstractContextManager[None]:
    """One heavy job at a time on this computer: builds, tests, mutations."""
    lock = global_state_dir() / "locks" / "build.lock"
    return file_lock(lock, what, timeout_s=timeout_s, poll_s=2)


def plain(text: str) -> str:
    return ANSI.sub("", text)


def tail(result: proc.Result, lines: int = 40) -> str:
    text = plain(result.stdout + "\n" + result.stderr)
    return "\n".join(text.strip().splitlines()[-lines:])


def last_line(result: proc.Result) -> str:
    lines = plain(result.stderr.strip() or result.stdout.strip()).splitlines()
    return lines[-1].strip()[:300] if lines else f"exit code {result.returncode}"


def added_lines(ctx: DiffContext) -> dict[str, set[int] | None]:
    """The lines each change added (None: a new file, every line is new)."""
    added: dict[str, set[int] | None] = {}
    for change in ctx.changes:
        if change.status == "A":
            added[change.path] = None
        elif change.status != "D":
            added[change.path] = {number for number, _ in change.added}
    return added


def is_added(added: dict[str, set[int] | None], file: str, line: int) -> bool:
    if file not in added:
        return False
    lines = added[file]
    return lines is None or line in lines


def overall(problems: list[Problem], timed_out: bool = False) -> str:
    if timed_out or (problems and all(p.kind == "environment" for p in problems)):
        return "ENVIRONMENT"
    return "FAIL" if problems else "PASS"


def safe(path: str) -> bool:
    """A file name that is passed to a tool as it is: never an option in disguise."""
    return bool(SAFE_ARG.match(path)) and not path.startswith("-")
