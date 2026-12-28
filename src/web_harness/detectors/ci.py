"""CI security: a workflow that lets a stranger's pull request run code with the project's
secrets, puts text a stranger wrote into a shell, or trusts an action that can change."""

from __future__ import annotations

import re

from .base import DiffContext, FileChange, Finding, Severity

NAME = "ci-security"
WORKFLOW = re.compile(r"^\.github/workflows/[^/]+\.ya?ml$|(?:^|/)action\.ya?ml$")
# These run with the secrets of this repository, for a pull request from anyone.
TRUSTED_TRIGGER = re.compile(r"^[^#\n]*\b(?:pull_request_target|workflow_run)\b", re.M)
THEIR_CODE = re.compile(
    r"^\s*(?:ref|repository)\s*:.*(?:github\.event\.pull_request\.head\.|github\.head_ref|"
    r"github\.event\.workflow_run\.head_|refs/pull/)|\bgh\s+pr\s+checkout\b"
)
# Text that whoever opens an issue or a pull request chooses.
THEIR_TEXT = re.compile(
    r"\$\{\{[^}]*\bgithub\.(?:head_ref|event\.(?:"
    r"(?:issue|pull_request|discussion)\.(?:title|body)|(?:comment|review|review_comment)\.body|"
    r"pull_request\.head\.(?:ref|label)|workflow_run\.head_branch|"
    r"head_commit\.(?:message|author)|commits))[^}]*\}\}"
)
SCRIPT = re.compile(r"^(\s*)(?:-\s+)?(?:run|script)\s*:")
WRITE_ALL = re.compile(r"^\s*permissions\s*:\s*write-all\b")
MOVING = re.compile(r"^\s*(?:-\s+)?uses\s*:\s*['\"]?([\w.-]+/[\w./-]+)@(main|master|latest|HEAD)\b")


def _in_script(lines: list[str], number: int) -> bool:
    """Whether line `number` (from 1) is in a `run:` or `script:` value."""
    if SCRIPT.match(lines[number - 1]):
        return True
    indent = len(lines[number - 1]) - len(lines[number - 1].lstrip())
    for line in reversed(lines[: number - 1]):
        here = len(line) - len(line.lstrip())
        if line.strip() and here < indent:
            return bool(SCRIPT.match(line))
    return False


def _workflow(change: FileChange) -> list[Finding]:
    text = change.new_text or ""
    lines = text.splitlines()
    trusted = TRUSTED_TRIGGER.search(text)
    trigger_is_new = any(TRUSTED_TRIGGER.search(line) for _, line in change.added)
    findings: list[Finding] = []

    def add(line: int, severity: Severity, message: str, hint: str) -> None:
        findings.append(Finding(NAME, severity, change.path, message, line, hint, escalate=True))

    new = {number for number, _ in change.added}
    for number, line in enumerate(lines, 1):
        if line.lstrip().startswith("#"):
            continue
        if trusted and THEIR_CODE.search(line) and (number in new or trigger_is_new):
            add(
                number,
                Severity.CRITICAL,
                "Code from anyone's pull request runs here with this repository's secrets.",
                "Use the pull_request trigger, or do not check out their code in this workflow.",
            )
        if number not in new:
            continue
        if THEIR_TEXT.search(line) and _in_script(lines, number):
            add(
                number,
                Severity.CRITICAL,
                "Text that a stranger can write is put into a script, so it can run commands.",
                "Pass it through env: and use the variable, in quotes, in the script.",
            )
        if WRITE_ALL.search(line):
            add(
                number,
                Severity.WARNING,
                "This workflow may change everything in the repository (write-all).",
                "Name only the permissions it needs, like `contents: read`.",
            )
        if match := MOVING.search(line):
            add(
                number,
                Severity.WARNING,
                f"{match.group(1)} is used from {match.group(2)}: its code can change any day.",
                "Use a version or, for someone else's action, the full commit hash.",
            )
    return findings


def detect(ctx: DiffContext) -> list[Finding]:
    return [
        finding
        for change in ctx.changes
        if change.status != "D" and WORKFLOW.search(change.path)
        for finding in _workflow(change)
    ]
