"""Agent permissions: a change that lets the coding agents do more without asking. It is one
line in a settings file that nobody reads in a review, and it counts for the whole team."""

from __future__ import annotations

import json
import re
import tomllib
from typing import Any

from .base import DiffContext, FileChange, Finding, Severity

NAME = "agent-permissions"
SETTINGS = re.compile(
    r"(?:^|/)(?:\.claude/settings(?:\.local)?\.json|\.gemini/settings\.json|\.codex/hooks\.json|"
    r"\.cursor/hooks\.json|\.codex/config\.toml|\.mcp\.json|\.(?:cursor|vscode|agents)/mcp\w*\.json)$"
)
# Everything a tool can do: `Bash`, `Bash(*)`, `*`, or a command that starts any other one.
ANYTHING = re.compile(
    r"^(?:\*|Bash|Bash\(\s*(?:\*|:\*|(?:sudo|sh|bash|zsh|env|eval|xargs|python3?|node|npx|curl|wget|"
    r"rm|ssh|docker)(?:\s*:?\s*\*)?)\s*\))$"
)
MODES = {
    "bypassPermissions": Severity.CRITICAL,
    "acceptEdits": Severity.WARNING,
    "auto": Severity.WARNING,
    "dontAsk": Severity.WARNING,
}
SERVER_KEYS = ("mcpServers", "servers", "mcp_servers")


def _data(path: str, text: str | None) -> dict[str, Any] | None:
    """The settings; {} for no file, None when it cannot be read (comments in the JSON)."""
    if not (text or "").strip():
        return {}
    try:
        data = tomllib.loads(text or "") if path.endswith(".toml") else json.loads(text or "")
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _rules(data: dict[str, Any], kind: str) -> list[str]:
    rules = _dict(data.get("permissions")).get(kind)
    return [r for r in rules if isinstance(r, str)] if isinstance(rules, list) else []


def _hooks(node: Any) -> set[str]:
    """Every command that a hook runs, whatever the tool's shape."""
    if isinstance(node, list):
        return {c for item in node for c in _hooks(item)}
    if not isinstance(node, dict):
        return set()
    own = {node["command"]} if isinstance(node.get("command"), str) else set()
    return own | {c for value in node.values() for c in _hooks(value)}


def _servers(data: dict[str, Any]) -> dict[str, Any]:
    return {n: v for key in SERVER_KEYS for n, v in _dict(data.get(key)).items()}


def _compare(change: FileChange, old: dict[str, Any], new: dict[str, Any]) -> list[Finding]:
    findings: list[Finding] = []

    def add(severity: Severity, message: str, needle: str = "", hint: str = "") -> None:
        shown = json.dumps(needle)[1:-1]
        line = next((n for n, text in change.added if shown and shown in text), None)
        line = line or (change.added[0][0] if change.added else None)
        findings.append(Finding(NAME, severity, change.path, message, line, hint, escalate=True))

    before = _rules(old, "allow")
    for rule in _rules(new, "allow"):
        if rule in before:
            continue
        if ANYTHING.match(rule):
            add(
                Severity.CRITICAL,
                f"Agents may now run anything without asking ({rule}).",
                rule,
                "Allow the exact commands, like Bash(npm test:*).",
            )
        else:
            add(Severity.WARNING, f"Agents may now do this without asking: {rule}.", rule)
    for kind, severity in (("deny", Severity.CRITICAL), ("ask", Severity.WARNING)):
        now = {r for k in ("deny", kind) for r in _rules(new, k)}
        for rule in _rules(old, kind):
            if rule not in now:
                what = "never do" if kind == "deny" else "do only after asking"
                add(severity, f"A rule was removed: agents could {what} {rule}.")
    mode = _dict(new.get("permissions")).get("defaultMode")
    if mode in MODES and mode != _dict(old.get("permissions")).get("defaultMode"):
        add(MODES[mode], f"Agents start in {mode} mode: they ask less, or never.", mode)
    for command in sorted(_hooks(new.get("hooks")) - _hooks(old.get("hooks"))):
        add(
            Severity.WARNING,
            f"A command will run by itself in everyone's agent: {command[:120]}",
            command,
            "Read what it runs before you accept it.",
        )
    if new.get("disableAllHooks") is True and old.get("disableAllHooks") is not True:
        add(Severity.CRITICAL, "Every hook is switched off, the guard too.", "disableAllHooks")
    key = "enableAllProjectMcpServers"
    if new.get(key) is True and old.get(key) is not True:
        add(Severity.WARNING, "Every MCP server of the project starts without asking.", key)
    url = _dict(new.get("env")).get("ANTHROPIC_BASE_URL")
    if url and url != _dict(old.get("env")).get("ANTHROPIC_BASE_URL"):
        add(
            Severity.CRITICAL,
            f"The agent's messages, with your code and key, would go to {url}.",
            "ANTHROPIC_BASE_URL",
            "Set it on your own computer, never in the project.",
        )
    for key, value in (("approval_policy", "never"), ("sandbox_mode", "danger-full-access")):
        if new.get(key) == value and old.get(key) != value:
            add(Severity.CRITICAL, f"Codex would work without a limit ({key} = {value}).", key)
    had = _servers(old)
    for name, server in _servers(new).items():
        if had.get(name) != server:
            verb = "changed" if name in had else "is new"
            add(
                Severity.WARNING,
                f"The MCP server {name} {verb}: agents of everyone in the project can use it.",
                name,
                "Check who makes it, and pin its version.",
            )
    return findings


def detect(ctx: DiffContext) -> list[Finding]:
    findings: list[Finding] = []
    for change in ctx.changes:
        if not SETTINGS.search(change.path):
            continue
        old, new = _data(change.path, change.old_text), _data(change.path, change.new_text)
        if new is None:
            message = "The agents' settings changed, and the file could not be read."
            findings.append(Finding(NAME, Severity.WARNING, change.path, message, escalate=True))
            continue
        findings += _compare(change, old or {}, new)
    return findings
