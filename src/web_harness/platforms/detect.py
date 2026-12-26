"""Detect which web platforms a project uses, and show the evidence."""

from __future__ import annotations

import os
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .js.project import JsPackage, JsProject

PLATFORMS = ("next", "react", "vue", "svelte", "angular", "node", "python", "web")
LABELS = {
    "next": "Next.js",
    "react": "React",
    "vue": "Vue",
    "svelte": "Svelte",
    "angular": "Angular",
    "node": "Node.js server",
    "python": "Python web server",
    "web": "Web (HTML, CSS, JS)",
}
JS_PLATFORMS = frozenset(PLATFORMS) - {"python"}
UI_PLATFORMS = frozenset({"next", "react", "vue", "svelte", "angular", "web"})

SKIP_DIRS = {
    ".git",
    "node_modules",
    "bower_components",
    "dist",
    "build",
    "out",
    "coverage",
    "storybook-static",
    "playwright-report",
    "test-results",
    "vendor",
    "venv",
    "env",
    "__pycache__",
    "site-packages",
    "staticfiles",
    "htmlcov",
    "target",
    ".web-harness",
}
MAX_SOURCE_FILES = 20000
# Languages with no build, lint or tests here. The detectors still read their new lines.
NO_CHECKS = {
    ".go": "Go", ".java": "Java", ".kt": "Kotlin", ".php": "PHP", ".rb": "Ruby", ".cs": "C#",
    ".rs": "Rust", ".swift": "Swift", ".dart": "Dart", ".scala": "Scala", ".ex": "Elixir",
    ".kts": "Kotlin", ".exs": "Elixir", ".c": "C", ".cc": "C++", ".cpp": "C++",
    ".m": "Objective-C", ".mm": "Objective-C",
}  # fmt: skip


def unchecked(paths: Iterable[str]) -> str:
    """Says which changed code nothing here built or tested, so silence is not a pass."""
    found = Counter(NO_CHECKS[s] for p in paths if (s := Path(p).suffix.lower()) in NO_CHECKS)
    if not found:
        return ""
    files = ", ".join(f"{count} {language} file(s)" for language, count in found.items())
    return f"Not built or tested: {files}. web-harness has no checks for them; run their own."


def source_files(
    root: Path, suffixes: tuple[str, ...], limit: int = MAX_SOURCE_FILES
) -> list[Path]:
    """Project files with these endings, in a stable order. Build output, dependencies and
    hidden folders are never entered, so a big node_modules folder costs nothing."""
    found: list[Path] = []
    for folder, dirs, files in os.walk(root):
        dirs[:] = sorted(
            d
            for d in dirs
            if d not in SKIP_DIRS
            and not d.startswith(".")
            and not (Path(folder) / d / "pyvenv.cfg").is_file()
        )
        for name in sorted(files):
            if name.endswith(suffixes):
                found.append(Path(folder) / name)
                if len(found) >= limit:
                    return found
    return found


@dataclass
class Detection:
    platforms: list[str] = field(default_factory=list)  # see PLATFORMS
    evidence: dict[str, list[str]] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)  # mobile packages: what is not checked

    def add(self, platform: str, why: str) -> None:
        if platform not in self.platforms:
            self.platforms.append(platform)
        reasons = self.evidence.setdefault(platform, [])
        if why not in reasons:
            reasons.append(why)


def _beside_phone_apps(project: JsProject) -> list[JsPackage]:
    """The packages that are not a phone app, a library only for one, or the bare root of
    their workspace."""
    if not any(p.native for p in project.packages):
        return project.packages
    found = []
    for package in project.packages:
        users = project.dependents(package)
        only_phone = bool(users) and all(user.native for user in users)
        bare = not package.rel and ("workspaces" in package.package or not package.deps)
        if not (package.native or only_phone or bare):
            found.append(package)
    return found


def _phone_page(package: JsPackage, path: str) -> bool:
    """Whether this HTML page belongs to the phone app (Expo's web/index.html)."""
    if package.rel:
        return package.owns(path)
    folder, inside, _ = path.partition("/")
    return not inside or folder in ("web", "public", "assets", "android", "ios")


def detect(root: Path) -> Detection:
    from .js import project as js_project
    from .python import project as python_project

    result = Detection()
    project = js_project.load(root)
    native = [p for p in project.packages if p.native] if project else []
    if project is not None:
        for package in project.packages:
            label, platform = package.framework
            where = package.path("package.json")
            if platform:
                result.add(platform, f"{where} uses {label}")
        result.notes = [
            f"{where}: a mobile app (Capacitor or Ionic), left alone"
            for where in project.skipped_mobile
        ] + [
            f"{p.rel or '.'}: a phone app ({p.framework[0]}), checked with the type check, linter "
            "and tests it has set up. It is not built or opened on a phone"
            for p in native
        ]
    for service in python_project.load(root):
        if service.framework:
            result.add("python", f"{service.evidence} uses {service.framework}")
    if not result.platforms:
        others = _beside_phone_apps(project) if project is not None else []
        if others:
            typed = any(p.typescript for p in others)
            result.add("web", f"package.json ({'TypeScript' if typed else 'JavaScript'})")
        elif project is None or native:
            for page in source_files(root, (".html",)):
                path = page.relative_to(root).as_posix()
                if not any(_phone_page(p, path) for p in native):
                    result.add("web", f"{path} (plain HTML)")
                    break
    result.platforms.sort(key=PLATFORMS.index)
    return result
