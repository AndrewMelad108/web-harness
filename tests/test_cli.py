"""The command line, run in-process."""

from __future__ import annotations

import io
import json
import os
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from web_harness import cli, config
from web_harness.config.schema import DEFAULT_PROJECT, deep_merge
from web_harness.paths import ProjectPaths
from web_harness.platforms import strength
from web_harness.platforms.results import SmokeResult

from .helpers import TempHomeTestCase, git, make_repo


class CliTests(TempHomeTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.root = make_repo(self.tmp / "app")
        (self.root / "README.md").write_text("# App\n", encoding="utf-8")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "init")
        self._old_cwd = os.getcwd()
        os.chdir(self.root)

    def tearDown(self) -> None:
        os.chdir(self._old_cwd)
        super().tearDown()

    def set_up_project(self) -> ProjectPaths:
        paths = ProjectPaths(self.root).ensure()
        config.save_project(deep_merge(DEFAULT_PROJECT, {}), paths)
        return paths

    def run_cli(self, *argv: str, stdin: str = "") -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with (
            mock.patch("sys.stdin", io.StringIO(stdin)),
            redirect_stdout(out),
            redirect_stderr(err),
        ):
            try:
                code = cli.main(list(argv))
            except SystemExit as exc:  # argparse exits for --version and usage errors
                code = int(exc.code or 0)
        return code, out.getvalue(), err.getvalue()

    def test_version_and_help(self) -> None:
        code, out, _ = self.run_cli("--version")
        self.assertEqual(code, 0)
        self.assertIn("web-harness", out)
        code, out, _ = self.run_cli()
        self.assertEqual(code, 0)
        self.assertIn("task", out)

    def test_task_commands_need_setup(self) -> None:
        code, out, _ = self.run_cli("task", "status")
        self.assertEqual(code, 1)
        self.assertIn("web-harness setup project", out)

    def test_task_lifecycle_without_agents(self) -> None:
        paths = self.set_up_project()
        code, out, _ = self.run_cli(
            "task", "new", "Fix typo", "--size", "S", "--request", "-", stdin="Fix the README typo"
        )
        self.assertEqual(code, 0, out)
        self.assertIn("Started task 001-fix-typo", out)
        self.assertIn("task run --background", self.run_cli("task", "status")[1])
        self.assertEqual(self.run_cli("task", "show", "request")[1].strip(), "Fix the README typo")
        code, out, _ = self.run_cli("task", "new", "Another")
        self.assertEqual(code, 1)
        self.assertIn("still created", out)
        code, out, _ = self.run_cli("task", "approve")
        self.assertEqual(code, 1)
        self.assertEqual(self.run_cli("task", "cancel")[0], 0)
        self.assertIn("001-fix-typo", self.run_cli("task", "history")[1])
        self.assertTrue(paths.history.exists())
        code, out, _ = self.run_cli("task", "status", "--json")
        self.assertEqual(json.loads(out)["message"], "No active task.")

    def test_models_and_a_task_model(self) -> None:
        self.set_up_project()
        code, out, _ = self.run_cli(
            "config", "set", "allowed_models.claude", '["sonnet", "opus"]', "--scope", "project"
        )
        self.assertEqual(code, 0, out)
        code, out, _ = self.run_cli("models")
        self.assertEqual(code, 0, out)
        self.assertIn("Allowed for the Lead to pick: sonnet, opus", out)
        self.assertIn("Offered: the aliases haiku, sonnet, opus, fable", out)
        self.assertIn("config set allowed_models.<provider>", out)
        self.run_cli("task", "new", "Fix typo", "--size", "S")
        code, out, _ = self.run_cli("task", "model", "implementer", "opus", "--reason", "hard")
        self.assertEqual(code, 0, out)
        self.assertIn("claude opus", out)
        code, out, _ = self.run_cli("task", "model", "qa", "haiku", "--reason", "fast")
        self.assertEqual(code, 1)
        self.assertIn("--user-choice", out)
        code, out, _ = self.run_cli("task", "include-edits")
        self.assertEqual(code, 1)
        self.assertIn("stops before the next step", out)

    def test_approve_needs_a_person(self) -> None:
        self.set_up_project()
        code, out, _ = self.run_cli("approve")
        self.assertEqual(code, 1)
        self.assertIn("own terminal", out)

    def test_setup_needs_a_terminal(self) -> None:
        code, out, _ = self.run_cli("setup", "project")
        self.assertEqual(code, 1)
        self.assertIn("own terminal", out)

    def test_guard_entry_point(self) -> None:
        self.set_up_project()
        event = {
            "cwd": str(self.root),
            "tool_name": "Read",
            "tool_input": {"file_path": ".env.local"},
        }
        code, out, _ = self.run_cli("guard", "claude", stdin=json.dumps(event))
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_config_set_get_and_validation(self) -> None:
        self.set_up_project()
        code, out, _ = self.run_cli("config", "set", "budget.S", "1234", "--scope", "project")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.run_cli("config", "get", "budget.S")[1].strip(), "1234")
        code, out, _ = self.run_cli("config", "set", "budget.S", "-5", "--scope", "project")
        self.assertEqual(code, 1)
        self.assertIn("Not saved", out)
        code, out, _ = self.run_cli("config", "get", "nothing.here")
        self.assertEqual(code, 1)
        code, out, _ = self.run_cli("config", "set", "git.allow_push", "true")
        self.assertEqual(code, 0, out)
        self.assertTrue(config.load_global()["git"]["allow_push"])
        self.assertIn("[git]", self.run_cli("config", "show", "--scope", "global")[1])

    def test_the_team_goes_off_and_on_with_one_setting(self) -> None:
        self.set_up_project()
        agents = self.root / "AGENTS.md"
        self.run_cli("rules", "sync")
        self.assertTrue(agents.exists())
        turn = ("config", "set", "team.enabled")
        code, out, _ = self.run_cli(*turn, "false", "--scope", "project")
        self.assertEqual(code, 0, out)
        self.assertIn("taken out", out)
        self.assertFalse(agents.exists())
        self.assertIn("The team is off here", self.run_cli("rules", "sync")[1])
        self.assertFalse(agents.exists())
        self.run_cli(*turn, "true", "--scope", "project")
        self.assertTrue(agents.exists())
        code, out, _ = self.run_cli(*turn, "maybe", "--scope", "project")
        self.assertEqual(code, 1)
        self.assertIn("team.enabled must be true or false", out)

    def test_doctor_without_the_team(self) -> None:
        from web_harness import doctor
        from web_harness.rules import generator

        paths = self.set_up_project()

        def lines() -> dict[str, bool | None]:
            return {line.name: line.ok for line in doctor.project_checks(self.root)}

        self.assertIs(lines()["Lead instructions"], False)
        config.save_project({**config.load_project(paths), "team": {"enabled": False}}, paths)
        found = lines()
        self.assertIs(found["team"], True)
        for name in ("Lead instructions", "code map"):
            self.assertNotIn(name, found)
        generator.sync_project(self.root, {})  # left over from before
        self.assertIs(lines()["Lead instructions"], False)

    def test_rules_add(self) -> None:
        paths = self.set_up_project()
        code, out, _ = self.run_cli("rules", "add", "Use Zod for form checks.")
        self.assertEqual(code, 0, out)
        self.assertIn("- Use Zod for form checks.", paths.rules.read_text())
        self.assertIn("already saved", self.run_cli("rules", "add", "Use Zod for  form checks.")[1])

    def test_check_opens_the_app_only_when_you_turned_it_on(self) -> None:
        paths = self.set_up_project()
        (self.root / "notes.txt").write_text("hello\n", encoding="utf-8")
        blank = SmokeResult("FAIL", "Smoke launch: blank page.")
        with mock.patch("web_harness.core.flow.smoke_launch", return_value=blank) as smoke:
            self.assertEqual(self.run_cli("check")[0], 0)
            smoke.assert_not_called()
            on = {"browser": {"smoke_launch": True}}
            config.save_project(deep_merge(DEFAULT_PROJECT, on), paths)
            code, out, _ = self.run_cli("check")
        self.assertEqual(code, 1)
        self.assertIn("blank page", out)

    def test_check_reads_a_whole_branch_for_a_pull_request(self) -> None:
        git(self.root, "checkout", "-q", "-b", "work")
        (self.root / "a, b.ts").write_text("eval(x);\n", encoding="utf-8")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "work")
        self.assertEqual(0, self.run_cli("check", "--detectors-only")[0])
        arguments = ("check", "--detectors-only", "--base", "main", "--format", "github")
        code, out, _ = self.run_cli(*arguments)
        self.assertEqual(1, code)
        self.assertIn(
            "::error file=a%2C b.ts,line=1,title=web-harness web-security::Text is run as code.%0A",
            out,
        )
        code, out, _ = self.run_cli("check", "--base", "nothing")
        self.assertEqual(1, code)
        self.assertIn("fetch-depth: 0", out)

    def test_check_measures_the_tests_when_asked(self) -> None:
        self.set_up_project()
        (self.root / "notes.txt").write_text("hello\n", encoding="utf-8")
        found = strength.Strength("PASS", caught=4)
        with mock.patch.object(strength, "measure", return_value=found) as measure:
            self.assertEqual(self.run_cli("check")[0], 0)
            measure.assert_not_called()
            code, out, _ = self.run_cli("check", "--mutation")
        self.assertEqual(code, 0, out)
        self.assertIn("the tests noticed 4 of 4 deliberate mistakes", out)

    def test_detect_check_and_debug_report(self) -> None:
        self.set_up_project()
        code, out, _ = self.run_cli("detect")
        self.assertEqual(code, 1)
        self.assertIn("No web platform", out)
        manifest = self.root / "package.json"
        manifest.write_text('{"dependencies": {"expo": "58"}}', encoding="utf-8")
        code, out, _ = self.run_cli("detect")
        self.assertEqual(code, 0, "a phone app is a known kind of project")
        self.assertIn("a phone app (Expo)", out)
        manifest.unlink()
        (self.root / "tool.go").write_text("package main\n", encoding="utf-8")
        self.assertIn("Not built or tested: 1 Go file(s)", self.run_cli("check")[1])
        (self.root / "tool.go").unlink()
        (self.root / "notes.txt").write_text("hello\n", encoding="utf-8")
        code, out, _ = self.run_cli("check", "--detectors-only")
        self.assertEqual(code, 0, out)
        self.assertIn("1 changed file(s)", out)
        code, out, _ = self.run_cli("debug", "report")
        self.assertEqual(code, 0, out)
        [report] = list((self.root / ".web-harness").glob("debug-report-*.zip"))
        with zipfile.ZipFile(report) as bundle:
            self.assertIn("summary.json", bundle.namelist())

    def test_unexpected_errors_are_short(self) -> None:
        self.set_up_project()
        with mock.patch("web_harness.core.flow.status", side_effect=RuntimeError("kaboom")):
            code, out, _ = self.run_cli("task", "status")
        self.assertEqual(code, 1)
        self.assertIn("kaboom", out)
        self.assertIn("debug report", out)
        self.assertNotIn("Traceback", out)
        log = "".join(p.read_text() for p in (self.root / ".web-harness/debug").glob("*.jsonl"))
        self.assertIn("kaboom", log)


class ScanDoctorTests(TempHomeTestCase):
    def test_scan_and_doctor_on_a_small_react_project(self) -> None:
        from web_harness import doctor
        from web_harness.scan import scan

        root = make_repo(self.tmp / "app")
        (root / "package.json").write_text(
            '{"name": "shop", "dependencies": {"react": "^19.0.0", "react-dom": "^19.0.0"}, '
            '"devDependencies": {"vite": "^8.0.0", "typescript": "^7.0.0"}}\n',
            encoding="utf-8",
        )
        (root / "tsconfig.json").write_text("{}\n", encoding="utf-8")
        source = root / "src/pages/Home.tsx"
        source.parent.mkdir(parents=True)
        source.write_text("export const Home = () => <main />;\n", encoding="utf-8")
        text = scan(root)
        self.assertIn("react", text.lower())
        self.assertTrue((root / ".web-harness/understanding.md").exists())
        lines = doctor.project_checks(root)
        self.assertTrue(lines)
        self.assertTrue(all(line.render() for line in lines))
        names = " ".join(line.name for line in lines)
        self.assertIn("setup", names.lower())


class PathHelpersTests(TempHomeTestCase):
    def test_text_arg(self) -> None:
        with mock.patch("sys.stdin", io.StringIO("from stdin")):
            self.assertEqual(cli._text_arg("-"), "from stdin")
        self.assertEqual(cli._text_arg("plain"), "plain")
        self.assertIsInstance(Path(self.tmp), Path)
