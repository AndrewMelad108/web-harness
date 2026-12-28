"""Python web services: the project model, the import graph, the zero-token checks (with a
fake interpreter and, for the syntax check, the real one) and the doctor."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any
from unittest import mock

from web_harness import proc
from web_harness.core import snapshot
from web_harness.detectors.base import build_context
from web_harness.platforms import detect
from web_harness.platforms.python import checks
from web_harness.platforms.python import doctor as py_doctor
from web_harness.platforms.python import project as py_project
from web_harness.platforms.python.graph import PyGraph

from .helpers import TempHomeTestCase, git, make_repo

FILES = {
    ".gitignore": ".venv/\n",
    "manage.py": "print('django')\n",
    "requirements.txt": "Django==5.2.1\npytest\nruff\n",
    "pyproject.toml": (
        "[tool.ruff]\nline-length = 100\n[tool.ruff.format]\n[tool.mypy]\n"
        "[tool.pytest.ini_options]\n"
    ),
    "shop/__init__.py": "",
    "shop/models.py": "class Order:\n    pass\n",
    "shop/prices.py": "def total(items):\n    return sum(items)\n",
    "shop/views.py": "from shop.prices import total\n\nPAGE = total([1])\n",
    "shop/tests/__init__.py": "",
    "shop/tests/test_views.py": (
        "from shop.views import PAGE\n\n\ndef test_page():\n    assert PAGE\n"
    ),
    "shop/tests/test_other.py": "def test_other():\n    assert True\n",
}
ALL = list(checks.MODULES)
REAL_RUN = proc.run  # git keeps working while the project's Python is faked


def write(root: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def result(stdout: str = "", code: int = 0, stderr: str = "") -> proc.Result:
    return proc.Result([], code, stdout, stderr, 0.1)


class FakePython:
    """Answers the project's interpreter from a script, and records what it ran."""

    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.installed = ALL
        self.answers: dict[str, proc.Result] = {}
        self.before: dict[str, proc.Result] = {}  # answers in a copy from before the change
        self.formatted: set[str] = set()  # texts that are formatted
        self.junit = ""

    def __call__(self, argv: list[str], **kw: Any) -> proc.Result:
        if argv[0] == "git":
            return REAL_RUN(argv, **kw)
        args = argv[1:]
        self.calls.append(args)
        if args[0] == "-c":
            if args[1] == checks.FIND:
                return result(json.dumps(self.installed))
            return REAL_RUN([sys.executable, *args], **kw)  # the syntax check, for real
        name = args[1]
        if args[:3] == ["-m", "ruff", "format"]:
            text = str(kw.get("input_text"))
            return result(text if text in self.formatted else text + "# tidy\n")
        if name == "pytest" and self.junit:
            report = next(a for a in args if a.startswith("--junitxml="))
            Path(report.split("=", 1)[1]).write_text(self.junit, encoding="utf-8")
        if "wh-strength-" in str(kw.get("cwd")):
            return self.before.get(name, result())
        if name == "flake8" and not any(a.endswith(".py") for a in args):
            return self.answers.get("flake8 folders", result())
        return self.answers.get(name, result())

    def tools(self) -> list[str]:
        return [args[1] for args in self.calls if args[0] != "-c"]


class ServiceCase(TempHomeTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.root = make_repo(self.tmp / "api").resolve()
        write(self.root, FILES)
        write(self.root, {".venv/pyvenv.cfg": "", ".venv/bin/python": ""})
        write(self.root, {".venv/Scripts/python.exe": ""})
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "init")
        self.base = snapshot.write_tree(self.root)
        self.fake = FakePython()
        patcher = mock.patch.object(checks.proc, "run", side_effect=self.fake)
        patcher.start()
        self.addCleanup(patcher.stop)

    def check(self, done: tuple[str, ...] = ("compile", "lint", "impacted_tests", "style")) -> Any:
        ctx = build_context(self.root, self.base, snapshot.write_tree(self.root))
        cfg = {"checks": {"definition_of_done": list(done)}}
        outcome = checks.check(self.root, ctx, cfg, timeout_s=60, wait_for_lock_s=5)
        assert outcome is not None
        return outcome


class ProjectTests(ServiceCase):
    def test_the_service(self) -> None:
        [service] = py_project.load(self.root)
        self.assertEqual((service.rel, service.framework), ("", "Django"))
        self.assertTrue(service.ruff and service.ruff_format and service.mypy and service.pytest)
        self.assertFalse(service.flake8 or service.black or service.isort)
        self.assertIsNotNone(service.manage)
        assert service.python is not None
        self.assertIn(".venv", service.python.parts)
        self.assertEqual(detect.detect(self.root).platforms, ["python"])

    def test_a_requirements_folder_belongs_to_its_project(self) -> None:
        root = make_repo(self.tmp / "split").resolve()
        write(root, {"requirements/requirements.txt": "Django==5.2\npytest\n"})
        write(root, {"requirements/test-requirements.txt": "pytest\n", "src/manage.py": ""})
        [service] = py_project.load(root)
        self.assertEqual((service.rel, service.framework, service.pytest), ("src", "Django", True))
        plan = checks.plan_checks([service], [("requirements/requirements.txt", "M")])
        self.assertEqual([(p.service.rel, p.tests) for p in plan.services], [("src", [])])

        root = make_repo(self.tmp / "flat").resolve()
        write(root, {"requirements/base.txt": "fastapi\n", "app/main.py": ""})
        [service] = py_project.load(root)
        self.assertEqual((service.rel, service.framework), ("", "FastAPI"))
        self.assertEqual(service.evidence, "requirements/base.txt")

    def test_the_configured_interpreter_wins(self) -> None:
        cfg = {"python": {"interpreter": "tools/python"}}
        [service] = py_project.load(self.root, cfg)
        self.assertIsNone(service.python, "a missing one is not replaced in silence")
        write(self.root, {"tools/python": ""})
        [service] = py_project.load(self.root, cfg)
        self.assertEqual(service.python, self.root / "tools/python")

    def test_which_tests_reach_a_change(self) -> None:
        graph = PyGraph(self.root)
        self.assertEqual(graph.tests_for(["shop/prices.py"]), ["shop/tests/test_views.py"])
        self.assertEqual(
            graph.tests_for(["shop/tests/test_other.py"]), ["shop/tests/test_other.py"]
        )

    def test_a_file_nothing_imports_runs_the_tests_of_its_folder(self) -> None:
        write(self.root, {"shop/pages.py": "def home(request):\n    return 1\n", "run.py": ""})
        graph = PyGraph(self.root)
        self.assertEqual(
            graph.tests_for(["shop/pages.py"]),
            ["shop/tests/test_other.py", "shop/tests/test_views.py"],
        )
        self.assertEqual(graph.tests_for(["run.py"]), [], "not the whole project")

    def test_a_fixture_leads_to_the_tests_below_it(self) -> None:
        write(
            self.root,
            {
                "api/main.py": "from api import orders\n",
                "api/orders.py": "",
                "tests/conftest.py": "from api.main import app\n",
                "tests/api/test_orders.py": "def test_a(client): ...\n",
                "other/test_apart.py": "",
            },
        )
        graph = PyGraph(self.root)
        self.assertEqual(graph.tests_for(["api/orders.py"]), ["tests/api/test_orders.py"])

    def test_a_service_behind_a_router_reaches_the_tests_of_the_api(self) -> None:
        write(
            self.root,
            {
                "api/booking.py": "",
                "api/prices.py": "",
                "api/lessons.py": "from . import booking, prices\n",
                "api/main.py": "from . import lessons\n",
                "tests/conftest.py": "from api.main import app\n",
                "tests/test_lessons.py": "def test_a(client): ...\n",
                "tests/test_prices.py": "from api import prices\n",
            },
        )
        graph = PyGraph(self.root)
        everything = ["tests/test_lessons.py", "tests/test_prices.py"]
        self.assertEqual(graph.tests_for(["api/booking.py"]), everything)
        self.assertEqual(graph.tests_for(["api/prices.py"]), ["tests/test_prices.py"], "a near one")


class CheckTests(ServiceCase):
    def test_a_passing_run(self) -> None:
        text = "def total(items):\n    return sum(items) + 1\n"
        self.fake.formatted = {text}
        write(self.root, {"shop/prices.py": text})
        outcome = self.check()
        self.assertEqual(outcome.status, "PASS", outcome.problems)
        self.assertEqual(self.fake.tools(), ["ruff", "ruff", "mypy", "check", "pytest"])
        self.assertEqual(self.fake.calls[-1][-1], "shop/tests/test_views.py")
        self.assertEqual(
            outcome.plan.tasks,
            ["syntax, lint and formatting: 1 file(s)", "manage.py check", "tests: 1 file(s)"],
        )

    def test_a_syntax_error_stops_the_run(self) -> None:
        write(self.root, {"shop/prices.py": "def total(items)\n    return 1\n"})
        outcome = self.check()
        [problem] = outcome.problems
        self.assertEqual(
            (problem.kind, problem.file, problem.line), ("compile", "shop/prices.py", 1)
        )
        self.assertEqual(self.fake.tools(), [])

    def test_lint_counts_on_added_lines(self) -> None:
        write(self.root, {"shop/prices.py": FILES["shop/prices.py"] + "import os\n"})
        name = str(self.root / "shop/prices.py")
        self.fake.answers["ruff"] = result(
            json.dumps(
                [
                    {"filename": name, "location": {"row": 3}, "code": "F401", "message": "unused"},
                    {"filename": name, "location": {"row": 1}, "code": "D103", "message": "doc"},
                ]
            ),
            1,
        )
        outcome = self.check(("lint",))
        self.assertEqual(
            [(p.kind, p.line, p.message) for p in outcome.problems], [("lint", 3, "unused (F401)")]
        )

    def test_formatting_only_where_the_file_was_formatted(self) -> None:
        self.fake.formatted = {FILES["shop/prices.py"]}
        write(
            self.root,
            {
                "shop/prices.py": "def total(items): return sum(items)\n",
                "shop/views.py": "PAGE=1\n",
            },
        )
        outcome = self.check(("style",))
        self.assertEqual([p.file for p in outcome.problems], ["shop/prices.py"])
        self.assertIn("ruff format shop/prices.py", outcome.problems[0].message)

    def test_a_model_change_needs_its_migration(self) -> None:
        text = "class Order:\n    paid = True\n"
        self.fake.formatted = {text}
        write(self.root, {"shop/models.py": text})
        self.fake.answers["makemigrations"] = result(
            "Migrations for 'shop':\n  shop/migrations/0002_order_paid.py\n    + Add field\n", 1
        )
        outcome = self.check()
        [problem] = outcome.problems
        self.assertIn("without its migration (shop/migrations/0002_order_paid.py)", problem.message)
        made = next(args for args in self.fake.calls if args[1] == "makemigrations")
        self.assertEqual(made[2:], ["--check", "--dry-run"], "the harness writes no migration")

    def test_migrations_that_were_missing_before(self) -> None:
        text = "class Order:\n    paid = True\n"
        self.fake.formatted = {text}
        write(self.root, {"shop/models.py": text})
        old = (
            "Migrations for 'billing':\n  billing/migrations/0003_alter_deleted.py\n"
            "    ~ Alter field deleted on invoice\n"
            "Migrations for 'shop':\n  shop/migrations/0002_alter_deleted.py\n"
            "    ~ Alter field deleted on order\n"
        )
        self.fake.before["makemigrations"] = result(old, 1)
        self.fake.answers["makemigrations"] = result(old, 1)
        outcome = self.check()
        self.assertEqual(outcome.problems, [])
        self.assertTrue(any("before this change: billing, shop." in n for n in outcome.notes))
        self.fake.answers["makemigrations"] = result(old + "    + Add field paid to order\n", 1)
        [problem] = self.check().problems
        self.assertIn("(shop/migrations/0002_alter_deleted.py)", problem.message)

    def test_flake8_leaves_an_excluded_folder_alone(self) -> None:
        write(
            self.root,
            {
                "pyproject.toml": "[project]\nname = 'api'\n",
                ".flake8": "[flake8]\nexclude = */migrations/\n",
                "shop/prices.py": "import os\n",
                "shop/migrations/0002_x.py": "x = 1\n",
                "top.py": "import re\n",
            },
        )
        long = "shop/migrations/0002_x.py:1:1: E501 line too long\n"
        used = "shop/prices.py:1:1: F401 'os' imported but unused\n"
        self.fake.answers["flake8"] = result(
            long + used + "top.py:1:1: F401 're' imported but unused\n", 1
        )
        self.fake.answers["flake8 folders"] = result(used, 1)
        outcome = self.check(("lint",))
        self.assertEqual(sorted(p.file for p in outcome.problems), ["shop/prices.py", "top.py"])

    def test_failing_tests_and_a_missing_database(self) -> None:
        write(self.root, {"shop/prices.py": "def total(items):\n    return 0\n"})
        self.fake.junit = (
            "<testsuites><testsuite><testcase name='test_page'><failure message='assert 0'>"
            "def test_page():\n&gt;   assert PAGE\nE   assert 0\n\n"
            "shop/tests/test_views.py:5: AssertionError</failure></testcase></testsuite>"
            "</testsuites>"
        )
        self.fake.answers["pytest"] = result("1 failed", 1)
        outcome = self.check(("impacted_tests",))
        [problem] = outcome.problems
        self.assertEqual(
            (problem.kind, problem.file, problem.line), ("test", "shop/tests/test_views.py", 5)
        )
        self.assertIn("test_page failed: assert 0", problem.message)
        self.fake.junit = ""
        self.fake.answers["pytest"] = result("", 1, "psycopg: connection refused\n")
        self.assertEqual(self.check(("impacted_tests",)).status, "ENVIRONMENT")

    def test_a_tool_that_is_not_installed_is_only_noted(self) -> None:
        self.fake.installed = ["pytest"]
        write(self.root, {"shop/prices.py": "def total(items):\n    return 0\n"})
        outcome = self.check()
        self.assertEqual(outcome.status, "PASS", outcome.problems)
        notes = "\n".join(outcome.notes)
        self.assertIn("Ruff is set up but not installed", notes)
        self.assertIn("mypy is set up but not installed", notes)

    def test_no_environment(self) -> None:
        write(self.root, {"shop/prices.py": "def total(items):\n    return 0\n"})
        with mock.patch.object(py_project.PyService, "python", None):
            outcome = self.check()
        self.assertEqual(outcome.status, "ENVIRONMENT")
        self.assertIn("No virtual environment was found", outcome.problems[0].message)


class DoctorTests(ServiceCase):
    def test_doctor(self) -> None:
        self.fake.installed = ["ruff", "django"]
        self.fake.answers = {}

        def run(argv: list[str], **kw: Any) -> proc.Result:
            if argv[1:] == ["--version"]:
                return result("Python 3.13.1\n")
            return self.fake(argv, **kw)

        with mock.patch.object(py_doctor.proc, "run", side_effect=run):
            lines = {c.name: c for c in py_doctor.run(self.root)}
        self.assertIn("Python 3.13.1", lines["Python"].detail)
        self.assertIn("checks use ruff, django", lines["Python"].detail)
        self.assertIn("not installed: mypy, pytest", lines["Python tools"].detail)
        with mock.patch.object(py_project.PyService, "python", None):
            [missing] = py_doctor.run(self.root)
        self.assertFalse(missing.ok)


class RealInterpreterTests(TempHomeTestCase):
    """The checks with a real (empty) virtual environment: only the standard library."""

    def test_syntax_with_the_projects_python(self) -> None:
        root = make_repo(self.tmp / "api").resolve()
        write(root, {"requirements.txt": "flask\n", "app.py": "X = 1\n", ".gitignore": ".venv/\n"})
        subprocess.run(
            [sys.executable, "-m", "venv", "--without-pip", str(root / ".venv")], check=True
        )
        git(root, "add", "-A")
        git(root, "commit", "-q", "-m", "init")
        base = snapshot.write_tree(root)
        write(root, {"app.py": "X = (1\n"})
        ctx = build_context(root, base, snapshot.write_tree(root))
        outcome = checks.check(root, ctx, {}, timeout_s=60)
        assert outcome is not None
        self.assertEqual(outcome.status, "FAIL")
        self.assertEqual((outcome.problems[0].file, outcome.problems[0].line), ("app.py", 1))
