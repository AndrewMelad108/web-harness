"""The `untrusted-input` check on a change: which holes are told, and how."""

from __future__ import annotations

from web_harness.detectors import Severity

from .test_detectors import DetectorTestCase

NAME = "untrusted-input"
VIEW = """def show(request):
    name = request.GET["name"]
    cursor.execute(f"SELECT * FROM users WHERE name = '{name}'")
"""


class UntrustedInputTests(DetectorTestCase):
    files = {
        "old/views.py": VIEW,
        "lib/run.js": "exports.run = (code) => eval(code);\n",
        "db.py": "def find(name):\n    cursor.execute(f\"SELECT a FROM b WHERE c = '{name}'\")\n",
    }

    def lines(self) -> list[str]:
        return [f"{f.severity} {f.where()} {f.message}" for f in self.findings(NAME)]

    def test_a_new_hole(self) -> None:
        self.write("app/views.py", VIEW)
        self.write("app/user.js", "app.get('/', (req, res) => res.redirect(req.query.next));\n")
        found = self.findings(NAME)
        self.assertEqual(
            [("app/user.js", 1, Severity.WARNING), ("app/views.py", 3, Severity.CRITICAL)],
            sorted((f.file, f.line, f.severity) for f in found),
        )
        self.assertTrue(all(f.escalate and f.hint for f in found))

    def test_an_old_hole_is_not_told_again(self) -> None:
        self.write("old/views.py", "import os\n\n\n" + VIEW + "    return None\n")
        self.assertEqual([], self.lines())
        self.write("old/views.py", VIEW + "    os.system(name)\n")
        self.assertEqual(
            ["critical old/views.py:4 `name` comes from the visitor and runs in a shell."],
            self.lines(),
        )

    def test_the_same_hole_twice_is_a_new_one(self) -> None:
        self.write("old/views.py", VIEW + VIEW.replace("show", "other"))
        self.assertEqual(1, len(self.lines()))

    def test_into_a_file_that_did_not_change(self) -> None:
        self.write(
            "app.js",
            "const { run } = require('./lib/run');\n"
            "app.get('/', (req, res) => run(req.query.code));\n",
        )
        self.write(
            "views.py", "from db import find\ndef show(request):\n    find(request.GET['a'])\n"
        )
        self.assertEqual(
            [
                "critical app.js:2 `code` comes from the visitor and runs as code"
                " (run in lib/run.js).",
                "critical views.py:3 `a` comes from the visitor and becomes a part of an SQL query"
                " (find in db.py).",
            ],
            sorted(self.lines()),
        )

    def test_not_in_tests_nor_in_what_people_run_on_their_own_computer(self) -> None:
        route = "app.get('/', (req, res) => {{ fs.readFile(req.query.file); {} }});\n"
        self.write("tests/server.test.js", route.format("eval(req.query.code)"))
        self.write("scripts/serve.js", route.format(""))
        self.assertEqual([], self.lines())
        self.write("scripts/serve.js", route.format("eval(req.query.code)"))
        self.assertEqual(1, len(self.lines()))

    def test_the_values_of_a_migration_are_its_own(self) -> None:
        self.write(
            "app/migrations/0002_names.py",
            "def forwards(apps, schema_editor):\n"
            "    for name in NAMES:\n"
            "        schema_editor.execute(f\"UPDATE users SET a = '{name}'\")\n",
        )
        self.assertEqual([], self.lines())

    def test_html_in_a_page_and_in_a_mail(self) -> None:
        self.write("web/a.js", "export const show = (user) => { box.innerHTML = user.bio; };\n")
        self.write("emails/a.js", "export const show = (user) => { box.innerHTML = user.bio; };\n")
        self.assertEqual(
            [
                "warning web/a.js:1 `bio` goes into the page as HTML. What a person can write in it"
                " can bring a script."
            ],
            self.lines(),
        )

    def test_html_that_a_linter_told_about(self) -> None:
        self.write(
            "app/tags.py",
            "def show(user):\n"
            "    first = mark_safe(user.bio)  # noqa: S308 - cleaned when it is saved\n"
            "    second = mark_safe(user.bio)  # noqa: E501\n"
            "    return first, second\n\n\n"
            "def page(request):\n"
            "    return mark_safe(request.GET['a'])  # noqa: S308\n",
        )
        self.write(
            "app/bio.jsx",
            "export const Bio = ({ user }) => (\n"
            "  // eslint-disable-next-line react/no-danger\n"
            "  <p dangerouslySetInnerHTML={{ __html: user.bio }} />\n);\n",
        )
        self.assertEqual(
            ["app/tags.py:3", "app/tags.py:8"], sorted(f.where() for f in self.findings(NAME))
        )

    def test_a_file_that_moved(self) -> None:
        (self.root / "old/views.py").rename(self.root / "views.py")
        self.assertEqual([], self.lines())
