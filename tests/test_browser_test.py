"""Agent browser tests: the browser session, the guard, the evidence check and the flow."""

from __future__ import annotations

import io
import json
import os
import time
from collections.abc import Iterator
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import mock

from web_harness import cli
from web_harness.config.schema import DEFAULT_GLOBAL, DEFAULT_PROJECT, deep_merge, validate
from web_harness.core import browser_session, evidence, flow
from web_harness.core.locks import LockBusy
from web_harness.core.tasks import Limits, Size, State, TaskError, TaskType, check_transition
from web_harness.doctor import browser_test_checks
from web_harness.guard.hook import run_hook
from web_harness.guard.policy import Policy, Verdict
from web_harness.platforms.browser import e2e, stage
from web_harness.platforms.results import BrowserTarget, Crash
from web_harness.providers.base import AgentResult
from web_harness.providers.claude import ClaudeProvider
from web_harness.providers.errors import ErrorKind
from web_harness.providers.fallback import Health, candidates
from web_harness.providers.runner import model_for
from web_harness.providers.schemas import TESTER, validate_json

from .helpers import TempHomeTestCase, git, make_repo
from .test_flow import PLAN, QA_PASS, FlowTestCase, edit

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 64
JPEG = b"\xff\xd8\xff\xe0" + b"\0" * 64
MP4 = b"\0\0\0\x18ftypmp42" + b"\0" * 64
WEBM = b"\x1a\x45\xdf\xa3" + b"\0" * 64
PW = "mcp__playwright__"
PLAYWRIGHT = {"mcpServers": {"playwright": {"command": "npx", "args": ["@playwright/mcp"]}}}
URL = "http://localhost:5173"
ENDPOINT = "http://127.0.0.1:9377"
TASK = "007-dark-mode"


def answer(files: list[str], status: str = "passed", **check: Any) -> dict[str, Any]:
    return {
        "status": status,
        "summary": "Tried it in the browser.",
        "checks": [
            {
                "ac": None,
                "what": "The settings screen shows the switch",
                "result": "passed",
                "evidence": files,
                "note": "The switch is on the screen",
                **check,
            }
        ],
        "issues": [],
        "created": [],
        "could_not": [],
        "tests": [],
    }


class SessionTests(TempHomeTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.root = make_repo(self.tmp / "app")
        self.folder = self.root / ".web-harness" / "runs" / TASK / "tester-1" / "evidence"

    def start(self, minutes: float = 5) -> browser_session.BrowserSession:
        return browser_session.start(
            self.root,
            TASK,
            minutes=minutes,
            browser="Chrome 143, desktop 1280x800",
            viewport="desktop",
            why="asked",
            evidence=self.folder,
            endpoint=ENDPOINT,
            url=URL,
            origins=browser_session.app_origins(URL, ["https://login.example.com/x"]),
        )

    def test_a_session_covers_only_its_tester(self) -> None:
        self.assertIsNone(browser_session.current(self.root))
        session = self.start()
        self.assertEqual(session.minutes_left(now=session.until - 300), 5)
        self.assertEqual(session.minutes_left(now=session.until - 241), 5)
        self.assertEqual(session.minutes_left(now=session.until - 30), 1)
        self.assertEqual(session.minutes_left(now=session.until), 0)
        self.assertEqual(session.minutes_left(now=session.until + 60), 0)
        self.assertEqual(browser_session.for_agent(self.root, "tester", TASK), session)
        self.assertIsNone(browser_session.for_agent(self.root, "tester", "008-other"))
        self.assertIsNone(browser_session.for_agent(self.root, "qa", TASK))
        self.assertIsNone(browser_session.for_agent(self.root, "lead", TASK))
        self.assertIsNone(browser_session.for_agent(self.root, "tester", None))
        self.assertIsNone(browser_session.current(self.root, now=time.time() + 600), "expired")
        browser_session.end(self.root)
        self.assertIsNone(browser_session.current(self.root))

    def test_a_changed_or_broken_file_grants_nothing(self) -> None:
        self.start()
        path = browser_session.path(self.root)
        data = json.loads(path.read_text(encoding="utf-8"))
        for change in ({"role": "implementer"}, {"evidence": "runs/evidence"}, {"until": "x"}):
            path.write_text(json.dumps({**data, **change}), encoding="utf-8")
            self.assertIsNone(browser_session.current(self.root), change)
        path.write_text("{", encoding="utf-8")
        self.assertIsNone(browser_session.current(self.root))

    def test_which_sites_it_may_open(self) -> None:
        self.assertEqual(
            self.start().origins,
            (URL, "http://127.0.0.1:5173", "https://login.example.com"),
        )
        self.assertEqual(browser_session.origin("HTTP://LocalHost:80/a?b"), "http://localhost:80")
        for bad in ("file:///etc/passwd", "javascript:alert(1)", "http://a@b.com/", "localhost"):
            self.assertEqual(browser_session.origin(bad), "", bad)

    def test_inside(self) -> None:
        folder = str(self.folder)
        self.assertTrue(browser_session.inside(str(self.folder / "home.png"), folder))
        self.assertTrue(browser_session.inside(str(self.folder / "a" / "b.mp4"), folder))
        self.assertFalse(browser_session.inside(folder, folder))
        self.assertFalse(browser_session.inside(str(self.folder / ".." / "x.png"), folder))
        self.assertFalse(browser_session.inside("home.png", folder), "relative paths never are")
        self.assertFalse(browser_session.inside(str(self.root / "x.png"), folder))


class GuardTests(SessionTests):
    def policy(self, role: str = "tester", task: str | None = TASK) -> Policy:
        return Policy(self.root, {}, role, task)

    def mcp(self, tool: str, role: str = "tester", task: str | None = TASK, **args: Any) -> Any:
        return self.policy(role, task).check_mcp(PW + tool, args)

    def test_the_tester_clicks_only_while_its_test_runs(self) -> None:
        denied = self.mcp("browser_click", ref="e3")
        self.assertEqual(denied.verdict, Verdict.DENY)
        self.assertIn("the browser test is over, or it never started", denied.reason)
        self.start()
        for tool in ("click", "snapshot", "type", "press_key", "navigate_back", "resize"):
            self.assertEqual(self.mcp(f"browser_{tool}").verdict, Verdict.ALLOW, tool)
        self.assertEqual(self.mcp("browser_click", task="008-other").verdict, Verdict.DENY)
        self.assertEqual(self.mcp("browser_click", role="qa").verdict, Verdict.DENY)
        self.assertEqual(self.mcp("browser_click", role="lead").verdict, Verdict.ASK)
        self.assertEqual(self.mcp("browser_click", role="implementer").verdict, Verdict.ASK)
        browser_session.end(self.root)
        self.assertEqual(self.mcp("browser_click").verdict, Verdict.DENY)

    def test_only_the_app_itself_is_opened(self) -> None:
        self.start()
        for url in (
            URL,
            URL + "/settings?a=1",
            "http://127.0.0.1:5173/",
            "https://login.example.com/in",
        ):
            self.assertEqual(self.mcp("browser_navigate", url=url).verdict, Verdict.ALLOW, url)
        for url in (
            "https://example.com",
            "http://localhost:3000",
            "file:///etc/passwd",
            "http://localhost:5173@evil.example",
            "settings",
        ):
            refused = self.mcp("browser_navigate", url=url)
            self.assertEqual(refused.verdict, Verdict.DENY, url)
            self.assertIn("not the app under test", refused.reason)
        tab = self.mcp("browser_tabs", action="new", url="https://example.com")
        self.assertEqual(tab.verdict, Verdict.DENY)

    def test_files_go_to_the_evidence_folder(self) -> None:
        self.start()
        inside = str(self.folder / "settings.png")
        self.assertEqual(
            self.mcp("browser_take_screenshot", filename=inside).verdict, Verdict.ALLOW
        )
        for value in (str(self.root / "app.png"), "settings.png", str(Path.home() / ".zshrc")):
            refused = self.mcp("browser_take_screenshot", filename=value)
            self.assertEqual(refused.verdict, Verdict.DENY, value)
            self.assertIn("outside the browser test's evidence folder", refused.reason)
        upload = self.mcp("browser_file_upload", paths=[inside, str(self.root / ".env")])
        self.assertEqual(upload.verdict, Verdict.DENY)
        lead = self.mcp("browser_take_screenshot", role="lead", filename="app.png")
        self.assertEqual(lead.verdict, Verdict.ASK, "outside a test, the user decides")

    def test_scripts_and_request_bodies_are_refused_in_a_test(self) -> None:
        self.start()
        for tool in ("evaluate", "run_code_unsafe", "network_request"):
            self.assertEqual(self.mcp(f"browser_{tool}").verdict, Verdict.DENY, tool)
            self.assertEqual(self.mcp(f"browser_{tool}", role="lead").verdict, Verdict.ASK, tool)

    def test_nothing_looks_at_the_page_while_a_password_is_typed(self) -> None:
        self.start()
        with browser_session.login_running(self.root):
            waiting = self.mcp("browser_snapshot")
            self.assertEqual(waiting.verdict, Verdict.DENY)
            self.assertIn("logging in", waiting.reason)
        self.assertEqual(self.mcp("browser_snapshot").verdict, Verdict.ALLOW)

    def test_asking_for_a_browser_test_needs_the_user(self) -> None:
        lead = self.policy("lead", None)
        for command, expected in (
            ("web-harness task browser-test --note -", Verdict.ASK),
            ("web-harness task browser-test --stop", Verdict.ALLOW),
            ("web-harness task show browser", Verdict.ALLOW),
        ):
            self.assertEqual(lead.check_command(command).verdict, expected, command)
        tester = self.policy().check_command("web-harness task browser-test")
        self.assertEqual(tester.verdict, Verdict.DENY)

    def test_the_hook_lets_the_tester_through_in_every_cli(self) -> None:
        self.start()
        env = {**os.environ, "WEB_HARNESS_ROLE": "tester", "WEB_HARNESS_TASK": TASK}
        claude = {
            "cwd": str(self.root),
            "tool_name": PW + "browser_click",
            "tool_input": {"ref": "e2"},
        }
        self.assertEqual(run_hook("claude", json.dumps(claude), env), (0, "", ""))
        self.assertEqual(run_hook("codex", json.dumps(claude), env)[0], 0)
        agy = {
            "cwd": str(self.root),
            "toolCall": {
                "name": "call_mcp_tool",
                "args": {
                    "ServerName": "playwright",
                    "ToolName": "browser_take_screenshot",
                    "Arguments": json.dumps({"filename": str(self.root / "x.png")}),
                },
            },
        }
        self.assertEqual(json.loads(run_hook("agy", json.dumps(agy), env)[1])["decision"], "deny")
        other = {**env, "WEB_HARNESS_TASK": "008-other"}
        self.assertEqual(run_hook("codex", json.dumps(claude), other)[0], 2)


class EvidenceTests(TempHomeTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.root = make_repo(self.tmp / "app")
        self.folder = self.root / ".web-harness" / "runs" / TASK / "tester-1" / "evidence"
        self.folder.mkdir(parents=True)
        self.keep = self.root / ".web-harness" / "tasks" / "active" / TASK / "evidence"
        self.started = time.time()

    def write(self, name: str, data: bytes, folder: Path | None = None) -> str:
        path = (folder or self.folder) / name
        path.write_bytes(data)
        return str(path)

    def test_kinds(self) -> None:
        self.assertEqual(evidence.kind_of(Path(self.write("a.png", PNG))), "screenshot")
        self.assertEqual(evidence.kind_of(Path(self.write("a.jpg", JPEG))), "screenshot")
        self.assertEqual(evidence.kind_of(Path(self.write("a.mp4", MP4))), "video")
        self.assertEqual(evidence.kind_of(Path(self.write("a.webm", WEBM))), "video")
        self.assertIsNone(evidence.kind_of(Path(self.write("a.txt", b"hello, I am a png"))))
        self.assertIsNone(evidence.kind_of(self.folder / "missing.png"))

    def test_only_real_new_files_in_the_folder_are_kept(self) -> None:
        good = self.write("settings.png", PNG)
        clip = self.write("flow.mp4", MP4)
        fake = self.write("fake.png", b"not an image")
        old = self.write("old.png", PNG)
        os.utime(old, (self.started - 600, self.started - 600))
        outside = self.write("outside.png", PNG, self.root)
        self.write("relative.jpg", JPEG)
        named = [good, clip, fake, old, outside, "relative.jpg", good, str(self.folder / "no.png")]
        link = self.folder / "link.png"
        try:
            link.symlink_to(outside)
            named.append(str(link))
        except (OSError, NotImplementedError):
            link = None
        kept, rejected = evidence.collect(
            named, self.folder, self.keep, self.root, "browser-1", self.started
        )
        prefix = ".web-harness/tasks/active/007-dark-mode/evidence/browser-1"
        self.assertEqual(
            kept,
            {
                good: f"{prefix}-01-settings.png",
                clip: f"{prefix}-02-flow.mp4",
                "relative.jpg": f"{prefix}-03-relative.jpg",
            },
        )
        self.assertTrue((self.root / kept[good]).exists())
        self.assertFalse(Path(good).exists(), "moved, not copied")
        reasons = "\n".join(rejected)
        self.assertIn(f"{fake}: not a PNG, JPEG, MP4, MOV or WebM file", reasons)
        self.assertIn(f"{old}: older than this browser test", reasons)
        self.assertIn(f"{outside}: not in the evidence folder", reasons)
        self.assertIn("no.png: not found", reasons)
        if link is not None:
            self.assertIn(f"{link}: a link, not a file", reasons)

    def test_judge(self) -> None:
        kept = {"/e/a.png": "kept/a.png"}
        passed = answer(["/e/a.png"])
        self.assertEqual(evidence.judge(passed, [], kept, []), ("PASS", []))
        status, reasons = evidence.judge(answer(["/e/b.png"]), [], kept, [])
        self.assertEqual(status, "PARTIAL")
        self.assertIn("No screenshot or video shows: The settings screen shows the switch", reasons)
        status, reasons = evidence.judge(passed, [1, 2], kept, [])
        self.assertEqual(
            (status, reasons),
            ("PARTIAL", ["AC1 was not shown in the browser.", "AC2 was not shown in the browser."]),
        )
        self.assertEqual(evidence.judge(answer(["/e/a.png"], ac=1), [1], kept, [])[0], "PASS")
        failed = answer(["/e/a.png"], result="failed")
        self.assertEqual(
            evidence.judge(failed, [], kept, []),
            ("FAIL", ["Failed: The settings screen shows the switch"]),
        )
        issue = {
            **passed,
            "issues": [
                {"severity": "major", "problem": "Text is cut", "steps": "x", "evidence": []}
            ],
        }
        self.assertEqual(
            evidence.judge(issue, [], kept, []), ("FAIL", ["Major issue: Text is cut"])
        )
        minor = {**passed, "issues": [{**issue["issues"][0], "severity": "minor"}]}
        self.assertEqual(evidence.judge(minor, [], kept, [])[0], "PASS")
        crashed = evidence.judge(passed, [], kept, ["uncaught error: boom at main.ts:3"])
        self.assertEqual(crashed[0], "FAIL")
        unchecked = answer(["/e/a.png"], result="could_not_check")
        self.assertEqual(
            evidence.judge(unchecked, [], kept, [])[1],
            ["Could not check: The settings screen shows the switch"],
        )
        nothing = {**passed, "checks": []}
        self.assertEqual(
            evidence.judge(nothing, [], kept, []), ("PARTIAL", ["It checked nothing."])
        )
        could_not = {**passed, "status": "could_not_run", "could_not": ["The page never loaded"]}
        self.assertEqual(
            evidence.judge(could_not, [], kept, []), ("NOT_RUN", ["The page never loaded"])
        )

    def test_criteria_and_languages(self) -> None:
        plan = {
            "acceptance": [
                {"id": 1, "text": "a", "evidence": "test"},
                {"id": 2, "text": "b", "evidence": "screenshot"},
                {"id": 3, "text": "c", "evidence": "manual"},
            ]
        }
        self.assertEqual(evidence.browser_criteria(plan), [2, 3])
        self.assertEqual(evidence.browser_criteria(None), [])
        self.assertEqual(evidence.rtl_locale({"locales": {"supported": ["en", "ar-EG"]}}), "ar-EG")
        self.assertEqual(evidence.rtl_locale({"locales": {"supported": ["en", "de"]}}), "")

    def test_the_schema_takes_a_real_answer(self) -> None:
        self.assertEqual(validate_json(answer(["/e/a.png"]), TESTER), [])
        broken = {**answer([]), "tests": "yes"}
        self.assertTrue(validate_json(broken, TESTER))


class BrowserFlowCase(FlowTestCase):
    """A project with Playwright for Claude; the app and the browser are fake."""

    def setUp(self) -> None:
        super().setUp()
        (self.root / ".mcp.json").write_text(json.dumps(PLAYWRIGHT), encoding="utf-8")
        self.commit()
        self.lock = self.tmp / "locks" / "browser.lock"
        self.opened: list[str] = []
        self.crashes: list[Crash] = []
        self.no_app = ""
        self.no_browser = ""
        self.start_error: Exception | None = None

        def choose(cfg: dict[str, Any], viewport: str) -> tuple[BrowserTarget | None, str]:
            if self.no_browser:
                return None, self.no_browser
            label = f"Chrome 143, {viewport} 1280x800"
            return BrowserTarget(viewport, "1280x800", label, self.lock), ""

        @contextmanager
        def running(root: Path, cfg: dict[str, Any]) -> Iterator[Any]:
            if self.start_error:
                raise self.start_error
            yield SimpleNamespace(url=URL, notes=[])

        @contextmanager
        def open_app(app: Any, cfg: dict[str, Any], target: BrowserTarget) -> Iterator[Any]:
            self.opened.append(target.platform)
            seen = SimpleNamespace(since=lambda: self.crashes, noted=lambda: [])
            yield stage.Stage(target, app.url, ENDPOINT, seen, [])  # type: ignore[arg-type]

        for target, name, effect in (
            (flow, "_no_app", lambda h: self.no_app),
            (stage, "choose", choose),
            (stage, "open_app", open_app),
            (flow.browser_app, "running", running),
        ):
            patcher = mock.patch.object(target, name, side_effect=effect)
            patcher.start()
            self.addCleanup(patcher.stop)

    def commit(self) -> None:
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "playwright")

    def finished(self) -> None:
        """A small change, checked and ready for review."""
        self.start()
        self.team.implementer.append(edit(("README.md", "# My app\n")))
        self.assertTrue(flow.run_pipeline(self.harness()).ok)
        self.assertEqual(self.state(), State.REVIEW_READY)

    def scripted_tester(self, *names: str, **kw: Any) -> Any:
        def run(root: Path) -> dict[str, Any]:
            session = browser_session.current(root)
            assert session is not None, "the browser session covers the tester's run"
            self.session = session
            files = []
            for name in names:
                path = Path(session.evidence) / name
                path.write_bytes(MP4 if name.endswith(".mp4") else PNG)
                files.append(str(path))
            return answer(files, **kw)

        return run


class BrowserFlowTests(BrowserFlowCase):
    def test_an_asked_browser_test_passes_with_real_screenshots(self) -> None:
        self.finished()
        h = self.harness()
        asked = flow.request_browser_test(h, "Open settings and flip dark mode")
        self.assertTrue(asked.ok, asked.message)
        self.assertEqual(self.state(), State.BROWSER_TEST)
        self.team.tester.append(self.scripted_tester("settings.png"))
        result = flow.run_pipeline(self.harness())
        self.assertTrue(result.ok, result.message)
        self.assertIn("Browser test (claude, Chrome 143, desktop 1280x800): PASS", result.message)
        h = self.harness()
        task = h.store.require_active()
        self.assertEqual(task.state, State.REVIEW_READY)
        self.assertEqual(task.verified_by, "agent")
        receipt = task.latest_receipt("browser")
        assert receipt is not None
        self.assertEqual((receipt["status"], receipt["why"]), ("PASS", "asked"))
        self.assertIsNone(browser_session.current(self.root), "the session ends with the test")
        self.assertEqual(self.opened, ["desktop"])
        kept = f".web-harness/tasks/active/{task.id}/evidence/browser-1-01-settings.png"
        self.assertTrue((self.root / kept).exists())
        saved = h.load_json(task, "browser-test.json")
        self.assertEqual(saved["files"], [kept])
        self.assertEqual(saved["note"], "Open settings and flip dark mode")

        [call] = [c for c in self.team.agent_calls if c.role == "tester"]
        self.assertFalse(call.write)
        self.assertEqual(call.env["WEB_HARNESS_ROLE"], "tester")
        self.assertEqual(call.env["WEB_HARNESS_TASK"], task.id)
        self.assertIn(PW + "browser_click", call.allowed_tools)
        self.assertNotIn(PW + "browser_evaluate", call.allowed_tools)
        self.assertNotIn(PW + "browser_run_code_unsafe", call.allowed_tools)
        self.assertIsNone(call.resume)
        for text in (
            URL,
            "Chrome 143, desktop 1280x800",
            str(Path(self.session.evidence)),
            "Open settings and flip dark mode",
            "README.md",
        ):
            self.assertIn(text, call.prompt)
        argv, _ = ClaudeProvider().command(call, "claude")
        self.assertIn("--disallowedTools=Edit,Write,MultiEdit,NotebookEdit", argv)
        self.assertEqual(
            [p for p, role in self.team.calls if role == "tester"],
            ["claude"],
            "only a CLI with Playwright can test: codex comes first for QA, but has none",
        )

        pack = flow.review_report(h).message
        self.assertIn(f"✓ The settings screen shows the switch: {kept}", pack)
        self.assertIn("Tried in a browser by: agent.", pack)
        self.assertTrue(flow.tested(h, "agent").ok)
        self.assertTrue(flow.close(h).ok)

    def test_the_other_vendor_tests_when_it_can(self) -> None:
        codex = '[mcp_servers.playwright]\ncommand = "npx"\nargs = ["@playwright/mcp"]\n'
        (self.root / ".codex").mkdir()
        (self.root / ".codex" / "config.toml").write_text(codex, encoding="utf-8")
        self.commit()
        self.finished()
        flow.request_browser_test(self.harness())
        self.team.tester.append(self.scripted_tester("home.png"))
        self.assertTrue(flow.run_pipeline(self.harness()).ok)
        self.assertEqual([p for p, role in self.team.calls if role == "tester"], ["codex"])
        [call] = [c for c in self.team.agent_calls if c.role == "tester"]
        self.assertEqual(call.allowed_tools, (), "Codex gets no Claude allowlist")

    def test_a_claim_without_real_files_does_not_count(self) -> None:
        self.finished()
        flow.request_browser_test(self.harness())

        def fake(root: Path) -> dict[str, Any]:
            session = browser_session.current(root)
            assert session is not None
            (Path(session.evidence) / "shot.png").write_text("not an image", encoding="utf-8")
            return answer([str(Path(session.evidence) / "shot.png"), "/tmp/elsewhere.png"])

        self.team.tester.append(fake)
        flow.run_pipeline(self.harness())
        h = self.harness()
        task = h.store.require_active()
        self.assertEqual(task.latest_receipt("browser")["status"], "PARTIAL")  # type: ignore[index]
        self.assertIsNone(task.verified_by)
        pack = flow.review_report(h).message
        self.assertIn("PARTIAL (not everything was shown)", pack)
        self.assertIn("No screenshot or video shows: The settings screen shows the switch", pack)
        self.assertIn("not a PNG, JPEG, MP4, MOV or WebM file", pack)
        self.assertIn("Tried in a browser: not yet.", pack)
        self.assertFalse(flow.tested(h, "agent").ok)
        self.assertFalse(flow.tested(h, "both").ok)

    def test_an_error_nobody_caught_fails_it(self) -> None:
        self.finished()
        self.crashes = [Crash("uncaught error", "TypeError: x is null", "src/main.ts:3")]
        flow.request_browser_test(self.harness())
        self.team.tester.append(self.scripted_tester("home.png"))
        result = flow.run_pipeline(self.harness())
        self.assertIn(
            "The app broke during the test: uncaught error: TypeError: x is null at src/main.ts:3",
            result.message,
        )
        task = self.harness().store.require_active()
        self.assertEqual(task.latest_receipt("browser")["status"], "FAIL")  # type: ignore[index]
        self.assertIsNone(task.verified_by)

    def test_when_it_cannot_run_the_task_goes_back_to_review(self) -> None:
        self.finished()
        cases: list[tuple[str, Any]] = [
            ("no app to open", lambda: setattr(self, "no_app", "no app to open")),
            ("no Chrome was found", lambda: setattr(self, "no_browser", "no Chrome was found")),
            (
                "the app did not start",
                lambda: setattr(
                    self, "start_error", flow.browser_app.AppError("the app did not start")
                ),
            ),
            (
                "No provider could run this step",
                lambda: self.team.tester.append(
                    AgentResult("x", ok=False, error=ErrorKind.TIMEOUT, error_message="too slow")
                ),
            ),
            ("unexpected error (boom)", lambda: self.team.tester.append(self.boom)),
        ]
        for expected, arrange in cases:
            self.no_app, self.no_browser, self.start_error = "", "", None
            arrange()
            flow.request_browser_test(self.harness())
            result = flow.run_pipeline(self.harness())
            self.assertIn(expected, result.message)
            task = self.harness().store.require_active()
            self.assertEqual(task.state, State.REVIEW_READY, expected)
            self.assertEqual(task.latest_receipt("browser")["status"], "NOT_RUN")  # type: ignore[index]
            self.assertIsNone(browser_session.current(self.root))
        with mock.patch.object(
            flow, "file_lock", side_effect=LockBusy(self.lock, {"purpose": "smoke launch"})
        ):
            flow.request_browser_test(self.harness())
            busy = flow.run_pipeline(self.harness())
        self.assertIn("the test browser is busy (smoke launch)", busy.message)
        (self.root / ".mcp.json").unlink()
        calls = len(self.team.calls)
        flow.request_browser_test(self.harness())
        missing = flow.run_pipeline(self.harness())
        self.assertIn("Playwright MCP is not set up for the agents", missing.message)
        self.assertEqual(len(self.team.calls), calls, "no agent ran")

    def boom(self, root: Path) -> dict[str, Any]:
        raise RuntimeError("boom")

    def test_only_a_finished_change_and_never_a_review(self) -> None:
        self.start()
        refused = flow.request_browser_test(self.harness())
        self.assertFalse(refused.ok)
        self.assertIn("ready for review", refused.message)
        flow.cancel(self.harness())
        task = self.harness().store.finished()[-1]
        task.type, task.state = TaskType.REVIEW, State.REVIEW_READY
        with self.assertRaises(TaskError) as raised:
            check_transition(task, State.BROWSER_TEST, Limits())
        self.assertIn("A review task has no app change to try in a browser.", str(raised.exception))

    def test_stop_and_cancel_end_the_session(self) -> None:
        self.finished()
        flow.request_browser_test(self.harness(), viewport="mobile")
        browser_session.start(
            self.root,
            self.harness().store.require_active().id,
            minutes=5,
            browser="b",
            viewport="mobile",
            why="asked",
            evidence=self.tmp / "e",
            endpoint=ENDPOINT,
            url=URL,
            origins=(URL,),
        )
        stopped = flow.stop_browser_test(self.harness())
        self.assertTrue(stopped.ok, stopped.message)
        self.assertIsNone(browser_session.current(self.root))
        self.assertEqual(self.state(), State.REVIEW_READY)
        self.assertIn("Browser test", flow.review_report(self.harness()).message)
        self.assertIn("stopped by you", flow.review_report(self.harness()).message)
        self.assertFalse(flow.stop_browser_test(self.harness()).ok)
        flow.request_browser_test(self.harness())
        browser_session.start(
            self.root,
            self.harness().store.require_active().id,
            minutes=5,
            browser="b",
            viewport="mobile",
            why="asked",
            evidence=self.tmp / "e",
            endpoint=ENDPOINT,
            url=URL,
            origins=(URL,),
        )
        flow.cancel(self.harness())
        self.assertIsNone(browser_session.current(self.root))

    def test_a_change_request_needs_a_new_browser_test(self) -> None:
        self.finished()
        h = self.harness()
        flow.tested(h, "user")
        flow.request_change(h, "Make the switch bigger")
        self.assertIsNone(self.harness().store.require_active().verified_by)


class E2eInATaskTests(BrowserFlowCase):
    """The project's own Playwright tests, and the ones the tester proposes."""

    SPEC = (
        "import { test, expect } from '@playwright/test';\n"
        "test('dark', async ({ page }) => { await page.goto('/settings'); });\n"
    )

    def setUp(self) -> None:
        super().setUp()
        package = {"name": "app", "devDependencies": {"@playwright/test": "^1.66.0"}}
        (self.root / "package.json").write_text(json.dumps(package), encoding="utf-8")
        (self.root / "playwright.config.ts").write_text("export default {};\n", encoding="utf-8")
        (self.root / "tests").mkdir()
        (self.root / "tests/home.spec.ts").write_text(self.SPEC, encoding="utf-8")
        self.commit()

    def run_with_suite(self, status: str) -> flow.StepResult:
        self.finished()
        flow.request_browser_test(self.harness())

        def run(root: Path) -> dict[str, Any]:
            tests = [
                {"name": "ac1", "code": self.SPEC},
                {"name": "ac2", "code": "import fs from 'node:fs';\n"},
            ]
            return {**self.scripted_tester("a.png")(root), "tests": tests}

        self.team.tester.append(run)
        ran = e2e.SuiteRun(status, f"The project's browser tests: {status}.")
        with mock.patch.object(e2e, "run_suite", return_value=ran):
            return flow.run_pipeline(self.harness())

    def test_the_projects_tests_run_first_and_new_ones_are_proposed(self) -> None:
        self.assertTrue(self.run_with_suite("PASS").ok)
        prompt = self.team.prompts["tester"][0]
        self.assertIn("## Browser tests to propose", prompt)
        self.assertIn("The project's browser tests: PASS.", prompt)
        h = self.harness()
        task, specs = flow.proposed_specs(h)
        assert task is not None
        self.assertEqual([p.name for p in specs], ["ac1.spec.ts"])
        saved = h.load_json(task, "browser-test.json")
        self.assertTrue(any("ac2" in line for line in saved["rejected"]), saved["rejected"])
        kept = e2e.keep_specs(self.root, specs, task.id)
        self.assertEqual(len(kept), 1)
        self.assertTrue(kept[0].startswith("tests/"), kept)
        self.assertEqual((self.root / kept[0]).read_text(encoding="utf-8"), self.SPEC)

    def test_a_failing_suite_fails_the_browser_test(self) -> None:
        self.run_with_suite("FAIL")
        task = self.harness().store.require_active()
        self.assertEqual(task.latest_receipt("browser")["status"], "FAIL")  # type: ignore[index]
        self.assertIsNone(task.verified_by)


class AgentTesterSettingTests(BrowserFlowCase):
    project_cfg: dict[str, Any] = {"browser": {"tester": "agent"}}

    def test_every_new_version_is_tried_once(self) -> None:
        self.start(Size.M)
        self.team.planner.append(PLAN)
        self.assertTrue(flow.run_pipeline(self.harness()).ok)
        flow.approve_plan(self.harness())
        self.team.implementer.append(edit(("README.md", "# My app\n")))
        self.team.qa.append(QA_PASS)
        self.team.tester.append(self.scripted_tester("home.png"))
        result = flow.run_pipeline(self.harness())
        self.assertTrue(result.ok, result.message)
        self.assertEqual(self.roles()[-3:], ["implementer", "qa", "tester"])
        task = self.harness().store.require_active()
        self.assertEqual((task.state, task.verified_by), (State.REVIEW_READY, "agent"))
        self.assertEqual(task.latest_receipt("browser")["why"], "setting")  # type: ignore[index]
        again = flow.start_background(self.harness())
        self.assertFalse(again.ok, "this version was tried already")
        flow.run_pipeline(self.harness())
        self.assertEqual(self.roles().count("tester"), 1)


class SettingsTests(TempHomeTestCase):
    def test_the_tester_uses_the_qa_settings(self) -> None:
        cfg = deep_merge(DEFAULT_GLOBAL, {"models": {"claude": {"qa": {"M": "opus"}}}})
        self.assertEqual(model_for(cfg, "claude", "tester", "M"), "opus")
        registry = {name: ClaudeProvider() for name in ("claude", "codex", "agy")}
        order, notes = candidates(
            "tester",
            cfg,
            registry,  # type: ignore[arg-type]
            Health(),
            check_installed=False,
            only=frozenset({"claude", "agy"}),
            only_why="Playwright MCP is not set up for it",
        )
        self.assertEqual(order, ["claude", "agy"])
        self.assertEqual(notes, ["codex: Playwright MCP is not set up for it"])

    def test_session_minutes(self) -> None:
        good = deep_merge(deep_merge(DEFAULT_GLOBAL, DEFAULT_PROJECT), {})
        self.assertEqual(good["browser"]["session_minutes"], 30)
        self.assertFalse([p for p in validate(good) if "session_minutes" in p])
        for bad in (0, 500, "30", True):
            cfg = deep_merge(good, {"browser": {"session_minutes": bad}})
            self.assertIn(
                "browser.session_minutes must be a whole number from 1 to 120", validate(cfg)
            )

    def test_doctor_line(self) -> None:
        root = make_repo(self.tmp / "app")

        def lines(tester: str) -> list[str]:
            found = browser_test_checks(root, {"browser": {"tester": tester}})
            return [line.render() for line in found if line.name == "browser test"]

        self.assertEqual(lines("user"), [])
        self.assertIn("web-harness mcp add playwright", lines("agent")[0])
        (root / ".mcp.json").write_text(json.dumps(PLAYWRIGHT), encoding="utf-8")
        self.assertEqual(
            lines("user"),
            ["✓ browser test: you; an agent only when you ask for it (Playwright for claude)"],
        )


class CliTests(BrowserFlowCase):
    def run_cli(self, *argv: str, stdin: str = "") -> tuple[int, str]:
        out = io.StringIO()
        old = os.getcwd()
        os.chdir(self.root)
        try:
            with (
                mock.patch("sys.stdin", io.StringIO(stdin)),
                redirect_stdout(out),
                redirect_stderr(io.StringIO()),
            ):
                code = cli.main(list(argv))
        finally:
            os.chdir(old)
        return code, out.getvalue()

    def test_browser_test_command(self) -> None:
        self.finished()
        code, out = self.run_cli("task", "browser-test", "--note", "-", stdin="Try the switch\n")
        self.assertEqual(code, 0, out)
        self.assertIn("An agent will try task", out)
        task = self.harness().store.require_active()
        self.assertEqual(task.browser_request["note"], "Try the switch")  # type: ignore[index]
        code, out = self.run_cli("task", "browser-test", "--stop")
        self.assertEqual(code, 0, out)
        code, out = self.run_cli("task", "show", "browser")
        self.assertIn("stopped by you", out)
        code, _ = self.run_cli("task", "browser-test", "--stop")
        self.assertNotEqual(code, 0)
