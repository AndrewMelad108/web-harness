"""Deliberate mistakes in the change: which ones are made, that the project's own files are
never touched, and that the tests which miss one are reported. The tests really run."""

from __future__ import annotations

import importlib.util
import shutil
import sys
import time
import unittest
from typing import Any
from unittest import mock

from web_harness import config, proc
from web_harness.config.schema import DEFAULT_GLOBAL, DEFAULT_PROJECT, deep_merge
from web_harness.core import snapshot
from web_harness.detectors.base import build_context
from web_harness.platforms import strength
from web_harness.platforms.mutants import mutants

from .helpers import TempHomeTestCase, git, make_repo

PYTEST = importlib.util.find_spec("pytest") is not None
PRICES = """\
def shipping(total):
    if total >= 100:
        return 0
    return 15


def code(text):
    return text.strip().lower()
"""
PYTHON = {
    ".gitignore": ".env\ncache/\n__pycache__/\n",
    "pyproject.toml": "[tool.pytest.ini_options]\n",
    "shop/__init__.py": "",
    "shop/prices.py": "",
    "tests/test_prices.py": (
        "from pathlib import Path\n\n"
        "from shop.prices import code, shipping\n\n\n"
        "def test_shipping():\n"
        "    assert Path('.env').read_text() == 'KEY=1'\n"
        "    assert shipping(100) == 0\n"
        "    assert shipping(99) == 15\n\n\n"
        "def test_code():\n"
        "    assert code(' sale ') == 'sale'\n"
    ),
}


def changed(path: str, text: str, added: set[int] | None = None) -> list[str]:
    return [f"{m.line}: {m.now}" for m in mutants(path, text, added)]


class MutantTests(unittest.TestCase):
    def test_javascript(self) -> None:
        text = (
            "import { a } from './a';\n"
            "export function find(notes: Note[], query: string) {\n"
            "  if (!query) return notes; // true && false\n"
            "  console.log(query.trim());\n"
            "  const url = `/a && b/${notes.length === 0 ? 'x || y' : 1}`;\n"
            "  save({ strict: true });\n"
            "  event.preventDefault();\n"
            "  return notes.filter((n) => n.text.toLowerCase() !== query && /a < b/.test(url));\n"
            "}\n"
        )
        found = changed("src/find.ts", text)
        self.assertIn("3: if (query) return notes; // true && false", found)
        self.assertIn("3: if (false) return notes; // true && false", found)
        self.assertIn("5: const url = `/a && b/${notes.length !== 0 ? 'x || y' : 1}`;", found)
        self.assertIn("6: (removed)", found)
        self.assertIn(
            "8: return notes.filter((n) => n.text !== query && /a < b/.test(url));", found
        )
        lines = {int(item.split(":")[0]) for item in found}
        self.assertEqual(lines, {3, 5, 6, 8}, "no import, log or browser call")
        joined = "\n".join(found)
        for never in ("false && false", "a || b", "'x && y'", "a <= b", "strict: false"):
            self.assertNotIn(never, joined, "texts, comments and options stay")

    def test_only_added_lines_of_code(self) -> None:
        self.assertEqual(changed("a.ts", "const a = b === c;\nconst d = e === f;\n", {2}),
                         ["2: const d = e !== f;"])  # fmt: skip
        vue = '<p v-if="a === b">x</p>\n<script setup>\nif (a > b) go();\n</script>\n'
        self.assertEqual({line[0] for line in changed("A.vue", vue)}, {"3"})

    def test_python(self) -> None:
        text = (
            "@login_required\n"
            "def show(request, flag=True):\n"
            '    """Is a < b and c."""\n'
            "    if request.user not in owners:\n"
            "        raise Http404(a + b)\n"
            "    found = Order.objects.filter(due__lt=today, open=True)\n"
            "    found.touch()\n"
            "    return found\n\n"
            "def __str__(self):\n"
            "    return self.title\n"
        )
        found = changed("shop/views.py", text)
        self.assertEqual(found[0], "1: (removed)", "the login check itself")
        self.assertIn("4: if request.user in owners:", found)
        self.assertIn("4: if True:", found)
        self.assertIn("6: found = Order.objects.filter(due__lte=today, open=True)", found)
        self.assertIn("6: found = Order.objects", found)
        self.assertIn("7: (removed)", found)
        self.assertIn("8: return None", found)
        self.assertEqual({int(item.split(":")[0]) for item in found}, {1, 4, 6, 7, 8})
        self.assertEqual(changed("shop/broken.py", 'a = "\n'), [])


class StrengthTests(TempHomeTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.root = make_repo(self.tmp / "app")
        self.cfg = deep_merge(DEFAULT_PROJECT, {"python": {"interpreter": sys.executable}})

    def write(self, files: dict[str, str]) -> None:
        for rel, text in files.items():
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")

    def commit(self, files: dict[str, str]) -> None:
        self.write(files)
        git(self.root, "add", "-A")
        git(self.root, "-c", "user.name=T", "-c", "user.email=t@example.com",
            "commit", "-qm", "start")  # fmt: skip

    def measure(self, minutes: float = 3) -> strength.Strength | None:
        base = snapshot.git(self.root, "rev-parse", "HEAD^{tree}").stdout.strip()
        tree = snapshot.write_tree(self.root)
        ctx = build_context(self.root, base, tree)
        return strength.measure(self.root, tree, ctx, self.cfg, minutes=minutes)

    def files(self) -> dict[str, tuple[bytes, int]]:
        return {
            str(p): (p.read_bytes(), p.stat().st_mtime_ns)
            for p in self.root.rglob("*")
            if p.is_file() and ".git/" not in str(p)
        }

    @unittest.skipUnless(PYTEST, "needs pytest")
    def test_a_missing_test_is_found_and_no_file_is_touched(self) -> None:
        self.commit(PYTHON)
        self.write({"shop/prices.py": PRICES, ".env": "KEY=1", "cache/data.txt": "mine"})
        before = self.files()
        result = self.measure()
        assert result is not None
        self.assertEqual(result.status, "WEAK", result.message)
        self.assertEqual([m.now for m in result.survived], ["return text.strip()"])
        self.assertGreater(result.caught, 5)
        self.assertIn("shop/prices.py:8: `return text.strip().lower()`", result.message)
        problems = result.problems()
        self.assertEqual(len(problems), 2)
        self.assertIn("[weak test]", problems[0])
        self.assertIn("Do not change the code", problems[1])
        self.assertEqual(self.files(), before)

        text = PYTHON["tests/test_prices.py"].replace("code(' sale ')", "code(' SALE ')")
        self.write({"tests/test_prices.py": text})
        result = self.measure()
        assert result is not None
        self.assertEqual(result.status, "PASS", result.message)
        self.assertEqual(result.problems(), [])

    @unittest.skipUnless(PYTEST, "needs pytest")
    def test_what_cannot_be_measured_is_said(self) -> None:
        self.commit(PYTHON)
        self.write({"README.md": "a < b\n"})
        self.assertIsNone(self.measure(), "no code changed")
        self.write({"shop/prices.py": PRICES})
        result = self.measure()  # there is no .env, so the tests fail before any mistake
        assert result is not None
        self.assertEqual(result.status, "SKIPPED")
        self.assertIn("do not pass in a copy", result.message)
        self.write({".env": "KEY=1", "tools/clean.py": "def clean(a):\n    return a + 1\n"})
        result = self.measure()
        assert result is not None
        self.assertEqual(result.untested, ["tools/clean.py"])
        self.assertIn("no test reaches tools/clean.py", result.message)

        with mock.patch.object(strength.python_checks, "tests_in_copy") as run:
            run.side_effect = lambda *_: (time.sleep(0.4), ([], False))[1]
            result = self.measure(minutes=0.02)
        assert result is not None
        self.assertIn("too long to repeat", result.message)

    @unittest.skipUnless(shutil.which("npm"), "needs Node.js")
    def test_javascript_and_an_endless_loop(self) -> None:
        self.commit({
            "package.json": '{"name": "a", "type": "module", "scripts": {"test": "node --test"}}',
            "src/sum.js": "",
            "test/sum.test.js": (
                "import assert from 'node:assert';\nimport test from 'node:test';\n"
                "import { sum } from '../src/sum.js';\n"
                "test('sum', () => assert.equal(sum([1, 2]), 3));\n"
            ),
        })  # fmt: skip
        self.write({"src/sum.js": (
            "export function sum(items) {\n  let i = 0;\n  let total = 0;\n"
            "  while (i < items.length) {\n    total += items[i];\n    i += 1;\n  }\n"
            "  return total;\n}\n"
        )})  # fmt: skip
        with mock.patch.object(strength, "_limit", return_value=4.0):
            result = self.measure()
        assert result is not None
        self.assertEqual(result.status, "PASS", result.message)
        self.assertEqual(result.caught, result.planned)


class ProcessTests(unittest.TestCase):
    @unittest.skipIf(sys.platform == "win32", "process groups")
    def test_a_timeout_stops_the_workers_too(self) -> None:
        worker = "import time; time.sleep(60)"
        code = f"import subprocess, sys; subprocess.run([sys.executable, '-c', {worker!r}])"
        start = time.monotonic()
        result = proc.run([sys.executable, "-c", code], timeout=1, tree=True)
        self.assertTrue(result.timed_out)
        self.assertLess(time.monotonic() - start, 20, "the worker held the output open")
        self.assertEqual(proc.run([sys.executable, "-c", "print(1)"], tree=True).stdout, "1\n")
        self.assertEqual(proc.run(["web-harness-no-such-program"], tree=True).returncode, 127)


class SettingTests(unittest.TestCase):
    def test_the_settings_are_checked(self) -> None:
        def problems(**checks: Any) -> list[str]:
            cfg = config.effective(DEFAULT_GLOBAL, deep_merge(DEFAULT_PROJECT, {"checks": checks}))
            return config.validate(cfg)

        self.assertEqual(problems(), [])
        self.assertIn("checks.mutation must be", problems(mutation="sometimes")[0])
        self.assertIn("checks.mutation_minutes", problems(mutation_minutes=0)[0])
        self.assertIn("checks.access must be", problems(access="yes")[0])
        self.assertIn("checks.access_public", problems(access_public="/a/")[0])


if __name__ == "__main__":
    unittest.main()
