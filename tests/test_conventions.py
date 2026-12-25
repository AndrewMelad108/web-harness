"""Commit, branch and pull request conventions learned from git history."""

from __future__ import annotations

import json
from pathlib import Path

from web_harness import conventions
from web_harness.conventions import Conventions, suggest_commit
from web_harness.platforms.js import project as js_project
from web_harness.platforms.js import stack as js_stack
from web_harness.platforms.python import project as python_project
from web_harness.platforms.python import stack as python_stack
from web_harness.sources import Sources

from .helpers import TempHomeTestCase, git, make_repo


def commit_all(root: Path, *subjects: str) -> None:
    git(root, "config", "user.email", "test@example.com")
    git(root, "config", "user.name", "Test")
    for subject in subjects:
        git(root, "commit", "-q", "--allow-empty", "-m", subject)


class DetectTests(TempHomeTestCase):
    def test_conventional_commits_branches_and_templates(self) -> None:
        root = make_repo(self.tmp / "app")
        commit_all(
            root,
            "feat(login): add biometric login",
            "fix(home): crash on resize",
            "chore: bump dependencies",
            "Merge stuff",
            "feat(cart): totals",
        )
        for branch in ("feature/a", "feature/b", "fix/c", "fix/d", "dependabot/x", "dependabot/y"):
            git(root, "branch", branch)
        (root / ".github").mkdir()
        (root / ".github/pull_request_template.md").write_text("## What\n", encoding="utf-8")
        conv = conventions.detect(root)
        self.assertEqual(conv.commits, 5)
        self.assertEqual(conv.style, "conventional")
        self.assertFalse(conv.ticket_in_scope)
        self.assertEqual(sorted(conv.branch_prefixes), ["feature/", "fix/"])
        self.assertEqual(conv.pr_template, ".github/pull_request_template.md")
        lines = "\n".join(conventions.describe(conv))
        self.assertIn("Conventional Commits", lines)
        self.assertIn("feature/", lines)
        self.assertIn(".github/pull_request_template.md", lines)

    def test_ticket_first_style_and_its_format(self) -> None:
        root = make_repo(self.tmp / "app")
        commit_all(root, "[SR-1] Add login", "[SR-22] Fix crash", "[SR-3] UTF-8 names", "UTF-8 fix")
        conv = conventions.detect(root)
        self.assertEqual(conv.style, "ticket")
        self.assertEqual(conv.ticket_prefix, "SR")
        self.assertEqual(conv.ticket_format, "[{key}] ")
        self.assertIn("[SR-123] summary", "\n".join(conventions.describe(conv)))

    def test_ticket_keys_as_conventional_scopes(self) -> None:
        root = make_repo(self.tmp / "app")
        commit_all(root, "feat(SR-1): login", "fix(SR-2): crash", "chore: deps")
        conv = conventions.detect(root)
        self.assertTrue(conv.ticket_in_scope)

    def test_free_style_and_no_history(self) -> None:
        root = make_repo(self.tmp / "app")
        self.assertEqual(
            conventions.describe(conventions.detect(root)), ["- Commits: no history yet [unsure]"]
        )
        commit_all(root, "Added login", "fixed the crash", "more work")
        conv = conventions.detect(root)
        self.assertEqual(conv.style, "free")
        self.assertIn("[unsure]", conventions.describe(conv)[0])


class SuggestTests(TempHomeTestCase):
    def test_conventional(self) -> None:
        conv = Conventions(commits=10, style="conventional")
        self.assertEqual(
            suggest_commit(conv, task_type="feature", title="Add dark mode"), "feat: add dark mode"
        )
        self.assertEqual(
            suggest_commit(conv, task_type="bugfix", title="RTL crash in settings."),
            "fix: RTL crash in settings",
        )
        self.assertEqual(
            suggest_commit(conv, task_type="upgrade", title="React 19.3"), "build: react 19.3"
        )
        scoped = Conventions(
            commits=10, style="conventional", ticket_in_scope=True, ticket_prefix="SR"
        )
        self.assertEqual(
            suggest_commit(scoped, task_type="feature", title="Login", request="Ticket SR-41"),
            "feat(SR-41): login",
        )

    def test_ticket_and_free(self) -> None:
        ticket = Conventions(
            commits=10, style="ticket", ticket_prefix="SR", ticket_format="{key}: "
        )
        self.assertEqual(
            suggest_commit(ticket, task_type="feature", title="SR-7 Login"), "SR-7: Login"
        )
        self.assertEqual(
            suggest_commit(ticket, task_type="feature", title="Login"), "SR-<number>: Login"
        )
        free = Conventions(commits=10, style="free")
        self.assertEqual(suggest_commit(free, task_type="feature", title="Login"), "Login")
        self.assertEqual(
            suggest_commit(free, task_type="feature", title="Hash", request="use SHA-256"),
            "Hash",
        )
        keyed = Conventions(commits=10, style="free", ticket_prefix="APP")
        self.assertEqual(
            suggest_commit(keyed, task_type="feature", title="Login", request="for APP-9"),
            "APP-9 Login",
        )


def write(root: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")


class StackTests(TempHomeTestCase):
    """The understanding file: what the project already uses."""

    def js(self, files: dict[str, str]) -> str:
        root = make_repo(self.tmp / "app")
        write(root, files)
        project = js_project.load(root)
        assert project is not None
        return "\n".join(js_stack.describe(root, project, Sources(root)))

    def test_a_next_app(self) -> None:
        package = {
            "name": "shop",
            "scripts": {"test": "vitest run"},
            "dependencies": {
                "next": "^16.0.0",
                "react": "19.3.1",
                "react-dom": "19.3.1",
                "next-intl": "4",
                "zustand": "5",
                "@tanstack/react-query": "5",
                "tailwindcss": "4",
                "zod": "4",
                "@prisma/client": "7",
            },
            "devDependencies": {"typescript": "5", "vitest": "5", "@playwright/test": "1.66"},
        }
        lines = self.js(
            {
                "package.json": json.dumps(package),
                "pnpm-lock.yaml": "lockfileVersion: '9.0'\n",
                "tsconfig.json": "{}\n",
                "eslint.config.mjs": "export default [];\n",
                "playwright.config.ts": "export default {};\n",
                "app/page.tsx": "export default function Page() { return null; }\n",
                "app/page.test.tsx": "test('x', () => {});\n",
                "components.json": "{}\n",
                "components/ui/button.tsx": "export const Button = () => null;\n",
                "messages/en.json": '{"a": "A"}\n',
                "messages/ar.json": '{"a": "أ"}\n',
            }
        )
        for expected in (
            "shop: Next.js ^16.0.0, React 19.3.1, TypeScript",
            "App Router: components are server components",
            "Checks: tsc, ESLint, Vitest, Playwright (browser tests)",
            "State: Zustand; Data: TanStack Query; UI: Tailwind CSS; "
            "Forms and validation: Zod; Database: Prisma",
            "`pnpm add`",
            "Translations with next-intl: JSON files in messages (ar, en)",
            "shadcn/ui (components.json), components in components/ui/",
            "Tests: 1 test file",
        ):
            self.assertIn(expected, lines)

    def test_a_workspace(self) -> None:
        lines = self.js(
            {
                "package.json": '{"name": "root", "private": true, "workspaces": ["apps/*"]}',
                "package-lock.json": "{}",
                "apps/web/package.json": '{"name": "web", "dependencies": {"vue": "3.6"}}',
                "apps/api/package.json": '{"name": "api", "dependencies": {"express": "5"}}',
            }
        )
        self.assertIn("A workspace of 2 packages", lines)
        self.assertIn("- apps/web/ (web): Vue 3.6 [detected]", lines)
        self.assertIn("- apps/api/ (api): Express", lines)
        self.assertNotIn("Translations", lines)
        self.assertNotIn("Design system", lines)

    def test_a_django_service(self) -> None:
        root = make_repo(self.tmp / "api")
        write(
            root,
            {
                "manage.py": "",
                "requirements.txt": "Django==5.2.1\ndjangorestframework==3.17\ncelery>=5\n",
                "pyproject.toml": "[tool.ruff]\nline-length = 100\n[tool.pytest.ini_options]\n",
                "orders/apps.py": "class OrdersConfig: ...\n",
                "orders/tests/test_api.py": "def test_x(): ...\n",
            },
        )
        services = python_project.load(root, {})
        lines = "\n".join(python_stack.describe(root, services, Sources(root)))
        for expected in (
            "The project's root: Django 5.2.1",
            "Checks: Ruff, manage.py check, pytest",
            "Libraries: Django REST framework, Celery",
            "Django apps (1): orders",
            "A model change needs its migration",
            "Tests: 1 test file",
        ):
            self.assertIn(expected, lines)


if __name__ == "__main__":
    import unittest

    unittest.main()
