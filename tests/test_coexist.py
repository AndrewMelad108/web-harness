"""Working next to other agent setups."""

from __future__ import annotations

from unittest import mock

from web_harness import coexist, doctor
from web_harness.cli import main
from web_harness.config.schema import DEFAULT_GLOBAL, DEFAULT_PROJECT, deep_merge
from web_harness.rules import generator

from .helpers import TempHomeTestCase, make_repo

THEIR_RULES = "<!-- BEGIN mobile-harness -->\nStart tasks with `mh task`.\n<!-- END -->\n"


class CoexistTests(TempHomeTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.root = make_repo(self.tmp / "app")

    def test_other_tools_and_settings_that_reach_our_agents(self) -> None:
        (self.root / ".cursor" / "rules").mkdir(parents=True)
        (self.root / ".github").mkdir()
        (self.root / ".github/copilot-instructions.md").write_text("x", encoding="utf-8")
        (self.root / ".claude").mkdir()
        (self.root / ".claude/settings.json").write_text('{"hooks": {}}', encoding="utf-8")
        (self.root / ".mcp.json").write_text("{}", encoding="utf-8")
        (self.root / "AGENTS.md").write_text("Set GIT_POLICY to never.\n", encoding="utf-8")
        found = coexist.detect(self.root)
        self.assertEqual([f.what for f in found.tools], ["Cursor", "GitHub Copilot"])
        self.assertEqual([f.path for f in found.settings], [".claude/settings.json", ".mcp.json"])
        self.assertEqual(found.harness_words, ["AGENTS.md"])
        self.assertIn("another agent harness", coexist.rules_note(found))

    def test_nothing_found(self) -> None:
        found = coexist.detect(self.root)
        self.assertTrue(found.empty())
        self.assertEqual(coexist.describe(found), [])
        self.assertEqual(coexist.rules_note(found), "")

    def test_our_own_block_is_not_another_harness(self) -> None:
        generator.sync_project(self.root, deep_merge(DEFAULT_GLOBAL, DEFAULT_PROJECT))
        self.assertEqual(coexist.detect(self.root).harness_words, [])

    def test_the_lead_block_says_which_workflow_to_follow(self) -> None:
        (self.root / "AGENTS.md").write_text(THEIR_RULES, encoding="utf-8")
        [line] = doctor.coexistence_checks(self.root)
        self.assertIsNone(line.ok)
        generator.sync_project(self.root, deep_merge(DEFAULT_GLOBAL, DEFAULT_PROJECT))
        text = (self.root / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn(THEIR_RULES, text, "their text stays")
        self.assertIn("only through `web-harness`", text.split(generator.BEGIN)[1])

    def test_role_prompts_ignore_other_workflows(self) -> None:
        for name in ("planner", "implementer", "qa"):
            self.assertIn(
                "Their code rules still apply", " ".join(generator.template(name).split())
            )

    def test_status_command(self) -> None:
        (self.root / "AGENTS.md").write_text(THEIR_RULES, encoding="utf-8")
        with (
            mock.patch("web_harness.cli.find_project_root", return_value=self.root),
            mock.patch("builtins.print") as printed,
        ):
            self.assertEqual(main(["coexist"]), 0)
        self.assertIn("another agent harness", str(printed.call_args_list))


if __name__ == "__main__":
    import unittest

    unittest.main()
