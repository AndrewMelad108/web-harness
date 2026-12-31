"""How often the checks speak up: the last commits of a project, each of them checked again.

Somebody accepted these commits, so a check that stops many of them will stop good work next time
too. It is also the quickest way to see what a new check does on real code. No agents, no tokens,
and nothing in the project is touched.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from statistics import mean, median
from typing import Any

from ..core import flow, snapshot
from ..detectors import Finding, Severity, build_context

MOST_FILES = 400  # in one commit: more of them came with a new tool, or changed their folder
SHOWN = 20


@dataclass
class Checked:
    commit: str
    subject: str
    files: int = 0
    seconds: float = 0.0
    findings: list[Finding] = field(default_factory=list)
    left_out: str = ""  # why nobody looked at it

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def commits(root: Path, count: int) -> list[tuple[str, str, str]]:
    """The last commits of this branch: the commit, the one before it, and its first line. A merge
    is one change, as it was when it came in."""
    log = snapshot.git(root, "log", "--first-parent", f"-n{count}", "--format=%H%x09%P%x09%s")
    lines = [line.split("\t", 2) for line in log.stdout.splitlines()]
    # The first commit has none before it. In a shallow clone that is the oldest one that is here.
    return [(commit, before.split()[0], subject) for commit, before, subject in lines if before]


def _check(root: Path, cfg: dict[str, Any], commit: str, before: str, subject: str) -> Checked:
    result = Checked(commit[:10], subject)
    began = time.monotonic()
    old, new = snapshot.tree_of(root, before), snapshot.tree_of(root, commit)
    result.files = len(snapshot.changed_files(root, old, new))
    if result.files > MOST_FILES:
        result.left_out = f"{result.files} files"
        return result
    try:
        result.findings = flow.all_findings(build_context(root, old, new), cfg)
    except Exception as exc:  # one commit that a check can not read must not end the measuring
        result.left_out = f"a check failed: {type(exc).__name__}: {exc}"
    result.seconds = round(time.monotonic() - began, 2)
    return result


def run(
    root: Path, cfg: dict[str, Any], count: int, say: Callable[[str], None] = print
) -> list[Checked]:
    """The newest commit first."""
    results = []
    for commit in commits(root, count):
        results.append(result := _check(root, cfg, *commit))
        critical = sum(finding.severity == Severity.CRITICAL for finding in result.findings)
        if critical or result.left_out:
            about = f"{critical} critical" if critical else f"left out, {result.left_out}"
            say(f"  {result.commit} {result.subject[:60]}: {about}")
    return results


def summary(results: list[Checked]) -> str:
    looked = [result for result in results if not result.left_out]
    if not looked:
        return "No commit to look at."
    slowest = max(looked, key=lambda result: result.seconds)
    stopped = [r for r in looked if any(f.severity == Severity.CRITICAL for f in r.findings)]
    warnings = mean(sum(f.severity == Severity.WARNING for f in r.findings) for r in looked)
    lines = [
        f"{len(looked)} commits checked. A critical finding stops {len(stopped)} of them "
        f"({100 * len(stopped) / len(looked):.0f}%), and one has {warnings:.1f} warnings on "
        f"average. Half of them take {median(r.seconds for r in looked):.1f}s or less, and "
        f"{slowest.commit} takes the longest: {slowest.seconds:.1f}s.",
        "",
        "| Check | Critical | Warnings | Commits |",
        "|---|---|---|---|",
    ]
    by_check: dict[str, list[tuple[Checked, Finding]]] = {}
    for result in looked:
        for finding in result.findings:
            by_check.setdefault(finding.detector, []).append((result, finding))
    for name, found in sorted(by_check.items(), key=lambda item: -len(item[1])):
        counts = [
            sum(finding.severity == severity for _, finding in found)
            for severity in (Severity.CRITICAL, Severity.WARNING)
        ]
        lines.append(
            f"| {name} | {counts[0]} | {counts[1]} | {len({r.commit for r, _ in found})} |"
        )
    critical = [
        f"- {result.commit} {finding.where()}: {finding.message}"
        for result in stopped
        for finding in result.findings
        if finding.severity == Severity.CRITICAL
    ]
    if critical:
        lines += ["", "Critical:", *critical[:SHOWN]]
    if len(critical) > SHOWN:
        lines.append(f"- ... and {len(critical) - SHOWN} more")
    return "\n".join(lines)
