"""Managed blocks in agent files, guard hooks in each CLI, and the setup wizard."""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from pathlib import Path
from unittest import mock

from web_harness import config
from web_harness.paths import ProjectPaths
from web_harness.rules import generator
from web_harness.setup.prompts import Prompter
from web_harness.setup.wizard import setup_global, setup_project

from .helpers import TempHomeTestCase, git, make_repo


class BlockTests(TempHomeTestCase):
    def test_upsert_keeps_the_users_text_and_remove_takes_only_ours(self) -> None:
        path = self.tmp / "AGENTS.md"
        path.write_text("# My rules\n\nBe kind.\n", encoding="utf-8")
        self.assertFalse(generator.upsert_block(path, "first"))
        self.assertFalse(generator.upsert_block(path, "second"))
        text = path.read_text(encoding="utf-8")
        self.assertIn("Be kind.", text)
        self.assertEqual(text.count(generator.BEGIN), 1)
        self.assertIn("second", text)
        self.assertNotIn("first", text)
        self.assertTrue(generator.remove_block(path, delete_if_empty=True))
        self.assertEqual(path.read_text(encoding="utf-8"), "# My rules\n\nBe kind.\n")

    def test_created_file_is_deleted_when_empty(self) -> None:
        path = self.tmp / "NEW.md"
        self.assertTrue(generator.upsert_block(path, "ours"))
        generator.remove_block(path, delete_if_empty=True)
        self.assertFalse(path.exists())

    def test_sync_and_remove_project(self) -> None:
        root = make_repo(self.tmp / "app")
        (root / "CLAUDE.md").write_text("# Team notes\n", encoding="utf-8")
        cfg = {"lead": {"name": "Nour", "language": "Egyptian Arabic"}}
        changes = generator.sync_project(root, cfg)
        self.assertEqual(len(changes), 2)
        agents = (root / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("You are Nour, the Lead", agents)
        self.assertIn("Reply in Egyptian Arabic", agents)
        self.assertIn("@AGENTS.md", (root / "CLAUDE.md").read_text(encoding="utf-8"))
        self.assertEqual(git(root, "status", "--porcelain", "--", "AGENTS.md"), "")
        generator.sync_project(root, cfg)  # idempotent
        self.assertEqual((root / "AGENTS.md").read_text(encoding="utf-8"), agents)
        self.assertEqual(sorted(generator.remove_project(root)), ["AGENTS.md", "CLAUDE.md"])
        self.assertFalse((root / "AGENTS.md").exists(), "we created it, so it goes")
        self.assertEqual((root / "CLAUDE.md").read_text(encoding="utf-8"), "# Team notes\n")


class HookTests(TempHomeTestCase):
    def test_install_is_idempotent_and_keeps_other_hooks(self) -> None:
        home = self.tmp / "user"
        settings = home / ".claude" / "settings.json"
        settings.parent.mkdir(parents=True)
        mine = {"matcher": "Bash", "hooks": [{"type": "command", "command": "my-hook"}]}
        settings.write_text(json.dumps({"hooks": {"PreToolUse": [mine]}, "model": "x"}))
        generator.install_hook("claude", home)
        generator.install_hook("claude", home)
        data = json.loads(settings.read_text())
        self.assertEqual(len(data["hooks"]["PreToolUse"]), 2)
        self.assertEqual(data["hooks"]["PreToolUse"][0], mine)
        self.assertIn("web_harness guard claude", json.dumps(data["hooks"]))
        self.assertIn("Read(**/.env)", data["permissions"]["deny"])
        self.assertEqual(1, len(data["hooks"]["Stop"]))
        self.assertTrue(generator.hook_installed("claude", home))
        self.assertTrue(settings.with_name("settings.json.web-harness.bak").exists())
        self.assertTrue(generator.uninstall_hook("claude", home))
        data = json.loads(settings.read_text())
        self.assertEqual(data, {"hooks": {"PreToolUse": [mine]}, "model": "x"})
        self.assertFalse(generator.hook_installed("claude", home))

    def test_codex_and_agy_files(self) -> None:
        home = self.tmp / "user"
        for cli in ("codex", "agy"):
            path = generator.install_hook(cli, home)
            self.assertTrue(path.exists())
            self.assertTrue(generator.hook_installed(cli, home))
            self.assertNotIn("permissions", json.loads(path.read_text()))
            self.assertNotIn("Stop", path.read_text())
            self.assertTrue(generator.uninstall_hook(cli, home))
            self.assertFalse(generator.hook_installed(cli, home))

    def test_agy_hooks_use_its_global_file_and_a_group_of_their_own(self) -> None:
        home = self.tmp / "user"
        path = home / ".gemini" / "config" / "hooks.json"
        self.assertEqual(generator.hook_files(home)["agy"], path)
        theirs = {"my-linter": {"PostToolUse": [{"matcher": "*", "hooks": []}]}}
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(theirs), encoding="utf-8")
        generator.install_hook("agy", home)
        generator.install_hook("agy", home)
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(set(data), {"my-linter", generator.AGY_GROUP})
        group = data[generator.AGY_GROUP]
        self.assertTrue(group["enabled"])
        [entry] = group["PreToolUse"]
        self.assertEqual(entry["matcher"], "*")
        self.assertIn("web_harness guard agy", entry["hooks"][0]["command"])
        group["enabled"] = False
        path.write_text(json.dumps(data), encoding="utf-8")
        self.assertFalse(generator.hook_installed("agy", home), "a switched-off group is off")
        self.assertTrue(generator.uninstall_hook("agy", home))
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), theirs)
        self.assertFalse(generator.uninstall_hook("agy", home))

    def test_a_broken_settings_file_is_left_alone(self) -> None:
        home = self.tmp / "user"
        settings = home / ".claude" / "settings.json"
        settings.parent.mkdir(parents=True)
        settings.write_text("{ not json")
        with self.assertRaises(ValueError):
            generator.install_hook("claude", home)
        self.assertEqual(settings.read_text(), "{ not json")


def react_app(root: Path) -> None:
    package = {
        "name": "shop",
        "scripts": {"dev": "vite"},
        "dependencies": {"react": "^19.0.0", "react-dom": "^19.0.0"},
        "devDependencies": {"vite": "^8.0.0", "typescript": "^7.0.0"},
    }
    (root / "package.json").write_text(json.dumps(package), encoding="utf-8")
    (root / "tsconfig.json").write_text("{}\n", encoding="utf-8")


def scripted(answers: list[str]) -> tuple[Prompter, list[str]]:
    said: list[str] = []
    queue: Iterator[str] = iter(answers)
    return Prompter(ask=lambda _q: next(queue, ""), say=said.append), said


class WizardTests(TempHomeTestCase):
    def setUp(self) -> None:
        super().setUp()
        home = str(self.tmp / "user")
        self._env = mock.patch.dict(os.environ, {"HOME": home, "USERPROFILE": home})
        self._env.start()
        self._gh = mock.patch("web_harness.accounts.gh_logins", return_value=[])
        self._gh.start()
        self._found = mock.patch("web_harness.mcp.connections.discover", return_value=[])
        self._found.start()
        self._profiles = mock.patch("web_harness.providers.profiles.discover", return_value=[])
        self._profiles.start()

    def tearDown(self) -> None:
        self._profiles.stop()
        self._found.stop()
        self._gh.stop()
        self._env.stop()
        super().tearDown()

    def test_global_setup_with_answers(self) -> None:
        prompter, said = scripted(
            [
                "2",  # the whole team
                "claude, codex",  # allowed CLIs
                "1",  # lead: claude
                "Nour",
                "Egyptian Arabic with English technical terms",
                "claude",  # planner
                "claude, codex",  # implementer
                "codex",  # qa
                "",  # we pick the models
                "",  # tester: default
                "n",  # commit
                "n",  # push
                "n",  # no GitHub accounts
                "",  # debug log on
                "y",  # guard in claude
                "n",  # guard in codex
            ]
        )
        cfg = setup_global(prompter)
        self.assertEqual(cfg["models"]["claude"]["planner"]["M"], "opus", "we picked")
        self.assertEqual(cfg["allowed_models"]["claude"], ["haiku", "sonnet", "opus"])
        self.assertEqual(cfg["privacy"]["allowed_providers"], ["claude", "codex"])
        self.assertEqual(cfg["lead"]["name"], "Nour")
        self.assertEqual(cfg["roles"]["qa"]["providers"], ["codex"])
        self.assertFalse(cfg["git"]["allow_commit"])
        saved = config.load_global()
        self.assertEqual(saved["lead"]["language"], "Egyptian Arabic with English technical terms")
        self.assertTrue(generator.hook_installed("claude", self.tmp / "user"))
        self.assertFalse(generator.hook_installed("codex", self.tmp / "user"))
        self.assertTrue(any("/hooks" in line for line in said), "Codex needs a one-time trust")

    def test_global_setup_where_the_user_picks_the_models(self) -> None:
        prompter, said = scripted(
            [
                "2",  # the whole team
                "claude",  # allowed CLIs
                "",  # lead: claude
                "",  # name
                "",  # language
                "",  # planner
                "",  # implementer
                "",  # qa
                "2",  # I pick each model
                "2, 3",  # allowed: sonnet, opus
                "3",  # planner: opus
                "2",  # implementer: sonnet
                "1",  # qa: the CLI's default
                "",  # tester
                "n",  # commit
                "n",  # push
                "",  # no GitHub accounts (the default)
                "",  # debug log
                "n",  # guard in claude
            ]
        )
        cfg = setup_global(prompter)
        self.assertEqual(cfg["allowed_models"]["claude"], ["sonnet", "opus"])
        self.assertEqual(
            cfg["models"]["claude"]["planner"], {"S": "opus", "M": "opus", "L": "opus"}
        )
        self.assertEqual(cfg["models"]["claude"]["implementer"]["L"], "sonnet")
        self.assertEqual(cfg["models"]["claude"]["qa"]["M"], "")
        self.assertTrue(any("Allowed for the Lead to pick: sonnet, opus" in s for s in said))

    def test_the_guard_and_the_checks_without_the_team(self) -> None:
        prompter, _ = scripted(
            [
                "",  # the first answer offered on a new computer
                "codex",  # allowed CLIs
                "n",  # no GitHub accounts
                "",  # debug log
                "y",  # guard in codex
            ]
        )
        cfg = setup_global(prompter)
        self.assertEqual(cfg["team"], {"enabled": False})
        self.assertEqual(cfg["lead"]["provider"], "codex")
        self.assertEqual(config.warnings(cfg), [])
        self.assertTrue(generator.hook_installed("codex", self.tmp / "user"))

        cfg["models"]["codex"] = {"planner": {"S": "mine", "M": "", "L": ""}}
        config.save_global(cfg)
        again = setup_global(scripted(["", "codex"])[0])
        self.assertEqual(again["team"], {"enabled": False}, "the last answer is the default")
        self.assertEqual(again["models"]["codex"]["planner"]["S"], "mine", "your models stay")

        root = make_repo(self.tmp / "app")
        react_app(root)
        (root / "CLAUDE.md").write_text("# Mine\n", encoding="utf-8")
        generator.sync_project(root, {})  # from an older setup
        asked: list[str] = []
        said: list[str] = []

        def ask(question: str) -> str:
            asked.append(question)
            return ""

        cfg = setup_project(Prompter(ask=ask, say=said.append), root)
        self.assertEqual(cfg["team"], {"enabled": False})
        self.assertFalse((root / "AGENTS.md").exists())
        self.assertEqual((root / "CLAUDE.md").read_text(encoding="utf-8").strip(), "# Mine")
        heard = "\n".join([*asked, *said])
        for word in ("Add the Lead", "Graphify", "tickets", "test account", "Which backend"):
            self.assertNotIn(word, heard)
        self.assertIn("web-harness check", said[-1])

        merged = config.effective(config.load_global(), config.load_project(ProjectPaths(root)))
        self.assertEqual(generator.sync_project(root, merged), [], "it stays out")
        merged["team"]["enabled"] = True
        self.assertTrue(generator.sync_project(root, merged))
        self.assertTrue(generator.has_block(root))

    def test_a_project_can_choose_the_team_by_itself(self) -> None:
        config.save_global({**config.load_global(), "team": {"enabled": False}})
        root = make_repo(self.tmp / "app")
        react_app(root)
        prompter, _ = scripted(["2"])
        self.assertEqual(setup_project(prompter, root)["team"], {"enabled": True})
        self.assertTrue(generator.has_block(root))
        prompter, said = scripted([])
        self.assertEqual(setup_project(prompter, root)["team"], {"enabled": True})

    def test_project_setup_with_defaults(self) -> None:
        root = make_repo(self.tmp / "app")
        react_app(root)
        for locale in ("en", "ar"):
            strings = root / f"src/locales/{locale}.json"
            strings.parent.mkdir(parents=True, exist_ok=True)
            strings.write_text('{"title": "x"}\n', encoding="utf-8")
        prompter, said = scripted([])
        cfg = setup_project(prompter, root)
        self.assertEqual(cfg["project"]["platforms"], ["react"])
        self.assertEqual(cfg["locales"]["supported"], ["en", "ar"])
        paths = ProjectPaths(root)
        for path in (paths.config, paths.rules, paths.understanding, root / "AGENTS.md"):
            self.assertTrue(path.exists(), path)
        self.assertEqual(git(root, "status", "--porcelain", "--", ".web-harness"), "")
        self.assertTrue(any("doctor" in line for line in said))
        self.assertEqual(cfg["browser"]["smoke_launch"], False, "off unless the user says yes")
        Path(paths.config).unlink()

    def test_project_setup_shows_the_checks_and_asks_about_the_browser(self) -> None:
        root = make_repo(self.tmp / "app")
        react_app(root)
        for name in ("eslint.config.js", ".prettierrc", "vitest.config.ts"):
            (root / name).write_text("{}\n", encoding="utf-8")
        asked: list[str] = []
        said: list[str] = []

        def ask(question: str) -> str:
            asked.append(question)
            return "y" if "look for errors" in question else ""

        with mock.patch(
            "web_harness.platforms.browser.chrome.find", return_value="/usr/bin/chrome"
        ):
            cfg = setup_project(Prompter(ask=ask, say=said.append), root)
        self.assertTrue(cfg["browser"]["smoke_launch"])
        self.assertTrue(any("login page" in q for q in asked))
        self.assertTrue(
            any("own type checker, ESLint, Prettier, Vitest" in line for line in said), said
        )
        self.assertTrue(any(line.startswith("Browser tests open") for line in said), said)

    def test_project_setup_in_a_workspace_with_two_apps(self) -> None:
        root = make_repo(self.tmp / "workspace")
        (root / "package.json").write_text(
            '{"name": "all", "private": true, "workspaces": ["apps/*"]}', encoding="utf-8"
        )
        for name in ("admin", "shop"):
            (root / "apps" / name).mkdir(parents=True)
            react_app(root / "apps" / name)
        for locale in ("en", "ar"):
            strings = root / f"apps/shop/public/locales/{locale}/common.json"
            strings.parent.mkdir(parents=True)
            strings.write_text('{"title": "x"}\n', encoding="utf-8")

        said: list[str] = []

        def ask(question: str) -> str:
            return "2" if any("Which app should" in line for line in said[-3:]) else ""

        cfg = setup_project(Prompter(ask=ask, say=said.append), root)
        self.assertEqual(cfg["web"]["app"], "apps/shop")
        self.assertEqual(cfg["locales"]["supported"], ["en", "ar"])
        self.assertTrue(any("Translations found: ar, en." in line for line in said), said)

    def test_lead_rules_require_plain_chat_plan_without_raw_json(self) -> None:
        root = make_repo(self.tmp / "chat_rules")
        cfg = {"lead": {"name": "Lead", "language": "Egyptian Arabic"}}
        generator.sync_project(root, cfg)
        agents = (root / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("Reply in Egyptian Arabic", agents)
        self.assertIn("Never paste", agents)
        self.assertIn("raw JSON", agents)
        self.assertNotIn("as printed", agents)

    def test_custom_profile_dir_hooks(self) -> None:
        custom = self.tmp / "claude-work"
        installed = generator.install_hook("claude", config_dir=custom)
        self.assertEqual(installed, custom / "settings.json")
        self.assertTrue(generator.hook_installed("claude", config_dir=custom))
        self.assertTrue(generator.uninstall_hook("claude", config_dir=custom))
        self.assertFalse(generator.hook_installed("claude", config_dir=custom))

    def test_global_and_project_setup_with_provider_profiles(self) -> None:
        from web_harness.providers import profiles as provider_profiles

        work_dir = self.tmp / "user" / ".claude-profiles" / "work"
        discovered = [
            provider_profiles.Discovered(
                "claude",
                "work",
                str(work_dir),
                provider_profiles.AuthStatus(
                    "claude", True, email="work@co.com", method="claude.ai"
                ),
            ),
            provider_profiles.Discovered(
                "agy",
                "default",
                "",
                provider_profiles.AuthStatus(
                    "agy", True, email="me@gmail.com", method="Google OAuth"
                ),
            ),
        ]
        prompter, said = scripted(
            [
                "2",  # the whole team
                "claude, agy",  # allowed CLIs
                "1",  # lead: claude
                "Lead",
                "Egyptian Arabic",
                "claude",  # planner
                "agy",  # implementer
                "claude",  # qa
                "",  # recommended models
                "",  # tester
                "n",  # commit
                "n",  # push
                "n",  # no GitHub accounts
                "y",  # confirm & save detected accounts
                "y",  # keep claude work@co.com
                "work",  # short name for claude
                "y",  # keep agy me@gmail.com
                "personal",  # short name for agy
                "n",  # no additional profile
                "",  # debug log
                "y",  # guard in claude (installs in default + work_dir!)
                "n",  # guard in agy
            ]
        )
        with mock.patch.object(provider_profiles, "discover", return_value=discovered):
            global_cfg = setup_global(prompter)
        self.assertEqual(
            global_cfg["provider_profiles"]["claude"]["work"],
            {"dir": str(work_dir), "email": "work@co.com"},
        )
        self.assertEqual(
            global_cfg["provider_profiles"]["agy"]["personal"],
            {"email": "me@gmail.com"},
        )
        self.assertEqual(global_cfg["providers"]["claude"], "work")
        self.assertEqual(global_cfg["providers"]["agy"], "personal")
        self.assertTrue(generator.hook_installed("claude", config_dir=work_dir))

        # Project setup lets the user choose which global profile this project uses.
        root = make_repo(self.tmp / "app_profiles")
        react_app(root)
        with mock.patch.object(
            provider_profiles,
            "auth_status",
            return_value=provider_profiles.AuthStatus("claude", True, email="work@co.com"),
        ):
            proj_prompter, _ = scripted(
                [
                    "",  # the team, as in the global setup
                    "",  # architecture
                    "",  # backend
                    "",  # login page
                    "",  # smoke launch
                    "",  # allowed providers
                    "1",  # claude profile: work
                    "1",  # agy profile: personal
                ]
            )
            proj_cfg = setup_project(proj_prompter, root)
        self.assertEqual(proj_cfg["providers"], {"claude": "work", "agy": "personal"})
