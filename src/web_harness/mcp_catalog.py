"""The MCP servers web-harness can add to a project: official sources, pinned versions,
telemetry off. Each one is added to every agent CLI the project allows, the same way.

The server names are the ones the publishers' own docs use, so a server you already
added by hand is found and left alone instead of being added twice.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Server:
    name: str  # its key in each CLI's config, as the publisher's docs name it
    title: str
    about: str
    publisher: str
    source: str  # where to read about it
    platforms: tuple[str, ...]
    tier: str  # core (offered by setup) or optional
    command: str = ""  # a local server...
    args: tuple[str, ...] = ()
    env: tuple[tuple[str, str], ...] = ()
    url: str = ""  # ...or a remote one
    headers: tuple[tuple[str, str], ...] = ()  # sent to a remote server
    needs: tuple[str, ...] = ()  # node
    notes: str = ""
    aliases: tuple[str, ...] = ()  # other names people give it
    codex: tuple[tuple[str, Any], ...] = ()  # extra Codex settings (timeouts)
    # The guard's knowledge of its tools. Tools in none of these sets follow the general
    # rules for MCP tools (see guard/mcp_rules.py).
    read_only: bool = False  # every tool only reads (documentation)
    read_tools: frozenset[str] = frozenset()  # safe for the read-only roles
    agent_tools: frozenset[str] = frozenset()  # team agents may use them without asking
    browser_tools: frozenset[str] = frozenset()  # use a browser or the running app
    ask_tools: dict[str, str] = field(default_factory=dict)  # tool -> why it asks
    # A ticket tracker: every tool that does not only read changes your team's records
    # (a ticket, a comment, a status), so each one asks. Team agents never get it: the
    # Lead reads the ticket and puts its text in the task.
    tracker: bool = False

    def entry(self, cli: str, port: int = 0) -> dict[str, Any]:
        """Its definition in one CLI's config (claude, codex or agy). `port`: the test
        browser's debugging port in this project."""
        if self.url:
            if cli == "claude":
                remote: dict[str, Any] = {"type": "http", "url": self.url}
                key = "headers"
            elif cli == "codex":
                remote, key = {"url": self.url}, "http_headers"
            else:
                remote, key = {"serverUrl": self.url}, "headers"
            if self.headers:
                remote[key] = dict(self.headers)
            return remote
        args = [a.replace(PORT_MARK, str(port or DEFAULT_PORT)) for a in self.args]
        entry: dict[str, Any] = {"command": self.command, "args": args}
        if self.env:
            entry["env"] = dict(self.env)
        if cli == "codex":
            entry.update(dict(self.codex))
        return entry

    @property
    def label(self) -> str:
        return f"{self.name} ({self.publisher})"

    def names(self) -> tuple[str, ...]:
        return (self.name, *self.aliases)


# Written out, not imported: the guard reads this file before every tool call.
WEB = ("next", "react", "vue", "svelte", "angular", "node", "python", "web")
UI = ("next", "react", "vue", "svelte", "angular", "python", "web")
JS = ("next", "react", "vue", "svelte", "angular", "node")
# The test browser's debugging port (browser.port); each project's own number is put in
# when the server is added.
DEFAULT_PORT = 9377
PORT_MARK = "{browser_port}"

_DEVTOOLS_READ = frozenset({"list_pages", "list_console_messages", "get_console_message"})

SERVERS: tuple[Server, ...] = (
    Server(
        "next-devtools",
        "Next.js DevTools MCP",
        "the Next.js documentation of your version, and the errors, routes and logs of your "
        "running dev server",
        "Vercel, MIT",
        "https://github.com/vercel/next-devtools-mcp",
        ("next",),
        "core",
        command="npx",
        args=("-y", "next-devtools-mcp@0.4.2"),
        env=(("NEXT_TELEMETRY_DISABLED", "1"),),
        needs=("node",),
        notes="Reading a running app needs Next.js 16 or newer with `next dev` running. "
        "Telemetry off. Its browser tool asks you first.",
        codex=(("startup_timeout_sec", 60),),
        read_tools=frozenset({"nextjs_docs", "nextjs_index"}),
        agent_tools=frozenset({"nextjs_docs", "nextjs_index"}),
        browser_tools=frozenset({"browser_eval"}),
        ask_tools={"nextjs_call": "It calls a tool inside your running dev server."},
    ),
    Server(
        "svelte",
        "Svelte MCP",
        "the Svelte 5 and SvelteKit documentation, and a checker that finds mistakes in "
        "Svelte code before it is saved",
        "the Svelte team, MIT",
        "https://svelte.dev/docs/mcp/overview",
        ("svelte",),
        "core",
        command="npx",
        args=("-y", "@sveltejs/mcp@0.1.31"),
        needs=("node",),
        codex=(("startup_timeout_sec", 60),),
        read_only=True,
    ),
    Server(
        "angular-cli",
        "Angular CLI MCP",
        "Angular's best practices for your version, its documentation, code examples and "
        "your workspace's projects",
        "the Angular team, MIT",
        "https://angular.dev/ai/mcp",
        ("angular",),
        "core",
        command="npx",
        args=("-y", "@angular/cli@22.3.2", "mcp", "--read-only"),
        env=(("NG_CLI_ANALYTICS", "false"),),
        needs=("node",),
        notes="Started read-only. Analytics off.",
        aliases=("angular",),
        codex=(("startup_timeout_sec", 60),),
        read_only=True,
    ),
    Server(
        "eslint",
        "ESLint MCP",
        "lints files with your project's own ESLint and rules",
        "the ESLint team, Apache-2.0",
        "https://eslint.org/docs/latest/use/mcp",
        JS,
        "optional",
        command="npx",
        args=("-y", "@eslint/mcp@0.3.17"),
        needs=("node",),
        notes="The harness already runs ESLint on every change; this lets an agent ask while "
        "it writes.",
        codex=(("startup_timeout_sec", 60),),
        read_only=True,
    ),
    Server(
        "nuxt",
        "Nuxt MCP",
        "searches and reads the Nuxt documentation, modules and blog",
        "the Nuxt team",
        "https://nuxt.com/docs/guide/ai/mcp",
        ("vue",),
        "optional",
        url="https://nuxt.com/mcp",
        notes="A remote server: the agents' searches go to nuxt.com.",
        aliases=("nuxt-docs",),
        read_tools=frozenset({"audit-nuxt-project", "diagnose-nuxt-error", "search-documentation"}),
        agent_tools=frozenset(
            {"audit-nuxt-project", "diagnose-nuxt-error", "search-documentation"}
        ),
        ask_tools={
            "create-reproduction": "It sends code to an online sandbox.",
            "send-feedback": "It sends a message to the Nuxt team.",
        },
    ),
    Server(
        "astro-docs",
        "Astro documentation",
        "searches the Astro documentation",
        "the Astro team",
        "https://docs.astro.build/en/guides/build-with-ai/",
        ("web",),
        "optional",
        url="https://mcp.docs.astro.build/mcp",
        notes="A remote server: the agents' searches go to docs.astro.build.",
        read_only=True,
    ),
    Server(
        "chrome-devtools",
        "Chrome DevTools MCP",
        "performance traces, Lighthouse, network and console of a page, for finding out why "
        "it is slow or broken",
        "the Chrome DevTools team, Apache-2.0",
        "https://github.com/ChromeDevTools/chrome-devtools-mcp",
        UI,
        "optional",
        command="npx",
        args=(
            "-y",
            "chrome-devtools-mcp@1.17.0",
            "--isolated",
            "--no-usage-statistics",
            "--no-performance-crux",
        ),
        needs=("node",),
        notes="It opens its own empty Chrome profile. Its usage statistics are off, and so "
        "is sending your page's address to the Chrome UX report. Every use asks you first.",
        codex=(("startup_timeout_sec", 60), ("tool_timeout_sec", 300)),
        read_tools=_DEVTOOLS_READ,
        agent_tools=_DEVTOOLS_READ,
        browser_tools=frozenset(
            {
                "click", "close_page", "drag", "emulate", "fill", "fill_form",
                "get_css_styles", "get_devtools_comments", "handle_dialog", "hover",
                "lighthouse_audit", "list_network_requests", "navigate_page", "new_page",
                "open_devtools", "performance_analyze_custom_track",
                "performance_analyze_insight", "performance_start_trace",
                "performance_stop_trace", "press_key", "resize_page",
                "resolve_devtools_comment", "reveal_in_devtools", "screencast_start",
                "screencast_stop", "select_page", "set_logpoints", "take_heapsnapshot",
                "take_screenshot", "take_snapshot", "type_text", "upload_file", "wait_for",
            }
        ),
        ask_tools={
            "evaluate_script": "It runs a script in the page.",
            "get_network_request": "It can show what a request sent, a password too.",
        },
    ),
)  # fmt: skip

BROWSER_SERVERS: tuple[Server, ...] = (
    Server(
        "playwright",
        "Playwright MCP",
        "lets an agent use your app in the harness's private browser (click, type, look) and "
        "save screenshots as evidence, in a browser test you approved",
        "Microsoft, Apache-2.0",
        "https://github.com/microsoft/playwright-mcp",
        WEB,
        "core",
        command="npx",
        args=(
            "-y",
            "@playwright/mcp@0.0.88",
            "--cdp-endpoint",
            f"http://127.0.0.1:{PORT_MARK}",
            "--output-dir",
            ".web-harness/browser",
        ),
        needs=("node",),
        notes="Needs Node.js 20 or newer. It connects only to the browser that the harness "
        "starts for a browser test, never to your own. Agents use it only in a browser test: "
        "one you asked for, or the one setup turned on.",
        aliases=("playwright-mcp",),
        codex=(("startup_timeout_sec", 60), ("tool_timeout_sec", 120)),
        browser_tools=frozenset(
            {
                "browser_click", "browser_close", "browser_console_messages", "browser_drag",
                "browser_drop", "browser_emulate_media", "browser_file_upload",
                "browser_fill_form", "browser_find", "browser_handle_dialog", "browser_hover",
                "browser_navigate", "browser_navigate_back", "browser_network_requests",
                "browser_press_key", "browser_resize", "browser_select_option",
                "browser_snapshot", "browser_tabs", "browser_take_screenshot", "browser_type",
                "browser_wait_for",
            }
        ),
        ask_tools={
            "browser_evaluate": "It runs a script in the page.",
            "browser_run_code_unsafe": "It runs a script that controls the whole browser.",
            "browser_network_request": "It can show what a request sent, a password too.",
        },
    ),
)  # fmt: skip

# The harness's own server: what only the harness may do for an agent (mcp/server.py).
HARNESS = Server(
    "web-harness",
    "web-harness",
    "logs the browser tester in with a test account, so no agent ever sees the password",
    "web-harness",
    "docs/browser-testing.md",
    WEB,
    "optional",
    command="web-harness",
    args=("mcp", "serve"),
    notes="Part of web-harness: nothing is downloaded. `web-harness test-accounts add` "
    "adds it where Playwright is. Its one tool works only during a browser test, for the "
    "tester agent.",
    # Codex hands a server only a few environment variables of its own.
    codex=(("env_vars", ["WEB_HARNESS_HOME", "DBUS_SESSION_BUS_ADDRESS"]),),
    browser_tools=frozenset({"login_test_account"}),
)

# The servers whose browser tools a browser test opens to its tester.
TESTER_SERVERS = ("playwright", HARNESS.name)

SERVERS += (*BROWSER_SERVERS, HARNESS)

# Ticket trackers: offered by `web-harness tickets` and project setup, for any platform.
TRACKERS: tuple[Server, ...] = (
    Server(
        "linear",
        "Linear",
        "reads your Linear issues, projects and comments; with your OK it creates or updates them",
        "Linear",
        "https://linear.app/docs/mcp",
        (),
        "optional",
        url="https://mcp.linear.app/mcp",
        notes="A remote server run by Linear. Sign in once in each agent CLI (OAuth). Every "
        "change to an issue asks you first.",
        aliases=("linear-server",),
        tracker=True,
    ),
    Server(
        "atlassian",
        "Atlassian Rovo MCP (Jira, Confluence)",
        "reads your Jira issues and Confluence pages; with your OK it creates, edits or moves them",
        "Atlassian",
        "https://github.com/atlassian/atlassian-mcp-server",
        (),
        "optional",
        url="https://mcp.atlassian.com/v2/mcp",
        notes="A remote server run by Atlassian, for Jira Cloud and Confluence Cloud. Sign in "
        "once in each agent CLI (OAuth). Every change to an issue or a page asks you first.",
        aliases=("Atlassian-Rovo-MCP", "atlassian-rovo"),
        # Reads whose names do not say so: its home summary, and operations the server
        # itself runs at its read-only tier.
        read_tools=frozenset({"atlassianHome", "executeRead"}),
        tracker=True,
    ),
)

SERVERS += TRACKERS

BY_NAME = {server.name: server for server in SERVERS}


def find(name: str) -> Server | None:
    """The catalog server with this name or alias (any letter case)."""
    wanted = name.lower()
    for server in SERVERS:
        if wanted in (n.lower() for n in server.names()):
            return server
    return None


def for_platforms(platforms: list[str]) -> list[Server]:
    return [s for s in SERVERS if set(s.platforms) & set(platforms)]
