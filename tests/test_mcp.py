"""MCP servers: the catalog, writing each CLI's config, the guard's rules and the CLI."""

from __future__ import annotations

import io
import json
import os
import tomllib
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from web_harness import mcp
from web_harness import mcp_catalog as catalog
from web_harness.cli import main
from web_harness.guard import hook, mcp_rules
from web_harness.guard.policy import Policy, Verdict
from web_harness.platforms.detect import PLATFORMS, UI_PLATFORMS
from web_harness.providers.base import AgentCall
from web_harness.providers.claude import ClaudeProvider

from .helpers import TempHomeTestCase, git, make_repo

ALL = ["claude", "codex", "agy"]
PLAYWRIGHT = catalog.BY_NAME["playwright"]
DOCS = catalog.BY_NAME["astro-docs"]


def status(root: Path) -> str:
    return git(root, "status", "--porcelain", "--untracked-files=all")


class CatalogTests(TempHomeTestCase):
    def test_the_platform_lists_are_the_real_ones(self) -> None:
        # Written out in the catalog, because the guard loads it before every tool call.
        self.assertEqual(set(PLATFORMS), set(catalog.WEB))
        self.assertEqual({*UI_PLATFORMS, "python"}, set(catalog.UI))

    def test_each_cli_gets_its_own_shape(self) -> None:
        self.assertEqual(DOCS.entry("claude"), {"type": "http", "url": DOCS.url})
        self.assertEqual(DOCS.entry("codex"), {"url": DOCS.url})
        self.assertEqual(DOCS.entry("agy"), {"serverUrl": DOCS.url})
        claude = PLAYWRIGHT.entry("claude")
        self.assertEqual(claude["command"], "npx")
        self.assertIn("@playwright/mcp@0.0.88", claude["args"])  # pinned, never @latest
        self.assertNotIn("tool_timeout_sec", claude)
        self.assertEqual(PLAYWRIGHT.entry("codex")["tool_timeout_sec"], 120)
        next_devtools = catalog.BY_NAME["next-devtools"].entry("claude")
        self.assertEqual(next_devtools["env"], {"NEXT_TELEMETRY_DISABLED": "1"})

    def test_playwright_reaches_only_the_harness_browser(self) -> None:
        self.assertIn("http://127.0.0.1:9377", PLAYWRIGHT.entry("claude")["args"])
        self.assertIn("http://127.0.0.1:9555", PLAYWRIGHT.entry("codex", 9555)["args"])

    def test_every_local_server_is_pinned(self) -> None:
        for server in catalog.SERVERS:
            if server.command == "npx":
                self.assertRegex(server.args[1], r"@\d+\.\d+\.\d+$", server.name)

    def test_names_match_the_publishers_docs(self) -> None:
        self.assertIs(catalog.find("playwright-mcp"), PLAYWRIGHT)
        self.assertIs(catalog.find("PLAYWRIGHT"), PLAYWRIGHT)
        self.assertIs(catalog.find("Astro-Docs"), DOCS)
        self.assertIsNone(catalog.find("something-else"))
        names = [n.lower() for s in catalog.SERVERS for n in s.names()]
        self.assertEqual(len(names), len(set(names)))

    def test_tool_lists_do_not_overlap(self) -> None:
        for server in catalog.SERVERS:
            self.assertFalse(server.browser_tools & server.agent_tools, server.name)
            self.assertFalse(server.browser_tools & server.read_tools, server.name)
            self.assertLessEqual(server.read_tools, server.agent_tools or server.read_tools)


class WriteTests(TempHomeTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.root = make_repo(self.tmp / "app")

    def read(self, rel: str) -> str:
        return (self.root / rel).read_text(encoding="utf-8")

    def add(self, *servers: catalog.Server, providers: list[str] | None = None) -> list[mcp.Change]:
        changes = mcp.plan(self.root, list(servers), [], providers or ALL)
        mcp.apply(self.root, changes)
        return changes

    def test_adds_one_definition_to_every_cli(self) -> None:
        changes = self.add(PLAYWRIGHT, DOCS)
        self.assertEqual([c.cli for c in changes], ALL)
        claude = json.loads(self.read(".mcp.json"))["mcpServers"]
        self.assertEqual(sorted(claude), ["astro-docs", "playwright"])
        agy = json.loads(self.read(".agents/mcp_config.json"))["mcpServers"]
        self.assertEqual(agy["astro-docs"], {"serverUrl": DOCS.url})
        codex = tomllib.loads(self.read(".codex/config.toml"))["mcp_servers"]
        self.assertEqual(codex["playwright"]["command"], "npx")
        self.assertEqual(codex["astro-docs"], {"url": DOCS.url})
        self.assertEqual(status(self.root), "")  # new files stay out of git
        self.assertEqual(sorted(mcp.managed(self.root)), sorted(ALL))
        self.assertEqual(mcp.plan(self.root, [PLAYWRIGHT, DOCS], [], ALL), [])  # nothing left to do

    def test_agents_md_names_them(self) -> None:
        self.assertEqual(mcp.rules_note(self.root), "")
        self.add(DOCS, providers=["claude"])
        self.assertIn("MCP servers for this project: astro-docs.", mcp.rules_note(self.root))
        self.assertIn("ask the user first", mcp.rules_note(self.root))

    def test_only_the_allowed_clis(self) -> None:
        self.add(PLAYWRIGHT, providers=["codex"])
        self.assertTrue((self.root / ".codex/config.toml").exists())
        self.assertFalse((self.root / ".mcp.json").exists())
        self.assertFalse((self.root / ".agents").exists())

    def test_keeps_your_servers_and_your_formatting(self) -> None:
        mine = {"mcpServers": {"figma": {"type": "http", "url": "https://x.example/mcp"}}}
        (self.root / ".mcp.json").write_text(json.dumps(mine, indent=4) + "\n", encoding="utf-8")
        git(self.root, "add", ".mcp.json")
        git(self.root, "commit", "-q", "-m", "mcp")
        [change] = self.add(DOCS, providers=["claude"])
        self.assertTrue(change.tracked)
        self.assertIn('        "figma": {', self.read(".mcp.json"))  # four spaces kept
        self.assertEqual(
            sorted(json.loads(self.read(".mcp.json"))["mcpServers"]), ["astro-docs", "figma"]
        )
        backups = list((self.root / ".web-harness/backups").glob("mcp-*/.mcp.json"))
        self.assertEqual(len(backups), 1)
        self.assertIn('+        "astro-docs": {', change.diff())
        mcp.apply(self.root, mcp.plan(self.root, [], ["astro-docs"], ["claude"]))
        self.assertEqual(status(self.root), "")  # your file is back, byte for byte
        compact = '{"mcpServers": {"figma": {"type": "http", "url": "u"}}}'
        (self.root / ".mcp.json").write_text(compact, encoding="utf-8")
        self.add(DOCS, providers=["claude"])
        self.assertEqual(mcp.remove_all(self.root), [".mcp.json"])
        self.assertEqual(self.read(".mcp.json"), compact)

    def test_a_server_you_already_have_is_left_alone(self) -> None:
        mine = {"mcpServers": {"playwright-mcp": {"command": "npx", "args": ["@playwright/mcp"]}}}
        (self.root / ".mcp.json").write_text(json.dumps(mine), encoding="utf-8")
        changes = mcp.plan(self.root, [PLAYWRIGHT], [], ["claude"])
        self.assertEqual(changes, [])
        (self.root / ".mcp.json").write_text("{}", encoding="utf-8")
        [change] = mcp.plan(self.root, [PLAYWRIGHT], [], ["claude"])
        self.assertEqual(change.added, ["playwright"])

    def test_skips_report_your_own_name(self) -> None:
        mine = {"mcpServers": {"playwright-mcp": {"command": "x"}, "other": {"command": "y"}}}
        (self.root / ".mcp.json").write_text(json.dumps(mine), encoding="utf-8")
        [change] = mcp.plan(self.root, [PLAYWRIGHT, DOCS], [], ["claude"])
        self.assertEqual(change.skipped, ["playwright (yours: playwright-mcp)"])
        self.assertEqual(change.added, ["astro-docs"])

    def test_an_entry_you_changed_becomes_yours(self) -> None:
        self.add(PLAYWRIGHT, providers=["claude"])
        data = json.loads(self.read(".mcp.json"))
        data["mcpServers"]["playwright"]["args"].append("--verbose")
        (self.root / ".mcp.json").write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(mcp.plan(self.root, [], ["playwright"], ["claude"]), [])
        self.assertEqual(mcp.remove_all(self.root), [])
        self.assertIn("--verbose", self.read(".mcp.json"))

    def test_remove_deletes_the_files_it_created(self) -> None:
        self.add(PLAYWRIGHT)
        changes = mcp.plan(self.root, [], ["playwright"], ALL)
        self.assertEqual([c.removed for c in changes], [["playwright"]] * 3)
        mcp.apply(self.root, changes)
        self.assertFalse((self.root / ".mcp.json").exists())
        self.assertFalse((self.root / ".codex").exists())
        self.assertFalse((self.root / ".agents").exists())
        self.assertEqual(mcp.managed(self.root), {})

    def test_codex_block_keeps_your_settings(self) -> None:
        original = (
            'model = "gpt-5.5"\n\n[mcp_servers.zoho]\ncommand = "zoho-mcp"\n\n'
            '[projects."/x"]\ntrust_level = "trusted"\n'
        )
        (self.root / ".codex").mkdir()
        (self.root / ".codex/config.toml").write_text(original, encoding="utf-8")
        self.add(PLAYWRIGHT, DOCS, providers=["codex"])
        text = self.read(".codex/config.toml")
        self.assertTrue(text.startswith(original))
        self.assertIn(mcp.BEGIN, text)
        data = tomllib.loads(text)
        self.assertEqual(data["model"], "gpt-5.5")
        self.assertEqual(sorted(data["mcp_servers"]), ["astro-docs", "playwright", "zoho"])
        self.assertEqual(mcp.plan(self.root, [PLAYWRIGHT, DOCS], [], ["codex"]), [])
        self.assertEqual(mcp.remove_all(self.root), [".codex/config.toml"])
        self.assertEqual(self.read(".codex/config.toml"), original)

    def test_codex_server_you_named_the_same_wins(self) -> None:
        (self.root / ".codex").mkdir()
        mine = '[mcp_servers.playwright]\ncommand = "my-build"\n'
        (self.root / ".codex/config.toml").write_text(mine, encoding="utf-8")
        self.assertEqual(mcp.plan(self.root, [PLAYWRIGHT], [], ["codex"]), [])

    def test_refuses_files_it_cannot_read_safely(self) -> None:
        (self.root / ".mcp.json").write_text("{not json", encoding="utf-8")
        with self.assertRaisesRegex(mcp.McpError, "not valid JSON"):
            mcp.plan(self.root, [DOCS], [], ["claude"])
        (self.root / ".mcp.json").write_text('{"mcpServers": []}', encoding="utf-8")
        with self.assertRaisesRegex(mcp.McpError, "expected shape"):
            mcp.plan(self.root, [DOCS], [], ["claude"])
        (self.root / ".codex").mkdir()
        (self.root / ".codex/config.toml").write_text("model = \n", encoding="utf-8")
        with self.assertRaisesRegex(mcp.McpError, "not valid TOML"):
            mcp.plan(self.root, [DOCS], [], ["codex"])
        # Servers in an inline table cannot be extended with a [mcp_servers.x] table.
        inline = 'mcp_servers = { zoho = { command = "z" } }\n'
        (self.root / ".codex/config.toml").write_text(inline, encoding="utf-8")
        with self.assertRaisesRegex(mcp.McpError, "not valid TOML"):
            mcp.plan(self.root, [DOCS], [], ["codex"])

    def test_claude_team_agents_get_the_safe_tools(self) -> None:
        mine = {"mcpServers": {"next-devtools": {"command": "x"}, "astro-docs": {"url": "u"}}}
        (self.root / ".mcp.json").write_text(json.dumps(mine), encoding="utf-8")
        writer = mcp.claude_agent_tools(self.root, write=True)
        reader = mcp.claude_agent_tools(self.root, write=False)
        self.assertIn("mcp__next-devtools__nextjs_docs", writer)
        self.assertIn("mcp__next-devtools__nextjs_docs", reader)
        self.assertIn("mcp__astro-docs", reader)
        self.assertFalse([t for t in writer if t.endswith(("__browser_eval", "__nextjs_call"))])
        call = AgentCall("qa", "p", self.root, self.tmp, allowed_tools=tuple(reader))
        argv, _ = ClaudeProvider().command(call, "claude")
        allowed = next(a for a in argv if a.startswith("--allowedTools="))
        self.assertIn("mcp__astro-docs", allowed)
        self.assertIn("Bash(git status *)", allowed)


class DoctorTests(TempHomeTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.root = make_repo(self.tmp / "app")
        needs = mock.patch.object(mcp, "missing_needs", return_value=[])
        needs.start()
        self.addCleanup(needs.stop)
        trust = mock.patch.object(mcp, "codex_trusted", return_value=None)
        trust.start()
        self.addCleanup(trust.stop)

    def test_lines(self) -> None:
        lines = mcp.doctor_lines(self.root, ["svelte"], ALL)
        self.assertEqual(lines, [(None, "recommended, not added: svelte, playwright", mock.ANY)])
        mcp.apply(self.root, mcp.plan(self.root, [PLAYWRIGHT], [], ALL))
        (self.root / ".mcp.json").write_text("{}", encoding="utf-8")  # another tool rewrote it
        lines = mcp.doctor_lines(self.root, ["svelte"], ALL)
        self.assertEqual(lines[0][0], False)
        self.assertIn("playwright is gone from .mcp.json", lines[0][1])
        self.assertIn((True, "added for claude, codex, agy: playwright", ""), lines)
        self.assertTrue(any("trust" in detail for _, detail, _ in lines))


class CodexTrustTests(TempHomeTestCase):
    def test_reads_the_projects_table(self) -> None:
        root = make_repo(self.tmp / "app")
        home = self.tmp / "home-dir"
        (home / ".codex").mkdir(parents=True)
        self.assertIsNone(mcp.codex_trusted(root, home))
        config = home / ".codex/config.toml"
        key = json.dumps(str(root.resolve()))  # a TOML string, backslashes escaped
        config.write_text(f'[projects.{key}]\ntrust_level = "trusted"\n', encoding="utf-8")
        self.assertTrue(mcp.codex_trusted(root, home))
        config.write_text(f'[projects.{key}]\ntrust_level = "untrusted"\n', encoding="utf-8")
        self.assertFalse(mcp.codex_trusted(root, home))


class GuardTests(TempHomeTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.root = make_repo(self.tmp / "app")

    def verdict(self, tool: str, role: str = "lead") -> Verdict:
        return Policy(self.root, {}, role).check_mcp(tool).verdict

    def test_names_from_each_cli(self) -> None:
        tool = mcp_rules.parse("mcp__playwright__browser_click")
        self.assertEqual(
            (tool.server, tool.tool, tool.known), ("playwright", "browser_click", PLAYWRIGHT)
        )
        tool = mcp_rules.parse("mcp_playwright_browser_navigate")  # Antigravity, eager
        self.assertEqual((tool.server, tool.tool), ("playwright", "browser_navigate"))
        tool = mcp_rules.parse("mcp_unknown_server_tool")
        self.assertEqual((tool.server, tool.tool, tool.known), ("", "unknown_server_tool", None))
        self.assertEqual(
            mcp_rules.words("browserTakeScreenshot"),
            ("browser", "take", "screenshot"),
        )

    def test_your_own_browser_asks_before_every_action(self) -> None:
        for server in ("claude-in-chrome", "Claude_Browser"):
            for tool in (
                "computer",
                "javascript_tool",
                "navigate",
                "form_input",
                "browser_batch",
                "file_upload",
                "read_network_requests",
                "a_tool_added_later",
            ):
                self.assertEqual(self.verdict(f"mcp__{server}__{tool}"), Verdict.ASK, tool)
            for tool in ("read_page", "get_page_text", "find", "read_console_messages"):
                self.assertEqual(self.verdict(f"mcp__{server}__{tool}"), Verdict.ALLOW, tool)
        self.assertEqual(self.verdict("mcp__desktop__computer"), Verdict.ASK)

    def test_using_a_browser_asks(self) -> None:
        for tool in (
            "mcp__playwright__browser_click",
            "mcp__playwright__browser_snapshot",
            "mcp__playwright__browser_evaluate",
            "mcp__chrome-devtools__navigate_page",
            "mcp__chrome-devtools__evaluate_script",
            "mcp__next-devtools__browser_eval",
            "mcp__puppeteer__puppeteer_screenshot",
            "mcp__other__click_on_element",
        ):
            self.assertEqual(self.verdict(tool), Verdict.ASK, tool)
            self.assertEqual(self.verdict(tool, "implementer"), Verdict.ASK, tool)

    def test_documentation_and_reading_are_allowed(self) -> None:
        for tool in (
            "mcp__astro-docs__search_astro_docs",
            "mcp__svelte__svelte-autofixer",
            "mcp__eslint__lint-files",
            "mcp__angular-cli__get_best_practices",
            "mcp__next-devtools__nextjs_docs",
            "mcp__chrome-devtools__list_console_messages",
            "mcp__context7__get_library_docs",
        ):
            self.assertEqual(self.verdict(tool, "implementer"), Verdict.ALLOW, tool)

    def test_read_only_roles_only_read(self) -> None:
        for role in ("planner", "qa"):
            self.assertEqual(self.verdict("mcp__playwright__browser_click", role), Verdict.DENY)
            self.assertEqual(self.verdict("mcp__next-devtools__nextjs_call", role), Verdict.DENY)
            self.assertEqual(self.verdict("mcp__files__write_file", role), Verdict.DENY)
            self.assertEqual(self.verdict("mcp__unknown__do_magic", role), Verdict.DENY)
            self.assertEqual(self.verdict("mcp__astro-docs__get_page", role), Verdict.ALLOW)
            self.assertEqual(self.verdict("mcp__files__read_file", role), Verdict.ALLOW)

    def test_changes_elsewhere_ask(self) -> None:
        self.assertEqual(self.verdict("mcp__firebase__deploy"), Verdict.ASK)
        self.assertEqual(self.verdict("mcp__zoho__create_item"), Verdict.ASK)  # a ticket
        self.assertEqual(self.verdict("mcp__linear__update_issue"), Verdict.ASK)
        self.assertEqual(self.verdict("mcp__slack__send_message"), Verdict.ASK)
        self.assertEqual(self.verdict("mcp__npm__install_package"), Verdict.ASK)
        self.assertEqual(self.verdict("mcp__vercel__deploy_to_vercel"), Verdict.ASK)
        self.assertEqual(self.verdict("mcp__nuxt__create-reproduction"), Verdict.ASK)
        # A server that edits a local file: the path rules decide, not a yes.
        self.assertEqual(self.verdict("mcp__files__write_file", "implementer"), Verdict.ALLOW)

    def run_hook(self, event: dict, role: str = "lead") -> Verdict:
        policy = Policy(self.root, {}, role)
        return hook.decide(policy, hook.extract_actions(event), event).verdict

    def test_antigravity_calls_through_one_tool(self) -> None:
        event = {
            "toolCall": {
                "name": "call_mcp_tool",
                "args": {"ServerName": "playwright", "ToolName": "browser_click", "Arguments": {}},
            }
        }
        self.assertEqual(hook.tool_call(event)[0], "mcp__playwright__browser_click")
        self.assertEqual(self.run_hook(event), Verdict.ASK)
        event["toolCall"]["args"].update(ServerName="svelte", ToolName="list-sections")
        self.assertEqual(self.run_hook(event, "qa"), Verdict.ALLOW)
        event["toolCall"]["args"]["Arguments"] = json.dumps({"filePath": ".env"})
        self.assertEqual(self.run_hook(event, "qa"), Verdict.DENY)  # a secret, in any tool
        broken = {"toolCall": {"name": "call_mcp_tool", "args": {"Arguments": {}}}}
        self.assertEqual(self.run_hook(broken, "qa"), Verdict.DENY)  # unknown: not read-only

    def test_file_tools_follow_the_path_rules(self) -> None:
        def call(tool: str, path: str) -> dict:
            return {"tool_name": tool, "tool_input": {"filePath": path, "content": "x"}}

        self.assertEqual(
            self.run_hook(call("mcp__files__write_file", "src/a.ts"), "implementer"),
            Verdict.ALLOW,
        )
        self.assertEqual(
            self.run_hook(call("mcp__files__write_file", ".mcp.json"), "implementer"),
            Verdict.DENY,
        )
        self.assertEqual(
            self.run_hook(call("mcp__files__write_file", "package-lock.json")),
            Verdict.DENY,
        )
        self.assertEqual(
            self.run_hook(call("mcp__files__read_file", "src/a.ts"), "qa"), Verdict.ALLOW
        )

    def test_harness_command_asks(self) -> None:
        policy = Policy(self.root, {}, "lead")
        decision = policy.check_command("web-harness mcp add playwright --yes")
        self.assertEqual(decision.verdict, Verdict.ASK)
        self.assertEqual(policy.check_command("web-harness mcp list").verdict, Verdict.ALLOW)


class CliTests(TempHomeTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.root = make_repo(self.tmp / "app")
        (self.root / "package.json").write_text(
            '{"name": "app", "devDependencies": {"svelte": "^5.0.0"}}\n', encoding="utf-8"
        )
        self.cwd = os.getcwd()
        os.chdir(self.root)

    def tearDown(self) -> None:
        os.chdir(self.cwd)  # Windows cannot delete the current folder
        super().tearDown()

    def run_cli(self, *args: str, needs: list[str] | None = None) -> tuple[int, str]:
        out = io.StringIO()
        with (
            redirect_stdout(out),
            mock.patch("sys.stdin.isatty", return_value=False),
            mock.patch.object(mcp, "missing_needs", return_value=needs or []),
            mock.patch.object(mcp, "codex_trusted", return_value=True),
        ):
            code = main(list(args))
        return code, out.getvalue()

    def test_list_add_check_remove(self) -> None:
        code, text = self.run_cli("mcp")
        self.assertEqual(code, 0)
        self.assertIn("playwright (Microsoft, Apache-2.0)", text)
        self.assertIn("not added", text)
        code, text = self.run_cli("mcp", "add", "--recommended")
        self.assertEqual(code, 1)
        self.assertIn("Nothing changed. Add --yes to go ahead.", text)
        self.assertIn("@playwright/mcp@0.0.88", text)  # the preview and the diff
        self.assertFalse((self.root / ".mcp.json").exists())
        code, text = self.run_cli("mcp", "add", "--recommended", "--yes")
        self.assertEqual(code, 0, text)
        self.assertIn("✓ .mcp.json: added svelte, added playwright", text)
        self.assertIn("Start a new agent session", text)
        code, text = self.run_cli("mcp", "check")
        self.assertEqual(code, 0, text)
        self.assertIn("added for claude, codex, agy: playwright, svelte", text)
        code, text = self.run_cli("mcp", "remove", "svelte", "playwright", "--yes")
        self.assertEqual(code, 0, text)
        self.assertFalse((self.root / ".mcp.json").exists())

    def test_refusals(self) -> None:
        code, text = self.run_cli("mcp", "add", "some-server", "--yes")
        self.assertEqual(code, 1)
        self.assertIn("Not in the catalog or your connections: some-server", text)
        code, text = self.run_cli("mcp", "remove", "astro-docs", "--yes")
        self.assertEqual(code, 1)
        self.assertIn("Not added by web-harness: astro-docs", text)
        code, text = self.run_cli("mcp", "add", "playwright", "--yes", needs=["no Node"])
        self.assertEqual(code, 1)
        self.assertIn("playwright: not added, no Node.", text)
        self.assertFalse((self.root / ".mcp.json").exists())

    def test_uninstall_takes_them_out(self) -> None:
        self.run_cli("mcp", "add", "playwright", "--yes")
        code, text = self.run_cli("uninstall")
        self.assertEqual(code, 0)
        self.assertIn("removed the MCP servers web-harness added from .mcp.json", text)
        self.assertFalse((self.root / ".mcp.json").exists())


class WizardTests(TempHomeTestCase):
    def test_setup_offers_the_core_servers(self) -> None:
        from web_harness.setup import wizard
        from web_harness.setup.prompts import Prompter

        root = make_repo(self.tmp / "app")
        said: list[str] = []
        answers = iter(["n", "y"])
        prompter = Prompter(ask=lambda question: next(answers), say=said.append)
        cfg = {"project": {"platforms": ["svelte"]}, "privacy": {"allowed_providers": ["claude"]}}
        with mock.patch.object(mcp, "missing_needs", return_value=[]):
            wizard._mcp(prompter, root, cfg)
            self.assertIn("Later: web-harness mcp add --recommended", said[-1])
            self.assertFalse((root / ".mcp.json").exists())
            wizard._mcp(prompter, root, cfg)
        self.assertIn("  .mcp.json: added svelte, playwright", said)
        self.assertTrue((root / ".mcp.json").exists())
        said.clear()
        with mock.patch.object(mcp, "missing_needs", return_value=["Node.js is not installed"]):
            wizard._mcp(prompter, make_repo(self.tmp / "other"), cfg)
        self.assertEqual(said, [])  # nothing to offer without Node


# Every tool of the pinned versions, as the servers themselves list them.
TOOLS = {
    "playwright": """browser_click browser_close browser_console_messages browser_drag
        browser_drop browser_emulate_media browser_evaluate browser_file_upload
        browser_fill_form browser_find browser_handle_dialog browser_hover browser_navigate
        browser_navigate_back browser_network_request browser_network_requests
        browser_press_key browser_resize browser_run_code_unsafe browser_select_option
        browser_snapshot browser_tabs browser_take_screenshot browser_type browser_wait_for""",
    "next-devtools": "browser_eval nextjs_call nextjs_docs nextjs_index",
    "chrome-devtools": """click close_page drag emulate evaluate_script fill fill_form
        get_console_message get_css_styles get_devtools_comments get_network_request
        handle_dialog hover lighthouse_audit list_console_messages list_network_requests
        list_pages navigate_page new_page open_devtools performance_analyze_custom_track
        performance_analyze_insight performance_start_trace performance_stop_trace press_key
        resize_page resolve_devtools_comment reveal_in_devtools screencast_start
        screencast_stop select_page set_logpoints take_heapsnapshot take_screenshot
        take_snapshot type_text upload_file wait_for""",
}
# A new version needs a new review of its tools.
REVIEWED = {
    "playwright": "@playwright/mcp@0.0.88",
    "next-devtools": "next-devtools-mcp@0.4.2",
    "chrome-devtools": "chrome-devtools-mcp@1.17.0",
}


class KnownToolsTests(TempHomeTestCase):
    def test_every_tool_of_the_pinned_versions_is_classified(self) -> None:
        for name, tools in TOOLS.items():
            server = catalog.BY_NAME[name]
            self.assertIn(REVIEWED[name], server.args)
            known = (
                server.read_tools
                | server.agent_tools
                | server.browser_tools
                | set(server.ask_tools)
            )
            self.assertEqual(sorted(known), sorted(tools.split()), name)
