"""The browser side: which app to start, the project's own browser tests, and, in a real
Chrome when this computer has one, the smoke launch, the watch and the login form."""

from __future__ import annotations

import json
import os
import socket
import sys
import time
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from web_harness import proc, testaccounts
from web_harness.config.schema import DEFAULT_GLOBAL, DEFAULT_PROJECT, deep_merge
from web_harness.core import browser_session
from web_harness.platforms.browser import app, chrome, e2e, login, smoke, stage
from web_harness.platforms.browser.cdp import Client

from .helpers import TempHomeTestCase, make_repo

REACT = {"react-dom": "19", "vite": "8"}


def write(root: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def any_port(case: unittest.TestCase) -> None:
    """Tests run side by side: each app gets its own port."""
    patcher = mock.patch.object(app, "free_port", side_effect=lambda _, f=app.free_port: f(0))
    patcher.start()
    case.addCleanup(patcher.stop)


def package(name: str, dependencies: dict[str, str], script: str = "") -> str:
    return json.dumps(
        {"name": name, "dependencies": dependencies, "scripts": {"dev": script} if script else {}}
    )


class AppPlanTests(TempHomeTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.root = make_repo(self.tmp / "app").resolve()

    def test_a_vite_app(self) -> None:
        write(self.root, {"package.json": package("shop", REACT, "vite")})
        plan = app.plan(self.root, {})
        self.assertEqual(plan.argv, ["npm", "run", "dev", "--", "--port", "{port}"])
        self.assertEqual((plan.port, plan.label), (5173, "React"))
        following = package("shop", {"next": "16"}, "next dev -p 4100")
        write(self.root, {"pnpm-lock.yaml": "", "package.json": following})
        plan = app.plan(self.root, {})
        self.assertEqual(plan.argv, ["pnpm", "run", "dev", "--port", "{port}"])
        self.assertEqual(plan.port, 4100)

    def test_a_workspace_with_two_apps_asks_which(self) -> None:
        write(
            self.root,
            {
                "package.json": '{"name": "root", "private": true, "workspaces": ["apps/*"]}',
                "apps/web/package.json": package("web", REACT, "vite"),
                "apps/admin/package.json": package("admin", REACT, "vite"),
                "apps/api/package.json": package("api", {"express": "5"}, "node ."),
            },
        )
        with self.assertRaisesRegex(app.AppError, "has 2 apps .*Set web.app"):
            app.plan(self.root, {})
        plan = app.plan(self.root, {"web": {"app": "apps/admin"}})
        self.assertEqual((plan.cwd, plan.package), (self.root / "apps/admin", "apps/admin"))
        with self.assertRaisesRegex(app.AppError, "web.app is apps/api"):
            app.plan(self.root, {"web": {"app": "apps/api"}})

    def test_your_own_command_and_server(self) -> None:
        plan = app.plan(self.root, {"web": {"dev_command": "make serve PORT=9000"}})
        self.assertEqual((plan.argv, plan.port), (["make", "serve", "PORT=9000"], 9000))
        plan = app.plan(self.root, {"web": {"dev_url": "http://localhost:3000/"}})
        self.assertEqual((plan.url, plan.argv), ("http://localhost:3000", []))
        with self.assertRaisesRegex(app.AppError, "must be on this computer"):
            app.plan(self.root, {"web": {"dev_url": "https://shop.example.com"}})

    def test_python_plain_html_and_nothing(self) -> None:
        with self.assertRaisesRegex(app.AppError, "Set web.dev_command"):
            app.plan(self.root, {})
        write(self.root, {"site/index.html": "<h1>Hi</h1>", "site/docs/index.html": "x"})
        plan = app.plan(self.root, {})
        self.assertEqual((plan.label, plan.cwd), ("plain HTML", self.root / "site"))
        write(self.root, {"requirements.txt": "fastapi\n"})
        with self.assertRaisesRegex(app.AppError, "FastAPI server starts in its own way"):
            app.plan(self.root, {})

    def test_a_server_starts_moves_to_a_free_port_and_stops(self) -> None:
        write(self.root, {"index.html": "<h1>Hi</h1>"})
        with socket.socket() as busy:
            busy.bind(("127.0.0.1", 0))
            busy.listen()
            taken = busy.getsockname()[1]
            command = f'"{sys.executable}" -m http.server {{port}} --bind 127.0.0.1'
            plan = app.AppPlan("site", self.root, app._split(command), taken)
            with (
                mock.patch.object(app, "plan", return_value=plan),
                app.running(self.root, {}, start_s=20) as running,
            ):
                self.assertNotIn(str(taken), running.url)
                self.assertIn(f"Port {taken} is in use", running.notes[0])
                self.assertEqual(app.answers(running.url), 200)
                url = running.url
        self.assertEqual(app.answers(url, 1), 0, "it stopped")

    def test_a_server_that_does_not_start_says_why(self) -> None:
        any_port(self)
        write(self.root, {"bad.py": "raise SystemExit('no DATABASE_URL')\n"})
        cfg = {"web": {"dev_command": f'"{sys.executable}" bad.py'}}
        with (
            self.assertRaisesRegex(app.AppError, "(?s)did not start:.*no DATABASE_URL"),
            app.running(self.root, cfg, start_s=20),
        ):
            self.fail("it did not start")


SPEC = "import { test } from '@playwright/test';\ntest('x', async ({ page }) => {});\n"


class E2eTests(TempHomeTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.root = make_repo(self.tmp / "app").resolve()
        write(
            self.root,
            {
                "package.json": package("shop", {"@playwright/test": "1.66", **REACT}, "vite"),
                "playwright.config.ts": "export default { testDir: './browser' };\n",
                "tsconfig.json": "{}",
                "browser/home.spec.ts": SPEC,
                "node_modules/@playwright/test/package.json": '{"bin": {"playwright": "cli.js"}}',
                "node_modules/@playwright/test/cli.js": "",
            },
        )

    def run_suite(self, report: Any, code: int = 0) -> tuple[e2e.SuiteRun, dict[str, Any]]:
        seen: dict[str, Any] = {}

        def run(argv: list[str], **kw: Any) -> proc.Result:
            seen.update(kw, argv=argv)
            if report is not None:
                Path(kw["env"]["PLAYWRIGHT_JSON_OUTPUT_NAME"]).write_text(json.dumps(report))
            return proc.Result(argv, code, "", "", 1.0)

        with (
            mock.patch.object(e2e.proc, "run", side_effect=run),
            mock.patch.object(e2e.js_project, "node", return_value="node"),
        ):
            return e2e.run_suite(self.root, "http://localhost:5173"), seen

    def test_the_suite(self) -> None:
        self.assertEqual(e2e.suite(self.root), ["browser/home.spec.ts"])
        report = {
            "suites": [
                {
                    "title": "home.spec.ts",
                    "specs": [
                        {"title": "opens", "ok": True, "tests": [{"status": "expected"}]},
                        {"title": "later", "ok": True, "tests": [{"status": "skipped"}]},
                    ],
                }
            ]
        }
        ran, seen = self.run_suite(report)
        self.assertEqual((ran.status, len(ran.specs)), ("PASS", 1))
        self.assertEqual(seen["env"]["BASE_URL"], "http://localhost:5173")
        report["suites"][0]["specs"].append(
            {
                "title": "pays",
                "ok": False,
                "tests": [{"results": [{"error": {"message": "Expected 3\nReceived 2"}}]}],
            }
        )
        ran, _ = self.run_suite(report, 1)
        self.assertEqual(ran.status, "FAIL")
        self.assertIn("1 of 2 Playwright test(s) failed. First: home.spec.ts > pays", ran.message)
        ran, _ = self.run_suite(None, 1)
        self.assertEqual(ran.status, "ENVIRONMENT")

    def test_the_password_is_passed_and_never_shown(self) -> None:
        secret = "s3cret-Pa55!"
        account = testaccounts.TestAccount("qa", "qa@example.com")
        message = {"error": {"message": f"typed {secret}"}}
        report = {"specs": [{"title": "in", "ok": False, "tests": [{"results": [message]}]}]}
        with (
            mock.patch.object(testaccounts, "load", return_value=[account]),
            mock.patch.object(testaccounts, "password", return_value=secret),
        ):
            ran, seen = self.run_suite(report, 1)
        self.assertEqual(seen["env"]["E2E_PASSWORD"], secret)
        self.assertNotIn(secret, " ".join(seen["argv"]))
        self.assertNotIn(secret, json.dumps(ran.as_dict()))

    def test_proposed_tests_are_checked(self) -> None:
        self.assertEqual(e2e.check_spec(SPEC, []), "")
        for code, why in (
            ("test('x', () => {});", "not a Playwright test"),
            (SPEC + "import fs from 'node:fs';", "imports node:fs"),
            (SPEC + "eval('1');", "uses eval"),
            (SPEC + "process.exit(1);", "which a browser test does not need"),
            (SPEC + "const k = process.env.STRIPE_KEY;", "uses process.env"),
            (SPEC + "await page.goto('https://example.com');", "which is not the app"),
            (SPEC + "const p = 'hunter2x';", "contains a password"),
        ):
            self.assertIn(why, e2e.check_spec(code, ["hunter2x"]), code)
        self.assertEqual(e2e.check_spec(SPEC + "process.env.E2E_PASSWORD;", []), "")

    def test_kept_tests_never_replace_a_file(self) -> None:
        write(self.root, {"task/dark.spec.ts": SPEC})
        source = self.root / "task/dark.spec.ts"
        self.assertEqual(e2e.keep_specs(self.root, [source], "007"), ["browser/007-dark.spec.ts"])
        self.assertEqual(e2e.keep_specs(self.root, [source], "007"), [])


SERVER = r"""
import http.server, sys, time, urllib.parse
FORM = '''<!doctype html><title>Login</title><form method=post action=/login>
<label>Email <input name=email type=email></label>
<label>Password <input name=password type=password></label><button>Sign in</button></form>%s'''
HOME = '''<!doctype html><title>Home</title><h1>Hello qa</h1>
<button onclick="missing()">Break</button><button onclick="fetch('/api/fail')">Fail</button>
<p style="width:900px">wide</p>'''
class Site(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def out(self, code, text, **headers):
        self.send_response(code); self.send_header('content-type', 'text/html')
        for key, value in headers.items(): self.send_header(key.replace('_', '-'), value)
        self.end_headers(); self.wfile.write(text.encode())
    def do_GET(self):
        if self.path == '/login': self.out(200, FORM % '')
        elif self.path == '/api/fail': self.out(500, 'no')
        elif self.path == '/blank': self.out(200, '<!doctype html><title>x</title>')
        elif self.path == '/broken': self.out(500, 'Traceback')
        elif self.path == '/throws':
            self.out(200, '<!doctype html><h1>x</h1><script>null.name</script>')
        elif self.path == '/jumps':
            self.out(200, "<!doctype html><h1>x</h1><main style='height:400px'>y</main><script>"
              "setTimeout(() => document.body.prepend(Object.assign(document.createElement('div'),"
              "{style: 'height:500px'})), 300)</script><img src=/slow>")
        elif self.path == '/slow': time.sleep(1); self.out(404, '')
        elif 'ok=1' in (self.headers.get('cookie') or ''): self.out(200, HOME)
        else: self.out(302, '', Location='/login')
    def do_POST(self):
        size = int(self.headers['content-length'])
        form = urllib.parse.parse_qs(self.rfile.read(size).decode())
        if form.get('password') == ['right-one'] and form.get('email') == ['qa@test.dev']:
            self.out(302, '', Location='/', Set_Cookie='ok=1')
        else: self.out(200, FORM % '<p role=alert>Wrong password</p>')
http.server.ThreadingHTTPServer(('127.0.0.1', int(sys.argv[1])), Site).serve_forever()
"""


@unittest.skipUnless(
    chrome.find() and not os.environ.get("WEB_HARNESS_NO_BROWSER"), "no Chrome on this computer"
)
class RealBrowserTests(TempHomeTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.root = make_repo(self.tmp / "site").resolve()
        write(self.root, {"server.py": SERVER})
        any_port(self)
        web = {"dev_command": f'"{sys.executable}" server.py {{port}}'}
        self.cfg = deep_merge(deep_merge(DEFAULT_GLOBAL, DEFAULT_PROJECT), {"web": web})

    def smoke(self, *paths: str) -> smoke.SmokeResult:
        self.cfg["browser"]["smoke_paths"] = list(paths)
        return smoke.smoke_launch(self.root, self.cfg, self.root / ".web-harness/smoke.png")

    def test_smoke_launch(self) -> None:
        good = self.smoke("/login")
        self.assertEqual(good.status, "PASS", good.message)
        picture = (self.root / ".web-harness/smoke.png").read_bytes()
        self.assertTrue(picture.startswith(b"\x89PNG"))
        for path, kind in (
            ("/blank", "blank page"),
            ("/broken", "the page answered 500"),
            ("/throws", "uncaught error"),
        ):
            bad = self.smoke(path)
            self.assertEqual(bad.status, "FAIL", path)
            assert bad.crash is not None
            self.assertEqual((bad.crash.kind, bad.crash.at), (kind, path))

    def test_a_page_that_jumps_is_noted(self) -> None:
        self.assertNotIn("CLS", self.smoke("/login").message)
        self.assertRegex(self.smoke("/jumps").message, r"/jumps: the page jumps.*CLS \d\.\d\d")

    def test_the_stage_logs_in_and_sees_errors(self) -> None:
        target, why = stage.choose(self.cfg, "mobile")
        assert target is not None, why
        with (
            app.running(self.root, self.cfg) as running,
            stage.open_app(running, self.cfg, target, port=0) as opened,
        ):
            session = browser_session.start(
                self.root,
                "001-x",
                minutes=5,
                browser=target.label,
                viewport="mobile",
                why="asked",
                evidence=self.root / "evidence",
                endpoint=opened.endpoint,
                url=opened.url,
                origins=browser_session.app_origins(opened.url, []),
            )
            ok, text = login.log_in(self.root, session, "qa@test.dev", "wrong-one")
            self.assertFalse(ok)
            self.assertIn("Wrong password", text)
            client = Client(opened.endpoint)
            self.addCleanup(client.close)
            page = client.attach(client.pages()[0]["targetId"])
            field = "document.querySelector('input[type=password]').value"
            self.assertEqual(page.evaluate(field), "", "no password is left in the page")
            # A "show password" button, and a field inside a web component.
            page.evaluate(login.FIND)
            page.evaluate(
                "(() => { const shown = document.querySelector('input[type=password]');"
                " shown.type = 'text'; shown.value = 'left'; window.shown = shown;"
                " const host = document.body.appendChild(document.createElement('div'));"
                " host.attachShadow({mode: 'open'}).innerHTML = '<input type=password value=left>';"
                " window.host = host; })()"
            )
            page.evaluate(login.CLEAR)
            left = "shown.value + host.shadowRoot.querySelector('input').value"
            self.assertEqual(page.evaluate(left), "")
            page.evaluate("shown.type = 'password'; host.remove()")
            ok, text = login.log_in(self.root, session, "qa@test.dev", "right-one")
            self.assertTrue(ok, text)
            self.assertNotIn("right-one", text)
            self.assertEqual(page.evaluate("document.querySelector('h1').innerText"), "Hello qa")
            self.assertEqual(page.evaluate("screen.width"), 390, "it looks like a phone")
            self.assertEqual(opened.seen.since(), [])
            page.evaluate("document.querySelectorAll('button').forEach(b => b.click())")
            deadline = time.monotonic() + 10
            while len(opened.seen.since()) < 2 and time.monotonic() < deadline:
                time.sleep(0.1)
            kinds = sorted(crash.kind for crash in opened.seen.since())
            self.assertEqual(kinds, ["server error 500", "uncaught error"])
