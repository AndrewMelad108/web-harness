"""Which Python test files a change reaches, the nearest first: tests that changed, tests
that import a changed module, then tests that reach it through other modules."""

from __future__ import annotations

import ast
import re
from collections import deque
from pathlib import Path

from ...detectors.source import python_tree
from ..detect import source_files

TEST_NAME = re.compile(r"(?:^|/)(?:test_[^/]*|[^/]*_test|tests)\.py$")
MAX_DEPTH = 3


def is_test(path: str) -> bool:
    return bool(TEST_NAME.search(path))


class PyGraph:
    def __init__(self, folder: Path, files: list[str] | None = None) -> None:
        self.folder = folder
        if files is None:
            files = [p.relative_to(folder).as_posix() for p in source_files(folder, (".py",))]
        self.files = set(files)
        self.modules: dict[str, str] = {}
        for path in self.files:
            name = path.removesuffix(".py").removesuffix("/__init__").replace("/", ".")
            self.modules[name] = path
            if name.startswith("src."):
                self.modules.setdefault(name[4:], path)
        self.users: dict[str, set[str]] = {}
        for path in sorted(self.files):
            for target in self.imports(path):
                self.users.setdefault(target, set()).add(path)
        # pytest gives the fixtures of a conftest.py to the tests next to it and below: they
        # reach the app through its `client`, and import nothing.
        for path in self.files:
            if path.rsplit("/", 1)[-1] == "conftest.py":
                folder = path.removesuffix("conftest.py")
                tests = {p for p in self.files if is_test(p) and p.startswith(folder)}
                self.users.setdefault(path, set()).update(tests)

    def imports(self, path: str) -> set[str]:
        try:
            text = (self.folder / path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return set()
        tree = python_tree(text)
        if tree is None:
            return set()
        package = path.rsplit("/", 1)[0].split("/") if "/" in path else []
        found: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                base = package[: len(package) - node.level + 1] if node.level else []
                module = ".".join([*base, *([node.module] if node.module else [])])
                names = [f"{module}.{alias.name}".strip(".") for alias in node.names]
                names.append(module)
            else:
                continue
            for name in names:
                if name in self.modules:
                    found.add(self.modules[name])
        found.discard(path)
        return found

    def _distances(self, changed: list[str], limit: int) -> dict[str, int]:
        """Every file that reaches a changed one, and how many imports away it is."""
        distance = {path: 0 for path in changed if path in self.files}
        queue = deque(distance)
        while queue:
            path = queue.popleft()
            if distance[path] >= limit:
                continue
            for user in sorted(self.users.get(path, ())):
                if user not in distance:
                    distance[user] = distance[path] + 1
                    queue.append(user)
        return distance

    def tests_for(self, changed: list[str]) -> list[str]:
        """Test files, the nearest first, up to MAX_DEPTH imports away, or as far as it takes
        when none is that near."""
        distance = self._distances(changed, MAX_DEPTH)
        found = [path for path in distance if is_test(path)]
        for path in changed:  # app/views.py: app/tests/test_views.py, app/tests/views/...
            stem = path.rsplit("/", 1)[-1].removesuffix(".py")
            app = path.rsplit("/", 1)[0] if "/" in path else ""
            for other in sorted(self.files):
                if other in found or not is_test(other):
                    continue
                if other.startswith(app) and re.search(
                    rf"(?:^|/|_){re.escape(stem)}(?:_|/|\.)", other
                ):
                    found.append(other)
                    distance.setdefault(other, 1)
        if not found:  # Django reaches a view through its URL, not through an import
            folders = {path.rsplit("/", 1)[0] + "/" for path in changed if "/" in path}
            found = [p for p in self.files if is_test(p) and p.startswith(tuple(folders))]
        if not found:  # service, router, main.py, conftest.py, test: more than MAX_DEPTH
            distance = self._distances(changed, len(self.files))
            found = [path for path in distance if is_test(path)]
        return sorted(found, key=lambda p: (distance.get(p, 9), p))
