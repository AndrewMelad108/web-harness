"""Shared helpers for the test suite."""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import ModuleType
from unittest import mock

from web_harness.detectors.follow import Project


class TempHomeTestCase(unittest.TestCase):
    """Gives each test its own WEB_HARNESS_HOME and a scratch folder."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self._old_home = os.environ.get("WEB_HARNESS_HOME")
        os.environ["WEB_HARNESS_HOME"] = str(self.tmp / "home")
        # Never download skills in tests: setup offers them only when Node can install them.
        no_node = mock.patch(
            "web_harness.skills.install.node_problem", return_value="Node.js is not installed"
        )
        no_node.start()
        self.addCleanup(no_node.stop)
        # Nor Graphify and Claude Code's plugins: setup looks as on a computer without them.
        self.no_uv = mock.patch("web_harness.codemap.install_argv", return_value=None)
        self.no_uv.start()
        self.addCleanup(self.no_uv.stop)
        no_claude = mock.patch("web_harness.lsp.claude", return_value=None)
        no_claude.start()
        self.addCleanup(no_claude.stop)

    def tearDown(self) -> None:
        if self._old_home is None:
            os.environ.pop("WEB_HARNESS_HOME", None)
        else:
            os.environ["WEB_HARNESS_HOME"] = self._old_home
        self._tmp.cleanup()


def git(cwd: Path, *args: str) -> str:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
        "GIT_CONFIG_NOSYSTEM": "1",
    }
    out = subprocess.run(
        ["git", *args], cwd=cwd, env=env, capture_output=True, text=True, check=True
    )
    return out.stdout.strip()


def make_repo(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "core.autocrlf", "false")
    return root


_MARKED = re.compile(r"(?://|#|\{/\*) ! ([a-z, ]+?)(?: \*/\})?$")


class FollowTestCase(unittest.TestCase):
    """Follows small programs. A line that does harm says so at its end: `eval(code)  // ! code`."""

    follow: ModuleType

    def follows(self, text: str, path: str = "", files: dict[str, str] | None = None) -> None:
        """Checks that exactly the marked lines are told."""
        project = Project({path, *(files or {})}, {path: text, **(files or {})}.get)
        told = {(h.line, h.harm) for h in self.follow.holes(text, path, project)}
        lines = text.split("\n")
        wanted = {
            (number, harm.strip())
            for number, line in enumerate(lines, 1)
            if (found := _MARKED.search(line))
            for harm in found[1].split(",")
        }
        shown = [
            sorted(f"{number}: {harm} | {lines[number - 1].strip()}" for number, harm in holes)
            for holes in (wanted, told)
        ]
        self.assertEqual(*shown)
