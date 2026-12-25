"""Deliberate mistakes in changed code: `<` for `<=`, a condition that is always false, a
`.toLowerCase()` left out... `strength.py` runs the tests on each one, to see if they notice.

The rules are regular expressions on a copy of the text where strings, comments and regular
expressions are blanked out, so nothing in a text or a comment is ever changed. Only lines
that the change added are touched.
"""

from __future__ import annotations

import io
import re
import tokenize
from collections.abc import Iterator
from dataclasses import dataclass

PER_LINE = 6
SHOWN = 160
QUOTED = '"'  # what stands for the characters of a string in the blanked text


@dataclass(frozen=True)
class Mutant:
    file: str  # from the project's root
    line: int
    start: int
    end: int
    new: str
    was: str = ""  # the line, and the same line with the mistake
    now: str = ""

    def apply(self, text: str) -> str:
        return text[: self.start] + self.new + text[self.end :]

    def short(self) -> str:
        return f"{self.file}:{self.line}: `{self.was}` changed to `{self.now}`"


# ---- blanking out strings and comments ---------------------------------------------------


def _blank_python(text: str) -> str | None:
    """None when the file cannot be read (the checks report its syntax error)."""
    starts = [0]
    for line in text.splitlines(keepends=True):
        starts.append(starts[-1] + len(line))
    out = list(text)
    strings = {tokenize.STRING, getattr(tokenize, "FSTRING_MIDDLE", tokenize.STRING)}
    strings |= {
        getattr(tokenize, name, tokenize.STRING) for name in ("FSTRING_START", "FSTRING_END")
    }
    try:
        for token in tokenize.generate_tokens(io.StringIO(text).readline):
            if token.type not in strings and token.type != tokenize.COMMENT:
                continue
            fill = " " if token.type == tokenize.COMMENT else QUOTED
            begin = starts[token.start[0] - 1] + token.start[1]
            for i in range(begin, starts[token.end[0] - 1] + token.end[1]):
                if out[i] != "\n":
                    out[i] = fill
    except (tokenize.TokenError, SyntaxError, IndexError):
        return None
    return "".join(out)


REGEX_BEFORE = re.compile(r"(?:^|[(,=:\[!&|?;+\-*%~^{]|\b(?:return|typeof|case|in|of|do|else))\s*$")
REGEX = re.compile(r"/(?![/*])(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\[\n])+/[a-z]*")
SCRIPT = re.compile(r"<script\b[^>]*>(.*?)</script>", re.S)


def _blank_js(text: str, path: str) -> str:
    out = list(text)

    def fill(start: int, end: int, char: str) -> None:
        for i in range(start, min(end, len(out))):
            if out[i] != "\n":
                out[i] = char

    holes: list[int] = []  # the brace depth inside each open `${`
    i, size = 0, len(text)
    while i < size:
        char = text[i]
        if text.startswith("//", i) or text.startswith("/*", i):
            mark = "\n" if text[i + 1] == "/" else "*/"
            found = text.find(mark, i + 2)
            end = size if found < 0 else found + (len(mark) if mark == "*/" else 0)
            fill(i, end, " ")
            i = end
        elif char in "'\"":
            end = i + 1
            while end < size and text[end] not in (char, "\n"):
                end += 2 if text[end] == "\\" else 1
            fill(i, end + 1, QUOTED)
            i = end + 1
        elif char == "`" or (char == "}" and holes and holes[-1] == 0):
            if char == "}":
                holes.pop()
            end = i + 1
            while end < size and text[end] != "`" and not text.startswith("${", end):
                end += 2 if text[end] == "\\" else 1
            hole = text.startswith("${", end)
            end += 2 if hole else 1
            fill(i, end, QUOTED)
            if hole:
                holes.append(0)
            i = end
        elif (
            char == "/"
            and REGEX_BEFORE.search(text[max(0, i - 20) : i])
            and (match := REGEX.match(text, i))
        ):
            fill(i, match.end(), QUOTED)
            i = match.end()
        else:
            if holes and char in "{}":
                holes[-1] += 1 if char == "{" else -1
            i += 1
    if path.endswith((".vue", ".svelte")):  # only the code, not the template
        keep = [match.span(1) for match in SCRIPT.finditer(text)]
        last = 0
        for start, end in [*keep, (size, size)]:
            fill(last, start, " ")
            last = end
    return "".join(out)


def _closing(code: str, opening: int) -> int:
    """The place after the bracket that closes the one at `opening`, or -1."""
    depth = 0
    for i in range(opening, len(code)):
        if code[i] in "([{":
            depth += 1
        elif code[i] in ")]}":
            depth -= 1
            if depth == 0:
                return i + 1
    return -1


def _balanced(code: str) -> bool:
    return bool(code) and all(
        code.count(a) == code.count(b) for a, b in (("(", ")"), ("[", "]"), ("{", "}"))
    )


# ---- the mistakes ------------------------------------------------------------------------

Edit = tuple[int, int, str]
Swap = tuple[re.Pattern[str], dict[str, str]]
BOUNDARY: Swap = (
    re.compile(r"(?<=\S )(<=|>=|<|>)(?= \S)"),
    {"<": "<=", "<=": "<", ">": ">=", ">=": ">"},
)
ARITHMETIC: Swap = (
    re.compile(rf"(?<=[^\s{QUOTED}] )(\+|-|\*|\+=|-=)(?= [^\s{QUOTED}])"),
    {"+": "-", "-": "+", "*": "/", "+=": "-=", "-=": "+="},
)
SWAPS_JS: list[Swap] = [
    BOUNDARY,
    (re.compile(r"(===|!==)"), {"===": "!==", "!==": "==="}),
    (re.compile(r"(?<![=!<>])(==|!=)(?!=)"), {"==": "!=", "!=": "=="}),
    (re.compile(r"(&&|\|\||\?\?)(?!=)"), {"&&": "||", "||": "&&", "??": "&&"}),
    (re.compile(r"(?<![\w)\]!=.])(!)(?=[\w(])"), {"!": ""}),
    (re.compile(r"\.(some|every)(?=\()"), {"some": "every", "every": "some"}),
    (re.compile(r"\bMath\.(min|max)(?=\()"), {"min": "max", "max": "min"}),
    (
        re.compile(r"(?<![\w.:$])(?<!: )\b(true|false)\b(?!\s*:)"),
        {"true": "false", "false": "true"},
    ),
    ARITHMETIC,
]
SWAPS_PYTHON: list[Swap] = [
    BOUNDARY,
    (re.compile(r"(==|!=)"), {"==": "!=", "!=": "=="}),
    (re.compile(r"\b(and|or)\b"), {"and": "or", "or": "and"}),
    (re.compile(r"\b(is not|is)\b"), {"is not": "is", "is": "is not"}),
    (re.compile(r"(?<!is )\b(not in)\b"), {"not in": "in"}),
    (re.compile(r"(?<!is )\b(not )(?!in\b)"), {"not ": ""}),
    (
        re.compile(r"__(lt|lte|gt|gte)(?=\s*=)"),  # a Django lookup
        {"lt": "lte", "lte": "lt", "gt": "gte", "gte": "gt"},
    ),
    (re.compile(r"(?<![\w.])(min|max|any|all)(?=\()"),
     {"min": "max", "max": "min", "any": "all", "all": "any"}),
    (re.compile(r"(?<![=\w.])(?<!: )\b(True|False)\b"), {"True": "False", "False": "True"}),
    ARITHMETIC,
]  # fmt: skip
DROPS_JS = re.compile(
    r"\??\.(?:toLowerCase|toUpperCase|toLocaleLowerCase|toLocaleUpperCase|trim|trimStart|trimEnd|"
    r"normalize|filter|slice|sort|toSorted|reverse|toReversed)(\()"
)
DROPS_PYTHON = re.compile(
    r"\.(?:lower|upper|casefold|strip|lstrip|rstrip|filter|exclude|order_by|distinct)(\()"
)
GUARD = re.compile(
    r"^[ \t]*(@[\w.]*(?:login|permission|require|auth)[\w.]*(?:\(.*\))?)[ \t]*$", re.M
)
IF_JS = re.compile(r"\bif (\()")
IF_PYTHON = re.compile(r"^[ \t]*(?:el)?if (.+):[ \t]*$", re.M)
CALL = re.compile(r"^[ \t]*((?:await )?[A-Za-z_$][\w.$?]*\(.*\));?[ \t]*$", re.M)
# Calls that a unit test has no way to notice, and texts that only a person reads.
UNSEEN = re.compile(r"(?:preventDefault|stopPropagation|focus|blur|scroll\w*)\(.*\)$")
FOR_PEOPLE = re.compile(r"def __(?:str|repr)__\(.*$")
CONTINUES = tuple(",([{=+-*/&|?.<\\")  # a line after one of these is not a statement
GOES_ON = re.compile(r"\s*(?:[.?:+*/|&-]|and\b|or\b)")  # the next line belongs to this one
RETURN = re.compile(r"\breturn (\S.*?);?[ \t]*$", re.M)
EMPTY = re.compile(rf"^(?:null|None|undefined|true|false|True|False|{QUOTED}*)$")
# Lines whose mistakes say nothing about the tests: logging, errors, types, imports.
SKIP = re.compile(
    r"^\s*(?:export [*{]|(?:import|from|raise|throw|assert|interface|type|declare|class|def|"
    r"async def|print|console|log|logger|logging|warnings|export (?:type|interface))\b)"
)


LOGIC = re.compile(r"(&&|\|\||\band\b|\bor\b)(?!=)")
# What ends one side of an `and` or an `or`.
SIDE = re.compile(
    r"&&|\|\||\?\?|\?(?!\.)|:|=>|(?<![=!<>])=(?![=>])|"
    r"\b(?:return|if|elif|else|and|or|while|assert|yield|lambda)\b"
)


def _side(code: str, at: int, step: int) -> tuple[int, int]:
    """The condition before (step -1) or after (step 1) the operator at `at`, on its line."""
    opening, closing = ("([{", ")]}") if step > 0 else (")]}", "([{")
    depth, flat, i = 0, [], at
    while 0 <= i < len(code) and code[i] != "\n":
        if code[i] in closing:
            depth -= 1
        if depth < 0 or (depth == 0 and code[i] in ",;"):
            break
        flat.append(code[i] if depth == 0 else "x")
        if code[i] in opening:
            depth += 1
        i += step
    if depth > 0:
        return at, at  # it goes on in another line
    text = "".join(flat[::step])
    if step > 0:
        found = SIDE.search(text)
        text = text[: found.start()] if found else text
        start = at + len(text) - len(text.lstrip())
        return start, start + len(text.strip())
    for found in SIDE.finditer(text):
        text = " " * found.end() + text[found.end() :]
    end = at + 1 - (len(text) - len(text.rstrip()))
    return end - len(text.strip()), end


def _ignored_conditions(code: str, python: bool) -> Iterator[Edit]:
    """`a and b` as if one of the two were not there."""
    for match in LOGIC.finditer(code):
        neutral = "true" if match.group(1) in ("&&", "and") else "false"
        for start, end in (_side(code, match.start() - 1, -1), _side(code, match.end(), 1)):
            side = code[start:end]
            whole = side and side[0] != "<" and not side.endswith(CONTINUES)  # `<`: JSX
            if whole and not EMPTY.match(side):
                yield start, end, neutral.capitalize() if python else neutral


def _edits(code: str, python: bool) -> Iterator[Edit]:
    if python:
        for match in GUARD.finditer(code):
            yield match.start(1), match.end(1), ""
    for pattern, swap in SWAPS_PYTHON if python else SWAPS_JS:
        for match in pattern.finditer(code):
            yield match.start(1), match.end(1), swap[match.group(1)]
    if python:
        for match in re.finditer(r"(?<=\S) (in) (?=\S)", code):
            before = code[code.rfind("\n", 0, match.start()) + 1 : match.start()]
            if not re.search(r"\b(?:for|not)\b", before):
                yield match.start(1), match.end(1), "not in"
    yield from _ignored_conditions(code, python)
    for match in (DROPS_PYTHON if python else DROPS_JS).finditer(code):
        if (end := _closing(code, match.start(1))) > 0:
            yield match.start(), end, ""
    if python:
        for match in IF_PYTHON.finditer(code):
            if _balanced(match.group(1)):
                yield match.start(1), match.end(1), "False"
                yield match.start(1), match.end(1), "True"
    else:
        for match in IF_JS.finditer(code):
            if (end := _closing(code, match.start(1))) > 0:
                yield match.start(1) + 1, end - 1, "false"
                yield match.start(1) + 1, end - 1, "true"
    for match in CALL.finditer(code):
        above = code[: match.start()].rstrip()
        starts = not above.endswith(CONTINUES) or (above.endswith("{") and not python)
        if starts and _balanced(match.group(1)) and not UNSEEN.search(match.group(1)):
            yield match.start(1), match.end(1), "pass" if python else "void 0"
    for match in RETURN.finditer(code):
        if FOR_PEOPLE.search(code[: match.start()].rstrip()):
            continue
        value = match.group(1)
        whole = not value.endswith(CONTINUES) and not GOES_ON.match(code, match.end())
        if whole and _balanced(value) and not EMPTY.match(value):
            yield match.start(1), match.end(1), "None" if python else "null"


def _shown(text: str, start: int, end: int, new: str) -> tuple[str, str]:
    first = text.rfind("\n", 0, start) + 1
    last = text.find("\n", end)
    last = len(text) if last < 0 else last
    if last - first > SHOWN:
        first = max(first, start - SHOWN // 3)
    was = " ".join(text[first:last].split())[:SHOWN]
    if new in ("", "pass", "void 0") and not (text[first:start] + text[end:last]).strip(" \t;"):
        return was, "(removed)"
    return was, " ".join((text[first:start] + new + text[end:last]).split())[:SHOWN]


def mutants(path: str, text: str, added: set[int] | None) -> list[Mutant]:
    """The mistakes to try in one file, in the order of its lines. `added` are the lines the
    change added; None means all of them."""
    python = path.endswith(".py")
    code = _blank_python(text) if python else _blank_js(text, path)
    if code is None:
        return []
    lines = code.split("\n")
    found: dict[int, list[Mutant]] = {}
    seen: set[Edit] = set()
    for start, end, new in _edits(code, python):
        line = code.count("\n", 0, start) + 1
        here = found.setdefault(line, [])
        if (
            (added is not None and line not in added)
            or SKIP.match(lines[line - 1])
            or len(here) >= PER_LINE
            or (start, end, new) in seen
        ):
            continue
        seen.add((start, end, new))
        here.append(Mutant(path, line, start, end, new, *_shown(text, start, end, new)))
    return [mutant for line in sorted(found) for mutant in found[line]]


__all__ = ["Mutant", "mutants"]
