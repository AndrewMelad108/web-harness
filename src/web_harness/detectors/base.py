"""What detectors see (the diff between two snapshots) and what they report."""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from enum import StrEnum
from functools import cached_property
from itertools import pairwise
from pathlib import Path

from ..core import snapshot

SCRIPTS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts")
JS = (*SCRIPTS, ".vue", ".svelte", ".astro")
MARKUP = (".tsx", ".jsx", ".vue", ".svelte", ".astro", ".html")
MAX_TEXT_BYTES = 1024 * 1024
LONG_LINE = 2000  # characters: a longer line was written by a tool, not by a person
# What a build tool calls its files: `app.min.js`, `assets/index-BZri4PDu.js`.
BUILT_NAME = re.compile(
    r"\.min\.\w+$|(?:^|/)(?:assets|static|dist|chunks)/(?:[^/]+/)*[\w.-]+[-.]"
    r"(?=[\w-]*\d)[\w-]{8}\.(?:m?js|css)$"
)
# A library that somebody copied into the project: by its folder, or by the name and the version
# at its top. A folder `vendor` alone can also be the part of a shop where people sell.
LIBRARY_PLACE = re.compile(
    r"(?:^|/)(?:static|public|assets|js|javascripts?|css)/(?:[^/]+/)*vendors?/|"
    r"(?:^|/)(?:third[_-]?party|bower_components|node_modules)/"
)
BUNDLED = "__webpack_require__("
LIBRARY_TEXT = re.compile(r"\A\s*/\*[\w\s.*!()-]{2,150}?\bv?\d+\.\d+(?:\.\d+)?\b")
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


def split_lines(text: str) -> list[str]:
    """The lines as git and an editor count them. `splitlines` also ends a line at a form feed
    and at a few other signs, and then every number after it is wrong."""
    lines = text.split("\n")
    if lines[-1] == "":
        lines.pop()
    return [line.removesuffix("\r") for line in lines]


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

    @cached_property
    def built(self) -> bool:
        """Whether a tool made this file out of others, such as a bundle, or it is a library of
        other people. Nobody reads it, and nobody mends it by hand."""
        if self.suffix not in (*SCRIPTS, ".css"):
            return False
        if BUILT_NAME.search(self.path) or LIBRARY_PLACE.search(self.path):
            return True
        text = self.new_text or self.old_text
        if text is None:  # too large to read
            text = "\n".join(line for _, line in self.added or self.removed)
        if len(text) > 1000 and len(text) > 200 * (text.count("\n") + 1) or BUNDLED in text:
            return True
        return self.suffix in (".js", ".css") and bool(LIBRARY_TEXT.match(text))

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


Lines = list[tuple[int, str]]


def places(change: FileChange) -> list[tuple[Lines, Lines]]:
    """The places of a change, from top to bottom: the lines taken out and the lines put in."""
    found: dict[int, tuple[Lines, Lines]] = {}
    for side, lines in enumerate((change.removed, change.added)):
        for index, (number, text) in enumerate(lines):
            # Lines with the same number of kept lines above them stand in one place.
            found.setdefault(number - index, ([], []))[side].append((number, text))
    return [found[kept] for kept in sorted(found)]


def _bare(lines: Lines) -> Lines:
    """The lines without their spaces, and without the empty ones."""
    return [(number, bare) for number, text in lines if (bare := "".join(text.split()))]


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

    @cached_property
    def written(self) -> list[FileChange]:
        """The changes in files that people write, so without bundles."""
        return [change for change in self.changes if not change.built]

    @cached_property
    def moved(self) -> set[tuple[str, int]]:
        """The added lines, as (file, number), that were in the project before. In the same place
        only their indent is new. In another one, or in another file, the line next to them came
        along: one line alone, such as `@csrf_exempt`, says something new there."""
        found: set[tuple[str, int]] = set()
        gone: Counter[tuple[str, str]] = Counter()
        for change in self.changes:
            gone.update((one, other) for (_, one), (_, other) in pairwise(_bare(change.removed)))
        for change in self.changes if gone else ():
            for (number, one), (after, other) in pairwise(_bare(change.added)):
                if gone[one, other] > 0:
                    gone[one, other] -= 1
                    found |= {(change.path, number), (change.path, after)}
        for change in self.changes:
            for removed, added in places(change) if change.removed and change.added else ():
                here = Counter(text for _, text in _bare(removed))
                for number, text in _bare(added):
                    if here[text] > 0:
                        here[text] -= 1
                        found.add((change.path, number))
        return found

    def text_before(self, change: FileChange) -> str | None:
        """What was in the file before, also when it had another name then."""
        if change.status != "A" or not change.new_text:
            return change.old_text
        lines = {line.strip() for line in split_lines(change.new_text)}
        best, most = None, len(lines) / 2
        for other in self.changes:
            if other.status == "D" and other.suffix == change.suffix and other.old_text:
                same = len(lines.intersection(map(str.strip, split_lines(other.old_text))))
                if same > most:
                    best, most = other.old_text, same
        return best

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
    for line in split_lines(text):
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
