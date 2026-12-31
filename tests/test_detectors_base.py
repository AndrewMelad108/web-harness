"""What the checks have in common: files that a tool wrote, lines, places, code without comments."""

from __future__ import annotations

import ast
import re
import unittest
import warnings
from pathlib import Path

from web_harness.core.report import findings_text
from web_harness.detectors.base import (
    DiffContext,
    FileChange,
    Finding,
    Severity,
    parse_unified_diff,
    places,
    split_lines,
)
from web_harness.detectors.facts import Facts
from web_harness.detectors.source import code_lines, python_tree

CODE = "export const total = (items) => items.length;\n" * 30


def new_file(path: str, text: str = CODE) -> FileChange:
    return FileChange("A", path, added=list(enumerate(split_lines(text), 1)), new_text=text)


def context(*changes: FileChange, base: tuple[str, ...] = ()) -> DiffContext:
    ctx = DiffContext(Path("."), "", "", list(changes))
    ctx.base_files = list(base)
    return ctx


class BuiltFileTests(unittest.TestCase):
    def built(self, path: str, text: str = CODE) -> bool:
        return new_file(path, text).built

    def test_the_name_of_what_a_build_tool_writes(self) -> None:
        for path in (
            "public/app.min.js",
            "web/assets/index-BZri4PDu.js",
            "static/chunks/main.4f2a9c1b.js",
            "dist/style-D4x9kQ2z.css",
        ):
            self.assertTrue(self.built(path), path)
        for path in (
            "src/app.js",
            "src/assets/index-tailwind.js",  # eight letters, but no number: a word
            "src/checkout/order-20260101.js",
            "assets/order-form.js",
            "docs/app.min.md",
        ):
            self.assertFalse(self.built(path), path)

    def test_a_library_of_others(self) -> None:
        for path in (
            "static/js/vendor/slider.js",
            "public/vendors/maps/map.js",
            "third_party/diff.js",
            "app/bower_components/a/a.js",
        ):
            self.assertTrue(self.built(path), path)
        # Here it is the part of a shop where people sell.
        self.assertFalse(self.built("src/vendor/orders.ts"))
        self.assertFalse(self.built("apps/vendors/page.tsx"))

        for start in ("/*!\n * jQuery JavaScript Library v3.7.1\n */\n", "/* Slider 2.0 */\n"):
            self.assertTrue(self.built("static/js/slider.js", start + CODE), start)
        for start in ("/* The slider of the shop. */\n", "// Node 24.1 is needed\n"):
            self.assertFalse(self.built("static/js/slider.js", start + CODE), start)

    def test_what_is_in_it(self) -> None:
        self.assertTrue(self.built("web/app.js", "var a=1;" * 1000))
        self.assertTrue(self.built("web/app.js", CODE + "var a = __webpack_require__(12);\n"))
        self.assertFalse(self.built("web/app.js", "var a=1;" * 20))
        self.assertFalse(self.built("data/cities.json", "[1]," * 1000))

    def test_a_file_that_is_too_large_to_read(self) -> None:
        change = FileChange("M", "web/app.js", added=[(1, "var a=1;" * 1000)])
        self.assertTrue(change.built)

    def test_the_checks_look_at_what_people_write(self) -> None:
        changes = [new_file("src/a.js"), new_file("static/a.min.js")]
        self.assertEqual(["src/a.js"], [c.path for c in context(*changes).written])


class LineTests(unittest.TestCase):
    def test_lines_are_counted_as_an_editor_counts_them(self) -> None:
        text = "one\x0c\ntwo\x85 and\u2028more\r\n\nfour"
        self.assertEqual(["one\x0c", "two\x85 and\u2028more", "", "four"], split_lines(text))
        self.assertEqual(["one"], split_lines("one\n"))
        self.assertEqual([], split_lines(""))

    def test_the_places_of_a_change(self) -> None:
        change = parse_unified_diff(
            "diff --git a/x.py b/x.py\n--- a/x.py\n+++ b/x.py\n"
            "@@ -2,2 +2 @@\n-one\n-two\n+both\n"
            "@@ -8,0 +8,2 @@\n+new\n+newer\n"
            "@@ -12 +12,0 @@\n-gone\n"
        )["x.py"]
        self.assertEqual(
            [
                ([(2, "one"), (3, "two")], [(2, "both")]),
                ([], [(8, "new"), (9, "newer")]),
                ([(12, "gone")], []),
            ],
            places(change),
        )


class SourceTests(unittest.TestCase):
    def test_python_without_what_only_talks_about_code(self) -> None:
        text = (
            '"""Never call eval() here."""\n'
            "from os import (\n    path,\n    system,\n)\n"
            "import json\n"
            "# eval(text)\n"
            'QUERY = """\nSELECT a  -- not a docstring\n"""\n'
            "run('# no comment', x)  # a comment\n"
        )
        lines = code_lines(text, ".py")
        self.assertEqual(len(text.split("\n")), len(lines))
        self.assertEqual(
            {8: 'QUERY = """', 9: "SELECT a  -- not a docstring", 10: '"""'},
            {n: line for n, line in enumerate(lines, 1) if line.strip() and n < 11},
        )
        self.assertEqual("run('# no comment', x)  ", lines[10])
        self.assertIn("import json", code_lines(text, ".py", imports=True))

    def test_scripts_without_what_only_talks_about_code(self) -> None:
        text = (
            "/* eval(a)\n   eval(b) */\n"
            "import { check } from './check';\n"
            "import {\n  other,\n} from './other';\n"
            "const fs = require('fs');\n"
            "const url = 'https://a.example/b'; // eval(c)\n"
            "const page = `// no comment`;\n"
        )
        lines = code_lines(text, ".ts")
        self.assertEqual(
            {8: "const url = 'https://a.example/b'; ", 9: "const page = `// no comment`;"},
            {n: line for n, line in enumerate(lines, 1) if line.strip()},
        )

    def test_a_python_file_is_read_without_a_warning(self) -> None:
        with warnings.catch_warnings(record=True) as told:
            warnings.simplefilter("always")
            self.assertIsInstance(python_tree('a = "\\d"\n'), ast.Module)
        self.assertEqual([], told)
        for broken in ("def a(:\n", "a = '\0'\n"):
            self.assertIsNone(python_tree(broken))


class FactsTests(unittest.TestCase):
    def facts(self, *paths: str) -> Facts:
        return Facts(context(base=paths))

    def test_the_files_of_the_project(self) -> None:
        known = self.facts(
            "b/package.json", "a.py", "node_modules/a/package.json", "web/dist/app.js",
            "vendor/x.py", "distance/a.py", "my-build/a.py", "a/.next/b.js", "package.json",
        )  # fmt: skip
        self.assertEqual(
            ["a.py", "b/package.json", "distance/a.py", "my-build/a.py", "package.json"],
            known.files,
        )
        self.assertEqual(["b/package.json", "package.json"], known.named("package.json", "none"))
        self.assertEqual(
            ["b/package.json", "package.json"], known.names_like(re.compile(r"package\.\w+"))
        )

    def test_a_deleted_file_is_no_part_of_it(self) -> None:
        change = FileChange("D", "a.py", old_text="")
        self.assertEqual(["b.py"], Facts(context(change, base=("a.py", "b.py"))).files)

    def test_languages(self) -> None:
        known = self.facts(
            "shop/locale/pt_BR/LC_MESSAGES/django.po", "web/locales/ar.ts", "web/locales/en-US.yml",
            "src/lang.ts",
        )  # fmt: skip
        self.assertEqual({"pt", "ar", "en"}, known.locales)


class ReportTests(unittest.TestCase):
    def finding(self, line: int, message: str = "TLS is off.", path: str = "a.py") -> Finding:
        return Finding("web-security", Severity.WARNING, path, message, line)

    def test_the_same_finding_is_one_line(self) -> None:
        found = [self.finding(3), self.finding(1, "Other."), self.finding(9, path="b.py")]
        self.assertEqual(
            "- [warning] a.py:3, b.py:9: TLS is off.\n- [warning] a.py:1: Other.",
            findings_text(found),
        )

    def test_many_places_and_many_findings(self) -> None:
        self.assertEqual(
            "- [warning] a.py:1, a.py:2, a.py:3, a.py:4, a.py:5, 3 more: TLS is off.",
            findings_text([self.finding(n) for n in range(1, 9)]),
        )
        many = [self.finding(n, f"Finding {n}.") for n in range(1, 9)]
        self.assertEqual(
            [
                "- [warning] a.py:1: Finding 1.",
                "- [warning] a.py:2: Finding 2.",
                "- ... and 6 more",
            ],
            findings_text(many, limit=2).split("\n"),
        )
        self.assertEqual("None.", findings_text([]))
