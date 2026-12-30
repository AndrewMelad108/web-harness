"""The proof of a bug fix: its test runs on the code from before the fix. The tests really
run, in a copy, and the project's own files stay as they are."""

from __future__ import annotations

import importlib.util
import json
import shutil
import sys
import unittest

from web_harness.config.schema import DEFAULT_GLOBAL, DEFAULT_PROJECT, deep_merge
from web_harness.core import snapshot
from web_harness.detectors.base import build_context
from web_harness.platforms import red_first

from .helpers import TempHomeTestCase, git, make_repo

PYTEST = importlib.util.find_spec("pytest") is not None
BUG = "def total(items):\n    return sum(items[1:])\n"
FIX = "def total(items):\n    return sum(items)\n"
TEST = "from shop.cart import total\n\n\ndef test_total():\n    assert total({}) == {}\n"


class ProofTestCase(TempHomeTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.root = make_repo(self.tmp / "app")

    def write(self, files: dict[str, str]) -> None:
        for name, text in files.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")

    def prove(self, before: dict[str, str], after: dict[str, str]) -> red_first.Proof | None:
        self.write(before)
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "init")
        base = snapshot.write_tree(self.root)
        self.write(after)
        ctx = build_context(self.root, base, snapshot.write_tree(self.root))
        cfg = deep_merge(DEFAULT_GLOBAL, DEFAULT_PROJECT)
        cfg = deep_merge(cfg, {"python": {"interpreter": sys.executable}})
        proof = red_first.measure(self.root, ctx, cfg, minutes=1)
        for name, text in after.items():
            self.assertEqual((self.root / name).read_text(encoding="utf-8"), text)
        return proof


@unittest.skipUnless(PYTEST, "needs pytest")
class PythonProofTests(ProofTestCase):
    before = {
        "pyproject.toml": "[tool.pytest.ini_options]\npythonpath = ['.']\n",
        ".gitignore": "__pycache__/\n",
        "shop/__init__.py": "",
        "shop/cart.py": BUG,
        "tests/test_cart.py": TEST.format("[0, 1]", 1),
    }

    def test_a_test_that_shows_the_bug(self) -> None:
        after = {"shop/cart.py": FIX, "tests/test_cart.py": TEST.format("[2, 1]", 3)}
        proof = self.prove(self.before, after)
        assert proof is not None
        self.assertEqual(proof.status, "PROVEN", proof.message)
        self.assertIn("fails on the old code: test_total failed", proof.message)
        self.assertEqual(proof.problems(), [])

    def test_a_test_that_passes_with_the_bug_too(self) -> None:
        after = {"shop/cart.py": FIX, "tests/test_more.py": TEST.format("[0, 5]", 5)}
        proof = self.prove(self.before, after)
        assert proof is not None
        self.assertEqual(proof.status, "UNPROVEN", proof.message)
        self.assertIn("tests/test_more.py", proof.message)
        self.assertIn("[bug fix] its tests pass on the old code too", proof.problems()[0])

    def test_a_test_of_something_new_says_nothing(self) -> None:
        after = {
            "shop/cart.py": FIX + "\n\ndef count(items):\n    return len(items)\n",
            "tests/test_more.py": "from shop.cart import count\n\n\ndef test_a():\n"
            "    assert count([1]) == 1\n",
        }
        proof = self.prove(self.before, after)
        assert proof is not None
        self.assertEqual(proof.status, "UNKNOWN", proof.message)
        self.assertEqual(proof.problems(), [])

    def test_no_test_and_no_code(self) -> None:
        proof = self.prove(self.before, {"shop/cart.py": FIX})
        assert proof is not None
        self.assertEqual(proof.status, "NO_TEST")
        self.assertIsNone(self.prove({"README.md": "a\n"}, {"README.md": "b\n"}))


@unittest.skipUnless(shutil.which("npm"), "needs Node.js")
class JavaScriptProofTests(ProofTestCase):
    def test_a_test_that_shows_the_bug(self) -> None:
        test = (
            "import assert from 'node:assert';\nimport test from 'node:test';\n"
            "import {{ sum }} from '../src/sum.js';\n"
            "test('sum', () => assert.equal(sum({}), {}));\n"
        )
        manifest = {"name": "a", "type": "module", "scripts": {"test": "node --test"}}
        before = {
            "package.json": json.dumps(manifest),
            "src/sum.js": "export const sum = (a) => a[0] + a[0];\n",
            "test/sum.test.js": test.format("[1, 1]", 2),
        }
        fix = "export const sum = (a) => a[0] + a[1];\n"
        after = {"src/sum.js": fix, "test/sum.test.js": test.format("[1, 2]", 3)}
        proof = self.prove(before, after)
        assert proof is not None
        self.assertEqual(proof.status, "PROVEN", proof.message)


class WithoutTestsTests(ProofTestCase):
    def test_a_project_without_tests_is_left_alone(self) -> None:
        before = {"package.json": '{"name": "a"}', "a.js": "let a = 1;\n"}
        self.assertIsNone(self.prove(before, {"a.js": "let a = 2;\n"}))


if __name__ == "__main__":
    unittest.main()
