"""The project's own browser tests (Playwright or Cypress) as its regression suite, for
zero tokens.

- Before a tester agent tries a change, the harness runs the suite itself against the app
  it started. A failing test fails the browser test.
- The tester proposes a Playwright test for each criterion it checked. They are proposals:
  `web-harness e2e keep` adds them to the project's test folder.
- Passwords never go in a test file. A test reads `process.env.E2E_USERNAME` and
  `process.env.E2E_PASSWORD`; the harness puts the test account's values there when it
  runs the suite, so they are not on a command line either."""

from __future__ import annotations

import json
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ... import proc, testaccounts
from ..common import plain, tail
from ..js import project as js_project
from ..quiet import ENV

USER_VAR = "E2E_USERNAME"
PASSWORD_VAR = "E2E_PASSWORD"
URL_VARS = ("BASE_URL", "PLAYWRIGHT_BASE_URL", "PLAYWRIGHT_TEST_BASE_URL", "CYPRESS_BASE_URL")
MAX_SPEC = 32 * 1024
MAX_SPECS = 20
SPEC_FILE = re.compile(r"\.(?:spec|test|e2e|cy)\.[cm]?[jt]sx?$")
TEST_DIR = re.compile(r"\btestDir\s*:\s*['\"]([^'\"]+)['\"]")
IMPORT = re.compile(r"(?:\bfrom\s*|\bimport\s*\(?\s*|\brequire\s*\(\s*)['\"]([^'\"]+)['\"]")
ALLOWED_IMPORTS = ("@playwright/test", "@axe-core/playwright")
UNSAFE = re.compile(
    r"\b(?:child_process|execSync|spawnSync|eval|Function|globalThis|"
    r"process\s*(?:\.\s*(?!env\b)\w+|\[))|"
    r"process\.env(?!\.(?:E2E_USERNAME|E2E_PASSWORD)\b)"
)
OUTSIDE_URL = re.compile(r"['\"`]https?://(?!localhost\b|127\.0\.0\.1\b)[^'\"`]+")


@dataclass
class SpecResult:
    name: str
    status: str  # PASS | FAIL
    message: str = ""


@dataclass
class SuiteRun:
    status: str  # PASS | FAIL | SKIPPED | ENVIRONMENT
    message: str
    specs: list[SpecResult] = field(default_factory=list)
    tail: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "message": self.message,
            "specs": [vars(spec) for spec in self.specs],
        }


def package(root: Path, app: str = "") -> js_project.JsPackage | None:
    """The package with browser tests: the app's own, else the first one that has them (a
    phone app's only when no other has)."""
    project = js_project.load(root)
    if project is None:
        return None
    found = sorted((p for p in project.packages if p.e2e), key=lambda p: p.native)
    return next((p for p in found if app and app in (p.rel, p.name)), found[0] if found else None)


def test_dir(owner: js_project.JsPackage) -> Path:
    """Where the package's Playwright tests live."""
    config = next(
        (owner.dir / n for n in js_project.PLAYWRIGHT_CONFIGS if (owner.dir / n).is_file()), None
    )
    if config is not None:
        match = TEST_DIR.search(config.read_text(encoding="utf-8", errors="replace"))
        folder = (owner.dir / match.group(1)).resolve() if match else None
        if folder is not None and owner.dir.resolve() in (folder, *folder.parents):
            return folder
    for name in ("e2e", "tests/e2e", "tests"):
        if (owner.dir / name).is_dir():
            return owner.dir / name
    return owner.dir / "e2e"


def suite(root: Path, app: str = "") -> list[str]:
    """The project's browser test files."""
    owner = package(root, app)
    if owner is None:
        return []
    folder = owner.dir / "cypress" if owner.e2e == "cypress" else test_dir(owner)
    if not folder.is_dir():
        return []
    return sorted(
        path.relative_to(root.resolve() if path.is_relative_to(root.resolve()) else root).as_posix()
        for path in folder.rglob("*")
        if path.is_file() and SPEC_FILE.search(path.name) and "node_modules" not in path.parts
    )


def login_env(root: Path, account: str = "") -> tuple[dict[str, str], str]:
    """The test account's user name and password for the tests, and its name."""
    accounts = [a for a in testaccounts.load(root) if testaccounts.has_password(root, a.name)]
    chosen = next((a for a in accounts if a.name == account), None) if account else None
    chosen = chosen or (accounts[0] if accounts else None)
    secret = testaccounts.password(root, chosen.name) if chosen else None
    if chosen is None or not secret:
        return {}, ""
    return {USER_VAR: chosen.username, PASSWORD_VAR: secret}, chosen.name


def parse_report(data: Any) -> list[SpecResult]:
    """Results from Playwright's JSON report. A test that passed on a retry passed."""
    found: list[SpecResult] = []

    def walk(node: dict[str, Any], names: list[str]) -> None:
        for spec in node.get("specs", []):
            tests = spec.get("tests", [])
            if tests and all(t.get("status") == "skipped" for t in tests):
                continue
            title = " > ".join([*names, str(spec.get("title", ""))])
            if spec.get("ok"):
                found.append(SpecResult(title, "PASS"))
                continue
            errors = [
                str((r.get("error") or {}).get("message", ""))
                for t in tests
                for r in t.get("results", [])
            ]
            text = plain(next((e for e in errors if e), "failed"))
            lines = [line.strip() for line in text.splitlines() if line.strip()]
            found.append(SpecResult(title, "FAIL", " ".join(lines[:4])[:300]))
        for child in node.get("suites", []):
            walk(child, [*names, str(child.get("title", ""))])

    if isinstance(data, dict):
        walk(data, [])
    return found


def run_suite(
    root: Path,
    url: str,
    *,
    app: str = "",
    account: str = "",
    timeout_s: float = 20 * 60,
) -> SuiteRun:
    """Run the project's browser tests against the app at `url`."""
    owner = package(root, app)
    if owner is None or not suite(root, app):
        return SuiteRun("SKIPPED", "The project has no Playwright or Cypress tests.")
    title = owner.e2e.capitalize()
    name = "@playwright/test" if owner.e2e == "playwright" else "cypress"
    script = js_project.tool(owner.dir, name, owner.e2e)
    node = js_project.node()
    if script is None or node is None:
        what = "Node.js" if node is None else f"{owner.e2e} in node_modules"
        return SuiteRun("ENVIRONMENT", f"The {title} tests did not run: {what} was not found.")
    login, used = login_env(root, account)
    env = {**ENV, **dict.fromkeys(URL_VARS, url), **login, "CI": ""}
    with tempfile.TemporaryDirectory(prefix="wh-e2e-") as temp:
        report = Path(temp) / "report.json"
        if owner.e2e == "playwright":
            env["PLAYWRIGHT_JSON_OUTPUT_NAME"] = str(report)
            env["PLAYWRIGHT_HTML_OPEN"] = "never"
            argv = [node, str(script), "test", "--reporter=json", f"--output={temp}/results"]
        else:
            argv = [node, str(script), "run", "--config", f"baseUrl={url},video=false"]
        out = proc.run(argv, cwd=owner.dir, env=env, timeout=timeout_s)
        try:
            data = json.loads(report.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = None
    hidden = [login[PASSWORD_VAR]] if login else []
    text = testaccounts.scrub_text(tail(out, 30), hidden)
    if out.timed_out:
        late = f"The {title} tests did not finish in {timeout_s // 60:.0f} min."
        return SuiteRun("ENVIRONMENT", late, tail=text)
    results = parse_report(data)
    if owner.e2e == "cypress":  # its exit code is the number of failed tests
        status = "PASS" if out.ok else "FAIL"
        results = [SpecResult("cypress run", status, "" if out.ok else text.splitlines()[-1][:300])]
    for result in results:
        result.message = testaccounts.scrub_text(result.message, hidden)
    if not results:
        errors = (data or {}).get("errors") if isinstance(data, dict) else None
        why = plain(str(errors[0].get("message", ""))) if errors else text
        why = testaccounts.scrub_text(why, hidden).strip()
        if out.ok:
            return SuiteRun("SKIPPED", f"{title} ran no test.", tail=text)
        return SuiteRun("ENVIRONMENT", f"The {title} tests could not run: {why[:300]}", tail=text)
    failed = [r for r in results if r.status == "FAIL"]
    if failed and all("Executable doesn't exist" in r.message for r in failed):
        return SuiteRun(
            "ENVIRONMENT",
            "The Playwright tests did not run: its browser is not installed. Run in "
            f"{owner.rel or 'the project'}: npx playwright install chromium",
            tail=text,
        )
    note = f" (logged in as test account {used})" if used else ""
    if failed:
        first = failed[0]
        return SuiteRun(
            "FAIL",
            f"Regression: {len(failed)} of {len(results)} {title} test(s) failed{note}. "
            f"First: {first.name}: {first.message or 'failed'}",
            results,
            text,
        )
    message = f"Regression: all {len(results)} {title} test(s) passed{note}."
    return SuiteRun("PASS", message, results, text)


# ---- tests the tester proposes -------------------------------------------------------------


def check_spec(code: str, secrets: list[str]) -> str:
    """Why a proposed test cannot be kept, or ""."""
    if len(code.encode()) > MAX_SPEC:
        return "too big"
    if any(s and len(s) >= testaccounts.MIN_SCRUB and s in code for s in secrets):
        return f"it contains a password (use process.env.{PASSWORD_VAR})"
    imports = IMPORT.findall(code)
    if "@playwright/test" not in imports or not re.search(r"\btest\s*[.(]", code):
        return "not a Playwright test"
    if other := next((name for name in imports if name not in ALLOWED_IMPORTS), ""):
        return f"it imports {other}"
    if match := UNSAFE.search(code):
        return f"it uses {match.group(0)}, which a browser test does not need"
    if match := OUTSIDE_URL.search(code):
        return f"it opens {match.group(0)[1:80]}, which is not the app"
    return ""


def collect_specs(
    proposed: list[dict[str, Any]], keep: Path, root: Path, secrets: list[str]
) -> tuple[list[str], list[str]]:
    """Save the tests the tester proposed (name and code) in the task's folder."""
    kept: list[str] = []
    rejected: list[str] = []
    for item in proposed:
        name, code = str(item.get("name", "")), str(item.get("code", ""))
        why = check_spec(code, secrets)
        if not why and len(kept) >= MAX_SPECS:
            why = f"more than {MAX_SPECS} tests"
        if why:
            rejected.append(f"{name or 'a test'}: {why}")
            continue
        stem = re.sub(r"\.(?:spec|test)\.[jt]s$", "", name)
        stem = re.sub(r"[^\w-]+", "-", stem).strip("-")[:50] or "test"
        keep.mkdir(parents=True, exist_ok=True)
        target = keep / f"{stem}.spec.ts"
        target.write_text(code.rstrip() + "\n", encoding="utf-8")
        kept.append(target.relative_to(root).as_posix())
    return kept, rejected


def keep_specs(root: Path, files: list[Path], prefix: str, app: str = "") -> list[str]:
    """Add proposed tests to the project's Playwright folder, named after the task. Never
    overwrites a file."""
    owner = package(root, app)
    if owner is None or owner.e2e != "playwright":
        return []
    folder = test_dir(owner)
    ending = ".ts" if owner.typescript else ".js"
    added: list[str] = []
    for source in files:
        target = folder / f"{prefix}-{source.name.removesuffix('.ts')}{ending}"
        if target.exists():
            continue
        folder.mkdir(parents=True, exist_ok=True)
        target.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
        added.append(target.resolve().relative_to(root.resolve()).as_posix())
    return added
