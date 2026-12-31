"""Zero-token JavaScript and TypeScript gates, run by the harness. Each runs only when the
project has set the tool up, with the copy in its node_modules (never downloaded). In a
workspace each changed package is checked, and the packages that use it are type checked.

1. Types: `tsc --noEmit`, or the framework's own checker (vue-tsc, svelte-check, astro
   check, Angular's ngc), so templates are checked too. A type error fails the checks when
   it is in code the change reaches; elsewhere it was there before and is only reported.
2. ESLint or Biome, and Stylelint, on the changed files: a problem counts on a line the
   change added; a file that no longer parses always counts.
3. Prettier or Biome formatting on the changed files: a file that was formatted before
   must stay formatted, and a new file must be formatted.
4. Tests related to the change (Vitest `related`, Jest `--findRelatedTests`), or the
   package's own test script when it uses another runner.
5. The production build, when the change can break it (see build.py), and your own
   commands from `web.extra_checks`.

Nothing here installs packages: the change must bring its lock file with it.
"""

from __future__ import annotations

import json
import re
import shlex
import shutil
import tempfile
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ... import proc
from ...config.schema import DEFAULT_DONE
from ...detectors.base import DiffContext, FileChange, Finding, Severity
from ...detectors.facts import facts
from ..common import Paths, added_lines, build_lock, is_added, last_line, overall, plain, safe, tail
from ..quiet import ENV
from ..results import CheckResult, Problem
from . import build
from .graph import SUFFIXES, ImportGraph
from .project import (
    BIOME_CONFIGS,
    BUILD_CONFIGS,
    ESLINT_CONFIGS,
    INSTALL,
    JEST_CONFIGS,
    LOCK_NAMES,
    PRETTIER_CONFIGS,
    STYLELINT_CONFIGS,
    TSCONFIG,
    VITEST_CONFIGS,
    JsPackage,
    JsProject,
    is_english,
    load,
    locale_of,
    node,
    node_modules,
    read_json,
    tool,
    translation_files,
)

NAME = "JavaScript"
STYLES = (".css", ".scss", ".sass", ".less")
FORMATTED = (*SUFFIXES, *STYLES, ".html", ".json", ".md", ".mdx", ".yml", ".yaml", ".graphql")
SETUP_NAMES = {"package.json", *LOCK_NAMES, *BUILD_CONFIGS, *JEST_CONFIGS, *VITEST_CONFIGS}
STYLE_SETUP = {*ESLINT_CONFIGS, *BIOME_CONFIGS, *PRETTIER_CONFIGS, *STYLELINT_CONFIGS}
TEST_FILE = re.compile(r"(?:^|/)__tests__/|\.(?:test|spec|e2e|cy)\.[cm]?[jt]sx?$|(?:^|/)e2e/")
MAX_SELECTED = 30  # more changed files than this in a package: run every test
MAX_FILES = 200  # files passed to a linter or formatter at most
MAX_BASE_CHECKS = 20  # changed files whose old version is checked for formatting
MAX_DEPENDENTS = 6  # packages type checked because they use a changed one
CI_ENV = {**ENV, "CI": "1", "NO_COLOR": "1", "FORCE_COLOR": "0"}
NO_NODE = "Node.js was not found. Install it, then run web-harness doctor."

TSC_LINE = re.compile(
    r"^(?P<file>[^\s(][^(\n]*)\((?P<line>\d+),(?P<col>\d+)\): "
    r"error (?P<code>[A-Z]+\d+): (?P<msg>.*)$"
)
# astro check and Angular's ngc: src/a.ts:5:3 - error TS2322: ... or error ts(2322): ...
PRETTY_LINE = re.compile(
    r"^(?P<file>[^\s:][^:\n]*):(?P<line>\d+):(?P<col>\d+) - error "
    r"(?P<code>[A-Za-z]+-?\(?\d+\)?): (?P<msg>.*)$"
)
# svelte-check --output machine: 1590680326283 ERROR "src/App.svelte" 1:3 "message"
SVELTE_LINE = re.compile(
    r"^\d+ ERROR (?P<file>\"(?:[^\"\\]|\\.)*\") (?P<line>\d+):(?P<col>\d+) (?P<msg>\".*\")$"
)
DEPRECATED = re.compile(r"TS51(?:01|07): .*\"ignoreDeprecations\": \"(?P<version>[\d.]+)\"")
TSC_GLOBAL = re.compile(r"^error (?P<code>TS\d+): (?P<msg>.*)$")
GITHUB_LINE = re.compile(
    r"^::(?P<level>error|warning|notice) (?P<props>[^:]*(?::(?!:)[^:]*)*)::(?P<msg>.*)$"
)
# Node.js cannot read these files, though the project's own tools can.
NOT_PLAIN = re.compile(r"@flow\b|\{%|<%|(?<!\$)\{\{")  # Flow, or a server's template
TAGS = re.compile(r"</[A-Za-z>]|/>")  # JSX
SNAPSHOT = re.compile(
    r"Snapshot `[^`\n]+` mismatched|Snapshot name: `[^`\n]+`|New snapshot was not written|"
    r"toMatch(?:Inline|File)?Snapshot"
)
ENVIRONMENT = re.compile(
    r"No space left on device|Cannot find module '[^']+/node_modules/|EMFILE|"
    r"No binary for Chrome|ChromeHeadless.*(?:not found|have not captured)|"
    r"(?:You installed|Unable to find) .* for another platform|"
    r"Cannot find native binding|ECONNREFUSED"
)


@dataclass
class PackagePlan:
    package: JsPackage
    typecheck: bool = False
    syntax: list[str] = field(default_factory=list)  # changed .js files that no linter reads
    lint: list[str] = field(default_factory=list)  # changed scripts, from the project's root
    styles: list[str] = field(default_factory=list)  # changed style sheets
    format: list[str] = field(default_factory=list)
    tests: list[str] | None = None  # None: no tests; []: all; else related to these files
    build: str = ""  # why the production build runs, "" when it does not
    setup: bool = False  # package.json, a lock file or a tool's config changed

    @property
    def needs_packages(self) -> bool:
        """Whether a step runs the project's own tools: Node.js alone checks the syntax."""
        steps = (self.typecheck, self.lint, self.styles, self.format, self.build)
        return any(steps) or self.tests is not None

    @property
    def tasks(self) -> list[str]:
        steps = []
        if self.typecheck:
            steps.append(f"{type_checker(self.package)[0]}: types")
        if self.syntax:
            steps.append(f"syntax: {len(self.syntax)} file(s)")
        lint = len(self.lint) + len(self.styles)
        if lint:
            steps.append(f"lint: {lint} file(s)")
        if self.format:
            steps.append(f"formatting: {len(self.format)} file(s)")
        if self.tests is not None:
            what = f"related to {len(self.tests)} file(s)" if self.tests else "all"
            steps.append(f"{self.package.test_runner} tests: {what}")
        if self.build:
            steps.append(f"production build ({self.build})")
        prefix = f"{self.package.rel}: " if self.package.rel else ""
        return [prefix + step for step in steps]


@dataclass
class JsPlan:
    packages: list[PackagePlan] = field(default_factory=list)
    lint_added: bool = True  # problems on added lines count (not only parse errors)
    reached: set[str] = field(default_factory=set)
    extra: list[str] = field(default_factory=list)  # web.extra_checks

    @property
    def tasks(self) -> list[str]:
        return [t for p in self.packages for t in p.tasks] + [
            f"your check: {c}" for c in self.extra
        ]


def is_code(path: str) -> bool:
    return (
        path.endswith(SUFFIXES)
        and "node_modules/" not in path
        and not path.endswith((".d.ts", ".min.js"))
    )


def plan_checks(
    project: JsProject,
    changes: list[tuple[str, str]],
    cfg: dict[str, Any] | None = None,
    *,
    graph: ImportGraph | None = None,
) -> JsPlan:
    """What to check for a change, given as (path, git status) pairs."""
    cfg = cfg or {}
    done = cfg.get("checks", {}).get("definition_of_done", list(DEFAULT_DONE))
    web = cfg.get("web", {})
    plan = JsPlan(lint_added="lint" in done)
    by_package: dict[str, PackagePlan] = {}
    mine: dict[str, list[tuple[str, str]]] = {}
    changed_templates: set[str] = set()
    for path, status in changes:
        package = project.package_for(path)
        if package is not None and "node_modules/" not in path:
            mine.setdefault(package.rel, []).append((path, status))
    for package in project.packages:
        owned = mine.get(package.rel, [])
        names = {path.rsplit("/", 1)[-1] for path, _ in owned}
        code = [path for path, _ in owned if is_code(path)]
        live = [path for path, status in owned if is_code(path) and status != "D"]
        styles = [p for p, status in owned if p.endswith(STYLES) and status != "D"]
        setup = bool(names & SETUP_NAMES) or any(
            name.startswith("tsconfig") and name.endswith(".json") for name in names
        )
        item = PackagePlan(package, setup=setup)
        templates = _templates(package, [path for path, _ in owned])
        changed_templates.update(templates)
        if "compile" in done and (code or templates or setup) and type_checker(package)[0]:
            item.typecheck = True
        if "compile" in done and not (package.eslint or package.biome):
            item.syntax = [p for p in live if p.endswith((".js", ".mjs", ".cjs"))][:MAX_FILES]
        if package.eslint or package.biome:
            item.lint = live[:MAX_FILES]
        if package.stylelint and "lint" in done:
            item.styles = [p for p in styles if safe(p)][:MAX_FILES]
        if "style" in done and (package.prettier or package.biome):
            item.format = [
                p
                for p, status in owned
                if status in ("A", "M")
                and p.endswith(FORMATTED)
                and p.rsplit("/", 1)[-1] not in LOCK_NAMES
            ][:MAX_FILES]
        if "impacted_tests" in done and package.test_runner:
            unit = [p for p in live if not _e2e_file(package, p)]
            # A test imports the component, never its template.
            scripts = dict.fromkeys(map(_script_of, templates))
            unit += [p for p in scripts if p not in unit and (package.root / p).is_file()]
            if (setup or len(unit) > MAX_SELECTED) and (code or templates or setup):
                item.tests = []
            elif unit:
                item.tests = unit
        if "compile" in done:
            item.build = build.why(package, owned, str(web.get("build", "auto")))
        if names & STYLE_SETUP and not (code or setup):
            item.lint = []
        if item.tasks:
            by_package[package.rel] = item
    if "compile" in done:  # the packages that use a changed one must still type check
        extra = 0
        for rel in list(by_package):
            if not (by_package[rel].typecheck or by_package[rel].tests is not None):
                continue
            for user in project.dependents(by_package[rel].package):
                if type_checker(user)[0] and extra < MAX_DEPENDENTS:
                    item = by_package.setdefault(user.rel, PackagePlan(user))
                    extra += not item.typecheck
                    item.typecheck = True
    plan.packages = [by_package[p.rel] for p in project.packages if p.rel in by_package]
    if any(item.typecheck for item in plan.packages):
        graph = graph or ImportGraph(project)
        sources = {p for p, _ in changes if is_code(p)} | set(map(_script_of, changed_templates))
        plan.reached = graph.reached(sources) | changed_templates
        plan.reached |= {  # a change in the script can break its template
            template
            for path in plan.reached
            if path.endswith(".ts")
            and (project.root / (template := path.removesuffix(".ts") + ".html")).is_file()
        }
    if changes and any(p.endswith(FORMATTED) for p, _ in changes):
        plan.extra = [str(c) for c in web.get("extra_checks") or []]
    return plan


def _templates(package: JsPackage, paths: list[str]) -> list[str]:
    """Angular's templates: ngc checks them, and the tests render them."""
    if "@angular/core" not in package.deps:
        return []
    return [
        p
        for p in paths
        if p.endswith(".component.html")
        or (p.endswith(".html") and (package.root / _script_of(p)).is_file())
    ]


def _script_of(template: str) -> str:
    return template.removesuffix(".html") + ".ts"


def _e2e_file(package: JsPackage, path: str) -> bool:
    """A Playwright or Cypress file: the browser suite runs it, not the unit tests."""
    inside = path[len(package.rel) + 1 :] if package.rel else path
    return bool(package.e2e) and inside.startswith(("e2e/", "cypress/", "playwright/"))


# ---- types -------------------------------------------------------------------------------


def _node(script: Path) -> list[str]:
    return [node() or "node", str(script)]


def type_checker(package: JsPackage) -> tuple[str, str, str]:
    """(command, npm package, bin name) of what checks this package's types."""
    if "svelte-check" in package.deps:
        return "svelte-check", "svelte-check", "svelte-check"
    if not package.typescript:
        return "", "", ""
    if "vue-tsc" in package.deps:
        return "vue-tsc", "vue-tsc", "vue-tsc"
    if "@astrojs/check" in package.deps:
        return "astro check", "astro", "astro"
    if "@angular/compiler-cli" in package.deps:
        return "ngc", "@angular/compiler-cli", "ngc"
    if "typescript" in package.deps or tool(package.dir, "typescript", "tsc"):
        return "tsc", "typescript", "tsc"
    return "", "", ""


def tsconfigs(package: JsPackage) -> list[str]:
    """The configs to check: tsconfig.json, or the ones it only refers to (Vite's
    template has tsconfig.app.json and tsconfig.node.json behind an empty tsconfig)."""
    data = read_json(package.dir / TSCONFIG) or {}
    references = [
        str(r["path"])
        for r in data.get("references") or []
        if isinstance(r, dict) and r.get("path")
    ]
    if not references or not (data.get("files") == [] and not data.get("include")):
        return [TSCONFIG]
    found = []
    for item in references:
        path = package.dir / item
        if path.is_dir():
            path = path / TSCONFIG
        elif not path.suffix:
            path = path.with_suffix(".json")
        if path.is_file() and package.dir.resolve() in path.resolve().parents:
            found.append(path.resolve().relative_to(package.dir.resolve()).as_posix())
    return found or [TSCONFIG]


def parse_types(text: str, paths: Paths, base: str = "") -> tuple[list[Problem], list[str]]:
    """Located errors and errors with no file (a broken tsconfig, a missing type package)."""
    located: list[Problem] = []
    general: list[str] = []
    for raw in plain(text).splitlines():
        line = raw.rstrip()
        if match := SVELTE_LINE.match(line):
            try:
                file, message = json.loads(match["file"]), json.loads(match["msg"])
            except ValueError:
                file, message = match["file"].strip('"'), match["msg"].strip('"')
            first = str(message).strip().splitlines()[0] if str(message).strip() else "type error"
            located.append(
                Problem("compile", first[:300], paths.relative(str(file), base), int(match["line"]))
            )
        elif match := TSC_LINE.match(line) or PRETTY_LINE.match(line):
            code = match["code"].upper().replace("(", "").replace(")", "")
            located.append(
                Problem(
                    "compile",
                    f"{match['msg'].strip()} ({code})"[:300],
                    paths.relative(match["file"], base),
                    int(match["line"]),
                )
            )
        elif match := TSC_GLOBAL.match(line.strip()):
            general.append(f"{match['msg'].strip()} ({match['code']})"[:300])
    unique = {(p.file, p.line, p.message): p for p in located}
    return list(unique.values()), general


def _prepare(package: JsPackage, timeout_s: float) -> None:
    """Write the type files a framework generates (git-ignored), when they are missing."""
    if "@sveltejs/kit" in package.deps and not (package.dir / ".svelte-kit").is_dir():
        script, args = tool(package.dir, "@sveltejs/kit", "svelte-kit"), ["sync"]
    elif "nuxt" in package.deps and not (package.dir / ".nuxt").is_dir():
        script, args = tool(package.dir, "nuxt", "nuxt"), ["prepare"]
    else:
        return
    if script is not None:
        proc.run([*_node(script), *args], cwd=package.dir, env=CI_ENV, timeout=timeout_s)


def _type_runs(package: JsPackage, script: Path, command: str) -> list[list[str]]:
    """The commands to run, one for each tsconfig."""
    if command == "svelte-check":
        config = ["--tsconfig", f"./{TSCONFIG}"] if package.typescript else ["--no-tsconfig"]
        return [[*_node(script), "--output", "machine", "--threshold", "error", *config]]
    if command == "astro check":
        return [[*_node(script), "check", "--minimumSeverity", "error"]]
    if command == "ngc":
        config = next(
            (n for n in ("tsconfig.app.json", TSCONFIG) if (package.dir / n).is_file()), TSCONFIG
        )
        return [[*_node(script), "-p", config, "--noEmit"]]
    return [
        [*_node(script), "--noEmit", "--pretty", "false", "-p", config, "--incremental", "false"]
        for config in tsconfigs(package)
    ]


def typecheck(
    item: PackagePlan, reached: set[str], paths: Paths, timeout_s: float
) -> tuple[list[Problem], list[str]]:
    package = item.package
    command, name, binary = type_checker(package)
    script = tool(package.dir, name, binary)
    if script is None:
        return [
            Problem("environment", f"{command} is set up but not installed in node_modules.")
        ], []
    _prepare(package, timeout_s)
    located: list[Problem] = []
    general: list[str] = []
    notes: list[str] = []

    def run(argv: list[str]) -> tuple[proc.Result, str]:
        out = proc.run(argv, cwd=package.dir, env=CI_ENV, timeout=timeout_s)
        return out, out.stdout + "\n" + out.stderr

    with tempfile.TemporaryDirectory(prefix="wh-types-") as folder:
        for argv in _type_runs(package, script, command):
            out, text = run(argv)
            if "TS6379" in text:  # a composite project cannot turn incremental off
                info = str(Path(folder) / "tsbuildinfo")
                argv = [*argv[:-2], "--tsBuildInfoFile", info]
                out, text = run(argv)
            old = DEPRECATED.search(text)
            if old and command == "tsc" and "typescript" not in package.deps:
                # The project never type checks itself: an old option is not its error, and
                # with it tsc stops before it reads the code.
                argv = [*argv, "--ignoreDeprecations", old["version"]]
                out, text = run(argv)
            if out.timed_out:
                minutes = f"{timeout_s // 60:.0f}"
                return [
                    Problem("environment", f"{command} did not finish in {minutes} min.")
                ], notes
            if out.ok:
                continue
            found, other = parse_types(text, paths, package.rel)
            unbuilt = [p for p in found if "(TS6305)" in p.message]
            if unbuilt:
                notes.append(
                    f"{package.name}: {len(unbuilt)} file(s) of referenced projects are not "
                    "built, so tsc could not follow them (run the project's own build once)."
                )
            located += [p for p in found if p not in unbuilt]
            general += other
            if not (found or other):
                return [Problem("environment", f"{command} could not run: {last_line(out)}")], notes
    if general and not located:
        kind = "compile" if item.setup else "environment"
        return [Problem(kind, general[0], package.path(TSCONFIG))], [
            *notes,
            *(f"{command}: {g}" for g in general[1:3]),
        ]
    problems: list[Problem] = []
    before: list[str] = []
    for problem in located:
        if item.setup or (problem.file or "") in reached:
            problems.append(problem)
        else:
            before.append(f"{problem.file}:{problem.line}")
    if before:
        notes.append(
            f"{len(before)} type error(s) in code this change does not reach, so they were "
            f"there before (first: {before[0]}). They need their own fix."
        )
    return problems, notes


def _parse_error(path: Path, folder: Path) -> tuple[str, int | None] | None:
    """Why Node.js cannot read the file, and the line. A copy says by its ending what the
    file is: Node.js itself only guesses, and passes a broken module without reading it."""
    text = path.read_bytes()
    kinds = {".mjs": (".mjs",), ".cjs": (".cjs",)}.get(path.suffix, (".cjs", ".mjs"))
    errors = {}
    for kind in kinds:
        copy = folder / f"copy{kind}"
        copy.write_bytes(text)
        argv = [node() or "node", "--check", str(copy)]
        out = proc.run(argv, cwd=folder, env=CI_ENV, timeout=60)
        error = re.search(r"^SyntaxError: (.+)$", out.stderr, re.M)
        if out.ok or error is None:
            return None
        line = re.search(r"copy\.[cm]js:(\d+)$", out.stderr, re.M)
        errors[kind] = (error[1], int(line[1]) if line else None)
    module = re.search(rb"^\s*(?:import\b[^(]|export\b)", text, re.M)
    return errors.get(".mjs" if module else ".cjs") or next(iter(errors.values()))


def syntax(item: PackagePlan) -> tuple[list[Problem], list[str]]:
    """Does Node.js read the file at all? For projects with no linter."""
    problems, unread = [], []
    with tempfile.TemporaryDirectory(prefix="wh-syntax-") as folder:
        for path in item.syntax:
            full = item.package.root / path
            error = _parse_error(full, Path(folder)) if full.is_file() else None
            if error is None:
                continue
            text = full.read_text(encoding="utf-8", errors="replace")
            if NOT_PLAIN.search(text) or "token '<'" in error[0] and TAGS.search(text):
                unread.append(path)
            else:
                problems.append(Problem("compile", error[0], path, error[1]))
    if not unread:
        return problems, []
    note = f"{len(unread)} file(s) with JSX, Flow or template tags (first: {unread[0]})"
    return problems, [f"{note} were not checked: the project has no linter that reads them."]


# ---- lint --------------------------------------------------------------------------------


def _inside(root: Path, folder: Path, files: list[str]) -> list[str]:
    """Files as paths from the folder the tool runs in; unusual names are left out."""
    found = []
    for path in files:
        full = root / path
        if safe(path) and full.is_file() and (folder == full.parent or folder in full.parents):
            found.append(full.relative_to(folder).as_posix())
    return found


def eslint(
    item: PackagePlan, plan: JsPlan, added: dict[str, set[int] | None], paths: Paths
) -> tuple[list[Problem], list[str]]:
    folder = item.package.eslint
    if folder is None:
        return [], []
    script = tool(item.package.dir, "eslint")
    files = _inside(item.package.root, folder, item.lint)
    if script is None or not files:
        note = "ESLint is set up but not installed in node_modules, so lint did not run."
        return [], [note] if script is None and files else []
    out = proc.run(
        [*_node(script), "--format", "json", "--no-warn-ignored", *files],
        cwd=folder,
        env=CI_ENV,
        timeout=900,
    )
    if "no-warn-ignored" in out.stderr:  # ESLint 8 and older do not know the option
        out = proc.run(
            [*_node(script), "--format", "json", *files], cwd=folder, env=CI_ENV, timeout=900
        )
    report = _json_line(out.stdout)
    if out.timed_out or not isinstance(report, list):
        return [], [f"ESLint could not run, so lint was not checked: {last_line(out)}"]
    problems: list[Problem] = []
    for result in report:
        if not isinstance(result, dict):
            continue
        file = paths.relative(str(result.get("filePath", "")))
        for message in result.get("messages") or []:
            if not isinstance(message, dict) or not isinstance(message.get("line"), int):
                continue  # "File ignored ..." and other notes without a place
            text = str(message.get("message", "")).strip()
            rule = message.get("ruleId")
            text = f"{text} ({rule})" if rule else text
            line = message["line"]
            if message.get("fatal"):
                problems.append(Problem("compile", text[:300], file, line))
            elif plan.lint_added and is_added(added, file, line):
                problems.append(Problem("lint", text[:300], file, line))
    return problems, []


def _json_line(text: str) -> Any:
    for line in reversed(text.splitlines()):
        if line.strip().startswith("["):
            try:
                return json.loads(line)
            except ValueError:
                return None
    return None


def parse_github(text: str, paths: Paths, base: str = "") -> list[tuple[str, Problem]]:
    """(rule, problem) of each `::error title=…,file=…,line=…::message` line (Biome)."""
    found = []
    for raw in plain(text).splitlines():
        match = GITHUB_LINE.match(raw.strip())
        if match is None:
            continue
        props = dict(p.split("=", 1) for p in match["props"].split(",") if "=" in p)
        if match["level"] == "notice" or not props.get("file"):
            continue
        rule = props.get("title", "")
        message = match["msg"].replace("%0A", " ").strip()
        line = int(props["line"]) if props.get("line", "").isdigit() else None
        found.append(
            (
                rule,
                Problem(
                    "lint", f"{message} ({rule})"[:300], paths.relative(props["file"], base), line
                ),
            )
        )
    return found


def biome_lint(
    item: PackagePlan, plan: JsPlan, added: dict[str, set[int] | None], paths: Paths
) -> tuple[list[Problem], list[str]]:
    folder = item.package.biome
    if folder is None:
        return [], []
    script = tool(item.package.dir, "@biomejs/biome", "biome")
    files = _inside(item.package.root, folder, [*item.lint, *item.styles])
    if script is None or not files:
        note = "Biome is set up but not installed in node_modules, so lint did not run."
        return [], [note] if script is None and files else []
    out = proc.run(
        [
            *_node(script),
            "lint",
            "--reporter=github",
            "--max-diagnostics=200",
            "--no-errors-on-unmatched",
            *files,
        ],
        cwd=folder,
        env=CI_ENV,
        timeout=600,
    )
    found = parse_github(out.stdout + "\n" + out.stderr, paths, _rel(folder, item.package.root))
    if not out.ok and not found:
        return [], [f"Biome could not run, so lint was not checked: {last_line(out)}"]
    problems = []
    for rule, problem in found:
        if rule.startswith("parse"):
            problem.kind = "compile"
            problems.append(problem)
        elif plan.lint_added and problem.line and is_added(added, problem.file or "", problem.line):
            problems.append(problem)
    return problems, []


def _rel(folder: Path, root: Path) -> str:
    rel = folder.relative_to(root).as_posix()
    return "" if rel == "." else rel


def stylelint(
    item: PackagePlan, added: dict[str, set[int] | None], paths: Paths
) -> tuple[list[Problem], list[str]]:
    folder = item.package.stylelint
    if folder is None:
        return [], []
    script = tool(item.package.dir, "stylelint")
    files = _inside(item.package.root, folder, item.styles)
    if script is None or not files:
        note = "Stylelint is set up but not installed in node_modules, so it did not run."
        return [], [note] if script is None and files else []
    out = proc.run(
        [*_node(script), "--formatter", "json", "--allow-empty-input", *files],
        cwd=folder,
        env=CI_ENV,
        timeout=600,
    )
    report = _json_line(out.stdout) or _json_line(out.stderr)  # 16 and later use stderr
    if not isinstance(report, list):
        if out.ok:
            return [], []
        return [], [f"Stylelint could not run, so styles were not checked: {last_line(out)}"]
    problems: list[Problem] = []
    for result in report:
        file = paths.relative(str(result.get("source", "")))
        for warning in result.get("warnings") or []:
            line = warning.get("line")
            text = str(warning.get("text", ""))[:300]
            if warning.get("rule") == "CssSyntaxError":
                problems.append(Problem("compile", text, file, line))
            elif isinstance(line, int) and is_added(added, file, line):
                problems.append(Problem("lint", text, file, line))
    return problems, []


# ---- formatting --------------------------------------------------------------------------


@dataclass
class Formatter:
    label: str
    folder: Path  # where it runs: next to its configuration
    argv: list[str]
    fix: str
    biome: bool = False

    def stdin(self, path: str, text: str) -> proc.Result:
        option = [f"--stdin-file-path={path}"] if self.biome else ["--stdin-filepath", path]
        command = [*self.argv, "format"] if self.biome else self.argv
        return proc.run(
            [*command, *option], cwd=self.folder, env=CI_ENV, timeout=120, input_text=text
        )

    def different(self, files: list[str]) -> tuple[set[str], str]:
        """The files (from the folder) that are not formatted, or why it could not tell."""
        if self.biome:
            argv = [*self.argv, "format", "--reporter=github", "--max-diagnostics=200"]
            argv += ["--no-errors-on-unmatched", *files]
        else:
            argv = [*self.argv, "--list-different", "--ignore-unknown", *files]
        out = proc.run(argv, cwd=self.folder, env=CI_ENV, timeout=600)
        if out.timed_out or out.returncode not in (0, 1, 2):
            return set(), last_line(out)
        if self.biome:
            found = parse_github(out.stdout + "\n" + out.stderr, Paths(self.folder))
            return {p.file or "" for rule, p in found if rule == "format"}, ""
        lines = plain(out.stdout).splitlines()
        return {
            line.strip().replace("\\", "/").removeprefix("./")
            for line in lines
            if line.strip() and not line.startswith("[")
        }, ""


def formatter(package: JsPackage) -> Formatter | None:
    """Prettier when the project has it set up, else Biome with its formatter on."""
    if package.prettier is not None:
        script = tool(package.dir, "prettier")
        if script is not None:
            return Formatter("Prettier", package.prettier, _node(script), "npx prettier --write")
    if package.biome is not None:
        data = next(
            (d for n in BIOME_CONFIGS if (d := read_json(package.biome / n)) is not None), {}
        )
        settings = data.get("formatter")
        off = isinstance(settings, dict) and settings.get("enabled") is False
        script = tool(package.dir, "@biomejs/biome", "biome")
        if script is not None and not off:
            fix = "npx biome format --write"
            return Formatter("Biome", package.biome, _node(script), fix, biome=True)
    return None


def _keeps_formatted(tool_: Formatter, package: JsPackage, ctx: DiffContext) -> bool:
    """Whether the package's untouched code is formatted: if not, new files need not be."""
    changed = {c.path for c in ctx.changes}
    sample = [
        path
        for path in ctx.base_files
        if is_code(path)
        and package.owns(path)
        and "/" in path
        and path not in changed
        and not TEST_FILE.search(path)
    ][:8]
    files = _inside(package.root, tool_.folder, sample)
    if not files:
        return True
    different, why = tool_.different(files)
    return not different and not why


def formatting(item: PackagePlan, ctx: DiffContext) -> tuple[list[Problem], list[str]]:
    tool_ = formatter(item.package)
    if tool_ is None:
        return [], []
    files = _inside(item.package.root, tool_.folder, item.format)
    if not files:
        return [], []
    different, why = tool_.different(files)
    if why:
        return [], [f"{tool_.label} could not run, so formatting was not checked: {why}"]
    by_path: dict[str, FileChange] = {c.path: c for c in ctx.changes}
    base = _rel(tool_.folder, item.package.root)
    problems: list[Problem] = []
    keeps: bool | None = None
    checked = 0
    for name in files:
        path = f"{base}/{name}" if base else name
        change = by_path.get(path)
        if name not in different or change is None:
            continue
        if change.status == "M" and checked < MAX_BASE_CHECKS:
            checked += 1
            old = ctx.base_text(path)
            if old is None:
                continue
            out = tool_.stdin(name, old)
            if not out.ok or out.stdout != old:
                continue  # it was not formatted before either
        else:
            if keeps is None:
                keeps = _keeps_formatted(tool_, item.package, ctx)
            if not keeps:
                continue
        problems.append(Problem("style", f"not formatted: run `{tool_.fix} {name}`", path))
    return problems, []


# ---- tests -------------------------------------------------------------------------------


@dataclass
class TestRun:
    __test__ = False  # not a test class, whatever pytest thinks of its name

    problems: list[Problem] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    timed_out: bool = False


def _first_lines(text: str, count: int = 3) -> str:
    lines = [
        line.strip()
        for line in plain(text).splitlines()
        if line.strip()
        and not line.strip().startswith(("at ", "●", "|", ">"))
        and not re.match(r"^\d+ \|", line.strip())
    ]
    return " / ".join(lines[:count])[:300]


def parse_report(report: dict[str, Any], paths: Paths, runner: str) -> list[Problem]:
    """Failures of a Jest JSON report; Vitest writes the same format."""
    problems: list[Problem] = []
    for suite in report.get("testResults") or []:
        if not isinstance(suite, dict):
            continue
        file = paths.relative(str(suite.get("name", "")))
        assertions = [a for a in suite.get("assertionResults") or [] if isinstance(a, dict)]
        failed = [a for a in assertions if a.get("status") == "failed"]
        if suite.get("status") == "failed" and not failed:
            message = plain(str(suite.get("message") or ""))
            where = re.search(r"\(?((?:/|[A-Za-z]:)[^()\s]+?):(\d+):(\d+)\)?", message)
            place = paths.relative(where.group(1)) if where else file
            own = where is not None and not place.startswith("/") and "node_modules" not in place
            problems.append(
                Problem(
                    "compile",
                    f"the test file could not run: {_first_lines(message, 2)}",
                    place if own else file,
                    int(where.group(2)) if where and own else None,
                )
            )
            continue
        for test in failed:
            name = str(test.get("fullName") or test.get("title") or "a test")
            body = "\n".join(str(m) for m in test.get("failureMessages") or [])
            location = test.get("location") if isinstance(test.get("location"), dict) else {}
            line = location.get("line") if isinstance(location.get("line"), int) else None
            if line is None and (own := _own_frame(body, file, paths)):
                line = own
            text = f"{name} failed: {_first_lines(body)}"
            if SNAPSHOT.search(body):
                text += (
                    " (a snapshot: if the page was meant to change, update it with "
                    f"`npx {runner} -u {file}` and show the snapshot's diff)"
                )
            problems.append(Problem("test", text[:400], file, line))
    return problems


def _own_frame(body: str, file: str, paths: Paths) -> int | None:
    for match in re.finditer(r"\(?((?:/|[A-Za-z]:|file:)[^()\s]+?):(\d+):\d+\)?", plain(body)):
        if paths.relative(match.group(1)) == file:
            return int(match.group(2))
    return None


def _runner_argv(item: PackagePlan, script: Path, report: Path) -> list[str]:
    root, runner = item.package.root, item.package.test_runner
    files = list(item.tests or [])
    if not all(safe(p) for p in files):
        files = []  # an unusual file name: run every test rather than quote it
    full = [str(root / p) for p in files]
    if runner == "jest":
        argv = [*_node(script), "--ci", "--json", f"--outputFile={report}"]
        argv += ["--testLocationInResults", "--watchman=false", "--passWithNoTests"]
        return [*argv, "--findRelatedTests", *full] if full else argv
    options = ["--run", "--reporter=json", f"--outputFile={report}", "--passWithNoTests"]
    return [*_node(script), "related" if full else "run", *options, *full]


def run_tests(item: PackagePlan, manager: str, paths: Paths, timeout_s: float) -> TestRun:
    package, runner = item.package, item.package.test_runner
    if runner in ("angular", "script"):
        return _run_script_tests(item, manager, timeout_s)
    run = TestRun()
    script = tool(package.dir, runner)
    if script is None:
        run.problems.append(Problem("environment", f"{runner} is set up but not installed."))
        return run
    with tempfile.TemporaryDirectory(prefix="wh-tests-") as folder:
        report_path = Path(folder) / "report.json"
        argv = _runner_argv(item, script, report_path)
        out = proc.run(argv, cwd=package.dir, env=CI_ENV, timeout=timeout_s, tree=True)
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            report = None
    if out.timed_out:
        run.timed_out = True
        minutes = f"{timeout_s // 60:.0f}"
        run.problems.append(Problem("environment", f"{runner} did not finish in {minutes} min."))
        return run
    if not isinstance(report, dict):
        if out.ok:
            run.notes.append(f"{package.name}: no tests are related to this change.")
        elif match := ENVIRONMENT.search(out.stdout + out.stderr):
            run.problems.append(Problem("environment", match.group(0)))
        else:
            run.problems.append(Problem("test", f"{runner} could not run: {last_line(out)}"))
        return run
    run.problems = parse_report(report, paths, runner)
    if not report.get("testResults"):
        run.notes.append(f"{package.name}: no tests are related to this change.")
    elif not out.ok and not run.problems:
        run.problems.append(Problem("test", f"{runner} failed: {last_line(out)}"))
    return run


def _run_script_tests(item: PackagePlan, manager: str, timeout_s: float) -> TestRun:
    """A runner with no report the harness reads (node --test, Mocha, Angular's builder):
    its own test script, judged by its exit code."""
    run = TestRun()
    package = item.package
    if package.test_runner == "angular":
        script = tool(package.dir, "@angular/cli", "ng")
        if script is None:
            run.problems.append(Problem("environment", "@angular/cli is not installed."))
            return run
        argv = [*_node(script), "test", "--watch=false", "--no-progress"]
        if "karma" in package.deps:
            argv.append("--browsers=ChromeHeadless")
    else:
        command = shutil.which(manager)
        if command is None:
            run.problems.append(Problem("environment", f"{manager} was not found."))
            return run
        argv = [command, "run", "test"]
    out = proc.run(argv, cwd=package.dir, env=CI_ENV, timeout=timeout_s, tree=True)
    if out.timed_out:
        run.timed_out = True
        minutes = f"{timeout_s // 60:.0f}"
        run.problems.append(Problem("environment", f"the tests did not finish in {minutes} min."))
    elif not out.ok:
        text = plain(out.stdout + "\n" + out.stderr)
        if match := ENVIRONMENT.search(text):
            run.problems.append(Problem("environment", match.group(0)))
            return run
        failed = re.findall(r"^\s*(?:✖|✗|×|not ok \d+ -|FAIL(?:ED)?\b|\d+\))\s*(.+)$", text, re.M)
        names = list(dict.fromkeys(name.strip()[:200] for name in failed))[:10]
        run.problems += [Problem("test", f"{name} failed", package.path("")) for name in names]
        if not names:
            run.problems.append(Problem("test", f"the test script failed: {last_line(out)}"))
    return run


# ---- running -----------------------------------------------------------------------------


def run_extra(root: Path, commands: list[str], timeout_s: float) -> list[Problem]:
    """Your own commands (web.extra_checks): each must end with exit code 0."""
    problems = []
    for command in commands:
        try:
            argv = shlex.split(command)
        except ValueError:
            argv = []
        found = shutil.which(argv[0]) if argv else None
        if found is None:
            problems.append(Problem("environment", f"web.extra_checks: cannot run `{command}`"))
            continue
        out = proc.run([found, *argv[1:]], cwd=root, env=CI_ENV, timeout=timeout_s)
        if out.timed_out:
            problems.append(Problem("environment", f"`{command}` did not finish in time."))
        elif not out.ok:
            shown = " / ".join(tail(out, 6).splitlines())[:600]
            problems.append(Problem("task", f"`{command}` failed: {shown}"))
    return problems


def run_checks(
    project: JsProject,
    plan: JsPlan,
    ctx: DiffContext,
    cfg: dict[str, Any] | None = None,
    *,
    timeout_s: float,
) -> CheckResult:
    """Types, lint, formatting, tests, then the build. The caller holds the lock."""
    start = time.monotonic()
    notes: list[str] = []

    def result(status: str, problems: list[Problem]) -> CheckResult:
        return CheckResult(status, plan, problems, time.monotonic() - start, notes)

    if not plan.tasks:
        return CheckResult("SKIPPED", plan, [], 0.0)
    if plan.packages and project.pnp:
        notes.append(
            "Yarn Plug'n'Play has no node_modules folder, so the JavaScript checks did not run."
        )
        plan.packages = []
    missing = [
        p
        for p in plan.packages
        if p.needs_packages and p.package.deps and not node_modules(p.package.dir)
    ]
    absent: list[Problem] = []
    if missing:
        where = missing[0].package.rel
        command = INSTALL[project.manager]
        text = f"Packages are not installed{f' in {where}' if where else ''}: run `{command}`."
        absent = [Problem("environment", text)]
        # The other packages are still checked, and the missing ones for their syntax.
        kept = [
            PackagePlan(p.package, syntax=p.syntax) if p in missing else p for p in plan.packages
        ]
        plan.packages = [p for p in kept if p.tasks]
        if not plan.packages:
            return result("ENVIRONMENT", absent)
    paths = Paths(project.root)
    added = added_lines(ctx)
    problems: list[Problem] = []
    for item in plan.packages:
        if item.typecheck:
            found, more = typecheck(item, plan.reached, paths, timeout_s)
            problems += found
            notes += more
            if found and all(p.kind == "environment" for p in found):
                return result("ENVIRONMENT", problems + absent)
        found, more = syntax(item)
        problems += found
        notes += more
        for found, more in (
            eslint(item, plan, added, paths) if item.lint else ([], []),
            biome_lint(item, plan, added, paths) if item.lint or item.styles else ([], []),
            stylelint(item, added, paths) if item.styles else ([], []),
            formatting(item, ctx) if item.format else ([], []),
        ):
            problems += found
            notes += more
    if any(p.kind == "compile" for p in problems):
        if any(p.tests is not None or p.build for p in plan.packages):
            notes.append("Tests and builds did not run: fix the errors above first.")
        return result("FAIL", problems + absent)
    timed_out = False
    for item in plan.packages:
        if item.tests is not None:
            run = run_tests(item, project.manager, paths, timeout_s)
            problems += run.problems
            notes += run.notes
            timed_out = timed_out or run.timed_out
    if not problems:
        budget = int((cfg or {}).get("web", {}).get("bundle_budget_kb") or 0)
        for item in plan.packages:
            if item.build:
                built = build.run(item.package, project.manager, paths, timeout_s, budget)
                problems += built.problems
                notes += built.notes
        problems += run_extra(project.root, plan.extra, timeout_s)
    elif plan.extra or any(p.build for p in plan.packages):
        notes.append("The build and your own checks did not run: fix the problems above first.")
    return result(overall(problems + absent, timed_out), problems + absent)


def check(
    root: Path,
    ctx: DiffContext,
    cfg: dict[str, Any],
    *,
    timeout_s: float,
    wait_for_lock_s: float = 30 * 60,
) -> CheckResult | None:
    """All JavaScript gates for a change, or None when the project has no package.json."""
    project = load(root)
    if project is None:
        return None
    plan = plan_checks(project, [(c.path, c.status) for c in ctx.changes], cfg)
    if not plan.tasks:
        return CheckResult("SKIPPED", plan, [], 0.0)
    if node() is None and not (plan.extra or any(p.needs_packages for p in plan.packages)):
        return CheckResult("SKIPPED", plan, [], 0.0, notes=[NO_NODE])
    if node() is None:
        return CheckResult("ENVIRONMENT", plan, [Problem("environment", NO_NODE)], 0.0)
    with build_lock(f"JavaScript checks in {root.name}", wait_for_lock_s):
        return run_checks(project, plan, ctx, cfg, timeout_s=timeout_s)


# ---- detectors ---------------------------------------------------------------------------

PLURAL = re.compile(r"_(?:zero|one|two|few|many|other)$")


def _keys(text: str | None) -> set[str]:
    """Flat keys of a translation file (a.b.c), plural forms counted once (i18next)."""
    try:
        data = json.loads(text or "{}")
    except ValueError:
        return set()
    found: set[str] = set()

    def walk(value: Any, prefix: str) -> None:
        if isinstance(value, dict):
            for key, child in value.items():
                walk(child, f"{prefix}.{key}" if prefix else str(key))
        elif prefix:
            found.add(PLURAL.sub("", prefix))

    if isinstance(data, dict):
        walk(data, "")
    return found


# A service or a tool fills in the other languages after the change.
TRANSLATED_ELSEWHERE = re.compile(
    r"(?:^|/)(?:\.?crowdin\.ya?ml|\.tx/config|\.?lokalise\.\w+|localazy\.json|i18n\.lock|"
    r"\.i18nrc(?:\.\w+)?|\.?weblate(?:\.\w+)?|\.phrase\.ya?ml|\.?gitlocalize\.\w+)$"
)


def translations_parity(ctx: DiffContext) -> list[Finding]:
    """New strings in the English translation file must be in every other language's."""
    deleted = {c.path for c in ctx.changes if c.status == "D"}
    present = sorted((set(ctx.base_files) | {c.path for c in ctx.changes}) - deleted)
    if any(TRANSLATED_ELSEWHERE.search(path) for path in present):
        return []
    findings: list[Finding] = []
    for files in translation_files([p for p in present if p.endswith(".json")]).values():
        english = [p for p in files if is_english(locale_of(p))]
        source = next((p for p in english if locale_of(p) == "en"), english[0] if english else "")
        change = next((c for c in ctx.changes if c.path == source and c.status != "D"), None)
        if change is None:
            continue
        added = sorted(_keys(change.new_text) - _keys(ctx.base_text(source)))
        if not added:
            continue
        lacking: dict[tuple[str, ...], list[str]] = {}
        for other in files:
            if other in english:
                continue
            present_keys = _keys(facts(ctx).text(other))
            if missing := tuple(key for key in added if key not in present_keys):
                lacking.setdefault(missing, []).append(other)
        for missing, others in lacking.items():
            names = [str(locale_of(path)) for path in others]
            where = f" in {len(names)} languages ({_some(names)})" if len(names) > 1 else ""
            findings.append(
                Finding(
                    "i18n",
                    Severity.WARNING,
                    others[0],
                    f"Missing translations{where}: {_some(missing)}.",
                    hint="Add them, or the page shows the key or the English text there.",
                )
            )
    return findings


def _some(names: Sequence[str], most: int = 10) -> str:
    more = f" and {len(names) - most} more" if len(names) > most else ""
    return ", ".join(names[:most]) + more


__all__ = ["check", "plan_checks", "run_checks", "translations_parity"]
