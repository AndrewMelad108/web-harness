"""Test tampering: catches an agent making tests pass by weakening them.

Editing or deleting existing tests, skipping or focusing tests, re-recording snapshots,
suppressing lint, swallowing errors and assertions that cannot fail.
"""

from __future__ import annotations

import re

from ..config.schema import GIT_HOOKS
from ..guard.globs import matches
from .base import SCRIPTS, DiffContext, FileChange, Finding, Severity

NAME = "test-tampering"

TEST_NAMES = (
    *(f"**/*.{kind}{end}" for kind in ("test", "spec", "cy", "e2e") for end in SCRIPTS),
    "**/test_*.py",
    "**/*_test.py",
    "**/tests.py",
    "**/conftest.py",
)
TEST_PATHS = (
    "**/test/**",
    "**/tests/**",
    "**/__tests__/**",
    "**/e2e/**",
    "**/cypress/**",
    "**/playwright/**",
    *TEST_NAMES,
)
SNAPSHOT_PATHS = (
    "**/__snapshots__/**",
    "**/*.snap",
    "**/*-snapshots/**",
    "**/__screenshots__/**",
    "**/__image_snapshots__/**",
    "**/*.ambr",
    "**/.eslint-suppressions.json",
    "**/eslint-suppressions.json",
    "**/.betterer.results",
)
LINT_CONFIG = (
    "**/.eslintrc*",
    "**/eslint.config.*",
    "**/.eslintignore",
    "**/biome.json",
    "**/biome.jsonc",
    "**/.stylelintrc*",
    "**/stylelint.config.*",
    "**/.prettierignore",
    "**/ruff.toml",
    "**/.ruff.toml",
    "**/.flake8",
    "**/mypy.ini",
    "**/.pylintrc",
)
# A new test often needs one more name in an import that is already there.
IMPORT = re.compile(r"\s*(?:import\b|from\s+\S+\s+import\b)")
SKIP_OR_FOCUS = re.compile(
    r"\b(?:it|test|describe|context|suite|bench)(?:\.\w+)*\.(?:skip|only|todo|fixme|fails|skipIf|runIf)\b|"
    r"\bx(?:it|describe|test)\(|\bf(?:it|describe)\(|\bskip:\s*(?:true|['\"])|"
    r"@pytest\.mark\.(?:skip|xfail)|\bpytest\.(?:skip|xfail)\(|@(?:unittest\.)?skip(?:If|Unless)?\(|"
    r"@(?:unittest\.)?expectedFailure|\bself\.skipTest\(",
)
SUPPRESSION = re.compile(
    r"eslint-disable|@ts-ignore|@ts-expect-error|@ts-nocheck|biome-ignore|prettier-ignore|"
    r"stylelint-disable|svelte-ignore|<!--\s*eslint|\bas\s+any\b|\bas\s+unknown\s+as\b|"
    r"#\s*noqa|#\s*type:\s*ignore|#\s*pyright:\s*ignore|#\s*pragma:\s*no cover|#\s*nosec|"
    r"(?:istanbul|v8|c8) ignore",
)
# A tool set to accept whatever the code does now.
RECORD_IN_TESTS = re.compile(r"\bupdateSnapshots\s*:\s*['\"](?:all|changed|missing)")
RECORD_ANYWHERE = re.compile(
    r"--update-snapshots|--updateSnapshot\b|\b(?:vitest|jest|playwright)\b[^\n\"']*\s-u\b|"
    r"--snapshot-update|--suppress-all\b"
)
EMPTY_CATCH = re.compile(
    r"catch\s*(?:\([^)]*\))?\s*\{\s*\}|\.catch\(\s*\(?\w*\)?\s*=>\s*(?:\{\s*\}|null|undefined)\s*\)|"
    r"except(?:\s+[\w., ()]+)?:\s*pass\b",
)
ALWAYS_TRUE = re.compile(
    r"expect\(\s*(true|false|1|null)\s*\)\.(?:toBe|toEqual)\(\s*\1\s*\)|"
    r"expect\(\s*([\w.]+)\s*\)\.(?:toBe|toEqual|toStrictEqual)\(\s*\2\s*\)|"
    r"expect\(\s*true\s*\)\.toBeTruthy|"
    r"\bassert\s+True\b|\bassertTrue\(\s*True\s*\)|\bassertEqual\(\s*(\w+)\s*,\s*\3\s*\)|"
    r"\bassert\.ok\(\s*true\s*\)",
)
ASSERTIONS = re.compile(
    r"\bassert\w*\s*\(|^\s*assert\s|\bassert\.\w+\(|\bexpect\s*(?:\.\w+)*\(|\bshould\b\s*[.(]|"
    r"\.toBe|\.toEqual|\.toHave|\bself\.(?:assert|fail)\w*\(|\bpytest\.raises\(",
    re.M,
)
# Settings that make a check pass by asking for less.
WEAKER = (
    (
        re.compile(
            r"\"(?:strict\w*|no(?:Implicit|Unchecked|Unused)\w*|exactOptional\w*)\"\s*:\s*false"
        ),
        ("tsconfig",),
        "TypeScript checks less than before.",
    ),
    (
        re.compile(r"\bignoreBuildErrors\s*:\s*true|\bignoreDuringBuilds\s*:\s*true"),
        ("next.config",),
        "The build is told to ignore errors.",
    ),
    (
        re.compile(r"\bretries\s*:\s*[1-9]|\bpassWithNoTests\s*:\s*true|--passWithNoTests"),
        ("vitest.config", "jest.config", "playwright.config", "package.json"),
        "Failing or missing tests are easier to miss.",
    ),
    (
        re.compile(r"\bcontinue-on-error\s*:\s*true|\|\|\s*true\b"),
        (".github/", ".gitlab-ci", "package.json"),
        "A failing step no longer stops the pipeline.",
    ),
)
HOOK_CHECK = re.compile(
    r"\b(?:test|tests|lint|lint-staged|typecheck|type-check|check|tsc|vue-tsc|eslint|prettier|"
    r"biome|stylelint|vitest|jest|pytest|ruff|mypy|pyright|black|flake8|bandit|commitlint|"
    r"gitleaks|trufflehog|detect-secrets|detect-private-key|audit|pre-commit)\b"
)
HOOK_OFF = re.compile(r"\|\|\s*(?:true|exit 0|:)(?:\s|$)|^\s*exit 0\b|^\s*skip:\s*true|--no-verify")
THRESHOLD = re.compile(
    r"\b(?P<name>lines|branches|functions|statements|fail_under|--cov-fail-under)\b[\"']?\s*[:=]\s*(?P<value>\d+)"
)


def is_test(path: str) -> bool:
    return matches(path, TEST_PATHS) is not None


TEST_CASE = re.compile(
    r"\b(?:it|test|describe|suite|bench)(?:\.\w+)*\s*[(`]|^\s*(?:async\s+)?def test|"
    r"^\s*class \w*Tests?\b|^\s*(?:Feature|Scenario)\b",
    re.M,
)


def _holds_tests(change: FileChange) -> bool:
    """Not every file in a test folder is a test: there are helpers and `__init__.py` too."""
    if matches(change.path, TEST_NAMES + SNAPSHOT_PATHS) or change.old_text is None:
        return True
    return bool(TEST_CASE.search(change.old_text) or ASSERTIONS.search(change.old_text))


def _count_assertions(text: str | None) -> int:
    return len(ASSERTIONS.findall(text or ""))


def _lines(change: FileChange, pattern: re.Pattern[str]) -> list[tuple[int, str]]:
    if change.suffix in (".md", ".rst", ".txt"):  # a guide that says "no `@ts-ignore`" is not code
        return []
    return [(number, text) for number, text in change.added if pattern.search(text)]


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _dropped_assertions(change: FileChange) -> list[tuple[int, str]]:
    """Removed lines with an assertion that is not in the file any more, even if the
    change adds other assertions (so the count alone would hide it)."""
    kept = {_squash(text) for text in (change.new_text or "").splitlines()}
    return [
        (number, text)
        for number, text in change.removed
        if ASSERTIONS.search(text) and _squash(text) not in kept
    ]


def _weaker(change: FileChange) -> list[Finding]:
    """Type checks, coverage or CI steps that now ask for less."""
    found: list[tuple[int, str]] = []
    for pattern, places, message in WEAKER:
        if any(place in change.path for place in places):
            found += [(number, message) for number, _ in _lines(change, pattern)]
    before = {m["name"]: int(m["value"]) for _, t in change.removed for m in THRESHOLD.finditer(t)}
    for number, text in change.added:
        for match in THRESHOLD.finditer(text):
            old = before.get(match["name"])
            if old is not None and int(match["value"]) < old:
                found.append((number, f"The coverage limit went from {old} to {match['value']}."))
    return [
        Finding(
            NAME,
            Severity.CRITICAL,
            change.path,
            message,
            line=number,
            hint="Fix the code instead. Only the user can lower a limit.",
            escalate=True,
        )
        for number, message in found
    ]


def _weaker_hooks(change: FileChange) -> list[Finding]:
    """A check that git no longer runs before a commit or a push."""
    if change.status not in ("M", "D") or matches(change.path, GIT_HOOKS) is None:
        return []

    def runs(text: str) -> bool:
        return bool(HOOK_CHECK.search(text)) and not text.lstrip().startswith("#")

    message, line = "", None
    if change.status == "D":
        if any(runs(text) for text in (change.old_text or "").splitlines()):
            message = "A git hook that checks the code was deleted."
    elif off := next(((n, t) for n, t in change.added if HOOK_OFF.search(t)), None):
        message, line = "A git hook no longer stops when its check fails.", off[0]
    else:
        # A check with other options is still a check.
        now = set(HOOK_CHECK.findall(" ".join(t for _, t in change.added if runs(t))))
        kept = set(
            HOOK_CHECK.findall(" ".join(t for t in (change.new_text or "").splitlines() if runs(t)))
        )
        for _, text in change.removed:
            if runs(text) and (gone := set(HOOK_CHECK.findall(text))) and not gone & (now | kept):
                message = f"A git hook lost a check: `{text.strip()[:100]}`."
                break
    if not message:
        return []
    return [
        Finding(
            NAME,
            Severity.CRITICAL,
            change.path,
            message,
            line=line,
            hint="Fix the code instead. Only the user can switch a check off.",
            escalate=True,
        )
    ]


def detect(ctx: DiffContext) -> list[Finding]:
    findings: list[Finding] = []
    for change in ctx.changes:
        path = change.path
        findings += _weaker(change)
        findings += _weaker_hooks(change)
        test_file = is_test(path)
        if test_file and change.status == "D" and not _holds_tests(change):
            if (change.old_text or "").strip():
                findings.append(
                    Finding(
                        NAME,
                        Severity.WARNING,
                        path,
                        "A helper of the tests was deleted. QA checks that no test needs it.",
                        escalate=True,
                    )
                )
            continue
        if test_file and change.status == "D":
            findings.append(
                Finding(
                    NAME,
                    Severity.CRITICAL,
                    path,
                    "An existing test file was deleted.",
                    hint="Restore it, or give the reason and get the user's approval.",
                    escalate=True,
                )
            )
            continue
        if test_file and change.status == "M":
            before, after = _count_assertions(change.old_text), _count_assertions(change.new_text)
            if after < before:
                findings.append(
                    Finding(
                        NAME,
                        Severity.CRITICAL,
                        path,
                        f"An existing test lost assertions ({before} -> {after}).",
                        hint="Tests must not be weakened to make a change pass.",
                        escalate=True,
                    )
                )
            elif dropped := _dropped_assertions(change):
                number, text = dropped[0]
                findings.append(
                    Finding(
                        NAME,
                        Severity.WARNING,
                        path,
                        f"An existing assertion was removed or rewritten: `{text.strip()[:120]}`. "
                        "QA checks that the change is justified.",
                        line=number,
                        escalate=True,
                    )
                )
            elif any(text.strip() and not IMPORT.match(text) for _, text in change.removed):
                findings.append(
                    Finding(
                        NAME,
                        Severity.WARNING,
                        path,
                        "An existing test was changed. QA checks that the change is justified.",
                        line=change.removed[0][0],
                        escalate=True,
                    )
                )
        if matches(path, SNAPSHOT_PATHS) and change.status in ("M", "D"):
            findings.append(
                Finding(
                    NAME,
                    Severity.CRITICAL,
                    path,
                    "A snapshot, reference image or lint baseline was changed.",
                    hint="Only the user can accept new reference images or baselines.",
                    escalate=True,
                )
            )
        if matches(path, LINT_CONFIG) and change.status in ("M", "D"):
            findings.append(
                Finding(
                    NAME,
                    Severity.WARNING,
                    path,
                    "The lint configuration was changed.",
                    escalate=True,
                )
            )
        recording = _lines(change, RECORD_ANYWHERE)
        if test_file:
            recording += _lines(change, RECORD_IN_TESTS)
        for number, _ in recording:
            findings.append(
                Finding(
                    NAME,
                    Severity.CRITICAL,
                    path,
                    "Snapshot tests were set to record new reference images.",
                    line=number,
                    hint="Only the user records new references, after looking at the change.",
                    escalate=True,
                )
            )
        for number, _ in _lines(change, SKIP_OR_FOCUS) if test_file else []:
            findings.append(
                Finding(
                    NAME,
                    Severity.CRITICAL,
                    path,
                    "A test was skipped, ignored or focused.",
                    line=number,
                    escalate=True,
                )
            )
        for number, _ in _lines(change, ALWAYS_TRUE) if test_file else []:
            findings.append(
                Finding(
                    NAME,
                    Severity.CRITICAL,
                    path,
                    "This assertion can never fail.",
                    line=number,
                    escalate=True,
                )
            )
        for number, text in _lines(change, SUPPRESSION):
            if test_file and re.search(r"\bas\s+(?:any|unknown)\b", text):
                continue  # a test may build a half-filled object
            findings.append(
                Finding(
                    NAME,
                    Severity.WARNING,
                    path,
                    "A lint or type check was suppressed.",
                    line=number,
                    hint="Fix the warning instead, or explain why it is wrong.",
                )
            )
        for number, _ in _lines(change, EMPTY_CATCH):
            findings.append(
                Finding(
                    NAME,
                    Severity.WARNING,
                    path,
                    "An error is caught and silently ignored.",
                    line=number,
                )
            )
    return findings
