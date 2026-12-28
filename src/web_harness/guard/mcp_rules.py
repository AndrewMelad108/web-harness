"""What an MCP tool does, from its name: reads, changes files, uses a browser, or needs a yes.

The CLIs name MCP tools differently. Claude Code and Codex send `mcp__<server>__<tool>`.
Antigravity sends `mcp_<server>_<tool>` for eager tools, and `call_mcp_tool` with the
server and tool in its arguments for the rest; the hook turns that into the first form.

For the servers in our catalog the guard knows each tool (mcp_catalog.py). For any other
server it reads the words of the tool's name, and when in doubt it does not count a tool
as read-only.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from ..core.browser_session import BrowserSession, inside, origin
from ..mcp_catalog import SERVERS, Server, find

READ_WORDS = frozenset(
    {
        "analyse",
        "analyze",
        "check",
        "count",
        "coverage",
        "definition",
        "describe",
        "diagnostics",
        "discover",
        "doctor",
        "docs",
        "documentation",
        "explain",
        "fetch",
        "find",
        "get",
        "glob",
        "grep",
        "help",
        "hover",
        "info",
        "inspect",
        "issues",
        "list",
        "lookup",
        "ls",
        "outline",
        "query",
        "read",
        "references",
        "search",
        "show",
        "status",
        "symbols",
        "validate",
        "view",
    }
)
# Words that mean the tool changes something, wherever they are in the name.
CHANGE_WORDS = frozenset(
    {
        "add",
        "append",
        "apply",
        "build",
        "clean",
        "clear",
        "close",
        "commit",
        "create",
        "delete",
        "deploy",
        "disable",
        "edit",
        "enable",
        "erase",
        "exec",
        "execute",
        "generate",
        "import",
        "insert",
        "install",
        "kill",
        "launch",
        "make",
        "merge",
        "mkdir",
        "move",
        "mv",
        "new",
        "open",
        "patch",
        "post",
        "publish",
        "push",
        "remove",
        "rename",
        "replace",
        "reset",
        "rm",
        "run",
        "save",
        "scaffold",
        "send",
        "set",
        "start",
        "stop",
        "submit",
        "sync",
        "test",
        "toggle",
        "uninstall",
        "update",
        "upload",
        "write",
    }
)
# A tool whose name has one of these and a path argument writes that file.
FILE_WRITE_WORDS = frozenset(
    {
        "add",
        "append",
        "create",
        "delete",
        "edit",
        "insert",
        "make",
        "mkdir",
        "move",
        "mv",
        "new",
        "patch",
        "remove",
        "rename",
        "replace",
        "rm",
        "save",
        "update",
        "write",
    }
)
# Using a browser or a running app.
BROWSER_WORDS = frozenset(
    {
        "breakpoint",
        "browser",
        "click",
        "computer",
        "cookies",
        "drag",
        "evaluate",
        "gesture",
        "javascript",
        "keyboard",
        "launch",
        "mouse",
        "navigate",
        "screenshot",
        "scroll",
        "swipe",
        "tap",
        "touch",
    }
)
BROWSER_VERBS = frozenset(
    {
        "attach",
        "close",
        "debug",
        "emulate",
        "fill",
        "input",
        "open",
        "press",
        "record",
        "resize",
        "run",
        "select",
        "snapshot",
        "start",
        "stop",
        "type",
        "wait",
    }
)
BROWSER_TARGETS = frozenset(
    {
        "app",
        "dialog",
        "element",
        "form",
        "key",
        "page",
        "pages",
        "screen",
        "server",
        "tab",
        "tabs",
        "ui",
        "viewport",
        "window",
    }
)
# Servers that drive your own browser or screen. Their tools' names do not always say so
# (`computer` clicks), so every tool asks, except the ones that only read an open page.
YOUR_BROWSER = frozenset({"claude-in-chrome", "claude_browser", "computer-use"})
YOUR_BROWSER_READS = frozenset(
    {
        "find",
        "get_page_text",
        "preview_list",
        "preview_logs",
        "read_console_messages",
        "read_page",
        "tabs_context",
        "tabs_context_mcp",
    }
)
OUTSIDE_WORDS = frozenset(
    {"deploy", "distribute", "promote", "publish", "release", "rollout", "submit", "upload"}
)
# For servers outside the catalog: words that change records somewhere else (a ticket,
# a message, a server). Every ticket write needs your OK.
EXTERNAL_WORDS = OUTSIDE_WORDS | {
    "archive",
    "assign",
    "close",
    "comment",
    "create",
    "delete",
    "merge",
    "post",
    "push",
    "remove",
    "send",
    "transition",
    "update",
}
TRACKER_HINTS = ("zoho", "youtrack", "jira", "atlassian", "linear")
VERBS = READ_WORDS | CHANGE_WORDS | BROWSER_WORDS | BROWSER_VERBS


@dataclass(frozen=True)
class McpTool:
    name: str  # as the CLI sent it
    server: str  # "" when the name does not say
    tool: str
    known: Server | None  # the catalog server, when it is one of ours
    words: tuple[str, ...]
    yours: bool = False  # the server is one of your connections

    @property
    def explicit(self) -> bool:
        """The catalog lists this tool, so its lists are the whole truth for it."""
        known = self.known
        if known is None:
            return False
        lists = (known.read_tools, known.agent_tools, known.browser_tools, known.ask_tools)
        return any(self.tool in group for group in lists)

    @property
    def read(self) -> bool:
        """Safe for the read-only roles: it only reads."""
        if self.known is not None:
            if self.known.read_only or self.tool in self.known.read_tools:
                return True
            if self.explicit:
                return False
        verb = next((w for w in self.words if w in VERBS), "")
        return verb in READ_WORDS and not self.browser

    @property
    def browser(self) -> bool:
        """It uses a browser or the running app."""
        if self.server.lower() in YOUR_BROWSER:
            return self.tool not in YOUR_BROWSER_READS
        if self.known is not None and (self.explicit or self.known.read_only):
            return self.tool in self.known.browser_tools
        words = set(self.words)
        if words & BROWSER_WORDS:
            return True
        return bool(words & BROWSER_VERBS and words & BROWSER_TARGETS)

    @property
    def ask_reason(self) -> str:
        """Why it needs your OK even away from a browser, or ""."""
        known = self.known
        if known is not None and self.tool in known.ask_tools:
            return known.ask_tools[self.tool]
        if known is not None and known.tracker and not self.read:
            return f"It can change your team's records in {known.title}: a ticket, a comment."
        if known is not None and (self.explicit or known.read_only):
            return ""
        words = set(self.words)
        if words & OUTSIDE_WORDS:
            return "It changes something outside your machine."
        if self.yours and not self.read:
            return (
                f"It can change things in {self.server} (your connection): a ticket, a "
                "message, a record."
            )
        if words & {"install", "uninstall"} and not self.browser:
            return "It installs or removes software."
        if known is None and not self.read and words & EXTERNAL_WORDS:
            return "It can change things outside this project: a ticket, a message, a server."
        return ""

    @property
    def writes_files(self) -> bool:
        """With a path argument, the path is checked like a file edit."""
        return not self.read and bool(set(self.words) & FILE_WRITE_WORDS)


def risky_arguments(
    tool: McpTool, arguments: dict[str, Any], session: BrowserSession | None = None
) -> str:
    """Why this call asks because of what it is or what it was given, or "".

    `session`: in a browser test, the sites it may open and the folder its files go to."""
    known = tool.known
    if known is None or known.name != "playwright":
        return ""
    if tool.tool in known.ask_tools:
        return known.ask_tools[tool.tool]
    if session is None:
        return ""
    url = arguments.get("url")
    if isinstance(url, str) and url.strip() and origin(url) not in session.origins:
        return f"It opens {url[:200]}, which is not the app under test ({session.url})."
    paths = arguments.get("paths")
    files = [arguments.get("filename"), *(paths if isinstance(paths, list) else [])]
    for value in files:
        if value and not (isinstance(value, str) and inside(value, session.evidence)):
            return (
                f"It uses the file {value}, outside the browser test's evidence folder "
                f"({session.evidence}). Give the whole path."
            )
    return ""


def words(name: str) -> tuple[str, ...]:
    """`browserTakeScreenshot` -> browser, take, screenshot."""
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", "_", name)
    return tuple(w for w in re.split(r"[^a-z0-9]+", spaced.lower()) if w)


def parse(name: str, yours: Iterable[str] = ()) -> McpTool:
    """Split an MCP tool name into its server and tool. `yours`: your connections' names."""
    own = {n.lower() for n in yours}
    server, tool = "", name
    if name.startswith("mcp__"):
        server, _, tool = name[len("mcp__") :].partition("__")
        if not tool:
            server, tool = "", server
    elif name.startswith("mcp_"):
        rest = name[len("mcp_") :]
        candidates = [alias for known in SERVERS for alias in known.names()]
        candidates += sorted(yours, key=len, reverse=True)
        for alias in candidates:
            if rest.lower().startswith(alias.lower() + "_"):
                server, tool = rest[: len(alias)], rest[len(alias) + 1 :]
                break
        else:
            tool = rest
    known = find(server) if server else None
    # A ticket tracker counts as yours by its name too: every change to a ticket asks.
    tracker = any(hint in server.lower() for hint in TRACKER_HINTS)
    mine = bool(server) and known is None and (server.lower() in own or tracker)
    return McpTool(name, server, tool, known, words(tool), mine)


def agent_tools(server: Server, write: bool, name: str = "") -> list[str]:
    """The tools a team agent may use without asking, for Claude's --allowedTools.

    `name` is the server's name in the project's config, when it differs from ours.
    """
    name = name or server.name
    if server.read_only:
        return [f"mcp__{name}"]
    tools = server.agent_tools if write else server.read_tools
    return [f"mcp__{name}__{tool}" for tool in sorted(tools)]
