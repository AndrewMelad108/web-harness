"""Path globs with `**`, matched the way .gitignore users expect."""

from __future__ import annotations

import re
from collections.abc import Iterable
from functools import lru_cache

from ..config.schema import SECRET_EXAMPLES


@lru_cache(maxsize=512)
def _compile(pattern: str) -> re.Pattern[str]:
    pattern = pattern.strip().replace("\\", "/")
    anchored = pattern.startswith("/")
    pattern = pattern.lstrip("/")
    if pattern.endswith("/"):
        pattern += "**"
    out = []
    i = 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    body = "".join(out)
    # A pattern without a slash matches a name at any depth, like .gitignore.
    if not anchored and "/" not in pattern:
        body = "(?:.*/)?" + body
    return re.compile(f"^{body}$", re.IGNORECASE)


@lru_cache(maxsize=512)
def _needs(pattern: str) -> str:
    """The longest plain text in a pattern, in small letters: every match has it."""
    text = pattern.strip().replace("\\", "/").lstrip("/").lower()
    return max(re.split(r"\*\*/|\*|\?", text), key=len) if text.isascii() else ""


def normalize(path: str) -> str:
    path = path.strip().strip("'\"").replace("\\", "/")
    while path.startswith("./"):
        path = path[2:]
    return path


def matches(path: str, patterns: Iterable[str]) -> str | None:
    """Return the first pattern that matches `path` (relative, forward slashes)."""
    path = normalize(path)
    small = path.lower() if path.isascii() else None
    for pattern in patterns:
        if small is not None and _needs(pattern) not in small:
            continue  # most patterns: looking for a text is much quicker than compiling
        if _compile(pattern).match(path):
            return pattern
    return None


def secret_rule(path: str, secrets: Iterable[str]) -> str | None:
    """The rule that makes `path` a secret. Example files (.env.example) hold no secrets."""
    if normalize(path).rsplit("/", 1)[-1].lower() in SECRET_EXAMPLES:
        return None
    return matches(path, secrets)
