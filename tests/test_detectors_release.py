"""The `release-impact` check: new packages, lock files and new variables of the environment."""

from __future__ import annotations

import json

from .helpers import git
from .test_detectors import DetectorTestCase

NAME = "release-impact"
LOCK = """lockfileVersion: '9.0'

importers:

  .: {}

  packages/ui:
    dependencies:
      clsx:
        specifier: ^2.0.0
        version: 2.1.1
"""
PYPROJECT = """[project]
name = "shop"
dependencies = [
    "django>=6",
]

[project.optional-dependencies]
pdf = ["reportlab"]

[dependency-groups]
dev = ["pytest"]
"""
POETRY = """[tool.poetry]
name = "shop"

[tool.poetry.dependencies]
python = "^3.12"
django = "^6.0"

[tool.poetry.group.dev.dependencies]
pytest = "^9.0"
"""


def package(**packages: str) -> str:
    return json.dumps({"name": "x", "dependencies": packages}, indent=2) + "\n"


class ReleaseTestCase(DetectorTestCase):
    def told(self, start: str = "") -> list[str]:
        return [
            f"{f.where()} {f.message}" for f in self.findings(NAME) if f.message.startswith(start)
        ]


class LockFileTests(ReleaseTestCase):
    files = {
        "package.json": package(next="^16.0.0"),
        "pnpm-lock.yaml": LOCK,
        "packages/ui/package.json": package(clsx="^2.0.0"),
        "templates/blank/package.json": package(react="^19.0.0"),
        "docs/package.json": package(astro="^6.0.0"),
        "docs/package-lock.json": '{"packages": {}}\n',
        "old/package.json": package(),
        "old/yarn.lock": '# yarn lockfile v1\n\n\n"lodash@^4.17.21":\n  version "4.17.21"\n',
        "old/packages/a/package.json": package(lodash="^4.17.21"),
        "old/examples/b/package.json": package(moment="^2.30.1"),
    }

    def test_a_lock_file_that_stayed_behind(self) -> None:
        change = "The dependencies changed, but {} did not."
        for path, lock in (
            ("package.json", "pnpm-lock.yaml"),
            ("packages/ui/package.json", "pnpm-lock.yaml"),
            ("docs/package.json", "docs/package-lock.json"),
            ("old/packages/a/package.json", "old/yarn.lock"),
        ):
            with self.subTest(path):
                self.write(path, package(clsx="^2.1.0"))
                self.assertEqual([f"{path} {change.format(lock)}"], self.told("The dependencies"))
                git(self.root, "checkout", "-q", "--", path)

    def test_a_template_is_no_part_of_the_workspace(self) -> None:
        self.write("templates/blank/package.json", package(react="^19.1.0"))
        self.write("old/examples/b/package.json", package(moment="^2.31.0"))
        self.assertEqual([], self.told("The dependencies"))

    def test_a_lock_file_that_changed_too(self) -> None:
        self.write("packages/ui/package.json", package(clsx="^2.1.0"))
        self.write("pnpm-lock.yaml", LOCK.replace("^2.0.0", "^2.1.0"))
        self.assertEqual([], self.told("The dependencies"))


class NewPackageTests(ReleaseTestCase):
    files = {
        "package.json": package(next="^16.0.0"),
        "packages/ui/package.json": package(clsx="^2.0.0"),
        "requirements.txt": "django==6.0\n",
        "requirements/base.txt": "Pillow==12.0\ndjango_filter==25.1\n",
        "api/pyproject.toml": PYPROJECT,
        "jobs/pyproject.toml": POETRY,
    }

    def test_a_package_that_another_part_asks_for_already(self) -> None:
        self.write(
            "package.json",
            package(next="^16.0.0", clsx="^2.0.0", ui="workspace:*", icons="portal:../icons"),
        )
        self.assertEqual([], self.told("New dependency"))
        self.write("package.json", package(next="^16.0.0", dayjs="^1.11.0"))
        self.assertEqual(
            ["package.json:5 New dependency: dayjs ^1.11.0."], self.told("New dependency")
        )

    def test_a_python_package_that_moved_to_another_file(self) -> None:
        self.write("requirements/base.txt", "")
        self.write("requirements.txt", "# pictures\npillow==12.1\ndjango-filter\ndjango==6.0\n")
        self.assertEqual([], self.told("New dependency"))
        self.write("requirements.txt", "django==6.0\npolars==2.0\n")
        self.assertEqual(["requirements.txt:2 New dependency: polars."], self.told("New dep"))

    def test_a_package_in_a_pyproject(self) -> None:
        self.write(
            "api/pyproject.toml",
            PYPROJECT.replace('"django>=6",', '"django>=6.1",\n    "httpx[http2]>=1",')
            .replace('["reportlab"]', '["reportlab", "pypdf"]')
            .replace('["pytest"]', '["pytest", "Freeze_Gun"]')
            .replace('name = "shop"', 'name = "shop"\nkeywords = ["orders"]'),
        )
        self.write("jobs/pyproject.toml", POETRY + 'factory-boy = "^4.0"\n')
        self.assertEqual(
            [
                "api/pyproject.toml New dependency: freeze-gun.",
                "api/pyproject.toml New dependency: pypdf.",
                "api/pyproject.toml:6 New dependency: httpx.",
                "jobs/pyproject.toml:10 New dependency: factory-boy.",
            ],
            sorted(self.told("New dependency")),
        )

    def test_a_pyproject_that_nobody_can_read(self) -> None:
        self.write("api/pyproject.toml", PYPROJECT + "\n[broken\n")
        self.assertEqual([], self.told("New dependency"))


class NewVariableTests(ReleaseTestCase):
    files = {
        ".env.example": "API_URL=\n",
        "apps/web/.env.sample": "WEB_KEY=\n",
        "src/old.ts": "const a = process.env.OLD_NAME;\n",
    }

    def test_what_a_server_must_be_told(self) -> None:
        self.write(
            "src/a.ts",
            "const a = process.env.PAY_REGION;\nconst b = import.meta.env.VITE_MAP;\n"
            "const c = process.env.PAY_REGION;\n",
        )
        self.write("jobs/a.py", "import os\n\nKEY = os.environ['MAIL_KEY']\n")
        found = self.findings(NAME)
        self.assertEqual(
            [
                "jobs/a.py:3 New environment variable: MAIL_KEY.",
                "src/a.ts:1 New environment variable: PAY_REGION.",
                "src/a.ts:2 New environment variable: VITE_MAP.",
            ],
            sorted(f"{f.where()} {f.message}" for f in found),
        )
        self.assertIn("add it to .env.example", found[0].hint)

    def test_names_that_are_known_or_that_the_system_gives(self) -> None:
        self.write(
            "src/a.ts",
            "const a = [process.env.API_URL, process.env.WEB_KEY, process.env.NODE_ENV];\n"
            "const b = [process.env.NO_COLOR, process.env.EDITOR, process.env.LOCALAPPDATA];\n",
        )
        self.write("src/old.ts", "const a = process.env.OLD_NAME ?? '';\n")
        self.assertEqual([], self.told())

    def test_code_that_no_server_runs(self) -> None:
        for path in ("scripts/build.js", ".github/label.js", "vite.config.ts", "e2e/a.spec.ts"):
            self.write(path, "const a = process.env.SOME_TOKEN;\n")
        self.assertEqual([], self.told("New environment"))


class NoLockFileTests(ReleaseTestCase):
    def test_nothing_stayed_behind(self) -> None:
        self.write("package.json", package(next="^16.0.0"))
        self.assertEqual([], self.told("The dependencies"))
