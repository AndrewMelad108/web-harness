"""The last look when Claude Code says it is done (checks.on_stop)."""

from __future__ import annotations

import json
import os
from unittest import mock

from web_harness import config
from web_harness.config.schema import DEFAULT_PROJECT, deep_merge
from web_harness.core import flow
from web_harness.core.tasks import TaskStore
from web_harness.guard.hook import run_hook
from web_harness.paths import ProjectPaths

from .helpers import TempHomeTestCase, git, make_repo


class StopCheckTests(TempHomeTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.root = make_repo(self.tmp / "app")
        (self.root / "a.ts").write_text("export const a = 1;\n", encoding="utf-8")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "init")
        self.paths = ProjectPaths(self.root).ensure()
        (self.root / ".git/info/exclude").write_text("/.web-harness/\n", encoding="utf-8")
        self.turn(True)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("WEB_HARNESS_ROLE")}

    def turn(self, on: bool) -> None:
        config.save_project(deep_merge(DEFAULT_PROJECT, {"checks": {"on_stop": on}}), self.paths)

    def stop(self, env: dict[str, str] | None = None, **event: object) -> str:
        event = {"cwd": str(self.root), "hook_event_name": "Stop", **event}
        code, out, err = run_hook("claude", json.dumps(event), {**self.env, **(env or {})})
        self.assertEqual((0, ""), (code, err))
        return out

    def break_it(self, name: str = "a.ts") -> None:
        (self.root / name).write_text("eval(input);\n", encoding="utf-8")

    def test_a_critical_finding_goes_back_once(self) -> None:
        self.assertEqual("", self.stop())
        self.break_it()
        answer = json.loads(self.stop())
        self.assertEqual("block", answer["decision"])
        self.assertIn("a.ts:1: Text is run as code.", answer["reason"])
        self.assertEqual("", self.stop(), "the user may have accepted it")
        self.break_it("b.ts")
        reason = json.loads(self.stop())["reason"]
        self.assertIn("b.ts:1", reason)
        self.assertNotIn("a.ts:1", reason)

    def test_when_it_stays_quiet(self) -> None:
        self.break_it()
        self.assertEqual("", self.stop(stop_hook_active=True))
        self.assertEqual("", self.stop({"WEB_HARNESS_ROLE": "implementer"}))
        with mock.patch.object(TaskStore, "active", return_value=object()):
            self.assertEqual("", self.stop())
        with mock.patch.object(flow, "all_findings", side_effect=RuntimeError("broken")):
            self.assertEqual("", self.stop())
        self.turn(False)
        self.assertEqual("", self.stop())
        self.turn(True)
        self.assertIn("block", self.stop())

    def test_it_is_off_until_you_turn_it_on(self) -> None:
        self.assertIs(False, DEFAULT_PROJECT["checks"]["on_stop"])
