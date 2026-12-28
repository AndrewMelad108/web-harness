from __future__ import annotations

import json
import unittest
from pathlib import Path

from web_harness.core import snapshot
from web_harness.detectors import Finding, Severity, layers, run_all
from web_harness.detectors.base import DiffContext, FileChange, parse_unified_diff
from web_harness.detectors.tampering import is_test

from .helpers import TempHomeTestCase, git, make_repo

PACKAGE = {
    "name": "shop",
    "dependencies": {"next": "^16.0.0", "react": "^19.0.0", "zustand": "^5.0.0"},
    "devDependencies": {"vitest": "^5.0.0", "tailwindcss": "^4.0.0", "typescript": "^7.0.0"},
}
TEST = """import { total } from './total';

test('adds', () => {
  expect(total([1, 2])).toBe(3);
  expect(total([])).toBe(0);
});
"""
PRISMA = """model Order {
  id    Int @id
  total Int
}
"""
MODELS = """from django.db import models


class Order(models.Model):
    total = models.IntegerField()
"""


class DiffParseTests(unittest.TestCase):
    def test_line_numbers(self) -> None:
        diff = (
            "diff --git a/x.ts b/x.ts\n--- a/x.ts\n+++ b/x.ts\n"
            "@@ -2,0 +3,2 @@\n+one\n+two\n@@ -10 +11 @@\n-old\n+new\n"
        )
        change = parse_unified_diff(diff)["x.ts"]
        self.assertEqual(change.added, [(3, "one"), (4, "two"), (11, "new")])
        self.assertEqual(change.removed, [(10, "old")])

    def test_test_paths(self) -> None:
        for path in (
            "src/total.test.ts",
            "src/__tests__/total.tsx",
            "e2e/login.spec.ts",
            "cypress/e2e/login.cy.js",
            "orders/tests/test_views.py",
            "orders/tests.py",
        ):
            self.assertTrue(is_test(path), path)
        for path in ("src/total.ts", "src/latest.ts", "orders/views.py"):
            self.assertFalse(is_test(path), path)


class DetectorTestCase(TempHomeTestCase):
    files: dict[str, str] = {}

    def setUp(self) -> None:
        super().setUp()
        self.root = make_repo(self.tmp / "app")
        for rel, text in self.files.items():
            self.write(rel, text)
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "--allow-empty", "-m", "init")
        self.base = snapshot.write_tree(self.root)

    def write(self, rel: str, text: str) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def findings(self, detector: str = "") -> list[Finding]:
        found = run_all(self.root, self.base, snapshot.write_tree(self.root))
        return [f for f in found if not detector or f.detector == detector]

    def messages(self, detector: str = "") -> str:
        return "\n".join(
            f"{f.severity} {f.detector} {f.where()} {f.message}" for f in self.findings(detector)
        )


class DetectorTests(DetectorTestCase):
    files = {
        "package.json": json.dumps(PACKAGE, indent=2),
        "package-lock.json": "{}\n",
        ".env.example": "API_URL=\n",
        "src/total.ts": "export const total = (n: number[]) => n.reduce((a, b) => a + b, 0);\n",
        "src/total.test.ts": TEST,
        "src/__snapshots__/home.snap": "one\n",
        "src/locales/en.json": '{"title": "Orders"}\n',
        "src/locales/ar.json": '{"title": "الطلبات"}\n',
        "src/theme.css": ":root { --brand: #112233; }\n",
        "prisma/schema.prisma": PRISMA,
        "prisma/migrations/1_init/migration.sql": "CREATE TABLE orders (id int);\n",
        "vitest.config.ts": (
            "export default { test: { coverage: { thresholds: { lines: 80 } } } };\n"
        ),
    }

    def test_no_changes_no_findings(self) -> None:
        self.assertEqual(self.findings(), [])

    # ---- tests ---------------------------------------------------------------------------

    def test_weakened_test_is_critical(self) -> None:
        self.write("src/total.test.ts", TEST.replace("  expect(total([])).toBe(0);\n", ""))
        self.assertIn("critical test-tampering", self.messages())
        self.assertIn("lost assertions (4 -> 2)", self.messages())

    def test_a_longer_import_is_not_a_changed_test(self) -> None:
        added = "test('more', () => {\n  expect(more()).toBe(1);\n});\n"
        self.write("src/total.test.ts", TEST.replace("{ total }", "{ more, total }") + added)
        self.assertEqual(self.findings("test-tampering"), [])
        self.write("src/total.test.ts", TEST.replace("test('adds'", "test('sums'"))
        self.assertIn("An existing test was changed", self.messages())

    def test_an_assertion_swapped_for_another_is_named(self) -> None:
        # One assertion removed and another added: the count alone would hide it.
        self.write(
            "src/total.test.ts",
            TEST.replace("expect(total([])).toBe(0)", "expect(total([5])).toBe(5)"),
        )
        found = self.findings("test-tampering")
        self.assertEqual([f.severity for f in found], [Severity.WARNING])
        self.assertIn("removed or rewritten: `expect(total([])).toBe(0);`", found[0].message)
        self.assertTrue(found[0].escalate)

    def test_skip_focus_and_always_true(self) -> None:
        self.write(
            "src/total.test.ts",
            TEST.replace("test('adds'", "test.skip('adds'").replace(
                "expect(total([])).toBe(0)", "expect(true).toBe(true)"
            ),
        )
        text = self.messages()
        self.assertIn("skipped, ignored or focused", text)
        self.assertIn("can never fail", text)

    def test_deleted_test_and_changed_snapshot(self) -> None:
        (self.root / "src/total.test.ts").unlink()
        self.write("src/__snapshots__/home.snap", "two\n")
        text = self.messages()
        self.assertIn("test file was deleted", text)
        self.assertIn("snapshot, reference image or lint baseline", text)

    def test_a_deleted_helper_is_not_a_deleted_test(self) -> None:
        helper = "export const startServer = async () => spawn('node', ['server.js']);\n"
        self.write("e2e/support/server.ts", helper)
        self.write(
            "e2e/support/checks.ts", "export const ok = (r) => expect(r.status).toBe(200);\n"
        )
        self.write("e2e/login.ts", "test('opens', async () => { await login(); });\n")
        self.write("e2e/orders.feature", "Feature: Orders\n  Scenario: Cancel\n")
        self.write("tests/__init__.py", "")
        self.write("tests/conftest.py", "import pytest\n")
        self.base = snapshot.write_tree(self.root)
        gone = ("support/server.ts", "support/checks.ts", "login.ts", "orders.feature")
        for path in (*(f"e2e/{name}" for name in gone), "tests/__init__.py", "tests/conftest.py"):
            (self.root / path).unlink()
        found = {f.file: f.severity.value for f in self.findings("test-tampering")}
        self.assertEqual(
            found,
            {
                "e2e/support/server.ts": "warning",
                "e2e/support/checks.ts": "critical",
                "e2e/login.ts": "critical",
                "e2e/orders.feature": "critical",
                "tests/conftest.py": "critical",
            },
        )

    def test_weaker_checks_and_silenced_errors(self) -> None:
        self.write(
            "vitest.config.ts",
            "export default { test: { coverage: { thresholds: { lines: 50 } } } };\n",
        )
        self.write(
            "src/save.ts",
            "// @ts-ignore\nexport const a: number = 'x';\n"
            "export const b = () => fetch('/x').catch(() => {});\n",
        )
        text = self.messages()
        self.assertIn("coverage limit went from 80 to 50", text)
        self.assertIn("lint or type check was suppressed", text)
        self.assertIn("silently ignored", text)

    def test_a_guide_about_code_is_not_code(self) -> None:
        self.write("docs/rules.md", "- No `catch {}`, no `@ts-ignore`, no `eslint-disable`.\n")
        text = self.messages()
        self.assertNotIn("suppressed", text)
        self.assertNotIn("silently ignored", text)

    # ---- data ----------------------------------------------------------------------------

    def test_prisma_change_needs_a_migration(self) -> None:
        self.write("prisma/schema.prisma", PRISMA.replace("total Int", "total Int\n  note  String"))
        [found] = self.findings("data-migration")
        self.assertIn("no new migration", found.message)
        self.assertTrue(found.escalate)
        self.write(
            "prisma/migrations/2_note/migration.sql",
            "ALTER TABLE orders ADD COLUMN note text NOT NULL DEFAULT '';\n",
        )
        self.assertEqual(self.findings("data-migration"), [])

    def test_migrations_that_lose_data(self) -> None:
        self.write(
            "prisma/migrations/2_x/migration.sql",
            "ALTER TABLE orders DROP COLUMN total;\n"
            "ALTER TABLE orders ADD COLUMN n int NOT NULL;\n",
        )
        self.write("prisma/migrations/1_init/migration.sql", "CREATE TABLE orders (id bigint);\n")
        text = self.messages("data-migration")
        self.assertIn("critical data-migration prisma/migrations/2_x/migration.sql:1", text)
        self.assertIn("a required column with no default", text)
        self.assertIn("An existing migration was edited", text)

    def test_a_list_of_migrations_is_not_a_migration(self) -> None:
        lists = ("db/migrations/ORDER", "shop/migrations/max_migration.txt", "migrations/atlas.sum")
        for path in lists:
            self.write(path, "0001_init\n")
        self.write("db/migrations/0001_init.ts", "export const up = 1;\n")
        self.base = snapshot.write_tree(self.root)
        for path in lists:
            self.write(path, "0001_init\n0002_note\n")
        self.assertEqual(self.findings("data-migration"), [])
        self.write("db/migrations/0001_init.ts", "export const up = 2;\n")
        self.assertIn("An existing migration was edited", self.messages("data-migration"))

    def test_renamed_browser_storage_key(self) -> None:
        self.write("src/cart.ts", "export const read = () => localStorage.getItem('cart');\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "cart")
        self.base = snapshot.write_tree(self.root)
        self.write("src/cart.ts", "export const read = () => localStorage.getItem('basket');\n")
        self.assertIn('storage key "cart" was renamed', self.messages("data-migration"))

    def test_a_storage_key_that_only_moved(self) -> None:
        for name in ("a", "b", "c"):
            self.write(f"src/{name}.ts", f"export const {name} = localStorage.getItem('lang');\n")
        self.write("src/dir.ts", "export const dir = localStorage.getItem('page.dir');\n")
        self.write("src/shared.ts", "export const read = () => localStorage.getItem('page.dir');\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "keys")
        self.base = snapshot.write_tree(self.root)
        # to a constant, and to a file that already read it
        self.write("src/keys.ts", "export const KEYS = { LANG: 'lang' };\n")
        for name in ("a", "b", "c"):
            self.write(
                f"src/{name}.ts", f"export const {name} = localStorage.getItem(KEYS.LANG);\n"
            )
        self.write("src/dir.ts", "export { read as dir } from './shared';\n")
        self.assertNotIn("storage key", self.messages("data-migration"))
        # gone from all three files: said once
        self.write("src/keys.ts", "export const KEYS = { LANG: 'locale' };\n")
        self.assertEqual(self.messages("data-migration").count('storage key "lang"'), 1)

    # ---- release and stack -----------------------------------------------------------------

    def test_release_impact(self) -> None:
        data = json.loads(json.dumps(PACKAGE))
        data["dependencies"]["next"] = "^17.0.0"
        data["dependencies"]["left-pad"] = "^1.0.0"
        data["engines"] = {"node": ">=24"}
        self.write("package.json", json.dumps(data, indent=2))
        self.write("middleware.ts", "export function middleware() {}\n")
        self.write(
            "src/api.ts",
            "export const url = process.env.API_URL;\nexport const k = process.env.PAY_REGION;\n",
        )
        text = self.messages("release-impact")
        self.assertIn("New dependency: left-pad ^1.0.0", text)
        self.assertIn("next moves from ^16.0.0 to ^17.0.0, a new major version", text)
        self.assertIn("critical release-impact package.json", text)
        self.assertIn("The dependencies changed, but package-lock.json did not", text)
        self.assertIn("The Node version changed", text)
        self.assertIn("The middleware changed", text)
        self.assertIn("New environment variable: PAY_REGION", text)
        self.assertNotIn("API_URL", text, ".env.example already names it")

    def test_stack_lock(self) -> None:
        data = json.loads(json.dumps(PACKAGE))
        data["dependencies"]["@reduxjs/toolkit"] = "^3.0.0"
        self.write("package.json", json.dumps(data, indent=2))
        self.assertIn(
            "Adds Redux Toolkit for state, but the project already uses Zustand", self.messages()
        )

    # ---- code ----------------------------------------------------------------------------

    def test_code_checks(self) -> None:
        key = "AIza" + "SyA1234567890abcdefghijklmnopqrstuv"
        self.write(
            "src/Home.tsx",
            "export const Home = () => (\n"
            '  <div className="ml-4 flex">\n'
            "    <h1>Your orders</h1>\n"
            "    <p style={{ color: '#112233' }}>{x}</p>\n"
            "  </div>\n);\n"
            f"const key = '{key}';\n",
        )
        found = {f.detector for f in self.findings()}
        self.assertTrue({"i18n", "design-system", "rtl", "secrets"} <= found, self.messages())

    def test_logical_classes_and_the_theme_are_fine(self) -> None:
        self.write(
            "src/Home.tsx",
            'export const Home = () => <div className="ms-4 text-start">{t("a")}</div>;\n',
        )
        self.write("src/theme.css", ":root { --brand: #445566; --accent: #112233; }\n")
        self.assertEqual(self.messages(), "")

    def test_accessibility(self) -> None:
        self.write(
            "src/Card.tsx",
            "export const Card = () => (\n"
            "  <section>\n"
            '    <img src="/a.png" />\n'
            "    <div onClick={() => open(id)}>{name}</div>\n"
            "    <button onClick={close}><CloseIcon /></button>\n"
            '    <img src="/b.png" alt="" />\n'
            "    <button onClick={close}>{label}</button>\n"
            "    <img {...props} />\n"
            "  </section>\n);\n",
        )
        found = self.findings("accessibility")
        self.assertEqual([f.line for f in found], [3, 4, 5], self.messages())

    # ---- security ------------------------------------------------------------------------

    def test_unescaped_templates(self) -> None:
        self.write("shop/templates/list.html", "<li>{{ item.title|safe }}</li>\n")
        self.assertIn("Raw HTML", self.messages("web-security"))
        self.write("shop/templates/list.html", "<li>{{ item.title }}</li>\n")
        self.assertEqual(self.messages("web-security"), "")

    def test_web_security(self) -> None:
        cases = {
            "<p dangerouslySetInnerHTML={{ __html: body }} />": "Raw HTML",
            "const r = eval(text);": "Text is run as code",
            "eval(text);": "Text is run as code",
            "window.eval(text);": "Text is run as code",
            "globalThis?.eval(text);": "Text is run as code",
            "const all = [...eval(text)];": "Text is run as code",
            "const f = new Function(text);": "Text is run as code",
            "localStorage.setItem('token', t);": "login token",
            "return this.sanitizer.bypassSecurityTrustHtml(text);": "Angular's cleaning",
            "const trust = this.dom['bypassSecurityTrustUrl'](link);": "Angular's cleaning",
            "await AsyncStorage.setItem('token', t);": "without encryption",
            "db.$queryRawUnsafe(`select ${id}`);": "SQL is built",
            "exec(`convert ${name}`);": "shell command",
            "const o = { rejectUnauthorized: false };": "TLS",
            "const k = process.env.NEXT_PUBLIC_STRIPE_SECRET;": "every visitor's browser",
        }
        for line, expected in cases.items():
            self.write("src/bad.tsx", line + "\n")
            self.assertIn(expected, self.messages("web-security"), line)
        for line in (
            "const html = { __html: DOMPurify.sanitize(body) };",
            "return this.dom.bypassSecurityTrustHtml(DOMPurify.sanitize(body));",
            "// never use eval(text) here",
            "db.$queryRaw`select ${id}`;",
            "const k = process.env.STRIPE_SECRET;",
            "medieval(text);",
            "await this.client.eval(SCRIPT, 1, key);",
            "const n = await page.$eval('h1', (e) => e.textContent);",
        ):
            self.write("src/bad.tsx", line + "\n")
            self.assertEqual(self.messages("web-security"), "", line)

    def test_a_web_address_checked_by_a_part_of_it(self) -> None:
        cases = {
            "src/link.ts": (
                "if (url.startsWith('https://zoom.us')) open(url);",
                "return new URL(link).hostname.endsWith('zoom.us');",
                "const ok = meetingUrl.toLowerCase().includes('zoom.us');",
                "const ok = (url ?? '').includes('zoom.us');",
            ),
            "app/links.py": (
                'return link.startswith("https://zoom.us")',
                'return urlsplit(link).hostname.endswith("zoom.us")',
                'if "zoom.us" not in data.meeting_url:',
                'return (urlsplit(link).hostname or "").endswith("zoom.us")',
                'return link.startswith(\n    ("https://zoom.us", "https://us02web.zoom.us")\n)',
            ),
        }
        for path, lines in cases.items():
            for line in lines:
                self.write(path, line + "\n")
                self.assertIn("by a part of its text", self.messages("web-security"), line)
            self.write(path, "\n")
        right = {
            "src/link.ts": (
                "if (url.startsWith('https://zoom.us/')) open(url);",
                "const ok = host === 'zoom.us' || host.endsWith('.zoom.us');",
                "if (url.endsWith('report.pdf')) download(url);",
                "const ok = ['zoom.us'].includes(host);",
                "if (url.startsWith('http://localhost')) mock();",
            ),
            "app/links.py": (
                'return host == "zoom.us" or host.endswith(".zoom.us")',
                'if not link.startswith("https://"):',
                'if "zoom.us" in allowed_hosts:',
                'if "index.html" in url:',
            ),
        }
        for path, lines in right.items():
            for line in lines:
                self.write(path, line + "\n")
                self.assertEqual(self.messages("web-security"), "", line)

    def test_server_and_client_code(self) -> None:
        self.write(
            "src/components/Orders.tsx",
            "'use client';\nimport { db } from '@/server/db';\nimport fs from 'node:fs';\n"
            "import type { Order } from '@/server/types';\n"
            "const key = process.env.PAY_KEY;\nconst url = process.env.NEXT_PUBLIC_URL;\n",
        )
        self.write(
            "src/app/orders/page.tsx",
            "import { useState } from 'react';\n"
            "export default function Page() {\n  const [a] = useState(0);\n  return a;\n}\n",
        )
        self.write(
            "src/app/actions.ts",
            "'use server';\nexport async function removeOrder(id: string) {\n  await del(id);\n}\n",
        )
        found = self.findings("server-client")
        got = {(f.file.rsplit("/", 1)[-1], f.line, f.severity.value) for f in found}
        self.assertEqual(
            got,
            {
                ("Orders.tsx", 2, "critical"),
                ("Orders.tsx", 3, "critical"),
                ("Orders.tsx", 5, "warning"),
                ("page.tsx", 3, "critical"),
                ("actions.ts", 2, "warning"),
            },
        )
        self.write(
            "src/app/actions.ts",
            "'use server';\nexport async function removeOrder(id: string) {\n"
            "  const user = await requireUser();\n  await del(user, id);\n}\n",
        )
        self.assertNotIn("actions.ts", self.messages("server-client"))

    def test_a_page_is_a_server_component_only_in_next(self) -> None:
        page = (
            "import { useRef } from 'react';\n"
            "export default function Page() {\n  const r = useRef(0);\n  return r.current;\n}\n"
        )
        router = {"dependencies": {"react-router": "^7"}, "devDependencies": {"vite": "^7"}}
        both = {"dependencies": {"next": "^16"}, "devDependencies": {"vite": "^7"}}
        self.write(
            "apps/web/package.json", json.dumps({"devDependencies": {"@react-router/dev": "7"}})
        )
        self.write("apps/admin/package.json", json.dumps(router))
        self.write("apps/docs/package.json", json.dumps(both))
        self.write("apps/shop/package.json", json.dumps({"name": "shop"}))  # Next.js is in the root
        for app in ("web", "admin", "docs", "shop"):
            self.write(f"apps/{app}/app/orders/page.tsx", page)
        found = {f.file for f in self.findings("server-client")}
        self.assertEqual(found, {"apps/docs/app/orders/page.tsx", "apps/shop/app/orders/page.tsx"})

    # ---- architecture --------------------------------------------------------------------

    def test_architecture_gate_runs_with_the_config(self) -> None:
        self.write("src/components/Orders.tsx", "import axios from 'axios';\n")
        head = snapshot.write_tree(self.root)

        def found(**kwargs):
            everything = run_all(self.root, self.base, head, **kwargs)
            return [(f.severity, f.line) for f in everything if f.detector == "architecture"]

        self.assertEqual(found(), [(Severity.WARNING, 1)])
        strict = found(cfg={"architecture": {"next": "next-app"}})
        self.assertEqual(strict, [(Severity.CRITICAL, 1)])
        self.assertEqual(found(disabled=("architecture",)), [])


class PlainProjectTests(DetectorTestCase):
    """A project with one language and no design system is not held to them."""

    files = {"index.html": '<!doctype html>\n<html lang="en"></html>\n'}

    def test_text_colours_and_sides_are_free(self) -> None:
        self.write(
            "index.html",
            '<!doctype html>\n<html lang="en">\n'
            "<style>\n  p { margin-left: 4px; color: #112233; }\n"
            "</style>\n<p>Your orders</p>\n</html>\n",
        )
        self.assertEqual(self.messages(), "")


class PythonTests(DetectorTestCase):
    files = {
        "manage.py": "",
        "requirements.txt": "django==6.0\nrequests==2.32\n",
        "orders/models.py": MODELS,
        "orders/migrations/__init__.py": "",
        "orders/migrations/0001_initial.py": "from django.db import migrations\n",
        "orders/serializers.py": (
            "class OrderSerializer(ModelSerializer):\n    total = serializers.IntegerField()\n"
            "    note = serializers.CharField()\n"
        ),
    }

    def test_a_model_needs_a_migration(self) -> None:
        self.write("orders/models.py", MODELS + "    note = models.TextField()\n")
        self.assertIn("A Django model changed, but there is no new", self.messages())
        self.write("orders/migrations/0002_note.py", "from django.db import migrations\n")
        self.assertEqual(self.messages("data-migration"), "")

    def test_a_method_on_a_model_needs_none(self) -> None:
        self.write("orders/models.py", MODELS + "\n    def tax(self):\n        return 1\n")
        self.assertEqual(self.messages("data-migration"), "")

    def test_a_field_that_leaves_the_api(self) -> None:
        text = self.files["orders/serializers.py"].replace(
            "    note = serializers.CharField()\n", ""
        )
        self.write("orders/serializers.py", text)
        self.assertIn('"note" left the API', self.messages())

    def test_dependencies(self) -> None:
        self.write("requirements.txt", "django==6.0\nrequests==2.32\nhttpx==1.0\n")
        text = self.messages()
        self.assertIn("New dependency: httpx", text)
        self.assertIn("Adds httpx for Python HTTP requests", text)

    def test_security(self) -> None:
        cases = {
            'cursor.execute(f"select {x}")': "SQL is built",
            'subprocess.run(cmd, shell=True)': "Input could run",
            "requests.get(url, verify=False)": "TLS",
            "@csrf_exempt": "CSRF",
            "DEBUG = True": "debug setting",
        }  # fmt: skip
        for line, expected in cases.items():
            self.write("orders/views.py", line + "\n")
            self.assertIn(expected, self.messages("web-security"), line)
        self.write("orders/views.py", 'cursor.execute("select %s", [x])\n')
        self.assertEqual(self.messages("web-security"), "")

    def test_layers(self) -> None:
        self.write("orders/services.py", "from rest_framework.response import Response\n")
        self.write("orders/views.py", "rows = Order.objects.raw('select 1')\n")
        self.assertEqual(
            [f.file for f in self.findings("architecture")],
            ["orders/services.py", "orders/views.py"],
        )


class ArchitectureGateTests(unittest.TestCase):
    """The layer rules read only the lines a change adds."""

    def findings(
        self, path: str, *lines: str, picks: dict[str, str] | None = None, status: str = "M"
    ) -> list[Finding]:
        change = FileChange(status, path, added=[(i + 1, t) for i, t in enumerate(lines)])
        return layers.detect(DiffContext(Path("."), "a", "b", [change]), picks)

    def test_a_component_that_calls_the_server_is_flagged(self) -> None:
        [found] = self.findings(
            "src/components/Orders.tsx",
            "import { useOrders } from '../orders/api';",
            "const r = await fetch('/api/orders');",
        )
        self.assertEqual((found.detector, found.severity), ("architecture", Severity.WARNING))
        self.assertEqual(found.line, 2)
        self.assertIn("(fetch)", found.message)
        self.assertIn("hook", found.hint)
        # A method that is called fetch is not the browser's.
        self.assertEqual(self.findings("src/components/A.tsx", "query.fetch('/a');"), [])

    def test_a_chosen_profile_makes_it_critical(self) -> None:
        path, line = "src/ui/Orders.vue", "import axios from 'axios';"
        for picks, severity in (
            ({"vue": "vue-composables"}, Severity.CRITICAL),
            ({"vue": "existing"}, Severity.WARNING),  # no profile: the rule only warns
            ({"python": "django-services"}, Severity.WARNING),  # another platform's
        ):
            self.assertEqual(self.findings(path, line, picks=picks)[0].severity, severity, picks)

    def test_domain_code_stays_plain(self) -> None:
        found = self.findings(
            "src/domain/order.ts",
            "import { useState } from 'react';",
            "import { z } from 'zod';",
            "import { headers } from 'next/headers';",
        )
        self.assertEqual([f.line for f in found], [1, 3])

    def test_a_feature_does_not_reach_into_another(self) -> None:
        path = "src/features/orders/List.tsx"
        line = "import { row } from '@/features/users/parts/row';"
        self.assertIn("inside of users", self.findings(path, line)[0].message)
        own = "import { row } from '@/features/orders/parts/row';"
        self.assertEqual(self.findings(path, own), [])
        self.assertEqual(self.findings(path, "import { U } from '@/features/users';"), [])

    def test_other_layers_tests_and_deleted_files_are_not_checked(self) -> None:
        line = "import axios from 'axios';"
        self.assertEqual(self.findings("src/api/orders.ts", line), [])
        self.assertEqual(self.findings("src/components/Orders.test.tsx", line), [])
        self.assertEqual(self.findings("src/components/Old.tsx", line, status="D"), [])


if __name__ == "__main__":
    unittest.main()
