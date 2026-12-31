"""JavaScript and TypeScript as a tree of tokens: enough to follow a value through the code.

A parser would be a package, and web-harness runs without any. Here everything between two
brackets is one token, so a comma or a `+` in a list of tokens belongs to that list and to nothing
inside it. Types are left out where they would stand in the way. JSX, and code that is only half
written, stay tokens that nobody asks about.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from collections.abc import Iterator
from dataclasses import dataclass, field

from .names import word_set

NAME, TEXT, NUMBER, PATTERN, TEMPLATE, MARK = (
    "name",
    "text",
    "number",
    "pattern",
    "template",
    "mark",
)
GROUPS = ("(", "[", "{")

_TOKEN = re.compile(
    r"(?P<gap>\s+|//[^\n]*|/\*[\s\S]*?(?:\*/|\Z)|<!--[\s\S]*?(?:-->|\Z))|"
    r"(?P<name>#?(?:[^\W\d]|\$)[\w$]*)|"
    r"(?P<text>\"(?:[^\"\\\n]|\\[\s\S])*\"|'(?:[^'\\\n]|\\[\s\S])*')|"
    r"(?P<number>\.?\d[\w.]*)|"
    r"(?P<mark>=>|\.\.\.|\?\.(?!\d)|\?\?=?|\|\|=?|&&=?|[=!]==?|\*\*=?|\+\+|--|[-+*/%&|^<>]=|[^\w\s])"
)
_CHUNK = re.compile(r"[^`\\$]+|\\[\s\S]|\$(?!\{)")
_PATTERN = re.compile(r"/(?![*/])(?:[^/\\\[\n]|\\.|\[(?:[^\]\\\n]|\\.)*\])+/[a-z]*")
_CLOSES = {"(": ")", "[": "]", "{": "}"}
# Words that wait for a value, so what follows them is no end of anything.
WAITS = word_set(
    "return typeof case in of delete void throw new do else await yield instanceof extends default"
)
# A new line with one of these starts a statement, whatever stood before it.
_STARTS = word_set("const let var return if for export while switch try throw break continue do")

# Types: `x as string[] | null`, `useState<string>(…)`, `<T,>(x: T) => …`, `<any>x`.
_ANY = r"=>|=(?!>)|(?!&&|\|\|)[^<>()=]|\((?:[^()]|\([^()]*\))*\)"
_INSIDE = rf"<(?:{_ANY}|<(?:{_ANY}|<(?:{_ANY})*>)*>)*>"
_ONE_TYPE = (
    rf"(?:(?:keyof|typeof|readonly)\s+)*(?:[\w$.]+(?:{_INSIDE})?|\{{(?:[^{{}}]|\{{[^{{}}]*\}})*\}}|"
    r"\[[^\[\]]*\]|'[^'\n]*'|\"[^\"\n]*\"|\([^()]*\))(?:\[[^\[\]]*\])*"
)
_TYPE = re.compile(rf"\s+{_ONE_TYPE}(?:\s*[|&](?![|&])\s*{_ONE_TYPE})*")
_GENERIC = re.compile(rf"{_INSIDE}(?=\()")
_GENERIC_ARROW = re.compile(
    rf"(?=<(?:[A-Z]\w?>|(?:const\s+)?\w+(?:,|\s+extends\b))){_INSIDE}(?=\()"
)
_CAST = re.compile(r"<any>(?=[\w$({\[])")


class Token:
    __slots__ = ("kind", "text", "at", "end", "fresh", "inner")

    def __init__(self, kind: str, text: str, at: int, end: int, fresh: bool) -> None:
        self.kind = kind
        self.text = text  # of a text without its quotes, of a group its first bracket
        self.at = at
        self.end = end
        self.fresh = fresh  # the first one on its line
        self.inner: list = []  # tokens; of a template texts and lists of tokens


Tokens = list[Token]


def is_mark(token: Token, *marks: str) -> bool:
    return token.kind == MARK and token.text in marks


def is_name(token: Token, *names: str) -> bool:
    return token.kind == NAME and token.text in names


def _complete(token: Token | None) -> bool:
    """Whether a value can end with this token, so that the next one does not belong to it."""
    if token is None:
        return False
    if token.kind == NAME:
        return token.text not in WAITS
    return token.kind != MARK or token.text in ("++", "--")


def _template(text: str, at: int) -> tuple[list[str | Tokens], int]:
    parts: list[str | Tokens] = []
    words: list[str] = []
    while at < len(text):
        if found := _CHUNK.match(text, at):
            words.append(found[0])
            at = found.end()
        elif text.startswith("${", at):
            parts.append("".join(words))
            words = []
            inner, at = _read(text, at + 2, inside=True)
            parts.append(inner)
        else:
            at += 1
            break
    parts.append("".join(words))
    return [part for part in parts if part], at


def _read(text: str, at: int = 0, inside: bool = False) -> tuple[Tokens, int]:
    """The tokens from here on; inside a `${…}` up to its last bracket."""
    here: Tokens = []
    groups: list[tuple[str, Tokens]] = []  # the bracket that ends each open group, and its list
    last: Token | None = None
    fresh = True
    end = len(text)
    while at < end:
        found = _TOKEN.match(text, at)
        if found is None:
            break
        kind, word = found.lastgroup or MARK, found[0]
        start, at = at, found.end()
        if kind == "gap":
            if word.startswith("//") and start and text[start - 1] == ":":
                at = start + 2  # an address in the text of a page
            fresh = fresh or "\n" in word
            continue
        if kind == MARK:
            if word in GROUPS:
                token = Token(word, word, start, at, fresh)
                here.append(token)
                groups.append((_CLOSES[word], here))
                here, last, fresh = token.inner, None, False
                continue
            if word in (")", "]", "}"):
                depth = next((n for n in reversed(range(len(groups))) if groups[n][0] == word), -1)
                if depth >= 0:
                    here = groups[depth][1]
                    del groups[depth:]
                    last, fresh = here[-1], False
                    last.end = at
                elif inside and word == "}":
                    break
                continue
            if word == "`":
                token = Token(TEMPLATE, "", start, at, fresh)
                token.inner, at = _template(text, at)
                token.end = at
            elif (
                word == "<"
                and not _complete(last)
                and (skipped := _GENERIC_ARROW.match(text, start) or _CAST.match(text, start))
            ):
                at = skipped.end()
                continue
            elif (
                word[0] == "/"
                and (last is None or not _complete(last) and last.text not in ("<", ">"))
                and (pattern := _PATTERN.match(text, start))
            ):
                at = pattern.end()
                token = Token(PATTERN, pattern[0], start, at, fresh)
            else:
                token = Token(MARK, word, start, at, fresh)
        elif kind == NAME:
            if (
                word in ("as", "satisfies")
                and not fresh
                and _complete(last)
                and (skipped := _TYPE.match(text, at))
            ):
                at = skipped.end()
                continue
            token = Token(NAME, word, start, at, fresh)
            if text.startswith("<", at) and (skipped := _GENERIC.match(text, at)):
                at = skipped.end()
        else:
            token = Token(kind, word[1:-1] if kind == TEXT else word, start, at, fresh)
        here.append(token)
        last, fresh = token, False
    return (groups[0][1] if groups else here), at


class Source:
    """The text of a file with its tokens."""

    def __init__(self, text: str) -> None:
        self.text = text
        self._lines = [match.start() for match in re.finditer("\n", text)]
        try:
            self.tokens = _read(text)[0]
        except RecursionError:
            self.tokens = []

    def line(self, token: Token) -> int:
        return bisect_right(self._lines, token.at) + 1

    def words(self, tokens: Tokens) -> str:
        """The tokens as they are written in the file."""
        return self.text[tokens[0].at : tokens[-1].end] if tokens else ""


# ---- parts of a list of tokens


def split(tokens: Tokens, mark: str) -> list[Tokens]:
    parts: list[Tokens] = [[]]
    for token in tokens:
        if token.kind == MARK and token.text == mark:
            parts.append([])
        else:
            parts[-1].append(token)
    return parts


def items(group: Token) -> list[Tokens]:
    """What stands between the commas of a group."""
    parts = split(group.inner, ",")
    return parts if parts[-1] else parts[:-1]


def find(tokens: Tokens, *marks: str) -> int:
    """The index of the first of these marks, or -1."""
    return next((n for n, t in enumerate(tokens) if t.kind == MARK and t.text in marks), -1)


def entries(group: Token) -> Iterator[tuple[str, Tokens]]:
    """The keys of an object with their values. The key of `...rest` is "...", and what is no
    object at all, such as the braces of JSX, has the key ""."""
    for item in items(group):
        if not item:
            continue
        if is_mark(item[0], "..."):
            yield "...", item[1:]
        elif len(item) == 1:
            yield item[0].text, item
        elif is_mark(item[1], ":"):
            yield item[0].text, item[2:]
        elif is_mark(item[1], "="):
            yield item[0].text, item[:1]  # `{ page = 1 }`
        elif not method_at(item, 0):
            yield "", item


def group_end(tokens: Tokens, at: int, kind: str) -> int:
    """The index after the first group of this kind."""
    for n in range(at, len(tokens)):
        if tokens[n].kind == kind:
            return n + 1
    return len(tokens)


def chain_end(tokens: Tokens, at: int) -> int:
    """The index after a name or a literal and everything that is asked of it: `a.b(c)[d]`."""
    at += 2 if is_name(tokens[at], "new") else 1
    while at < len(tokens):
        token = tokens[at]
        if is_mark(token, ".", "?."):
            at += 2 if at + 1 < len(tokens) and tokens[at + 1].kind == NAME else 1
        elif token.kind in ("(", "[") or token.kind == TEMPLATE and not token.fresh:
            at += 1
        elif is_mark(token, "!") and not token.fresh:
            at += 1  # `user!.name`
        else:
            break
    return min(at, len(tokens))


def end_of(tokens: Tokens, at: int, *marks: str) -> int:
    """Where the expression ends that starts at `at`: at a `;`, at one of the marks, or at a new
    line that can not go on with it."""
    for n in range(at, len(tokens)):
        token = tokens[n]
        if token.kind == MARK and (token.text == ";" or token.text in marks):
            return n
        if n == at or not token.fresh:
            continue
        if token.kind == NAME:
            if token.text in _STARTS:
                return n
            if token.text in ("in", "of", "instanceof"):
                continue
        elif token.kind == MARK:
            if token.text not in ("++", "--", "!", "~", "@", "..."):
                continue
        elif token.kind in ("(", "["):
            continue
        # `>` ends an element of JSX as often as it waits for a number.
        if _complete(tokens[n - 1]) or is_mark(tokens[n - 1], ">"):
            return n
    return len(tokens)


# ---- functions


@dataclass(eq=False)
class Function:
    name: str
    given: Tokens  # what stands in its brackets, or the only name of `x => …`
    body: Tokens
    short: bool = False  # the body is one expression
    at: Token | None = None
    later: bool = False  # it answers with a promise: `async`, or `: Promise<boolean>`
    marks: list[tuple[str, Tokens]] = field(default_factory=list)  # `@Get(':id')`


@dataclass
class Parameter:
    pattern: Tokens
    kind: str = ""  # its type, as it is written
    default: Tokens = field(default_factory=list)
    marks: list[tuple[str, Tokens]] = field(default_factory=list)
    kept: bool = False  # `constructor(private users: Users)` also makes it a field


_MODIFIERS = word_set(
    "public private protected readonly static async abstract override declare get set accessor"
)


def _type_end(tokens: Tokens, at: int, *marks: str) -> int:
    """Where a type ends that starts at `at`. The commas in `Map<string, number>` are its own."""
    depth = 0
    for n in range(at, len(tokens)):
        token = tokens[n]
        if token.kind != MARK:
            continue
        depth += {"<": 1, ">": -1}.get(token.text, 0)
        if depth <= 0 and token.text in marks:
            return n
    return len(tokens)


def _body(tokens: Tokens, at: int) -> int:
    """The index of the `{…}` of a function whose brackets end before `at`, or -1. The braces of
    its type are no body: `(): { id: string } {`."""
    if at < len(tokens) and tokens[at].kind == "{":
        return at
    if at >= len(tokens) or not is_mark(tokens[at], ":"):
        return -1
    for n in range(at + 1, len(tokens)):
        token, before = tokens[n], tokens[n - 1]
        if token.kind == "{" and not is_mark(before, ":", "|", "&", "<", ",", "=>"):
            return n
        if is_mark(token, ";", "=") or is_name(token, *_STARTS):
            return -1
    return -1


def _arrow(tokens: Tokens, at: int) -> int:
    """The index of the `=>` of an arrow function whose brackets are at `at`, or -1."""
    after = at + 1
    if after >= len(tokens):
        return -1
    if is_mark(tokens[after], "=>"):
        return after
    if tokens[at].kind == "(" and is_mark(tokens[after], ":"):
        found = _type_end(tokens, after + 1, "=>", ",", ";", "=", "?", ":")
        if found < len(tokens) and is_mark(tokens[found], "=>"):
            return found
    return -1


def _is_later(before: Tokens, after: Tokens) -> bool:
    """`async` before the brackets of a function, or `: Promise<boolean>` after them, but not
    `: Promise<Page> | null`."""
    return any(is_name(token, "async") for token in before) or (
        any(is_name(token, "Promise") for token in after[:2])
        and not any(is_mark(token, "|") for token in after)
    )


def function_at(tokens: Tokens, at: int) -> tuple[Function, int] | None:
    """The function that starts here, and the index after it."""
    first = at
    if is_name(tokens[at], "async") and at + 1 < len(tokens) and not is_mark(tokens[at + 1], "=>"):
        at += 1
    token = tokens[at]
    if is_name(token, "function"):
        at += 1
        if at < len(tokens) and is_mark(tokens[at], "*"):
            at += 1
        name = ""
        if at < len(tokens) and tokens[at].kind == NAME:
            name = tokens[at].text
            at += 1
        if at < len(tokens) and tokens[at].kind == "(":
            body = _body(tokens, at + 1)
            if body >= 0:
                found = Function(name, tokens[at].inner, tokens[body].inner, at=tokens[first])
                found.later = _is_later(tokens[first:at], tokens[at + 1 : body])
                return found, body + 1
        return None
    if token.kind not in ("(", NAME):
        return None
    arrow = _arrow(tokens, at)
    if arrow < 0 or arrow + 1 >= len(tokens):
        return None
    given = token.inner if token.kind == "(" else [token]
    later = _is_later(tokens[first:at], tokens[at + 1 : arrow])
    if tokens[arrow + 1].kind == "{":
        return Function(
            "", given, tokens[arrow + 1].inner, at=tokens[first], later=later
        ), arrow + 2
    end = end_of(tokens, arrow + 1, ",", ":")
    return Function("", given, tokens[arrow + 1 : end], True, tokens[first], later), end


def method_at(tokens: Tokens, at: int) -> tuple[Function, int] | None:
    """The method of a class or an object that starts here: `async find(id) {…}`."""
    first = at
    while (
        at + 1 < len(tokens)
        and is_name(tokens[at], *_MODIFIERS)
        and tokens[at + 1].kind != "("
        and not is_mark(tokens[at + 1], "=", ":", ";", ",", "?", "!")
    ):
        at += 1
    if at < len(tokens) and is_mark(tokens[at], "*"):
        at += 1
    if at + 1 >= len(tokens) or tokens[at].kind not in (NAME, TEXT, "["):
        return None
    after = at + 2 if is_mark(tokens[at + 1], "?") else at + 1
    if after >= len(tokens) or tokens[after].kind != "(":
        return None
    body = _body(tokens, after + 1)
    if body < 0:
        return None
    found = Function(tokens[at].text, tokens[after].inner, tokens[body].inner, at=tokens[first])
    found.later = _is_later(tokens[first:at], tokens[after + 1 : body])
    return found, body + 1


def marks_at(tokens: Tokens, at: int) -> tuple[list[tuple[str, Tokens]], int]:
    """The decorators that start here, `@Get(':id')`, and the index after them."""
    found = []
    while at + 1 < len(tokens) and is_mark(tokens[at], "@") and tokens[at + 1].kind == NAME:
        name = tokens[at + 1].text
        at += 2
        while at + 1 < len(tokens) and is_mark(tokens[at], ".") and tokens[at + 1].kind == NAME:
            name += f".{tokens[at + 1].text}"
            at += 2
        given: Tokens = []
        if at < len(tokens) and tokens[at].kind == "(":
            given = tokens[at].inner
            at += 1
        found.append((name, given))
    return found, at


def parameters(source: Source, given: Tokens) -> list[Parameter]:
    """What a function takes."""
    found = []
    at = 0
    while at < len(given):
        marks, at = marks_at(given, at)
        kept = False
        while (
            at + 1 < len(given)
            and is_name(given[at], *_MODIFIERS)
            and given[at + 1].kind in (NAME, "{", "[")
        ):
            kept = True
            at += 1
        if at < len(given) and is_mark(given[at], "..."):
            at += 1
        if at >= len(given):
            break
        one = Parameter([given[at]], marks=marks, kept=kept)
        at += 1
        if at < len(given) and is_mark(given[at], "?"):
            at += 1
        if at < len(given) and is_mark(given[at], ":"):
            end = _type_end(given, at + 1, ",", "=")
            one.kind = source.words(given[at + 1 : end])
            at = end
        if at < len(given) and is_mark(given[at], "="):
            end = _type_end(given, at + 1, ",")
            one.default = given[at + 1 : end]
            at = end
        while at < len(given) and not is_mark(given[at], ","):
            at += 1
        at += 1
        found.append(one)
    return found


# ---- classes


@dataclass
class Field:
    name: str
    kind: str
    value: Tokens


def members(source: Source, body: Tokens) -> Iterator[Function | Field]:
    """The methods and the fields of a class."""
    at = 0
    while at < len(body):
        marks, at = marks_at(body, at)
        if at >= len(body):
            return
        if method := method_at(body, at):
            method[0].marks = marks
            yield method[0]
            at = method[1]
            continue
        end = end_of(body, at)
        one = body[at:end]
        name = next((n for n, t in enumerate(one) if not is_name(t, *_MODIFIERS)), 0)
        if name < len(one) and one[name].kind == NAME:
            equals = find(one, "=")
            typed = find(one[: equals if equals >= 0 else None], ":")
            kind = one[typed + 1 : equals if equals >= 0 else None] if typed >= 0 else []
            yield Field(
                one[name].text, source.words(kind), one[equals + 1 :] if equals >= 0 else []
            )
        at = max(end, at) + 1 if end < len(body) and is_mark(body[end], ";") else max(end, at + 1)


# ---- statements


def statement_end(tokens: Tokens, at: int) -> int:
    """The index after the statement that starts here."""
    if at >= len(tokens):
        return at
    token = tokens[at]
    after = at + 1
    if token.kind == "{":
        return after
    if is_mark(token, "@"):
        _, after = marks_at(tokens, at)
        return statement_end(tokens, max(after, at + 1))
    word = token.text if token.kind == NAME else ""
    if after < len(tokens) and is_mark(tokens[after], ":") and word not in ("", "default"):
        return statement_end(tokens, after + 1)  # `outer: for (…)`
    if word in ("export", "default", "declare", "abstract") and after < len(tokens):
        return statement_end(tokens, after)
    if word in ("if", "for", "while", "switch", "with"):
        after = group_end(tokens, after, "(")
        after = statement_end(tokens, after)
        if word == "if" and after < len(tokens) and is_name(tokens[after], "else"):
            return statement_end(tokens, after + 1)
        return after
    if word == "do":
        return end_of(tokens, group_end(tokens, statement_end(tokens, after), "("))
    if word == "try":
        after = group_end(tokens, after, "{")
        while after < len(tokens) and is_name(tokens[after], "catch", "finally"):
            after = group_end(tokens, after, "{")
        return after
    if word == "class" or (
        word in ("interface", "enum", "namespace", "module")
        and after < len(tokens)
        and tokens[after].kind == NAME
    ):
        return group_end(tokens, after, "{")
    if word in ("function", "async") and (found := function_at(tokens, at)):
        after = found[1]
        if word == "function" or is_name(tokens[at + 1], "function"):
            return after
    end = end_of(tokens, at)
    return end + 1 if end < len(tokens) and is_mark(tokens[end], ";") else max(end, at + 1)


def without_end(tokens: Tokens) -> Tokens:
    """A statement without the `;` that ends it."""
    return tokens[:-1] if tokens and is_mark(tokens[-1], ";") else tokens
