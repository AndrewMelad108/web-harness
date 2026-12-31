"""What a call of JavaScript or TypeScript does with what it gets: run it as a query, open it as a
file, send the visitor there. `follow_script` says whether that comes from a visitor.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass

from . import script_frameworks as js
from .follow import LOGS, NOTHING, SQL_TEXT, STARTS_AS_SQL, Value, one_of
from .names import words
from .script_file import ScriptFile
from .script_tree import NUMBER, TEMPLATE, TEXT, Token, Tokens, is_name

A_TAG = re.compile(r"<[a-z!/]", re.I)
_SQL_KEYS = ("sql", "text", "query")


@dataclass(frozen=True)
class Harm:
    kind: str  # "text" is a query that the visitor may have no part in
    value: Value
    first: bool = False  # only the start of the value counts
    raw: bool = False  # HTML that is told too when nobody can see where it comes from


class Args:
    """What stands in the brackets of a call. Each value is looked at when somebody asks, once."""

    def __init__(self, given: list[Tokens], value: Callable[[Tokens], Value]) -> None:
        self._value = value
        self.tokens = given
        self._values: dict[int, Value] = {}

    def __getitem__(self, index: int) -> Value:
        if index >= len(self.tokens):
            return NOTHING
        if index not in self._values:
            self._values[index] = self._value(self.tokens[index])
        return self._values[index]

    def all(self) -> list[Value]:
        return [self[index] for index in range(len(self.tokens))]

    def text(self, index: int) -> str:
        """An argument that is a text in the code; "" for any other."""
        given = self.tokens[index] if index < len(self.tokens) else []
        if len(given) != 1:
            return ""
        if given[0].kind == TEXT:
            return given[0].text
        inner = given[0].inner if given[0].kind == TEMPLATE else []
        return inner[0] if len(inner) == 1 and isinstance(inner[0], str) else ""


@dataclass
class Call:
    at: Token
    here: str  # what this file calls it, with everything before it: `this.db.query`
    module: str  # where it is imported from
    name: str  # the same as `here`, or its name in that module
    last: str
    on: Value | None  # what its method is called on
    before: Tokens
    args: Args
    made: bool = False  # `new URL(…)`

    @property
    def holder(self) -> str:
        return self.name[: -len(self.last) - 1] if self.name != self.last else ""


def harms(call: Call, file: ScriptFile) -> Iterator[Harm]:
    """What this call can do with the values that it gets."""
    name, last, holder, args = call.name, call.last, call.holder, call.args
    if not args.tokens:
        return
    if call.made:
        yield from _made(call, file)
    elif file.shell and js.SHELLS.search(name):
        yield Harm("shell", args[0])
    elif last in js.QUERIES and (
        last not in js.ALSO_OTHERS or SQL_TEXT.search(_key(args[0], *_SQL_KEYS).text)
    ):
        yield from _query(call)
    elif last in js.CONDITIONS and js.IN_CONDITION.search(args[0].text):
        yield Harm("sql" if args[0].parts else "text", args[0])
    elif file.shell and last in js.PROCESSES:
        yield _process(call, file)
    elif js.RUNS.search(name):
        # `import(`./posts/${slug}.mdx`)` stays in its folder.
        yield Harm("code", args[0], first=last == "import")
    elif last in js.COMPILES and js.ENGINES.search(holder):
        yield Harm("template", args[0])
    elif js.FILE_CALLS.search(last) and _is_file_call(call, file):
        for index in range(2 if js.TWO_FILES.search(last) else 1):
            yield Harm("path", args[index])
    elif js.RESPONSE.search(holder):
        yield from _response(call, file)
    elif last in js.REDIRECT_CALLS and (not holder or js.REDIRECT_HOLDERS.search(holder)):
        yield from _redirect(call, file)
    elif _opens(call, file):
        yield Harm("address", _key(args[0], "url", "uri", "baseURL"), first=True)
    elif last in js.MONGO_CALLS and file.mongo and not args.text(0):
        yield Harm("operator", args[0])
    elif found := _in_browser(call, file):
        yield found
    elif STARTS_AS_SQL.match(args[0].text) and not LOGS.search(name):
        yield Harm("text", args[0])


def _options(call: Call, file: ScriptFile, start: int = 1) -> str:
    """The arguments from this one on, as they are written."""
    return file.source.words([token for given in call.args.tokens[start:] for token in given])


def _made(call: Call, file: ScriptFile) -> Iterator[Harm]:
    """`new Function(code)`, `new RegExp(text)`, `new Response(page)`"""
    args = call.args
    if call.last == "Function":
        yield Harm("code", one_of(args.all()))
    elif call.last == "Script" and call.holder == "vm":
        yield Harm("code", args[0])
    elif call.last == "RegExp":
        if not (args.tokens[0] and is_name(args.tokens[0][-1], "source")):  # a copy of a pattern
            yield Harm("pattern", args[0])
    elif (
        call.last in ("Response", "NextResponse")
        and "text/html" in _options(call, file)
        and A_TAG.search(args[0].text)
    ):
        yield Harm("html", args[0])


def _is_file_call(call: Call, file: ScriptFile) -> bool:
    if call.holder:
        return bool(js.FILE_HOLDERS.search(call.holder))
    return bool(re.search(r"\bfs\b|fs-extra", call.module))


def _process(call: Call, file: ScriptFile) -> Harm:
    """A program is no shell, unless it is one or the options ask for one."""
    args = call.args
    options = _options(call, file)
    if js.A_SHELL.search(args.text(0)) or re.search(r"\bshell\s*:\s*(?!false)", options):
        return Harm("shell", one_of(args.all()))
    return Harm("shell", args[0], first=True)


def _response(call: Call, file: ScriptFile) -> Iterator[Harm]:
    """`res.send(…)`, `res.redirect(…)`, `res.sendFile(…)`"""
    last, args, holder = call.last, call.args, f" {call.holder}"
    if last == "redirect":
        yield from _redirect(call, file)
    elif last in ("sendFile", "download", "sendfile"):
        # In Fastify every file is looked for in the folder of the plugin.
        if not re.search(r"\broot\b|Root|\breply$", _options(call, file) + holder):
            yield Harm("path", args[0])
    elif last == "render":
        yield Harm("path", args[0])
    elif last == "location":
        yield Harm("redirect", args[0], first=True)
    elif last in ("send", "end", "write", "html"):
        if A_TAG.search(args[0].text):
            yield Harm("html", args[0])
    elif last in ("setHeader", "set", "header") and args.text(0).lower() == "location":
        yield Harm("redirect", args[1], first=True)
    elif last == "writeHead":
        for given in args.all()[1:]:
            if given.keys:
                yield Harm("redirect", _key(given, "Location", "location"), first=True)


def _redirect(call: Call, file: ScriptFile) -> Iterator[Harm]:
    """The address is the last argument that can be one: `redirect(302, url)`."""
    args = call.args
    if call.last == "navigateTo" and "external" not in _options(call, file, 0):
        return  # Nuxt stays on the site
    status = args.tokens[0][:1] and args.tokens[0][0].kind == NUMBER
    after = status or call.last == "sendRedirect" or (call.holder and not args[0].parts)
    yield Harm("redirect", args[1 if after and len(args.tokens) > 1 else 0], first=True)


def _opens(call: Call, file: ScriptFile) -> bool:
    """Whether the server sends a request to the address that this call gets."""
    if not call.holder:
        return call.last in js.HTTP_CALLS and (
            ("", call.last) not in file.functions
            and ("fetch" in call.last or bool(js.HTTP_MODULES.search(call.module)))
        )
    if js.PAGE_VISITS.search(call.holder):
        return call.last == "goto"
    return call.last in js.HTTP_METHODS and bool(js.HTTP_HOLDERS.search(call.holder))


def _moves(call: Call, file: ScriptFile) -> bool:
    """Whether the browser goes to the address that this call gets."""
    if call.last in ("assign", "replace") and js.LOCATION.search(call.holder):
        return True
    # `const { push } = useRouter()`
    return file.next_router and call.name in ("router.push", "router.replace", "push")


def _in_browser(call: Call, file: ScriptFile) -> Harm | None:
    """The calls that only a page in the browser has."""
    last, args = call.last, call.args
    if last == "insertAdjacentHTML":
        return Harm("html", args[1], raw=True)
    if js.WRITES_PAGE.search(call.name):
        return Harm("html", args[0], raw=True)
    if _moves(call, file):
        return Harm("redirect", args[0], first=True)
    library = last in js.QUERY_HTML and js.QUERY_LIBRARY.search(call.holder)
    if library and last == "html":
        return Harm("html", args[0])
    # Hono: `c.html(…)`
    if library or last == "html" and js.IS_CONTEXT.search(call.holder):
        return Harm("html", args[0]) if A_TAG.search(args[0].text) else None
    return None


def _query(call: Call) -> Iterator[Harm]:
    value = _key(call.args[0], *_SQL_KEYS)
    known = SQL_TEXT.search(value.text)
    if not value.parts:
        if known:
            yield Harm("text", value)
        return
    holder = words(call.holder.rpartition(".")[2])
    database = bool(holder) and holder[-1] in js.DATABASES
    if known or call.last in js.ONLY_QUERIES and database and "strapi" not in call.holder:
        yield Harm("sql", value)


def _key(value: Value, *names: str) -> Value:
    """What an object has under one of these keys; what is no object is that itself."""
    if value.keys is None:
        return value
    return next((value.keys[name] for name in names if name in value.keys), NOTHING)
