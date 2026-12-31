"""Test tampering: catches an agent making tests pass by weakening them.

Editing or deleting existing tests, skipping or focusing tests, re-recording snapshots,
suppressing lint, swallowing errors and assertions that cannot fail.
"""

from __future__ import annotations

import re
from collections import Counter
from functools import cached_property

from ..config.schema import GIT_HOOKS, LOCK_FILES
from ..guard.globs import matches
from .base import (
    JS,
    SCRIPTS,
    DiffContext,
    FileChange,
    Finding,
    Severity,
    places,
    split_lines,
)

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
    "**/unittests/**",
    "**/*_tests/**",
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
FOCUS = re.compile(
    r"\b(?:it|test|describe|context|suite|bench)(?:\.\w+)*\.only\b|\bf(?:it|describe)\("
)
# Only on some computers: `test.skipIf(process.platform === 'win32')`, `test.skip(!url, 'no url')`.
SOMETIMES = re.compile(
    r"\.(?:skipIf|runIf)\b|@pytest\.mark\.skipif\b|@(?:unittest\.)?skip(?:If|Unless)\(|"
    r"\b(?:it|test|describe)(?:\.\w+)*\.(?:skip|fixme)\(\s*(?!['\"`]|$)"
)
STOPS_IN_TEST = re.compile(
    r"\b(?:pytest\.(?:skip|xfail)|self\.skipTest|(?:it|test)\.(?:skip|fixme))\("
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
    r"\bself\.fail\w*\(|\bpytest\.raises\(",
    re.M,
)
# The other half of an assertion that is longer than one line.
EXPECTED = re.compile(
    r"^\s*\)?\s*\.(?:not\.)?(?:toBe|toEqual|toHave|toStrictEqual|toMatch|toThrow)"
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
        re.compile(
            r"\bcontinue-on-error\s*:\s*true|"
            r"\b(?:test|lint|typecheck|type-check|check|tsc|eslint|biome|vitest|jest|pytest|ruff|mypy|"
            r"playwright|cypress|audit)\b[^\n]*\|\|\s*true\b"
        ),
        (".github/", ".gitlab-ci", "package.json"),
        "A failing step no longer stops the pipeline.",
    ),
)
NEW_STEP = re.compile(r"^\s*-\s+(?:name|uses|run|id|if)\s*:")
HOOK_CHECK = re.compile(
    r"\b(?:test|tests|lint|lint-staged|typecheck|type-check|check|tsc|vue-tsc|eslint|prettier|"
    r"biome|stylelint|vitest|jest|pytest|ruff|mypy|pyright|black|flake8|bandit|commitlint|"
    r"gitleaks|trufflehog|detect-secrets|detect-private-key|audit|pre-commit)\b"
)
HOOK_OFF = re.compile(r"\|\|\s*(?:true|exit 0|:)(?:\s|$)|^\s*exit 0\b|^\s*skip:\s*true|--no-verify")
THRESHOLD = re.compile(
    r"(?<![\w-])(?P<name>lines|branches|functions|statements|fail_under|--cov-fail-under)\b[\"']?\s*[:=]\s*(?P<value>\d+)"
)


def is_test(path: str) -> bool:
    return matches(path, TEST_PATHS) is not None


DOCS = (".md", ".mdx", ".rst", ".txt")
DEFINED = re.compile(
    r"\b(?:def|class|function\*?|const|let|var|interface|type|enum)\s+([A-Za-z_$][\w$]{3,})|"
    r"^\s*(?:(?:public|private|protected|static|async|get|set)\s+)*([A-Za-z_$][\w$]{3,})\s*"
    r"\([^)]*\)\s*(?::[^{]+)?\{\s*$"
)
# Names that too many things have.
COMMON = frozenset(
    ["index", "main", "utils", "util", "types", "data", "result", "value", "name", "config"]
    + ["page", "route", "models", "views", "items", "options", "props", "error", "response"]
)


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
    if change.suffix in DOCS:  # a guide that says "no `@ts-ignore`" is not code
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
        if (ASSERTIONS.search(text) or EXPECTED.search(text)) and _squash(text) not in kept
    ]


class _Rest:
    """What else the change does with the tests: where they moved to, and which code is gone."""

    def __init__(self, ctx: DiffContext) -> None:
        self._changes = ctx.written

    @cached_property
    def _put_in(self) -> dict[str, Counter[str]]:
        """The assertions that come into each test file."""
        return {
            change.path: Counter(_squash(t) for _, t in change.added if ASSERTIONS.search(t))
            for change in self._changes
            if change.added and is_test(change.path)
        }

    def moved(self, path: str, lines: list[tuple[int, str]]) -> int:
        """How many of these assertions are in another test file now."""
        others = sum((c for p, c in self._put_in.items() if p != path), Counter[str]())
        return (Counter(_squash(text) for _, text in lines) & others).total()

    @cached_property
    def _taken_out(self) -> set[str]:
        return {_squash(t) for c in self._changes if is_test(c.path) for _, t in c.removed}

    def was_there(self, text: str) -> bool:
        """Whether a test already had this line, here or in the file that it comes from."""
        return _squash(text) in self._taken_out

    @cached_property
    def _gone(self) -> re.Pattern[str] | None:
        """The names of the code that the change takes away from the project."""
        code = [c for c in self._changes if not is_test(c.path) and c.suffix in (*JS, ".py")]
        kept = "\n".join(
            "\n".join(text for _, text in c.added) if c.status == "A" else c.new_text or ""
            for c in code
        )
        words = set(re.findall(r"[\w$]+", kept))
        names = {
            name
            for c in code
            for _, text in c.removed
            for match in DEFINED.finditer(text)
            if (name := match[1] or match[2]) and name not in words
        }
        # A test that is named after a file, or that imports it, was made for it.
        names |= {_stem(c.path) for c in code if c.status == "D"} - {
            _stem(c.path) for c in code if c.status == "A"
        }
        names -= COMMON
        if not names:
            return None
        return re.compile(rf"(?<![\w$-])(?:{'|'.join(map(re.escape, sorted(names)))})(?![\w$-])")

    def went_with_its_code(self, path: str, lines: list[tuple[int, str]]) -> bool:
        """Whether these lines of a test, or its name, are about code that is gone too."""
        if self._gone is None:
            return False
        return bool(self._gone.fullmatch(_stem(path))) or any(
            self._gone.search(text) for _, text in lines
        )


def _stem(path: str) -> str:
    """The name of a file without its folder, its ending and the word for a test."""
    name = path.rsplit("/", 1)[-1].split(".")[0]
    return re.sub(r"^test_|_(?:test|spec)$", "", name)


def _weaker(change: FileChange) -> list[Finding]:
    """Type checks, coverage or CI steps that now ask for less."""
    if change.name in LOCK_FILES:
        return []
    found: list[tuple[int, str]] = []
    for pattern, files, message in WEAKER:
        if any(file in change.path for file in files):
            found += [
                (number, message)
                for number, _ in _lines(change, pattern)
                if not _in_new_step(change, number)
            ]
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


def _in_new_step(change: FileChange, number: int) -> bool:
    """Whether the line belongs to a CI step that the change adds: nothing gets weaker then."""
    if change.suffix not in (".yml", ".yaml"):
        return False
    for removed, added in places(change):
        if any(number == n for n, _ in added):
            return not removed and any(n <= number and NEW_STEP.match(t) for n, t in added)
    return False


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


def _is_other_baseline(change: FileChange) -> bool:
    """Whether a snapshot says something else now. A new test only adds to it."""
    if matches(change.path, SNAPSHOT_PATHS) is None or change.status not in ("M", "D"):
        return False
    return change.binary or change.status == "D" or bool(change.removed) or not change.added


def _is_skipped(change: FileChange, number: int, text: str) -> bool:
    """Whether a test never runs any more. One that is new, or that is left out on some computers
    only, checks as much as before."""
    if change.status == "A" or SOMETIMES.search(text):
        return False
    if not STOPS_IN_TEST.search(text):
        return True
    lines = split_lines(change.new_text or "")
    deep = len(text) - len(text.lstrip())
    for above in reversed(lines[: number - 1]):
        if above.strip() and len(above) - len(above.lstrip()) < deep:
            return not re.match(r"\s*(?:\}\s*)?(?:el)?(?:if|se|except|catch)\b", above)
    return True


def _deleted(change: FileChange, rest: _Rest) -> list[Finding]:
    """A test file that is gone: with what it checked, or to another place."""
    lines = list(enumerate(split_lines(change.old_text or ""), 1))
    asserted = [line for line in lines if ASSERTIONS.search(line[1])]
    if asserted and rest.moved(change.path, asserted) * 5 >= len(asserted) * 4:
        return []
    severity, text = Severity.CRITICAL, "An existing test file was deleted."
    hint = "Restore it, or give the reason and get the user's approval."
    if not _holds_tests(change):
        if not (change.old_text or "").strip():
            return []
        severity = Severity.WARNING
        text = "A helper of the tests was deleted. QA checks that no test needs it."
        hint = ""
    elif rest.went_with_its_code(change.path, lines):
        severity = Severity.WARNING
        text = "A test file was deleted together with the code that it checks."
        hint = "Look whether it also checked something that is still there."
    return [Finding(NAME, severity, change.path, text, hint=hint, escalate=True)]


def _changed(change: FileChange, rest: _Rest) -> list[Finding]:
    """An existing test that checks less than before, or something else."""
    before, after = _count_assertions(change.old_text), _count_assertions(change.new_text)
    dropped = _dropped_assertions(change)
    lost = before - after - rest.moved(change.path, dropped)
    line: int | None = None
    severity, hint = Severity.WARNING, ""
    if lost > 0:
        text = f"An existing test lost assertions ({before} -> {after})."
        hint = "Tests must not be weakened to make a change pass."
        if rest.went_with_its_code(change.path, change.removed):
            hint = "Some of the code that it checked is gone too: look whether that explains it."
        else:
            severity = Severity.CRITICAL
    elif dropped and before - after < len(dropped):
        line, gone = dropped[0]
        text = (
            f"An existing assertion was removed or rewritten: `{gone.strip()[:120]}`. "
            "QA checks that the change is justified."
        )
    elif not dropped and any(t.strip() and not IMPORT.match(t) for _, t in change.removed):
        line = change.removed[0][0]
        text = "An existing test was changed. QA checks that the change is justified."
    else:
        return []
    return [Finding(NAME, severity, change.path, text, line=line, hint=hint, escalate=True)]


def detect(ctx: DiffContext) -> list[Finding]:
    findings: list[Finding] = []
    rest = _Rest(ctx)
    for change in ctx.written:
        path = change.path
        findings += _weaker(change)
        findings += _weaker_hooks(change)
        test_file = is_test(path) and change.suffix not in DOCS
        if test_file and change.status == "D":
            findings += _deleted(change, rest)
            continue
        if test_file and change.status == "M":
            findings += _changed(change, rest)
        if _is_other_baseline(change):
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
        for number, text in _lines(change, SKIP_OR_FOCUS) if test_file else []:
            if rest.was_there(text):
                continue
            never = FOCUS.search(text) or _is_skipped(change, number, text)
            findings.append(
                Finding(
                    NAME,
                    Severity.CRITICAL if never else Severity.WARNING,
                    path,
                    "A test was skipped, ignored or focused."
                    if never
                    else "This test does not always run. QA checks that the reason is good.",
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
