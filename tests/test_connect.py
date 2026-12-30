"""Tests for `web-harness connect` and dynamic `web-harness <service>` shortcuts."""

from __future__ import annotations

import io
import os
from contextlib import redirect_stdout
from unittest import mock

from web_harness import accounts, cli, config, mcp, tickets
from web_harness.config.schema import DEFAULT_GLOBAL, DEFAULT_PROJECT, deep_merge
from web_harness.core import flow
from web_harness.core.tasks import Size, TaskType
from web_harness.guard.policy import Policy, Verdict
from web_harness.mcp import connect
from web_harness.paths import ProjectPaths
from web_harness.setup.prompts import Prompter

from .helpers import TempHomeTestCase, git, make_repo


class ConnectTests(TempHomeTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.root = make_repo(self.tmp / "ops-app")
        git(self.root, "config", "user.email", "default@example.com")
        git(self.root, "config", "user.name", "Default")
        (self.root / "README.md").write_text("# App\n", encoding="utf-8")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "init")

        self.paths = ProjectPaths(self.root).ensure()
        global_cfg = deep_merge(
            DEFAULT_GLOBAL,
            {
                "accounts": {
                    "personal": {
                        "login": "dev-home",
                        "name": "Nour",
                        "email": "personal@example.com",
                        "host": "github.com",
                    },
                    "studio": {
                        "login": "dev-work",
                        "name": "Nour Work",
                        "email": "work@studio.example",
                        "host": "github.com",
                    },
                },
                "provider_profiles": {
                    "claude": {
                        "personal": {"email": "personal@example.com"},
                        "acme": {
                            "dir": str(self.tmp / "claude-work"),
                            "email": "me@acme.example",
                        },
                    }
                },
                "providers": {"claude": "personal"},
                "connections": {
                    "linear-personal": {
                        "transport": "http",
                        "url": "https://mcp.linear.app/mcp",
                        "about": "Linear personal (personal@example.com)",
                    },
                    "linear-acme": {
                        "transport": "http",
                        "url": "https://mcp.linear.app/mcp",
                        "about": "Linear Acme (me@acme.example)",
                    },
                    "github-dev-home": {
                        "transport": "stdio",
                        "command": "/bin/echo",
                        "args": ["dev-home"],
                    },
                    "github-dev-work": {
                        "transport": "stdio",
                        "command": "/bin/echo",
                        "args": ["dev-work"],
                    },
                    "sentry": {
                        "transport": "http",
                        "url": "https://mcp.sentry.dev/mcp",
                        "about": "Sentry Acme",
                    },
                    "zoho_sprints": {
                        "transport": "stdio",
                        "command": "/bin/echo",
                        "args": ["zoho"],
                    },
                    "figma-local": {
                        "transport": "stdio",
                        "command": "/bin/echo",
                        "args": ["figma"],
                    },
                },
            },
        )
        config.save_global(global_cfg)
        project_cfg = deep_merge(
            DEFAULT_PROJECT,
            {
                "project": {"platforms": ["android"]},
                "privacy": {"allowed_providers": ["claude", "codex", "agy"]},
                "tickets": {"tool": "linear", "server": "linear", "key": "SB"},
                "git": {"account": "personal"},
            },
        )
        config.save_project(project_cfg, self.paths)
        # Start with catalog `linear` + `github-dev-home` managed in the project.
        linear_srv = mcp.lookup("linear", global_cfg)
        gh_srv = mcp.lookup("github-dev-home", global_cfg)
        assert linear_srv is not None and gh_srv is not None
        changes = mcp.plan(self.root, [linear_srv, gh_srv], [], ["claude", "codex", "agy"])
        mcp.apply(self.root, changes)

    def _run_cli(self, argv: list[str]) -> tuple[int, str]:
        buf = io.StringIO()
        old = os.getcwd()
        os.chdir(self.root)
        try:
            with (
                redirect_stdout(buf),
                mock.patch("sys.stdin.isatty", return_value=False),
            ):
                code = cli.main(argv)
        finally:
            os.chdir(old)
        return code, buf.getvalue()

    def test_family_grouping_and_service_resolution(self) -> None:
        self.assertEqual(connect.family_of("linear-acme"), "linear")
        self.assertEqual(connect.family_of("github-dev-home"), "github")
        self.assertEqual(connect.family_of("zoho_sprints"), "zoho")
        self.assertEqual(connect.family_of("figma-local"), "figma")
        self.assertEqual(connect.family_of("app-store-connect"), "app-store-connect")

        self.assertEqual(connect.resolve_service("claude", root=self.root), ("provider", "claude"))
        self.assertEqual(connect.resolve_service("github", root=self.root), ("github", "github"))
        self.assertEqual(
            connect.resolve_service("github-dev-home", root=self.root), ("github", "github")
        )
        self.assertEqual(connect.resolve_service("linear", root=self.root), ("service", "linear"))
        self.assertEqual(
            connect.resolve_service("linear-acme", root=self.root), ("service", "linear")
        )
        self.assertEqual(connect.resolve_service("zoho", root=self.root), ("service", "zoho"))
        self.assertEqual(connect.resolve_service("figma", root=self.root), ("service", "figma"))
        self.assertEqual(connect.resolve_service("jira", root=self.root), ("service", "atlassian"))
        self.assertIsNone(connect.resolve_service("not-a-service", root=self.root))

    def test_overview_and_dynamic_service_status(self) -> None:
        code, out = self._run_cli(["connect"])
        self.assertEqual(code, 0)
        self.assertIn("AI agents", out)
        self.assertIn("claude: personal", out)
        self.assertIn("GitHub", out)
        self.assertIn("github-dev-home", out)
        self.assertIn("linear:", out)
        self.assertIn("linear-acme", out)
        self.assertIn("sentry", out)

        code, out = self._run_cli(["linear"])
        self.assertEqual(code, 0)
        self.assertIn("linear-personal", out)
        self.assertIn("linear-acme", out)
        self.assertIn("tickets.server = linear", out)

        code, out = self._run_cli(["github"])
        self.assertEqual(code, 0)
        self.assertIn("dev-home", out)
        self.assertIn("dev-work", out)
        self.assertIn("github-dev-home", out)

        with self.assertRaises(SystemExit) as ctx:
            self._run_cli(["definitely-unknown-cmd"])
        self.assertEqual(ctx.exception.code, 2)

    def test_direct_linear_switch_updates_mcp_and_tickets_then_off(self) -> None:
        code, out = self._run_cli(["linear", "acme"])
        self.assertEqual(code, 0, out)
        self.assertIn("now uses linear-acme", out)
        self.assertIn("Updated tickets.server = linear-acme", out)
        self.assertIn("codex mcp login linear-acme", out)

        for cli_name in ("claude", "codex", "agy"):
            srvs = mcp.servers_in(self.root, cli_name)
            self.assertIn("linear-acme", srvs)
            self.assertNotIn("linear", srvs)
        proj = config.load_project(self.paths)
        self.assertEqual(proj["tickets"]["server"], "linear-acme")

        # Turn Linear off completely
        code, out = self._run_cli(["linear", "off"])
        self.assertEqual(code, 0, out)
        self.assertIn("Turned off linear", out)
        for cli_name in ("claude", "codex", "agy"):
            self.assertNotIn("linear-acme", mcp.servers_in(self.root, cli_name))
        proj = config.load_project(self.paths)
        self.assertEqual(proj["tickets"]["server"], "")

    def test_a_zoho_switch_updates_the_tickets_too(self) -> None:
        raw = config.load_project(self.paths)
        raw["tickets"] = {"tool": "zoho-sprints", "server": "", "key": "SB"}
        config.save_project(raw, self.paths)
        code, out = self._run_cli(["zoho", "on"])
        self.assertEqual(code, 0, out)
        self.assertIn("Updated tickets.server = zoho_sprints", out)
        self.assertEqual(config.load_project(self.paths)["tickets"]["server"], "zoho_sprints")
        for tool in connect.FAMILY_TRACKER_TOOL.values():
            self.assertIn(tool, tickets.TOOLS)

    def test_single_variant_on_off_and_github_paired_switch(self) -> None:
        code, out = self._run_cli(["sentry", "on"])
        self.assertEqual(code, 0, out)
        self.assertIn("now uses sentry", out)
        self.assertIn("sentry", mcp.servers_in(self.root, "claude"))

        code, out = self._run_cli(["sentry", "off"])
        self.assertEqual(code, 0, out)
        self.assertNotIn("sentry", mcp.servers_in(self.root, "claude"))

        # Switching GitHub to `studio` updates git identity AND swaps MCP to github-dev-work
        code, out = self._run_cli(["github", "studio"])
        self.assertEqual(code, 0, out)
        self.assertIn("work@studio.example", out)
        self.assertIn("now uses github-dev-work", out)
        self.assertEqual(accounts.effective_value(self.root, "user.email"), "work@studio.example")
        self.assertIn("github-dev-work", mcp.servers_in(self.root, "claude"))
        self.assertNotIn("github-dev-home", mcp.servers_in(self.root, "claude"))

        # With an open task, git commit identity stays unchanged while MCP can still switch
        h = flow.Harness.open(self.root)
        self.assertTrue(flow.start_task(h, "Demo", "Demo req", TaskType.FEATURE, Size.S).ok)
        code, out = self._run_cli(["github", "personal"])
        self.assertEqual(code, 0, out)
        self.assertIn("git commit identity was left unchanged", out)
        self.assertIn("now uses github-dev-home", out)
        self.assertEqual(accounts.effective_value(self.root, "user.email"), "work@studio.example")
        self.assertIn("github-dev-home", mcp.servers_in(self.root, "claude"))

    def test_interactive_service_add_switch_remove_and_connect_hub(self) -> None:
        # 1. Interactive `manage_service("linear")`: add `linear-work`, enable, then remove it
        answers = iter(
            [
                "3",  # Add a new linear connection
                "work",  # label -> linear-work
                "",  # default URL https://mcp.linear.app/mcp
                "Linear Work (me@corp.com)",  # description
                "y",  # Use linear-work in this project now?
                "5",  # Remove a saved linear connection
                "3",  # pick linear-work (3rd saved)
                "y",  # confirm removal
                "5",  # Done (options: Switch, Add, Test, Remove, Done -> 5)
            ]
        )
        said: list[str] = []
        p = Prompter(ask=lambda _: next(answers), say=said.append)
        rc = connect.manage_service("linear", p, self.root)
        self.assertEqual(rc, 0)
        joined = "\n".join(said)
        self.assertIn("Saved linear-work", joined)
        self.assertIn("now uses linear-work", joined)
        self.assertIn("Removed linear-work", joined)
        self.assertNotIn("linear-work", config.load_global().get("connections", {}))

        # 2. Interactive `manage_connect`: enter linear -> switch to personal -> Back -> Done
        hub_labels = iter(
            [
                "Connection: linear",
                "Switch / enable linear for this project",
                "linear-personal (Linear personal (personal@example.com))",
                "Back",
                "Done",
            ]
        )
        hub_said: list[str] = []
        p2 = Prompter(ask=lambda _: next(hub_labels), say=hub_said.append)
        rc2 = connect.manage_connect(p2, self.root)
        self.assertEqual(rc2, 0)
        self.assertIn("linear-personal", mcp.servers_in(self.root, "claude"))

    def test_a_secret_in_a_service_address_goes_to_the_store(self) -> None:
        store: dict[str, str] = {}
        address = "https://mcp.linear.app/mcp?api_key=abc123def456ghi789"
        answers = iter(["work", address, "", "n"])
        said: list[str] = []
        p = Prompter(ask=lambda _: next(answers), say=said.append)
        with (
            mock.patch.object(connect.credstore, "backend", return_value="keychain"),
            mock.patch.object(connect.credstore, "put", side_effect=store.__setitem__),
        ):
            connect._add_connection_flow("linear", p, self.root)
        self.assertEqual(store, {"linear-work/url": address})
        self.assertNotIn("abc123def456", str(config.load_global()) + "".join(said))

    def test_guard_policy_for_connect_and_dynamic_service_shortcuts(self) -> None:
        cfg = config.effective(config.load_global(), config.load_project(self.paths))
        lead = Policy(self.root, cfg, role="lead")
        sub = Policy(self.root, cfg, role="implementer")

        # Read-only status checks allowed for Lead
        self.assertEqual(lead.check_command("wh connect").verdict, Verdict.ALLOW)
        self.assertEqual(lead.check_command("wh connect linear").verdict, Verdict.ALLOW)
        self.assertEqual(lead.check_command("wh linear").verdict, Verdict.ALLOW)
        self.assertEqual(lead.check_command("wh github").verdict, Verdict.ALLOW)

        # Mutating switches require user approval
        self.assertEqual(lead.check_command("wh connect linear acme").verdict, Verdict.ASK)
        self.assertEqual(lead.check_command("wh linear acme").verdict, Verdict.ASK)
        self.assertEqual(lead.check_command("wh github studio").verdict, Verdict.ASK)
        self.assertEqual(lead.check_command("wh sentry off").verdict, Verdict.ASK)
        self.assertEqual(lead.check_command("wh connect claude acme --global").verdict, Verdict.ASK)

        # Subagents denied completely
        self.assertEqual(sub.check_command("wh connect").verdict, Verdict.DENY)
        self.assertEqual(sub.check_command("wh linear").verdict, Verdict.DENY)
