"""An edit in a file that a program writes: the next run of that program undoes it."""

from __future__ import annotations

from ..generated import says_generated
from .base import DiffContext, Finding, Severity

NAME = "generated-file"


def detect(ctx: DiffContext) -> list[Finding]:
    return [
        Finding(
            NAME,
            Severity.WARNING,
            change.path,
            "This file says that a program writes it, and the change edits it.",
            line=change.added[0][0] if change.added else None,
            hint="Change what it is made from and run the generator, or say that you did.",
        )
        for change in ctx.changes
        if change.status == "M"
        and change.suffix != ".lock"  # an install changes it
        and change.old_text
        and says_generated(change.old_text)
    ]
