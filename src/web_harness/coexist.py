"""Find other agent setups in a project, so web-harness can work next to them.

Rules for other tools (Cursor, Copilot and so on) do not reach our agents; they are only
listed. Project settings that do reach them (Claude Code hooks, MCP servers) are listed
too, so the user knows they also apply to the team. Rules that another harness wrote in
AGENTS.md or CLAUDE.md stay, and the Lead is told whose task workflow counts.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

AGY_HOOKS = ".agents/hooks.json"
# Words that show another harness wrote rules into the agent files.
OTHER_HARNESS_WORDS = (
    "agent-harness",
    "mobile-harness",
    "harness-rules",
    ".harness/",
    "GIT_POLICY",
)

OTHER_TOOLS: tuple[tuple[str, str], ...] = (
    (".cursorrules", "Cursor"),
    (".cursor/rules", "Cursor"),
    (".github/copilot-instructions.md", "GitHub Copilot"),
    (".github/instructions", "GitHub Copilot"),
    (".windsurfrules", "Windsurf"),
    (".windsurf/rules", "Windsurf"),
    (".clinerules", "Cline"),
    (".roo/rules", "Roo Code"),
    (".junie/guidelines.md", "Junie"),
    (".continue/rules", "Continue"),
    (".amazonq/rules", "Amazon Q"),
    (".kilocode/rules", "Kilo Code"),
    (".goosehints", "Goose"),
)


@dataclass
class Found:
    path: str
    what: str


@dataclass
class Coexistence:
    harness_words: list[str] = field(default_factory=list)  # agent files with other rules
    tools: list[Found] = field(default_factory=list)  # other tools' rule files
    settings: list[Found] = field(default_factory=list)  # settings that reach our agents

    def empty(self) -> bool:
        return not (self.harness_words or self.tools or self.settings)


# ---- detection ---------------------------------------------------------------------------


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""


def _outside_our_block(text: str) -> str:
    from .rules.generator import BEGIN, END

    if BEGIN in text and END in text:
        return text.split(BEGIN)[0] + text.split(END, 1)[-1]
    return text


def detect(root: Path) -> Coexistence:
    found = Coexistence()
    for name in ("AGENTS.md", "CLAUDE.md", "GEMINI.md"):
        outside = _outside_our_block(_read(root / name))
        if any(word in outside for word in OTHER_HARNESS_WORDS):
            found.harness_words.append(name)
    if (root / AGY_HOOKS).is_file():
        found.settings.append(Found(AGY_HOOKS, "Antigravity hooks for this project"))
    for rel, tool in OTHER_TOOLS:
        if (root / rel).exists():
            found.tools.append(Found(rel, tool))
    claude = root / ".claude" / "settings.json"
    if claude.is_file() and '"hooks"' in _read(claude):
        found.settings.append(Found(".claude/settings.json", "Claude Code hooks for this project"))
    if (root / ".mcp.json").is_file():
        found.settings.append(Found(".mcp.json", "MCP servers Claude Code loads in this project"))
    if (root / ".codex" / "config.toml").is_file():
        found.settings.append(Found(".codex/config.toml", "Codex settings for this project"))
    if (root / ".gemini" / "settings.json").is_file():
        found.settings.append(Found(".gemini/settings.json", "Gemini settings for this project"))
    return found


def describe(found: Coexistence) -> list[str]:
    """Plain lines for the setup wizard and `web-harness coexist`."""
    lines: list[str] = []
    for name in found.harness_words:
        lines.append(
            f"{name} has rules from another agent harness. web-harness adds its own block "
            "and leaves them alone; check that the two do not contradict each other."
        )
    if found.tools:
        names = ", ".join(f"{f.what} ({f.path})" for f in found.tools)
        lines.append(f"Rules for other tools: {names}. They do not reach web-harness agents.")
    for item in found.settings:
        lines.append(f"{item.what} ({item.path}): they apply to web-harness agents too.")
    return lines


def rules_note(found: Coexistence) -> str:
    """Extra text for the Lead's block in AGENTS.md when another harness is here."""
    if not found.harness_words:
        return ""
    return (
        "\nThis project's agent files also have rules from another agent harness. Its rules "
        "about code, architecture and the platform still apply. Its task workflow does not: "
        "start, approve and close tasks only through `web-harness`.\n"
    )
