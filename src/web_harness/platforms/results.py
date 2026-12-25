"""What the zero-token checks and the browser found: shared by every web platform."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Problem:
    kind: str  # compile | test | lint | style | build | size | task | environment | crash
    message: str
    file: str | None = None
    line: int | None = None

    def short(self) -> str:
        where = f"{self.file}:{self.line} " if self.file and self.line else ""
        if self.file and not self.line:
            where = f"{self.file} "
        return f"[{self.kind}] {where}{self.message}".strip()


@dataclass
class CheckResult:
    status: str  # PASS | FAIL | ENVIRONMENT | SKIPPED
    plan: Any  # the adapter's plan; it lists its steps in .tasks
    problems: list[Problem]
    duration_s: float
    output_tail: str = ""
    notes: list[str] = field(default_factory=list)  # reported, never sent back to agents
    unit: str = "steps"  # what plan.tasks counts, for the summary

    def summary(self, limit: int = 20) -> str:
        if self.status == "PASS":
            lines = [f"All checks passed ({len(self.plan.tasks)} {self.unit})."]
        elif self.status == "SKIPPED":
            lines = ["Nothing to check."]
        else:
            lines = [f"Checks: {self.status}. {len(self.problems)} problem(s)."]
            lines += [f"- {p.short()}" for p in self.problems[:limit]]
            if len(self.problems) > limit:
                lines.append(f"- ... and {len(self.problems) - limit} more")
        lines += [f"Note: {note}" for note in self.notes]
        return "\n".join(lines)


@dataclass
class Crash:
    """Something the page or its server got wrong while it ran in the browser."""

    kind: str  # "uncaught error", "server error 500", "blank page", "console error"
    message: str
    at: str = ""  # the page, or the place in the app's code
    lines: list[str] = field(default_factory=list)

    def short(self) -> str:
        text = f"{self.kind}: {self.message}" if self.message else self.kind
        return f"{text} at {self.at}" if self.at else text


@dataclass
class SmokeResult:
    status: str  # PASS | FAIL | SKIPPED
    message: str
    crash: Crash | None = None


@dataclass
class BrowserTarget:
    """The browser window a job uses, chosen before anything runs in it."""

    platform: str  # desktop | mobile
    ident: str  # the viewport, like 1280x800
    label: str  # as the user knows it: "Chrome 143, desktop 1280x800"
    lock: Any  # Path of the lock held while anything runs in it


@dataclass
class Installed:
    """The current version of the app, running for a browser test (or why not)."""

    ok: bool
    message: str
    url: str = ""
    endpoint: str = ""  # the browser's debugging address, on this computer only
