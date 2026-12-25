"""Scan a project and write what agents should know: .web-harness/understanding.md.

Every fact carries a tag: [confirmed] the user chose it, [detected] read from build
files or code, [unsure] a guess to check before relying on it.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

from . import architecture, config, conventions
from .architecture import Report
from .paths import ProjectPaths
from .platforms.detect import LABELS, detect
from .platforms.js import project as js_project
from .platforms.js import stack as js_stack
from .platforms.python import project as python_project
from .platforms.python import stack as python_stack
from .sources import Sources

TAGS = (
    "Tags: [confirmed] you chose it; [detected] read from build files or code; "
    "[unsure] a guess, check it before relying on it."
)


def _project_config(root: Path) -> dict[str, Any]:
    paths = ProjectPaths(root)
    return config.load_project(paths) if paths.config.exists() else {}


def architecture_lines(reports: dict[str, Report], cfg: dict[str, Any]) -> list[str]:
    lines = ["", "## Architecture"]
    picks = architecture.chosen(cfg)
    for platform, report in reports.items():
        label = architecture.LABEL[platform]
        pick = picks.get(platform)
        if pick == architecture.EXISTING:
            lines.append(f"- {label}, new code: the project's own pattern [confirmed]")
        elif pick and (profile := architecture.get(platform, pick)):
            lines.append(f"- {label}, new code: {profile.name} [confirmed]")
        found_tag = (
            "[detected]"
            if report.status in (architecture.CLEAN, architecture.OTHER)
            else "[unsure]"
        )
        lines.append(f"- {label}, found: {report.found()} {found_tag}")
        lines += [f"  - {note}" for note in report.notes]
        if not pick and report.status != architecture.NEW:
            lines.append(
                "  - New code: not chosen yet. Follow the nearest existing code; "
                "`web-harness setup project` asks. [unsure]"
            )
    if len(lines) == 2:
        return []
    return lines


def scan(
    root: Path,
    cfg: dict[str, Any] | None = None,
    reports: dict[str, Report] | None = None,
) -> str:
    """Write the understanding file and return its text."""
    cfg = _project_config(root) if cfg is None else cfg
    detection = detect(root)
    sources = Sources(root)
    if reports is None:
        reports = architecture.analyze(root, detection.platforms, sources)
    lines = [
        "# Project understanding",
        "",
        f"Written by `web-harness scan` on {date.today().isoformat()}. Agents read this "
        "first; scan again after big changes.",
        TAGS,
        "",
        f"Platforms: {', '.join(LABELS[p] for p in detection.platforms) or 'unknown'} [detected]",
    ]
    for platform, evidence in detection.evidence.items():
        lines.append(f"- {LABELS[platform]}: {'; '.join(evidence)}")
    lines += [f"- Left alone: {item}" for item in detection.skipped]
    lines += architecture_lines(reports, cfg)
    if (project := js_project.load(root)) is not None:
        lines += js_stack.describe(root, project, sources)
    if services := python_project.load(root, cfg):
        lines += python_stack.describe(root, services, sources)
    lines += ["", "## Conventions", *conventions.describe(conventions.detect(root))]
    lines += [
        "",
        "## For agents",
        "- Follow the patterns of the files you touch; old code keeps its own style.",
        "- Ask before adding a library: the project already made its choices above.",
    ]
    text = "\n".join(lines) + "\n"
    paths = ProjectPaths(root).ensure()
    paths.understanding.write_text(text, encoding="utf-8")
    return text
