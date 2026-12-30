"""What to look at first in a change, and what in it nobody planned.

Both are for the reader of the review pack: neither one stops a task.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

from ..config.schema import DEFAULT_GENERATED, LOCK_FILES
from ..detectors.tampering import SNAPSHOT_PATHS, is_test
from ..guard.globs import matches
from ..sources import short_list

LOCKS = (*LOCK_FILES, "Cargo.lock")
WRITTEN_BY_TOOLS = (*LOCKS, *DEFAULT_GENERATED, *SNAPSHOT_PATHS)
RISKY = re.compile(
    r"(?:^|[/_.-])(?:auth\w*|log-?in|sign-?in|sessions?|permissions?|roles?|security|middleware|"
    r"payments?|billing|checkout|stripe|webhooks?|migrations?|schema\.prisma|admin|crypto|tokens?|"
    r"settings\.py|settings/|package\.json|pyproject\.toml|requirements[\w-]*\.txt|Dockerfile\w*|"
    r"\.github/|\.husky/|\.gitlab-ci|vercel\.json|netlify\.toml|nginx\w*|next\.config|\.env)",
    re.IGNORECASE,
)
TEXTS = re.compile(
    r"(?:^|/)(?:docs?|locales?|i18n|lang|messages|LC_MESSAGES)/|\.(?:md|mdx|rst|txt|po|mo|svg|png|"
    r"jpe?g|webp|ico|gif|woff2?)$",
    re.IGNORECASE,
)
# What comes with a planned file, so a plan need not name it.
COMES_ALONG = re.compile(r"(?:^|/)(?:migrations|alembic/versions|__init__\.py|index\.[jt]s$)")


def reading_order(paths: Iterable[str], flagged: Iterable[str] = ()) -> list[str]:
    """Risky files first, then the app's code, texts, tests, and what a tool wrote."""
    noted = set(flagged)

    def place(path: str) -> int:
        if matches(path, WRITTEN_BY_TOOLS):
            return 4
        if is_test(path):
            return 3
        if path in noted or RISKY.search(path):
            return 0
        return 2 if TEXTS.search(path) else 1

    return sorted(paths, key=lambda path: (place(path), path))


def _planned(plan: dict[str, Any]) -> list[str]:
    """The paths in the plan's steps: "`src/a.ts` (new)" is src/a.ts."""
    found = []
    for step in plan.get("steps", []):
        for text in step.get("files", []):
            path = re.split(r"\s+[(\[–—-]|\s*:\d+", str(text).strip().strip("`"))[0].strip("` ")
            if path := path.removeprefix("./").rstrip("/"):
                found.append(path)
    return list(dict.fromkeys(found))


def _covers(planned: str, path: str) -> bool:
    return (
        path == planned
        or path.startswith(planned + "/")
        or matches(path, [planned]) is not None
        or path.endswith("/" + planned)
    )


def against_plan(
    plan: dict[str, Any] | None, changed: Iterable[str]
) -> tuple[list[str], list[str]]:
    """(changed files that no step names, files of the steps that did not change)."""
    planned = _planned(plan or {})
    if not planned:
        return [], []
    changed = sorted(set(changed))
    unplanned = [
        path
        for path in changed
        if not any(_covers(p, path) for p in planned)
        and not is_test(path)
        and not matches(path, WRITTEN_BY_TOOLS)
        and not TEXTS.search(path)
        and not COMES_ALONG.search(path)
    ]
    untouched = [p for p in planned if not any(_covers(p, path) for path in changed)]
    return unplanned, untouched


def plan_note(plan: dict[str, Any] | None, changed: Iterable[str]) -> list[str]:
    """The lines for the review pack and for QA."""
    unplanned, untouched = against_plan(plan, changed)
    lines = []
    if unplanned:
        lines.append(f"Changed, but in no step of the plan: {short_list(unplanned, 8)}")
    if untouched:
        lines.append(f"In the plan, but not changed: {short_list(untouched, 8)}")
    return lines
