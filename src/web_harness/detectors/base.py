"""What detectors see (the diff between two snapshots) and what they report."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from enum import StrEnum
from functools import cached_property
from pathlib import Path

from ..core import snapshot

SCRIPTS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts")
JS = (*SCRIPTS, ".vue", ".svelte", ".astro")
MARKUP = (".tsx", ".jsx", ".vue", ".svelte", ".astro", ".html")
MAX_TEXT_BYTES = 1024 * 1024
LONG_LINE = 2000  # characters: a longer line was written by a tool, not by a person
_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


class Severity(StrEnum):
    CRITICAL = "critical"  # must be fixed, or waived by you with a reason
    WARNING = "warning"  # shown in the review; QA must look at it
    INFO = "info"


def json_object(text: str | None) -> dict:
    """The object in a JSON text; {} when there is none."""
    try:
        data = json.loads(text or "{}")
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


@dataclass
class Finding:
    detector: str
    severity: Severity
    file: str
    message: str
    line: int | None = None
    hint: str = ""
    escalate: bool = False  # a risk: small tasks become medium (QA required)

    def where(self) -> str:
        return f"{self.file}:{self.line}" if self.line else self.file


@dataclass
class FileChange:
    status: str  # A, M, D or T
    path: str
    added: list[tuple[int, str]] = field(default_factory=list)  # (new line number, text)
    removed: list[tuple[int, str]] = field(default_factory=list)  # (old line number, text)
    old_text: str | None = None
    new_text: str | None = None
    binary: bool = False

    @property
    def name(self) -> str:
        return self.path.rsplit("/", 1)[-1]

    @cached_property
    def suffix(self) -> str:
        return Path(self.path).suffix.lower()

    def added_text(self) -> str:
        return "\n".join(text for _, text in self.added)

    def added_code(self) -> list[tuple[int, str]]:
        """The added lines, without comments and without the lines that a tool wrote."""
        marks = ("#",) if self.suffix == ".py" else ("//", "*", "/*")
        return [
            (number, text)
            for number, text in self.added
            if len(text) <= LONG_LINE and not text.lstrip().startswith(marks)
        ]


@dataclass
class DiffContext:
    root: Path
    base: str
    head: str
    changes: list[FileChange]
    base_files: list[str] = field(default_factory=list)  # every path in the base snapshot
    _base: dict[str, str | None] = field(default_factory=dict, repr=False)

    def find(self, predicate: Callable[[FileChange], bool]) -> list[FileChange]:
        return [c for c in self.changes if predicate(c)]

    def base_text(self, path: str) -> str | None:
        if path not in self._base:
            self._base[path] = _blob_text(self.root, self.base, path)
        return self._base[path]

    def base_texts(self, paths: list[str]) -> Iterator[tuple[str, str]]:
        """The same for many files, read together. Files without a text are left out."""
        return snapshot.blobs(self.root, self.base, paths, MAX_TEXT_BYTES)


def _blob_text(root: Path, tree: str, path: str) -> str | None:
    result = snapshot.git(root, "cat-file", "-s", f"{tree}:{path}", check=False)
    if not result.ok or int(result.stdout.strip() or 0) > MAX_TEXT_BYTES:
        return None
    blob = snapshot.git(root, "cat-file", "-p", f"{tree}:{path}", check=False)
    if not blob.ok or "\0" in blob.stdout[:8000]:
        return None
    return blob.stdout


def _texts(root: Path, tree: str, paths: list[str]) -> dict[str, str | None]:
    found: dict[str, str | None] = dict(snapshot.blobs(root, tree, paths, MAX_TEXT_BYTES))
    # git reads the names of many files line by line, so these are read alone.
    found |= {p: _blob_text(root, tree, p) for p in paths if "\n" in p}
    return found


def parse_unified_diff(text: str) -> dict[str, FileChange]:
    """Parse `git diff -U0` output into per-file added and removed lines."""
    files: dict[str, FileChange] = {}
    current: FileChange | None = None
    old_line = new_line = 0
    for line in text.splitlines():
        if line.startswith("diff --git "):
            current = None
            continue
        if line.startswith("+++ "):
            target = line[4:].strip()
            if target != "/dev/null":
                path = target[2:] if target.startswith("b/") else target
                current = files.setdefault(path, FileChange("M", path))
            continue
        if line.startswith("--- "):
            source = line[4:].strip()
            if source != "/dev/null":
                path = source[2:] if source.startswith("a/") else source
                current = files.setdefault(path, FileChange("M", path))
            continue
        if line.startswith("Binary files ") and current is not None:
            current.binary = True
            continue
        match = _HUNK.match(line)
        if match:
            old_line, new_line = int(match.group(1)), int(match.group(3))
            continue
        if current is None:
            continue
        if line.startswith("+"):
            current.added.append((new_line, line[1:]))
            new_line += 1
        elif line.startswith("-"):
            current.removed.append((old_line, line[1:]))
            old_line += 1
    return files


def build_context(root: Path, base: str, head: str) -> DiffContext:
    changes = snapshot.changed_files(root, base, head)
    diff_text = snapshot.git(
        root, "diff", "-U0", "--no-color", "--no-ext-diff", "--no-renames", base, head
    ).stdout
    parsed = parse_unified_diff(diff_text)
    old = _texts(root, base, [c.path for c in changes if c.status != "A"])
    new = _texts(root, head, [c.path for c in changes if c.status != "D"])
    out: list[FileChange] = []
    for change in changes:
        item = parsed.get(change.path, FileChange(change.status, change.path))
        item.status = change.status
        item.old_text = old.get(change.path)
        item.new_text = new.get(change.path)
        out.append(item)
    listing = snapshot.git(root, "ls-tree", "-r", "--name-only", "-z", base, check=False).stdout
    return DiffContext(root, base, head, out, [p for p in listing.split("\0") if p])
