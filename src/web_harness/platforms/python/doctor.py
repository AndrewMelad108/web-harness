"""Python doctor: the project's own environment, and the tools its checks use."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ... import proc
from ..common import Check
from .checks import FIND, MODULES
from .project import load


def run(root: Path, cfg: dict[str, Any] | None = None) -> list[Check]:
    checks: list[Check] = []
    for service in load(root, cfg):
        name = f"Python ({service.rel})" if service.rel else "Python"
        python = service.python
        if python is None:
            checks.append(
                Check(
                    name,
                    False,
                    "no virtual environment was found",
                    "Create .venv and install the packages, or set python.interpreter in "
                    ".web-harness/project.toml",
                )
            )
            continue
        version = proc.run([str(python), "--version"], timeout=30)
        out = proc.run([str(python), "-c", FIND, *MODULES], cwd=service.dir, timeout=60)
        if not (version.ok and out.ok):
            checks.append(Check(name, False, f"{python} does not run", "Create the venv again"))
            continue
        installed = set(json.loads(out.stdout))
        wanted = [
            tool
            for tool, on in (
                ("ruff", service.ruff),
                ("flake8", service.flake8 and not service.ruff),
                ("isort", service.isort),
                ("black", service.black),
                ("mypy", service.mypy),
                ("pytest", service.pytest),
                ("django", service.framework == "Django"),
            )
            if on
        ]
        have = [tool for tool in wanted if tool in installed]
        detail = f"{version.stdout.strip()} at {python}"
        checks.append(
            Check(name, True, f"{detail}; checks use {', '.join(have)}" if have else detail)
        )
        missing = [tool for tool in wanted if tool not in installed]
        if missing:
            checks.append(
                Check(
                    f"{name} tools",
                    None,
                    f"set up but not installed: {', '.join(missing)}",
                    "Install the project's development requirements",
                )
            )
    return checks
