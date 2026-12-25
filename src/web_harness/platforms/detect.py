"""Detect which web platforms a project uses, and show the evidence."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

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
    skipped: list[str] = field(default_factory=list)  # mobile packages, left alone

    def add(self, platform: str, why: str) -> None:
        if platform not in self.platforms:
            self.platforms.append(platform)
        reasons = self.evidence.setdefault(platform, [])
        if why not in reasons:
            reasons.append(why)


def detect(root: Path) -> Detection:
    from .js import project as js_project
    from .python import project as python_project

    result = Detection()
    project = js_project.load(root)
    if project is not None:
        for package in project.packages:
            label, platform = package.framework
            where = package.path("package.json")
            if platform:
                result.add(platform, f"{where} uses {label}")
        result.skipped = [
            f"{where}: a mobile app (React Native, Expo or Capacitor)"
            for where in project.skipped_mobile
        ]
    for service in python_project.load(root):
        if service.framework:
            result.add("python", f"{service.evidence} uses {service.framework}")
    if not result.platforms:
        if project is not None:
            typed = any(p.typescript for p in project.packages)
            result.add("web", f"package.json ({'TypeScript' if typed else 'JavaScript'})")
        elif pages := source_files(root, (".html",), limit=1):
            result.add("web", f"{pages[0].relative_to(root).as_posix()} (plain HTML)")
    result.platforms.sort(key=PLATFORMS.index)
    return result
