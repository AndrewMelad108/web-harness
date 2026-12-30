"""Hidden text: characters that an agent or a compiler reads and a person does not see.
They can turn code around on the screen, or hide an order to the agents in AGENTS.md or
another tool's rules file. Translations keep their direction marks: Arabic needs them."""

from __future__ import annotations

import re
from pathlib import Path

from ..coexist import OTHER_TOOLS
from ..core import snapshot
from ..skills.scan import DECEIVE, HIDDEN
from .base import JS, DiffContext, Finding, Severity

NAME = "hidden-text"
CODE = frozenset(
    {*JS, ".py", ".css", ".scss", ".sass", ".less", ".sql", ".prisma", ".graphql", ".sh", ".bash",
     ".go", ".rb", ".php", ".java", ".rs", ".toml", ".tf"}
)  # fmt: skip
AGENT_NAMES = frozenset({"agents.md", "claude.md", "gemini.md", "skill.md", "agents.override.md"})
AGENT_FOLDERS = tuple(
    f"{folder}/" for folder in (".claude", ".codex", ".agents", ".gemini", ".cursor")
) + tuple(f"{path}/" for path, _ in OTHER_TOOLS)
AGENT_FILES = frozenset(path for path, _ in OTHER_TOOLS)
TURNS = re.compile("[\u202a-\u202e\u2066-\u2069]")  # what is shown is not what runs
TAGS = re.compile("[\U000e0000-\U000e007f]")  # a whole invisible alphabet
FLAG = re.compile("\U0001f3f4[\U000e0020-\U000e007e]+\U000e007f")  # Scotland, Wales, England
MAX_FILES = 300
MAX_BYTES = 500_000


def for_agents(path: str) -> bool:
    """Whether agents read this file as instructions."""
    return (
        path.rsplit("/", 1)[-1].lower() in AGENT_NAMES
        or path in AGENT_FILES
        or path.startswith(AGENT_FOLDERS)
    )


def _names(text: str) -> str:
    return ", ".join(sorted({f"U+{ord(c):04X}" for c in HIDDEN.findall(text)})[:4])


def detect(ctx: DiffContext) -> list[Finding]:
    findings: list[Finding] = []

    def add(path: str, line: int, severity: Severity, message: str, hint: str) -> None:
        findings.append(Finding(NAME, severity, path, message, line, hint, escalate=True))

    for change in ctx.changes:
        if change.status == "D" or change.binary:
            continue
        agents = for_agents(change.path)
        for number, text in change.added:
            text = FLAG.sub("", text)
            if agents and DECEIVE.search(text):
                add(
                    change.path,
                    number,
                    Severity.CRITICAL,
                    "Agents are told here to hide something or to drop their rules.",
                    "Remove the line, and tell the user where it came from.",
                )
            if not HIDDEN.search(text):
                continue
            if agents or TAGS.search(text) or TURNS.search(text) and change.suffix in CODE:
                add(
                    change.path,
                    number,
                    Severity.CRITICAL,
                    f"Characters nobody can see are in this line ({_names(text)}).",
                    "Remove them. If the text needs one, write it as an escape, like \\u2066.",
                )
            elif change.suffix in CODE:
                add(
                    change.path,
                    number,
                    Severity.WARNING,
                    f"An invisible character is in this line ({_names(text)}).",
                    "Remove it, or write it as an escape, like \\u200b.",
                )
    return findings


def review(root: Path) -> list[tuple[str, str]]:
    """(file:line, what) for the instructions that agents already read in this project."""
    listed = snapshot.git(root, "ls-files", "-z", "-co", "--exclude-standard", check=False).stdout
    paths = sorted({p for p in listed.split("\0") if p and for_agents(p)})[:MAX_FILES]
    found: list[tuple[str, str]] = []
    for path in paths:
        try:
            data = (root / path).read_bytes()
        except OSError:
            continue
        if len(data) > MAX_BYTES or b"\0" in data:
            continue
        for number, line in enumerate(data.decode("utf-8", "replace").splitlines(), 1):
            line = FLAG.sub("", line)
            if HIDDEN.search(line):
                found.append((f"{path}:{number}", f"hidden characters ({_names(line)})"))
            if DECEIVE.search(line):
                found.append((f"{path}:{number}", "tells agents to hide something or drop rules"))
    return found
