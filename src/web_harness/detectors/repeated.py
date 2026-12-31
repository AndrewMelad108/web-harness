"""Repeated code: a new block that is already in the project, word for word. Agents write
again what they did not find, and the next fix then reaches only one of the copies."""

from __future__ import annotations

import re

from ..guard.globs import matches
from .base import JS, DiffContext, FileChange, Finding, Severity, split_lines
from .facts import facts
from .tampering import is_test

NAME = "repeated-code"
LINES = 10  # lines that say something, one after the other
MIN_CHARS = 200  # ten closing brackets with a word are not a copy
MAX_FILES = 3000
MAX_FINDINGS = 5
FAMILIES = (frozenset(JS), frozenset({".py"}))
# Alike on purpose: made by a tool, or a list of settings.
SKIP = (
    "**/migrations/**", "**/alembic/**", "**/icons/**", "**/locales/**", "**/translations.*",
    "**/generated/**", "**/__generated__/**", "**/*.gen.*", "**/*.min.js",
    "**/*.d.ts", "**/*.config.*", "**/*.stories.*", "**/components/ui/**", "**/vendor/**",
    "**/static/**", "**/public/**", "**/dist/**", "**/build/**", "**/fixtures/**",
    "**/examples/**", "**/*_pb2.py",
)  # fmt: skip
NOTHING = re.compile(
    r"^[\W_]*$|^(?:import|from|using|use)\b|^export (?:type )?[{*]|^\} from\b|^(?://|#|\*|/\*)"
)
# A line of a table, a type or a translation: `name: "text",`. Lists look alike everywhere.
DATA = re.compile(
    r"^(?:[\"']?[\w .-]+[\"']?\??\s*:\s*[^()]*|[\"'`].*[\"'`]|(?:type )?[\w.]+)[,;]?$"
)
MIN_CODE = 6  # lines of a block that are more than data

Block = tuple[str, ...]


def _family(suffix: str) -> frozenset[str] | None:
    return next((f for f in FAMILIES if suffix in f), None)


def _telling(lines: list[tuple[int, str]]) -> list[tuple[int, str]]:
    stripped = ((number, " ".join(text.split())) for number, text in lines)
    return [(number, text) for number, text in stripped if text and not NOTHING.match(text)]


def _blocks(lines: list[tuple[int, str]]) -> list[tuple[int, Block]]:
    """Every window of LINES telling lines, with the number of its first line."""
    texts = [text for _, text in lines]
    logic = [not DATA.match(text) for text in texts] if len(texts) >= LINES else []
    found = []
    for i in range(len(lines) - LINES + 1):
        block = tuple(texts[i : i + LINES])
        if sum(logic[i : i + LINES]) >= MIN_CODE and sum(map(len, block)) >= MIN_CHARS:
            found.append((lines[i][0], block))
    return found


def _new_blocks(change: FileChange) -> list[tuple[int, Block]]:
    """The windows whose every line is new: the file's lines, cut where an old one is."""
    new = {number for number, _ in change.added}
    everything = _telling(list(enumerate(split_lines(change.new_text or ""), 1)))
    found, run = [], []
    for item in [*everything, None]:
        if item is not None and item[0] in new:
            run.append(item)
            continue
        found += _blocks(run)
        run = []
    return found


def _looks(path: str) -> bool:
    return not is_test(path) and not matches(path, SKIP)


def detect(ctx: DiffContext) -> list[Finding]:
    wanted: dict[Block, list[tuple[str, int]]] = {}
    families: set[str] = set()
    for change in ctx.written:
        family = _family(change.suffix)
        if change.status == "D" or change.binary or family is None or not _looks(change.path):
            continue
        if len(change.added) < LINES:
            continue
        for number, block in _new_blocks(change):
            wanted.setdefault(block, []).append((change.path, number))
            families |= family
    if not wanted:
        return []
    new_files = {path for places in wanted.values() for path, _ in places}
    firsts = {block[0] for block in wanted}
    # A file with a copy has the longest line of the block too, and few other files have that.
    longest = {max(block, key=len) for block in wanted}
    paths = [p for p in facts(ctx).files if p.endswith(tuple(families)) and _looks(p)]
    findings: list[Finding] = []
    told: set[str] = set()  # one per file is enough to look at it
    for path, text in facts(ctx).texts(paths[:MAX_FILES]):
        rows = split_lines(text)
        if longest.isdisjoint(map(str.strip, rows)):
            continue
        lines = _telling(list(enumerate(rows, 1)))
        texts = [text for _, text in lines]
        for i, (number, first) in enumerate(lines):
            if first not in firsts:
                continue
            for new_path, new_number in wanted.get(tuple(texts[i : i + LINES]), ()):
                if new_path in told or path == new_path and number >= new_number:
                    continue  # of two copies in one file, the later one is told
                told |= {new_path, path} if path in new_files else {new_path}
                findings.append(
                    Finding(
                        NAME,
                        Severity.WARNING,
                        new_path,
                        f"This code is already in {path}:{number}, word for word.",
                        new_number,
                        "Use that one, or move it to a place that both can use.",
                    )
                )
    return findings[:MAX_FINDINGS]
