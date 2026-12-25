"""Accessibility: mistakes in new markup that keep people out and that a reviewer misses.

Only tags that start on a line the change added are read. A project's own ESLint rules
or an axe run (`browser.accessibility`) find more; these need no setup."""

from __future__ import annotations

import re

from .base import DiffContext, FileChange, Finding, Severity
from .tampering import is_test

NAME = "accessibility"
MARKUP = (".tsx", ".jsx", ".vue", ".svelte", ".astro", ".html")
TAG = re.compile(
    r"<(?P<name>img|Image|NuxtImg|div|span|li|td|p|html|iframe|a|button|video)\b"
    r"(?P<attrs>(?:[^<>\"'{}]|\"[^\"]*\"|'[^']*'|"
    r"\{(?:[^{}]|\{(?:[^{}]|\{[^{}]*\})*\})*\}|=>)*)(?P<end>/?)>"
)
CLICK = re.compile(r"(?:\bonClick|@click|v-on:click|on:click|\bonclick|\(click\))[.\w]*\s*=")
KEYS = re.compile(r"key(?:down|up|press)", re.I)
NO_ZOOM = re.compile(r"user-scalable\s*=\s*(?:no|0)|maximum-scale\s*=\s*1(?:\.0)?\b")
POSITIVE_TABINDEX = re.compile(r"\btab[iI]ndex\s*=\s*[\"'{]*[1-9]")
NO_OUTLINE = re.compile(r"\boutline\s*:\s*(?:none|0)\b|\b(?:focus:)?outline-none\b")
FOCUS = re.compile(r"focus-visible|focus:ring|:focus\b[^{]*\{[^}]*(?:box-shadow|border|outline)")


def _has(attrs: str, *names: str) -> bool:
    if "{..." in attrs or "v-bind=" in attrs:
        return True  # it may come from the spread props
    return any(re.search(rf"(?<![\w-])(?::|v-bind:|\[)?{name}\b", attrs) for name in names)


def _problem(name: str, attrs: str, after: str) -> tuple[str, str]:
    """(what is wrong, how to fix it) for one tag, ("", "") when it is fine."""
    if name in ("img", "Image", "NuxtImg") and not _has(attrs, "alt"):
        return "An image has no alt text.", 'Describe it, or use alt="" when it is decoration.'
    plain = name in ("div", "span", "li", "td", "p") and CLICK.search(attrs)
    if plain and not (_has(attrs, "role") and KEYS.search(attrs)):
        return (
            f"A <{name}> reacts to clicks, but not to the keyboard or a screen reader.",
            "Use a <button>, or a link when it opens a page.",
        )
    if name == "html" and not _has(attrs, "lang"):
        return "The page does not say its language.", "Add lang (and dir for right-to-left)."
    if name == "iframe" and not _has(attrs, "title"):
        return "An iframe has no title.", "Say what is in it with title."
    if name == "a" and re.search(r"href\s*=\s*[\"'{]+\s*(?:#|javascript:[^\"']*)?[\"'}]", attrs):
        return "A link goes nowhere.", "Use a <button> for an action."
    if name == "button" and not _has(attrs, "aria-label", "aria-labelledby", "title"):
        body = after.split("</button>", 1)[0]
        icon_only = re.fullmatch(
            r"\s*(?:<svg\b.*</svg>|<\w*(?:Icon|Svg)\b[^>]*/>|<i\b[^>]*>\s*</i>|[×✕✖☰…])\s*",
            body,
            re.S,
        )
        if icon_only:
            return "A button shows only an icon and has no name.", "Add aria-label."
    return "", ""


def _tags(change: FileChange) -> list[Finding]:
    text = change.new_text or ""
    added = {number for number, _ in change.added}
    findings = []
    for match in TAG.finditer(text):
        line = text.count("\n", 0, match.start()) + 1
        if line not in added:
            continue
        message, hint = _problem(
            match["name"], match["attrs"], text[match.end() : match.end() + 900]
        )
        if message:
            findings.append(
                Finding(NAME, Severity.WARNING, change.path, message, line=line, hint=hint)
            )
    return findings


def detect(ctx: DiffContext) -> list[Finding]:
    findings: list[Finding] = []
    for change in ctx.changes:
        if change.status == "D" or change.binary or is_test(change.path):
            continue
        if change.suffix in MARKUP:
            findings += _tags(change)
        styled = change.suffix in (*MARKUP, ".css", ".scss", ".less")
        for number, text in change.added if styled or change.suffix == ".ts" else []:
            message = hint = ""
            if NO_ZOOM.search(text):
                message = "People cannot zoom the page on a phone."
                hint = "Leave user-scalable and maximum-scale out of the viewport."
            elif POSITIVE_TABINDEX.search(text):
                message = "A positive tabindex changes the order of the Tab key."
                hint = "Use 0 or -1, and put the elements in the right order."
            elif NO_OUTLINE.search(text) and not FOCUS.search(change.new_text or ""):
                message = "The focus outline is removed, and nothing replaces it."
                hint = "Give :focus-visible a style that people can see."
            if message:
                findings.append(
                    Finding(NAME, Severity.WARNING, change.path, message, line=number, hint=hint)
                )
    return findings
