"""JavaScript doctor: Node, installed packages, and the tools the checks use.

Most "the agent broke the build" reports are the machine: a different Node than the
project asks for, or packages that were never installed.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from ... import proc
from ..common import Check
from . import build
from .checks import type_checker
from .project import (
    INSTALL,
    JsPackage,
    load,
    node,
    node_modules,
    package_version,
    satisfies,
    wanted_node,
)


def _tools(package: JsPackage) -> list[tuple[str, str]]:
    """(label, npm package) of every tool this package has set up."""
    command, name, _ = type_checker(package)
    tools = [(command, name)] if command else []
    for label, dependency, on in (
        ("ESLint", "eslint", package.eslint),
        ("Biome", "@biomejs/biome", package.biome),
        ("Prettier", "prettier", package.prettier),
        ("Stylelint", "stylelint", package.stylelint),
        ("Jest", "jest", package.test_runner == "jest"),
        ("Vitest", "vitest", package.test_runner == "vitest"),
        ("Playwright", "@playwright/test", package.e2e == "playwright"),
        ("Cypress", "cypress", package.e2e == "cypress"),
    ):
        if on:
            tools.append((label, dependency))
    return tools


def run(root: Path, cfg: dict[str, Any] | None = None) -> list[Check]:
    project = load(root)
    if project is None:
        return []
    found = node()
    if found is None:
        return [
            Check("Node.js", False, "node was not found", "Install Node.js LTS: https://nodejs.org")
        ]
    out = proc.run([found, "--version"], timeout=30)
    have = out.stdout.strip().removeprefix("v") if out.ok else ""
    wanted = wanted_node(root)
    checks: list[Check] = []
    if have and wanted and satisfies(have, wanted) is False:
        checks.append(
            Check(
                "Node.js",
                False,
                f"Node {have}, but the project asks for {wanted}",
                f"Install Node {wanted} (for example with nvm: nvm install {wanted})",
            )
        )
    else:
        checks.append(Check("Node.js", True, f"Node {have or 'found'}"))
    if shutil.which(project.manager) is None:
        fix = "corepack enable" if project.manager in ("yarn", "pnpm") else ""
        checks.append(
            Check(
                "Package manager",
                False,
                f"the project uses {project.manager}, and {project.manager} was not found",
                f"Run: {fix}" if fix else f"Install {project.manager}",
            )
        )
    install = INSTALL[project.manager]
    if project.pnp:
        checks.append(
            Check(
                "JavaScript packages",
                None,
                "Yarn Plug'n'Play: the checks need a node_modules folder",
                "Add `nodeLinker: node-modules` to .yarnrc.yml, then run: yarn install",
            )
        )
        return checks
    missing = [p for p in project.packages if p.deps and node_modules(p.dir) is None]
    if missing:
        where = f" in {missing[0].rel}" if missing[0].rel else ""
        checks.append(
            Check("JavaScript packages", False, f"not installed{where}", f"Run: {install}{where}")
        )
        return checks
    installed: dict[str, str] = {}
    absent: list[str] = []
    for package in project.packages:
        for label, name in _tools(package):
            version = package_version(package.dir, name)
            if version:
                installed.setdefault(label, version)
            elif label not in absent:
                absent.append(label)
    using = ", ".join(f"{label} {version}" for label, version in installed.items())
    checks.append(
        Check(
            "JavaScript packages", True, f"installed; checks use {using}" if using else "installed"
        )
    )
    if absent:
        checks.append(
            Check(
                "JavaScript tools",
                None,
                f"set up but not installed: {', '.join(absent)}",
                f"Run: {install}",
            )
        )
    if (cfg or {}).get("web", {}).get("build", "auto") != "never":
        for package in project.packages:
            if package.scripts.get("build") and package.framework[1]:
                reason = build.refuse(package)
                if reason:
                    checks.append(
                        Check(
                            "Production build",
                            None,
                            f"{package.name}: the checks will not build it: {reason}",
                            "Fix that, or set web.build to never",
                        )
                    )
    for where in project.skipped_mobile:
        checks.append(
            Check("Mobile app", None, f"{where} is a mobile app: this harness leaves it alone")
        )
    return checks
