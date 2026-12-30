"""The Python side of a web project: its services (Django, FastAPI, Flask), the
environment they run in, and the tools they have set up. Read from files only: nothing
here runs the project's Python."""

from __future__ import annotations

import configparser
import os
import re
import sys
import tomllib
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import Any

from ..detect import SKIP_DIRS

FRAMEWORKS = (("django", "Django"), ("fastapi", "FastAPI"), ("flask", "Flask"))
REQUIREMENTS = re.compile(r"^requirements[\w.-]*\.(?:txt|in)$")
MARKERS = ("pyproject.toml", "setup.py", "setup.cfg", "Pipfile", "manage.py")
VENV_NAMES = (".venv", "venv", "env")
MAX_DEPTH = 3


@dataclass
class PyService:
    """One folder with Python code that installs or runs as a unit."""

    root: Path  # the project's root
    rel: str  # the folder from the root, "" for the root itself
    framework: str  # Django, FastAPI, Flask or ""
    evidence: str  # the file that says so
    interpreter: str = ""  # python.interpreter from the config

    @cached_property
    def dir(self) -> Path:
        return self.root / self.rel if self.rel else self.root

    def path(self, name: str) -> str:
        return f"{self.rel}/{name}" if self.rel else name

    def owns(self, path: str) -> bool:
        return not self.rel or path.startswith(self.rel + "/")

    def inside(self, path: str) -> str:
        """A path from the project's root, as this service's folder sees it."""
        return path[len(self.rel) + 1 :] if self.rel and self.owns(path) else path

    def _parents(self) -> list[Path]:
        """The service's folder and the ones above it, up to the project's root."""
        found = [self.dir]
        while found[-1] != self.root and found[-1].parent != found[-1]:
            found.append(found[-1].parent)
        return found

    @cached_property
    def python(self) -> Path | None:
        """The project's own interpreter: configured, or a virtual environment in the
        service, the project, or the folder that holds the project."""
        if self.interpreter:
            path = Path(self.interpreter).expanduser()
            path = path if path.is_absolute() else self.root / path
            return path if path.is_file() else None
        binary = "Scripts/python.exe" if sys.platform == "win32" else "bin/python"
        folders = [*self._parents(), self.root.parent]
        for folder in folders:
            for name in VENV_NAMES:
                if (folder / name / "pyvenv.cfg").is_file():
                    path = folder / name / binary
                    if path.is_file():
                        return path
        active = os.environ.get("VIRTUAL_ENV")
        if active and (Path(active) / binary).is_file():
            return Path(active) / binary
        return None

    @cached_property
    def pyproject(self) -> dict[str, Any]:
        for folder in self._parents():
            path = folder / "pyproject.toml"
            if path.is_file():
                try:
                    return tomllib.loads(path.read_text(encoding="utf-8"))
                except (OSError, tomllib.TOMLDecodeError):
                    return {}
        return {}

    def _tool(self, name: str) -> bool:
        tools = self.pyproject.get("tool")
        return isinstance(tools, dict) and name in tools

    def config_dir(self, files: tuple[str, ...], section: str = "") -> Path | None:
        """The nearest folder with one of these files, or with `section` in its
        setup.cfg or tox.ini."""
        for folder in self._parents():
            if any((folder / name).is_file() for name in files):
                return folder
            for name in ("setup.cfg", "tox.ini") if section else ():
                parser = configparser.ConfigParser(interpolation=None, strict=False)
                try:
                    parser.read(folder / name, encoding="utf-8")
                except (configparser.Error, OSError, UnicodeDecodeError):
                    continue
                if parser.has_section(section):
                    return folder
        return None

    @cached_property
    def ruff(self) -> bool:
        return self._tool("ruff") or self.config_dir(("ruff.toml", ".ruff.toml")) is not None

    @cached_property
    def flake8(self) -> bool:
        return self.config_dir((".flake8",), "flake8") is not None

    @cached_property
    def isort(self) -> bool:
        return (
            self._tool("isort")
            or self.config_dir((".isort.cfg",), "isort") is not None
            or self.config_dir((), "settings") is not None
        )

    @cached_property
    def black(self) -> bool:
        return self._tool("black")

    @cached_property
    def ruff_format(self) -> bool:
        ruff = (self.pyproject.get("tool") or {}).get("ruff")
        if isinstance(ruff, dict) and "format" in ruff:
            return True
        for folder in self._parents():
            try:
                hooks = (folder / ".pre-commit-config.yaml").read_text(encoding="utf-8")
            except OSError:
                continue
            return "ruff-format" in hooks
        return False

    @cached_property
    def mypy(self) -> bool:
        return self._tool("mypy") or self.config_dir(("mypy.ini", ".mypy.ini"), "mypy") is not None

    @cached_property
    def pytest(self) -> bool:
        return (
            self._tool("pytest")
            or self.config_dir(("pytest.ini", "conftest.py"), "tool:pytest") is not None
            or self.config_dir((), "pytest") is not None
            or re.search(r"\bpytest\b", self.requirements) is not None
        )

    @cached_property
    def requirements(self) -> str:
        return "\n".join(_requirements(folder) for folder in self._parents())

    @property
    def manage(self) -> Path | None:
        path = self.dir / "manage.py"
        return path if path.is_file() else None


def _requirements(folder: Path) -> str:
    """The text of every file that lists dependencies in this folder."""
    parts = []
    files = [folder / name for name in ("pyproject.toml", "setup.py", "setup.cfg", "Pipfile")]
    for parent in (folder, folder / "requirements"):
        if parent.is_dir():
            files += [p for p in sorted(parent.iterdir()) if p.suffix in (".txt", ".in")]
    for path in files:
        loose = path.suffix in (".txt", ".in") and path.parent.name != "requirements"
        if loose and not REQUIREMENTS.match(path.name):
            continue
        try:
            parts.append(path.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
    return "\n".join(parts)


def _framework(text: str) -> str:
    """The first framework named as a dependency: `Django==5.2`, `"fastapi[standard]>=0.1"`."""
    for name, label in FRAMEWORKS:
        if re.search(rf"^[\s\"'-]*{name}(?:\[[\w,-]+\])?\s*(?:[=<>~!\"',;@]|$)", text, re.I | re.M):
            return label
    return ""


def load(root: Path, cfg: dict[str, Any] | None = None) -> list[PyService]:
    """The project's Python services, the deepest folders last. A folder counts when it
    has a dependency file or Django's manage.py."""
    interpreter = str((cfg or {}).get("python", {}).get("interpreter") or "")
    found: list[PyService] = []
    for folder, dirs, files in os.walk(root):
        path = Path(folder)
        depth = len(path.relative_to(root).parts)
        dirs[:] = (
            sorted(
                d
                for d in dirs
                if d not in SKIP_DIRS
                and not d.startswith(".")
                and not (path / d / "pyvenv.cfg").is_file()
            )
            if depth < MAX_DEPTH
            else []
        )
        markers = [n for n in sorted(files) if n in MARKERS or REQUIREMENTS.match(n)]
        if path != root and path.name == "requirements":
            # The dependency files of the folder above, not a service of their own.
            markers = [n for n in markers if n in MARKERS]
        elif "requirements" in dirs:
            listed = sorted((path / "requirements").iterdir())
            markers += [f"requirements/{p.name}" for p in listed if p.suffix in (".txt", ".in")]
        if not markers:
            continue
        rel = path.relative_to(root).as_posix()
        rel = "" if rel == "." else rel
        text = _requirements(path)
        framework = "Django" if "manage.py" in files else _framework(text)
        marker = "manage.py" if "manage.py" in files else markers[0]
        evidence = f"{rel}/{marker}" if rel else marker
        found.append(PyService(root, rel, framework, evidence, interpreter))
    return _merge(found)


def _merge(services: list[PyService]) -> list[PyService]:
    """A Django project often keeps requirements.txt at the root and manage.py in src/:
    that is one service, in the folder with manage.py."""
    django = [s for s in services if (s.dir / "manage.py").is_file()]
    kept = []
    for service in services:
        inside = [d for d in django if d is not service and service.owns(d.path("manage.py"))]
        if inside and not (service.dir / "manage.py").is_file():
            continue
        above = [d for d in django if d is not service and d.owns(service.evidence)]
        if above and not service.framework:
            continue  # requirements/ or a tool's folder inside the Django project
        kept.append(service)
    return kept


def service_for(services: list[PyService], path: str) -> PyService | None:
    owners = [s for s in services if s.owns(path)]
    if owners:
        return max(owners, key=lambda s: len(s.rel))
    return services[0] if len(services) == 1 else None
