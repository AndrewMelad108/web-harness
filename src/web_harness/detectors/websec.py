"""Web security: new lines that open a known hole. OWASP's usual list, as far as a line of code
can show it; Semgrep, CodeQL or your scanner go further.

The lines stand in `web_rules`. Here are the checks that need the lines around: a cookie whose
options are on other lines, a login check above the route that it should guard, and the HTML of a
component. `untrusted-input` follows a value from the request to the place where it does harm.
"""

from __future__ import annotations

import re
from collections.abc import Iterator

from .base import JS, LONG_LINE, DiffContext, FileChange, Finding, Severity, split_lines
from .follow import raw_markup
from .names import WHO, protects
from .tampering import is_test
from .web_rules import (
    A_SWITCH,
    COMPONENT_HTML,
    COOKIE,
    DEEP_MERGE,
    LOGIN_COOKIE,
    PUBLIC_SECRET,
    RULES,
    SAFE_KEYS,
    Rule,
)

NAME = "web-security"
CRITICAL, WARNING = Severity.CRITICAL, Severity.WARNING
NO_CODE = (".md", ".mdx", ".rst", ".txt", ".lock", ".svg", ".map")
COMMENT = ("//", "#", "*", "/*", "<!--")
# A linter said the same about this line. `test-tampering` tells who made it silent.
ACCEPTED = re.compile(r"#\s*(?:noqa:[\w, ]*\b(?:S\d{3}|DJ007)\b|nosec\b)|\bnosemgrep\b")
NEAR = 8  # lines
LONGEST_CALL = 14  # lines
# `@app.route("/orders")` keeps the function as it is below it, and `@api_view(["GET"])` reads its
# settings there: what stands above comes too late.
A_ROUTE = re.compile(r"^\s*@(?:[\w.]+\.(?:route|get|post|put|patch|delete)\(\s*f?['\"]|api_view\b)")
SETTINGS = ("permission_classes", "authentication_classes", "throttle_classes")
A_DECORATOR = re.compile(r"^\s*@([\w.]+)")

# The options say it, or they stand somewhere else: `res.cookie("token", token, options)`.
HTTP_ONLY = re.compile(
    r"http_?only|\.\.\.|\*\*|,\s*[\w.$]*(?:opt|conf|setting)\w*(?:\([^()]*\))?\s*,?\s*\)", re.I
)
# A cookie that is taken back: `res.cookie("token", "", { maxAge: 0 })`.
TAKEN_BACK = re.compile(
    r"max_?age['\"]?\s*[:=]\s*-?[01]\b|new Date\((?:0|1)\)|,\s*(?:''|\"\"|null)\s*[,)]", re.I
)

Found = tuple[Severity, str, str]  # how bad it is, what is wrong, what to do


class _File:
    """The lines of a changed file, for the rules that look around."""

    def __init__(self, change: FileChange) -> None:
        self.change = change
        self.lines = split_lines(change.new_text or "")
        self.added = dict(change.added)

    def text(self) -> str:
        return self.change.new_text or ""

    def near(self, number: int, pattern: re.Pattern[str]) -> bool:
        around = self.lines[max(0, number - 1 - NEAR) : number + NEAR]
        return any(pattern.search(line) for line in around)

    def call(self, number: int, at: int) -> str:
        """The text of a call from this place on, up to its last bracket."""
        rest = [self.lines[number - 1][at:], *self.lines[number : number + LONGEST_CALL]]
        text, deep = "\n".join(rest), 0
        for index, sign in enumerate(text):
            deep += (sign == "(") - (sign == ")")
            if sign == ")" and deep <= 0:
                return text[: index + 1]
        return text

    def broken_call(self, number: int) -> str:
        """What follows a line that ends in "(", when the change added that too."""
        rest = ""
        text = self.added[number]
        while text.rstrip().endswith("(") and number + 1 in self.added:
            number += 1
            text = self.added[number]
            rest += text.strip()
        return rest


def _by_rule(rule: Rule, file: _File, number: int, text: str) -> Found | None:
    found = rule.pattern.search(text)
    if not found and rule.wraps and (rest := file.broken_call(number)):
        # What the rest says by itself is found on its own line.
        found = None if rule.pattern.search(rest) else rule.pattern.search(text + rest)
    if (
        found is None
        or (rule.skip and rule.skip.search(text))
        or (rule.file and not rule.file.search(file.text()))
        or (rule.near and not file.near(number, rule.near))
        or (rule.unless and file.near(number, rule.unless))
    ):
        return None
    names = {name: value for name, value in found.groupdict().items() if value}
    return rule.severity, rule.message.format(**names) if names else rule.message, rule.hint


def _raw_html(file: _File, text: str) -> Found | None:
    """`v-html`, `{@html}` and `set:html` with a value that nothing in the file cleans."""
    for match in COMPONENT_HTML.finditer(text):
        value = match[match.lastindex or 0].strip()
        value = value.partition(" ? ")[2] or value  # not what `open ? ICON : text` asks
        names = re.findall(
            r"(?<!['\"\w])[A-Za-z_$][\w$.]*", re.sub(r"'[^']*'|\"[^\"]*\"", "", value)
        )
        if not names or raw_markup("".join(f"\0{name}\0" for name in names[:1])) is None:
            continue  # a text of the code, or a call that cleans: `sanitize(body)`
        # `const html: string = clean(x)`, `const { html } = page`, and not an attribute of a tag.
        made = re.compile(
            rf"\b{re.escape(names[0].split('.')[0])}\b"
            r"(?:\s*:\s*[\w<>\[\]|. ]+|[\w\s,:$]*[}\]])?\s*=(?![=>])[^;]{0,400}"
        )
        if any(raw_markup(f"\0{part[0][:400]}\0") is None for part in made.finditer(file.text())):
            continue
        return (
            WARNING,
            f"`{names[0].rpartition('.')[2]}` goes into the page as HTML. What a person can write "
            "in it can bring a script.",
            "Show it as text. If it must be HTML, clean it first with the project's sanitizer.",
        )
    return None


def _login_cookie(file: _File, number: int, text: str) -> Found | None:
    """A cookie that is a login, set without `httpOnly`."""
    match = COOKIE.search(text)
    if match is None:
        return None
    call = file.call(number, match.end() - 1)
    if not LOGIN_COOKIE.match(call) or HTTP_ONLY.search(call) or TAKEN_BACK.search(call):
        return None
    return (
        WARNING,
        "A login cookie is set without `httpOnly`, so any script on the page can read it.",
        "Set `httpOnly`, `secure` and `sameSite`.",
    )


def _late_check(file: _File, number: int, text: str) -> Found | None:
    """`@login_required` above `@app.route(…)`: the route is already made, without the check."""
    if not A_DECORATOR.match(text):
        return None
    above = [text]
    for line in reversed(file.lines[: number - 1]):
        if not A_DECORATOR.match(line):
            break
        above.insert(0, line)
    if not A_ROUTE.match(text):
        # The check itself is new here: the route can stand on a line below it.
        for line in file.lines[number : number + 6]:
            if A_ROUTE.match(line) and number + 1 not in file.added:
                above.append(line)
                break
            if not A_DECORATOR.match(line):
                return None
        else:
            return None
    for line in above[:-1]:
        name = A_DECORATOR.match(line)[1]  # type: ignore[index]
        late = name in SETTINGS if "api_view" in above[-1] else protects(name) == WHO
        if late and not A_ROUTE.match(line):
            return (
                CRITICAL,
                f"`@{name}` stands above the route, so the route never asks it: everybody gets in.",
                "Put it below the route, next to the function.",
            )
    return None


def _found(file: _File, rules: list[Rule], number: int, text: str) -> Iterator[Found]:
    suffix = file.change.suffix
    if (match := PUBLIC_SECRET.search(text)) and not A_SWITCH.search(match["name"]):
        message = f"{match['name']} would reach every visitor's browser."
        yield CRITICAL, message, "Remove the public prefix and read it on the server."
    if suffix in JS and DEEP_MERGE.search(text) and not SAFE_KEYS.search(file.text()):
        message = "Objects are merged key by key: data with __proto__ changes every object."
        yield WARNING, message, "Skip __proto__, constructor and prototype."
    if suffix in (".vue", ".svelte", ".astro") and (found := _raw_html(file, text)):
        yield found
    if suffix in (".py", *JS) and (found := _login_cookie(file, number, text)):
        yield found
    if suffix == ".py" and (found := _late_check(file, number, text)):
        yield found
    for rule in rules:
        if found := _by_rule(rule, file, number, text):
            yield found


def detect(ctx: DiffContext) -> list[Finding]:
    findings: list[Finding] = []
    for change in ctx.written:
        if change.status == "D" or change.binary or is_test(change.path):
            continue
        if change.suffix in NO_CODE or change.path.endswith(".d.ts"):
            continue
        file = _File(change)
        rules = [
            rule
            for rule in RULES
            if (not rule.suffixes or change.suffix in rule.suffixes)
            and not (rule.elsewhere and rule.elsewhere.search(change.path))
        ]
        for number, text in change.added:
            if text.lstrip().startswith(COMMENT) or len(text) > LONG_LINE:
                continue
            for severity, message, hint in _found(file, rules, number, text):
                if severity == WARNING and ACCEPTED.search(text):
                    continue
                findings.append(
                    Finding(NAME, severity, change.path, message, number, hint, escalate=True)
                )
    return findings
