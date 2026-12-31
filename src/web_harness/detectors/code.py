"""Code-level checks: secrets in code, hardcoded user-facing text and colours, and
layouts that break in right-to-left languages such as Arabic. The last three apply only
to projects that have translations, design tokens or a right-to-left language."""

from __future__ import annotations

import re

from ..config.schema import LOCK_FILES
from ..guard.globs import matches
from ..redact import has_real_token, looks_like_secret
from .base import JS, MARKUP, DiffContext, FileChange, Finding, Severity
from .facts import facts
from .tampering import is_test

THEME_FILES = (
    "**/theme/**",
    "**/themes/**",
    "**/theme.*",
    "**/tokens/**",
    "**/tokens.*",
    "**/tailwind.config.*",
    "**/globals.css",
    "**/global.css",
    "**/variables.*",
    "**/_variables.*",
    "**/colors.*",
    "**/*.stories.*",
)
STYLES = (".css", ".scss", ".sass", ".less")
KEY_START = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")
KEY_LINE = re.compile(r"\s*(?:\\[nr])*[\"'`]?[A-Za-z0-9+/=]{40,}")
# Files with invented data: for the tests, or to show how something is done.
SAMPLES = re.compile(
    r"(?:^|/)(?:_*(?:fixtures?|mocks?)_*|testdata|test[-_]\w+|examples?)/|"
    r"\.(?:stories|mock|example|sample)\.|_test\.\w+$|\bexample[-_.]|[-_.]example\b|\.(?:mdx?|rst)$"
)
TAG_TEXT = re.compile(r">\s*([A-Za-z][A-Za-z ,.!?'’-]{2,}?)\s*</[A-Za-z]")
TAG_ATTRIBUTE = re.compile(
    r"\s(?:placeholder|title|alt|label|aria-label)=\"([A-Z][A-Za-z ,.!?'’-]{2,})\""
)
HARD_COLOR = re.compile(
    r"(?<![\w&/#-])#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{3,4})\b|"
    r"\b(?:rgba?|hsla?|oklch)\(\s*\d"
)
NOT_COLOR = re.compile(r"\b(?:href|to|id|htmlFor|xlink:href)=|url\(#|^\s*--[\w-]+\s*:|\$[\w-]+\s*:")
RTL_CSS = re.compile(
    r"(?:^|[;{\s])(?:(?:margin|padding|border)-(?:left|right)[\w-]*|"
    r"border-(?:top|bottom)-(?:left|right)-radius|(?:left|right))\s*:|"
    r"(?:text-align|float|clear)\s*:\s*(?:left|right)\b"
)
RTL_CLASS = re.compile(
    r"(?:^|[\s\"'`:!-])(?:(?:ml|mr|pl|pr|left|right|scroll-ml|scroll-mr)-(?:\d|\[|auto|px|full)|"
    r"(?:border|rounded)-(?:l|r|tl|tr|bl|br)(?:-|\b)|text-(?:left|right)\b|float-(?:left|right)\b)"
)
RTL_INLINE = re.compile(
    r"\b(?:margin|padding|border)(?:Left|Right)\s*:|textAlign\s*:\s*['\"](?:left|right)['\"]"
)
DIRECTED = re.compile(r"\b(?:rtl|ltr):|\[dir=|:dir\(|scoped-dir")
CLASS_LINE = re.compile(
    r"class(?:Name|List|:list)?\s*[=(:]|\b(?:cn|clsx|cva|twMerge|tw)\s*[(`]|@apply"
)


def _text_findings(change: FileChange, number: int, text: str) -> list[Finding]:
    match = TAG_TEXT.search(text) or TAG_ATTRIBUTE.search(text)
    if change.suffix not in MARKUP or match is None:
        return []
    return [
        Finding(
            "i18n",
            Severity.WARNING,
            change.path,
            f'Hardcoded text for users: "{match.group(1).strip()[:60]}".',
            line=number,
            hint="This project has translations: use its i18n, in every language.",
        )
    ]


def _physical(change: FileChange, text: str) -> bool:
    if DIRECTED.search(text):
        return False
    if change.suffix in STYLES:
        return bool(RTL_CSS.search(text) or (RTL_CLASS.search(text) and "@apply" in text))
    if CLASS_LINE.search(text) and RTL_CLASS.search(text):
        return True
    in_style_block = change.suffix in (".vue", ".svelte", ".astro", ".html")
    return bool(RTL_INLINE.search(text) or (in_style_block and RTL_CSS.search(text)))


def _secret(change: FileChange, text: str, following: str) -> bool:
    """Whether a line gives away a secret. A test or a guide has passwords that open nothing, and
    a lock file has sums and versions."""
    if len(text) >= 5000 or change.suffix == ".lock" or change.name in LOCK_FILES:
        return False
    if is_test(change.path) or SAMPLES.search(change.path):
        return has_real_token(text)
    if key := KEY_START.search(text):  # and not only the code that looks for one
        return bool(KEY_LINE.match(text[key.end() :] or following))
    return looks_like_secret(text, quoted=change.suffix in (*JS, ".py"))


def detect(ctx: DiffContext) -> list[Finding]:
    findings: list[Finding] = []
    known = facts(ctx)
    for change in ctx.changes:
        if change.status == "D" or change.binary:
            continue
        after = dict(change.added)
        for number, text in change.added:
            if _secret(change, text, after.get(number + 1, "")):
                findings.append(
                    Finding(
                        "secrets",
                        Severity.CRITICAL,
                        change.path,
                        "This line looks like it contains a secret (key, token or password).",
                        line=number,
                        hint="Read it from an environment variable, and add its name (no value) "
                        "to .env.example.",
                    )
                )
        if change.suffix not in (*MARKUP, *STYLES, ".ts", ".js"):
            continue
        if change.built or is_test(change.path):
            continue
        theme_file = matches(change.path, THEME_FILES) is not None
        for number, text in change.added:
            stripped = text.strip()
            if stripped.startswith(("//", "*", "/*", "<!--", "import ", "{/*")):
                continue
            if known.i18n:
                findings += _text_findings(change, number, text)
            if (
                known.tokens
                and not theme_file
                and HARD_COLOR.search(text)
                and not NOT_COLOR.search(text)
                and change.suffix not in (".ts", ".js")
            ):
                findings.append(
                    Finding(
                        "design-system",
                        Severity.WARNING,
                        change.path,
                        "Hardcoded colour. Use the design system's colours.",
                        line=number,
                    )
                )
            if known.rtl and _physical(change, text):
                findings.append(
                    Finding(
                        "rtl",
                        Severity.WARNING,
                        change.path,
                        "Left or right in a layout: the app has a right-to-left language too.",
                        line=number,
                        hint="Use the logical form: margin-inline-start, ms-4, text-start.",
                    )
                )
    return findings
