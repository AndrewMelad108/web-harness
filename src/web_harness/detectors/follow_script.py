"""Follows what a visitor sends through JavaScript and TypeScript, function by function.

`follow_python` has the idea. Here the tokens of `script_tree` stand in for a syntax tree.
`script_file` finds the functions of the project, `script_harm` says what a call does, and
`script_frameworks` has the names that tell what comes from outside.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import replace

from . import script_frameworks as js
from .follow import (
    A_NUMBER,
    DEEP,
    EMPTY,
    NOTHING,
    SQL_TEXT,
    Hole,
    Project,
    Reach,
    Sent,
    Value,
    cleaned,
    given_back,
    is_from_the_code,
    joined,
    name_of,
    one_of,
    raw_markup,
    reach_of,
    reaches,
    replaced,
    unknown,
    without,
    written_value,
)
from .names import CLEANING, protects, word_set
from .script_file import ScriptFile, names_of
from .script_harm import A_TAG, Args, Call, harms
from .script_tree import (
    MARK,
    NAME,
    NUMBER,
    PATTERN,
    TEMPLATE,
    TEXT,
    WAITS,
    Function,
    Parameter,
    Token,
    Tokens,
    chain_end,
    entries,
    find,
    function_at,
    group_end,
    is_mark,
    is_name,
    items,
    members,
    method_at,
    split,
    statement_end,
    without_end,
)

COMPARES = ("===", "!==", "==", "!=", "<", ">", "<=", ">=")
MATHS = frozenset(("-", "*", "/", "%", "**", "&", "|", "^", "~"))
ASSIGNS = ("=", "+=", "||=", "??=", "&&=")
BEFORE_ONE = frozenset(("!", "-", "+", "~", "++", "--"))
LONG = 200  # characters of the name of a call
ADDRESSES = word_set("url originalUrl nextUrl href")
EACH = word_set("forEach map filter some every find findLast flatMap then findIndex")
SAME_TEXT = word_set(
    "toString trim trimStart trimEnd toLowerCase toUpperCase slice substring substr normalize "
    "padStart padEnd toArray flat reverse sort"
)
# A quick look: whether the file may write a value into a query.
A_QUERY = re.compile(
    r"\.\s*(?:query\w*|execute\w*|raw|\w*(?:Raw|Unsafe)|unsafe|literal|all|get|run|each|exec|"
    r"prepare|where|andWhere|orWhere|having)\s*\(|sql",
    re.I,
)
_ESCAPED = re.compile(r"\\([\s\S])")


def _plain(text: str) -> str:
    """A text as the program sees it."""
    if "\\" not in text:
        return text
    return _ESCAPED.sub(lambda match: " " if match[1] in "nrt\n" else match[1], text)


class _Walk:
    """One function, from its first statement to its last."""

    def __init__(
        self,
        file: _File,
        known: dict[str, Value],
        owner: str = "",
        deep: int = 0,
        outer: _Walk | None = None,
    ) -> None:
        self.file = file
        self.known = known
        self.owner = owner  # the class that the function is in
        self.deep = deep
        self.holes: list[tuple[Token, str, Sent, str]] = []
        self.returned: list[Value] = []
        self.told: set[str] = outer.told if outer else set()  # texts of queries
        self.seen: set[str] = set(outer.seen) if outer else set()  # other names that it checked
        self.sent: dict[tuple[str, str], Value] = outer.sent if outer else {}
        # What equals a text of the code here: `if (sort === "name")`.
        self.settled: frozenset[Sent] = outer.settled if outer else frozenset()
        # What a schema says about something sent; None when nobody can tell what it says.
        self.schemas: dict[Sent, Tokens | None] = outer.schemas if outer else {}
        self.own: set[str] = set()  # the names that it makes itself

    def _sent(self, name: str, only: str = js.ALL) -> Value:
        """What the visitor sent under this name: a check of one reading is a check of all."""
        if (name, only) not in self.sent:
            sent = Sent(name, only=only)
            self.sent[name, only] = Value((sent,), (sent,), f"\0{name}\0")
        return self.sent[name, only]

    def _given(self, name: str) -> Value:
        """An argument of a function that is looked at by itself, or one key of it."""
        if (name, "given") not in self.sent:
            sent = Sent(name, given=True)
            self.sent[name, "given"] = Value((sent,), (sent,), f"\0{name}\0")
        return self.sent[name, "given"]

    # ---- what a value is made of

    def value(self, tokens: Tokens) -> Value:
        while tokens and (is_name(tokens[0], "await", "yield") or is_mark(tokens[0], "...")):
            tokens = tokens[1:]
        if not tokens or function_at(tokens, 0):
            return NOTHING
        if len(tokens) > 1:
            marks = {token.text for token in tokens if token.kind == MARK} - {".", "?."}
            if marks and (found := self._composed(tokens, marks)) is not None:
                return found
            if is_name(tokens[0], "typeof", "void", "delete"):
                return A_NUMBER
            if any(is_name(token, "instanceof", "in") for token in tokens[1:]):
                return A_NUMBER
        return self._chain(tokens)

    def _composed(self, tokens: Tokens, marks: set[str]) -> Value | None:
        """A value with operators in it, from the one that binds least to the one that binds
        most."""
        if is_mark(tokens[0], "<"):
            return NOTHING  # JSX
        if "=" in marks:
            return self.value(tokens[find(tokens, "=") + 1 :])
        if "?" in marks:
            return self._choice(tokens)
        for mark in ("??", "||"):
            if mark in marks:
                return one_of([self.value(part) for part in split(tokens, mark)])
        if "&&" in marks:
            *tests, last = split(tokens, "&&")
            for test in tests:
                self.check(test)
            return self.value(last)
        if marks & {*COMPARES}:
            return A_NUMBER
        if tokens[0].kind == MARK and tokens[0].text in BEFORE_ONE:
            return A_NUMBER
        if "+" in marks:
            return joined([self.value(part) for part in split(tokens, "+")])
        return A_NUMBER if marks & MATHS else None

    def _choice(self, tokens: Tokens) -> Value:
        """`test ? one : other`"""
        start = find(tokens, "?")
        depth = 0
        for n in range(start + 1, len(tokens)):
            if is_mark(tokens[n], "?"):
                depth += 1
            elif is_mark(tokens[n], ":"):
                if not depth:
                    test = tokens[:start]
                    self.check(test)
                    one = without(self.value(tokens[start + 1 : n]), self._equal(test, True))
                    other = without(self.value(tokens[n + 1 :]), self._equal(test, False))
                    return one_of([one, other])
                depth -= 1
        return NOTHING

    def _chain(self, tokens: Tokens, tell: bool = False) -> Value:
        """A name or a literal with what follows it: `new A(b).c[d](e)`. With `tell`, its calls
        are looked at for the harm that they do, and so is everything inside its brackets."""
        made = is_name(tokens[0], "new") and len(tokens) > 1
        at = 1 if made else 0
        token = tokens[at]
        where = token
        last = token.text if token.kind == NAME else ""
        on: Value | None = None
        start = at
        path = last  # as long as it is a name with dots: `filter.name`
        value = self._first(token, tell)
        at += 1
        if at == len(tokens) and token.kind == NAME and (more := self.known.get(f"{last}.*")):
            return one_of([value, more])
        while at < len(tokens):
            token = tokens[at]
            after = tokens[at + 1] if at + 1 < len(tokens) else None
            if is_mark(token, ".", "?.") and after is not None and after.kind == NAME:
                on, last, where, start = value, after.text, after, at
                at += 2
                path = path and f"{path}.{last}"
                if at == len(tokens) or tokens[at].kind != "(":
                    value = self.known.get(path) or self._member(on, last)
                continue
            path = ""
            if token.kind == "(":
                here, module = last if on is None else f"{_holder(on)}.{last}", ""
                if on is None:
                    module, last = self.file.imported(last)
                name = last if on is None else here
                args = Args(items(token), self.value)
                before = tokens[int(made) : start]
                call = Call(where, here, module, name, last, on, before, args, made)
                value = self._called(call, tell)
                on, last, made = None, "", False
            elif token.kind == "[":
                if tell:
                    self.visit(token.inner)
                on, last, start = value, _text_in(token), at
                value = self._index(value, last)
            elif token.kind == TEMPLATE:
                if tell:
                    self._inside(token)
                value = NOTHING  # sql`…` and its like know what is a value
            at += 1
        return value

    def _first(self, token: Token, tell: bool) -> Value:
        if token.kind == NAME:
            name = token.text
            return self.known.get(name) or self.file.constant(name, self) or unknown(name)
        if token.kind == TEXT:
            return Value(text=_plain(token.text)) if token.text else EMPTY
        if token.kind == NUMBER:
            return A_NUMBER
        if tell:
            self._inside(token)
        if token.kind == TEMPLATE:
            parts = [Value(text=_plain(p)) if isinstance(p, str) else self.value(p)
                     for p in token.inner]  # fmt: skip
            return joined(parts) if len(parts) != 1 else replace(parts[0])
        if token.kind == "(":
            return self.value(split(token.inner, ",")[-1])
        if token.kind == "[":
            given = items(token)
            if not given:
                return EMPTY
            values = [self.value(item) for item in given]
            spread = any(item and is_mark(item[0], "...") for item in given)
            keys = None if spread else {str(n): value for n, value in enumerate(values)}
            return replace(one_of(values), keys=keys)
        if token.kind == "{":
            keys = {key: self.value(item) for key, item in entries(token)}
            return replace(one_of([*keys.values()]), first=(), keys=keys)
        return NOTHING

    def _member(self, on: Value, key: str) -> Value:
        if key == "length":
            return A_NUMBER
        if on.keys is not None:
            if key in on.keys or "..." not in on.keys:
                return on.keys.get(key) or unknown(key)
            return self._member(on.keys["..."], key)
        if on.parts:
            one = on.parts[0]
            if key in js.PARTS and (one.name in ADDRESSES or one.name not in js.WHOLE):
                return replace(on, clean=on.clean | {"path", "address", "redirect"})
            if key in ("searchParams", "query") and one.name in ADDRESSES:
                return self._sent("searchParams", js.BROWSER if one.only == js.BROWSER else js.ALL)
            if key in js.SCHEMA_RESULTS and one in self.schemas:
                return on
            return self._named(on, key)
        name = name_of(on)
        if not name:
            return unknown(key)
        full = f"{name}.{key}"
        if found := self.known.get(full):
            return found
        if key in js.FIELD_NAMES and not name.startswith(js.OWN_NAME):
            for holder, keys, only in js.FIELDS:
                if key in keys and holder.search(name):
                    return self._sent(key, only)
        return unknown(full)

    def _index(self, on: Value, key: str) -> Value:
        if key and (on.keys is not None or not key.isdigit()):
            return self._member(on, key)
        return on if on.parts or not name_of(on) else unknown(name_of(on))

    def _named(self, value: Value, key: str) -> Value:
        """`req.query.next` is called next."""
        one = value.parts[0]
        if (
            one.given
            and len(value.parts) == 1
            and "." not in one.name
            and key not in js.PARTS_OF_URL
        ):
            return replace(self._given(f"{one.name}.{key}"), clean=value.clean)
        if not key or len(value.parts) != 1 or one.name not in js.WHOLE:
            return value
        if one.name in ("file", "files") and key not in js.FILE_NAMES:
            return value if one.name == "files" and key not in js.FILE_KEYS else NOTHING
        if one in self.schemas and not self._lets_pass(self.schemas[one], key):
            return NOTHING
        sent = self._sent(key, one.only)
        if one.name in js.OBJECTS and one not in self.schemas:
            return replace(sent, clean=value.clean)
        return replace(sent, clean=value.clean | {"operator"})

    def _lets_pass(self, schema: Tokens | None, key: str = "") -> bool:
        """Whether a schema takes any text here. One that nobody can read counts as strict."""
        if schema is None:
            return False
        rule = schema
        if key:
            objects = [t for token in schema if token.kind == "(" for t in token.inner]
            keys = dict(e for t in objects if t.kind == "{" for e in entries(t))
            rule = keys.get(key, [])
        if len(rule) == 1 and rule[0].kind == NAME:
            rule = self.file.value_of(rule[0].text) or []
        text = self.file.source.words(rule)
        return bool(js.A_TEXT_RULE.search(text)) and not js.STRICT_RULE.search(text)

    # ---- calls

    def _called(self, call: Call, tell: bool) -> Value:
        if tell:
            self._sink(call)
            for n, tokens in enumerate(call.args.tokens):
                if found := function_at(tokens, 0) if tokens else None:
                    given = self._callback(call, n, found[0])
                    inner = self.file.walk(found[0], dict(self.known), self, given=given)
                    if call.last in EACH:
                        self._ran(inner)
                else:
                    self._expression(tokens)
            if call.last in ("push", "unshift") and len(call.before) == 1:
                name = call.before[0].text
                added = [self.known.get(name, NOTHING), *call.args.all()]
                self._name(name, one_of(added))
        return self._result(call)

    def _ran(self, inner: _Walk) -> None:
        """A function that ran here also filled what stands around it:
        `rows.forEach((row) => { html += row.name; })`"""
        for name, old in list(self.known.items()):
            value = inner.known.get(name, old)
            if value is not old and name not in inner.own:
                self.known[name] = one_of([old, value])

    def _result(self, call: Call) -> Value:
        """What a call gives back."""
        on, last, name, args = call.on, call.last, call.name, call.args
        if (found := self._asked(call)) is not None:
            return found
        if call.made:
            return self._new(call)
        passes = js.passes(name)
        if last in js.SCHEMA_CALLS and not passes and (found := self._validated(call)):
            return found
        if (harms := js.CLEANERS.get(last)) and args.tokens:
            value = cleaned(args[0], harms)
            return replace(value, text=f"\0{name}\0") if "sql" in harms else value
        if what := protects(name):
            if what != CLEANING:
                self._checked(on, args)
            return unknown(name)
        if (on is None or name_of(on)) and (found := self._own(call)) is not None:
            return found
        if last in js.NUMBERS or name.startswith("Math."):
            return A_NUMBER
        if on is not None and not name_of(on):
            return self._method(call, on) or unknown(name)
        if passes:
            values = args.all()
            if (
                last == "keys"
                and args[0].text != f"\0{args[0].parts[0].name if args[0].parts else ''}\0"
            ):
                return unknown(name)  # the code wrote these keys
            if last in ("join", "resolve", "normalize"):
                return joined(values)
            found = one_of(values)
            return replace(found, clean=found.clean | {"operator"}) if name == "String" else found
        return on is not None and self._method(call, on) or unknown(name)

    def _asked(self, call: Call) -> Value | None:
        """A call that reads the request: `await request.json()`, `c.req.param("id")`."""
        last, args = call.last, call.args
        if call.on is None or not call.holder:
            if last in ("headers", "cookies") and call.module.startswith("next/"):
                return self._sent(last, js.OWN)
            if last in js.PAGE_HOOKS:
                return unknown(js.PAGE_HOOKS[last])
            if last not in js.READERS:
                return None
            name, only = js.READERS[last]
            if only != js.BROWSER:
                given = args.tokens[0] if args.tokens else []
                if len(given) != 1 or not js.AN_EVENT.search(given[0].text):
                    return None
            found = self._sent(name, only)
            return self._named(found, args.text(1)) if args.text(1) else found
        if not js.IS_REQUEST.search(call.holder):
            return None
        if last in js.OWN_READS:
            return self._named(self._sent("headers", js.OWN), args.text(0))
        if last == "valid":  # what a schema let pass
            return NOTHING
        if last not in js.READS or last in ("body", "raw") and args.tokens:
            return None
        found = self._sent(js.READS[last])
        if last == "param" and not call.holder.endswith("req"):
            return None
        return self._named(found, args.text(0)) if args.text(0) else found

    def _new(self, call: Call) -> Value:
        args = call.args
        if call.last == "URL":
            given = [value for value in args.all() if value.parts]
            first = args[0].first
            if not first and args[0].text.startswith("/") and len(args.tokens) > 1:
                first = args[1].first
            return replace(one_of(given), first=first, text=args[0].text) if given else args[0]
        if call.last in ("Date", "ObjectId", "RegExp", "Error"):
            return A_NUMBER
        if call.last in ("URLSearchParams", "Set", "Map", "Array", "String", "Request", "Blob"):
            return args[0]
        return unknown(call.name)

    def _method(self, call: Call, on: Value) -> Value | None:
        """A method of a text or of a list, whatever it holds."""
        last, args = call.last, call.args
        if last in ("map", "flatMap"):
            return self._mapped(on, args)
        if last == "join":
            return replace(on, text=on.text + (args.text(0) or ","))
        if name_of(on) and not on.parts:
            if last in ("replace", "replaceAll"):
                left = self._replaced(on, last, args)
                return left if left.text != on.text else None
            return on if last in SAME_TEXT else None
        if last in ("get", "getAll") and on.parts:
            return self._named(on, args.text(0))
        if last == "has":
            return A_NUMBER
        if last == "filter":
            self._each(on, args)
            return on
        if last in ("replace", "replaceAll"):
            return self._replaced(on, last, args)
        if last == "concat":
            return joined([on, *args.all()])
        if last == "split" and args.text(0) in ("/", "\\"):
            return replace(on, clean=on.clean | {"path"})
        if last == "toString":
            return replace(on, clean=on.clean | {"operator"})
        return on if last in js.SAME_METHODS else None

    def _callback_of(self, on: Value, args: Args) -> tuple[_Walk, Function] | None:
        """A function that gets each part of a list, ready to be asked what it makes of it."""
        found = function_at(args.tokens[0], 0) if args.tokens and args.tokens[0] else None
        if found is None:
            return None
        walk = _Walk(self.file, dict(self.known), self.owner, self.deep, self)
        for n, parameter in enumerate(self.file.parameters(found[0])):
            walk.put(parameter.pattern, NOTHING if n else on)
            if not n and parameter.pattern[0].kind == NAME:
                walk.known[parameter.pattern[0].text] = on
        return walk, found[0]

    def _mapped(self, on: Value, args: Args) -> Value | None:
        """`ids.map((id) => `'${id}'`)`"""
        if (found := self._callback_of(on, args)) is None:
            given = args.tokens[0] if args.tokens else []
            name = given[-1].text if given and given[-1].kind == NAME else ""
            if name in js.NUMBERS:
                return A_NUMBER
            return cleaned(on, js.CLEANERS.get(name, frozenset()))
        walk, function = found
        if function.short:
            return walk.value(function.body)
        returned = [walk.value(given) for given in _returns(function.body)]
        return one_of(returned) if returned else NOTHING

    def _each(self, on: Value, args: Args) -> None:
        """`names.filter((name) => ALLOWED.includes(name))` checks every name."""
        if found := self._callback_of(on, args):
            walk, function = found
            for test in [function.body] if function.short else _returns(function.body):
                walk.check(test)

    @staticmethod
    def _replaced(on: Value, last: str, args: Args) -> Value:
        """What a `replace` takes away, a value can not use any more."""
        given = args.tokens[0] if args.tokens else []
        if len(given) != 1 or given[0].kind not in (TEXT, PATTERN):
            return on
        taken, _, flags = given[0].text, "", ""
        if given[0].kind == PATTERN:
            taken, _, flags = taken[1:].rpartition("/")
        # `name.replace("'", "''")` only takes the first one away.
        left = replaced(on, taken) if last == "replaceAll" or "g" in flags else on
        return joined([left, args[1]]) if args[1].parts else left

    def _validated(self, call: Call) -> Value | None:
        """What a schema lets pass: `schema.parse(body)`, `validate(body)`."""
        value = next((value for value in call.args.all() if value.parts), None)
        if value is None:
            return None
        schema: Tokens | None = call.before
        if [token.text for token in call.before] in (["v"], ["valibot"]):
            schema = call.args.tokens[0]
        if schema and len(schema) == 1 and schema[0].kind == NAME:
            schema = self.file.value_of(schema[0].text)
        for sent in value.parts:
            if sent.name in js.WHOLE:
                sent.text = True
                self.schemas[sent] = schema or None
            elif not self._lets_pass(schema or None):
                sent.checked = True
        return value

    # ---- the project's own functions

    def _own(self, call: Call) -> Value | None:
        """A call of a function of this file, or of one that it imports."""
        if self.deep >= DEEP or not any(value.parts for value in call.args.all()):
            return None
        found = self.file.function(call.here, self.owner)
        if found is None:
            return None
        file, function, owner = found
        values = self._bound(file.parameters(function), call.args)
        reach = file.reach(function, owner, self.deep)
        for name in reach.names():
            whole, _, key = name.partition(".")
            if key and whole in values:
                values[name] = self._member(values[whole], key)
        where = "" if file is self.file else f"{function.name} in {file.path}"
        for name, harm in reach.holes:
            if name in values:
                first = harm in ("address", "redirect")
                self._harm(call.at, harm, values[name], first=first, where=where)
        back = [given_back(value, values) for value in reach.returned]
        return one_of(back) if len(back) != 1 else back[0]

    def _bound(self, given: list[Parameter], args: Args) -> dict[str, Value]:
        """The names that the function gives to the visitor's values."""
        bound = {}
        for n, parameter in enumerate(given):
            pattern = parameter.pattern[0]
            if pattern.kind == NAME:
                bound[pattern.text] = args[n]
            elif pattern.kind == "{":
                for key, inner in entries(pattern):
                    name = inner[0].text if inner else ""
                    bound[name] = self._member(args[n], key)
        return {name: value for name, value in bound.items() if value.parts}

    # ---- conditions

    def check(self, tokens: Tokens) -> None:
        """A condition that says something about a value, and not only whether there is one."""
        while tokens and (is_mark(tokens[0], "!") or is_name(tokens[0], "await")):
            tokens = tokens[1:]
        if not tokens:
            return
        for mark in ("||", "&&", "??"):
            if find(tokens, mark) >= 0:
                for part in split(tokens, mark):
                    self.check(part)
                return
        if len(tokens) == 1 and tokens[0].kind == "(":
            self.check(tokens[0].inner)
            return
        at = find(tokens, *COMPARES)
        if at < 0:
            at = next((n for n, t in enumerate(tokens) if n and is_name(t, "instanceof", "in")), -1)
        if at <= 0:
            self._check_call(tokens)
            return
        sides = (tokens[:at], tokens[at + 1 :])
        if is_name(sides[0][0], "typeof"):
            for sent in self.value(sides[0][1:]).parts:
                sent.text = True
        elif not any(_is_constant(side) for side in sides) or any(
            len(side) > 2 and side[-1].kind == "(" and is_name(side[-2], *js.LOOKUPS)
            for side in sides
        ):
            for side in sides:
                if side and side[-1].kind == "(" and len(side) > 1:
                    self._check_call(side)
                else:
                    self._mark(self.value(side))

    def _equal(self, tokens: Tokens, is_so: bool) -> frozenset[Sent]:
        """What equals a text of the code when this condition is so, or when it is not."""
        while tokens and (is_mark(tokens[0], "!") or len(tokens) == 1 and tokens[0].kind == "("):
            if tokens[0].kind == "(":
                tokens = tokens[0].inner
            else:
                tokens, is_so = tokens[1:], not is_so
        for mark in ("||", "&&"):
            if find(tokens, mark) >= 0:
                each = [self._equal(part, is_so) for part in split(tokens, mark)]
                every = (mark == "&&") == is_so
                return frozenset.union(*each) if every else frozenset.intersection(*each)
        at = find(tokens, *(("===", "==") if is_so else ("!==", "!=")))
        if at > 0:
            sides = (tokens[:at], tokens[at + 1 :])
            for one, other in (sides, sides[::-1]):
                if _is_constant(other) and not is_name(one[0], "typeof"):
                    return frozenset(self.value(one).parts)
        return frozenset()

    def _check_call(self, tokens: Tokens) -> None:
        """`ALLOWED.includes(name)`, `isSafe(path)`; and `ALLOWED[name]`."""
        last = tokens[-1]
        if last.kind == "[" and len(tokens) > 1:
            if not self.value(tokens[:-1]).parts:
                self._mark(self.value(last.inner))
            return
        if last.kind != "(" or len(tokens) < 2 or tokens[-2].kind != NAME:
            return
        name = tokens[-2].text
        on = self.value(tokens[:-3]) if len(tokens) > 3 else None
        args = Args(items(last), self.value)
        if name in ("some", "every") and on is not None:
            self._each(on, args)
        if name in js.NO_CHECK or js.ONLY_AN_ADDRESS.search(name):
            return
        if name == "startsWith" and js.WEAK_START.fullmatch(args.text(0)):
            return
        self._checked(on, args)

    def _checked(self, on: Value | None, args: Args) -> None:
        for value in (on or NOTHING, *args.all()):
            self._mark(value)

    def _mark(self, value: Value) -> None:
        for sent in value.parts:
            sent.checked = True
        if name := name_of(value):
            self.seen.add(name)

    # ---- expressions

    def visit(self, tokens: Tokens) -> None:
        """Looks at every call of an expression, and into every function that stands in it."""
        at = 0
        while at < len(tokens):
            token = tokens[at]
            if found := function_at(tokens, at):
                self.file.walk(found[0], dict(self.known), self)
                at = found[1]
            elif is_name(token, "class"):
                end = group_end(tokens, at, "{")
                self._class(tokens[at:end])
                at = end
            elif token.kind == MARK or token.kind == NAME and token.text in WAITS - {"new"}:
                at += 1
            else:
                end = chain_end(tokens, at)
                self._chain(tokens[at:end], tell=True)
                at = end

    def _expression(self, tokens: Tokens) -> None:
        """An expression that may also give a name a new value."""
        if find(tokens, ",") >= 0:
            for part in split(tokens, ","):
                self._expression(part)
            return
        at = find(tokens, *ASSIGNS)
        if at <= 0 or chain_end(tokens, 0) != at:
            self.visit(tokens)
            return
        target, source = tokens[:at], tokens[at + 1 :]
        self.visit(target[1:])
        self._expression(source)
        value = self.value(source)
        if tokens[at].text == "+=":
            value = joined([self.value(target), value])
        self._shown(target, value)
        self._assign(target, value, source)

    def _shown(self, target: Tokens, value: Value) -> None:
        """What a page or a browser does with a value that is put here."""
        names = [token.text for token in target if token.kind == NAME] or [""]
        last, before = names[-1], ".".join(names[:-1])
        if last in ("innerHTML", "outerHTML", "srcdoc") and before:
            self._harm(target[-1], "html", value, raw="style" not in before.lower())
        elif last == "location" or last == "href" and js.LOCATION.search(before):
            self._harm(target[-1], "redirect", value, first=True)
        elif last == "body" and js.IS_CONTEXT.search(before) and A_TAG.search(value.text):
            self._harm(target[-1], "html", value)  # Koa: `ctx.body = …`

    def _inside(self, token: Token) -> None:
        """What stands in the brackets of a literal."""
        if token.kind == TEMPLATE:
            for part in token.inner:
                if isinstance(part, list):
                    self.visit(part)
        elif token.kind == "{":
            self._object(token)
        elif token.kind in ("(", "["):
            for part in items(token):
                self._expression(part)

    def _object(self, group: Token) -> None:
        for item in items(group):
            if method := method_at(item, 0) if item else None:
                self.file.walk(method[0], dict(self.known), self)
                continue
            named = len(item) > 2 and is_mark(item[1], ":")
            value = item[2:] if named else item
            if named and item[0].text in ("__html", "$where"):
                harm = "code" if item[0].text == "$where" else "html"
                raw = harm == "html" and not self._is_data(item)
                self._harm(item[0], harm, self.value(value), raw=raw)
            if named and (found := function_at(value, 0)):
                found[0].name = item[0].text
                self.file.walk(found[0], dict(self.known), self)
            else:
                self._expression(value)

    def _is_data(self, item: Tokens) -> bool:
        """`<style dangerouslySetInnerHTML={{ __html: css }} />` is no page; `web-security` looks
        at `{ __html: JSON.stringify(data) }`."""
        before = self.file.source.text[max(0, item[0].at - LONG) : item[0].at]
        words = self.file.source.words(item)
        return "JSON.stringify" in words or bool(re.search(r"<style\b[^<>]*$", before))

    def _callback(self, call: Call, index: int, function: Function) -> dict[int, Value]:
        """What a function gets that is given to this call, by the number of the argument."""
        on, last = call.on, call.last
        if on is not None and on.parts and last in (EACH | {"reduce"}):
            return {int(last == "reduce"): on}
        given = self.file.parameters(function)
        if not given:
            return {}
        if last in js.ROUTES and js.ROUTERS.search(call.holder):
            if (
                last == "on"
                or index
                and not call.args.text(0).startswith(("/", "*"))
                and (last not in ("route", "use"))
            ):
                return {}
            self.sent = {}  # another request: what was checked before says nothing about it
            self._middleware(call, index)
            if len(given) == 4:  # (error, request, response, next)
                return {1: unknown(js.REQUEST)}
            alone = len(given) == 1 and given[0].pattern[0].kind == NAME
            return {0: unknown(js.CONTEXT if alone else js.REQUEST)}
        if last in js.PROCEDURES:
            return self._procedure(call, given)
        if last == "on" and index == 1 and js.SOCKET.search(call.holder) and self.file.sockets:
            pattern = given[0].pattern[0]
            if not js.SOCKET_EVENTS.search(call.args.text(0)):
                return {0: self._sent(pattern.text if pattern.kind == NAME else "data")}
        return {}

    def _middleware(self, call: Call, index: int) -> None:
        """The checks that a route does before its last function."""
        for tokens in call.args.tokens[1:index]:
            text = self.file.source.words(tokens)
            for name in js.VALIDATED_FIELD.findall(text):
                self._mark(self._sent(name))
            if js.A_VALIDATOR.search(text) and not js.VALIDATED_FIELD.search(text):
                for name in ("body", "query", "params"):
                    self.schemas[self._sent(name).parts[0]] = None

    def _procedure(self, call: Call, given: list[Parameter]) -> dict[int, Value]:
        """The input of tRPC and of its like, with the schema that stands before it."""
        pattern = given[0].pattern[0]
        keys = [key for key, _ in entries(pattern)] if pattern.kind == "{" else []
        name = next((key for key in js.PROCEDURE_INPUT[:3] if key in keys), "")
        if not name:
            return {}
        schema: Tokens | None = None
        for n, token in enumerate(call.before[:-1]):
            if is_name(token, "input", "inputSchema", "schema", "validator", "inputValidator"):
                after = call.before[n + 1]
                schema = after.inner if after.kind == "(" else None
        if schema and len(schema) == 1 and schema[0].kind == NAME:
            schema = self.file.value_of(schema[0].text)
        value = Value((sent := Sent(name, text=True),), (sent,), f"\0{name}\0")
        self.schemas[sent] = schema
        self.known[f"(procedure).{name}"] = value
        return {0: unknown("(procedure)")}

    # ---- where it does harm

    def _harm(
        self, at: Token, harm: str, value: Value, *, first: bool = False, where: str = "",
        raw: bool = False,
    ) -> None:  # fmt: skip
        if sent := reaches(value, harm, first, self.settled):
            self.holes.append((at, harm, sent, where))
        elif raw and not value.parts and (name := raw_markup(value.text)) is not None:
            self.holes.append((at, "markup", Sent(name), ""))

    def _sink(self, call: Call) -> None:
        """Whether this call does harm with what it gets."""
        for harm in harms(call, self.file):
            if harm.kind == "text":
                self._written(call.at, harm.value.text)
            else:
                self._harm(call.at, harm.kind, harm.value, first=harm.first, raw=harm.raw)

    def _written(self, at: Token, text: str) -> None:
        """A value that stands in the text of a query, wherever it comes from."""
        if text not in self.told and (name := written_value(text, self.seen)) is not None:
            self.told.add(text)
            self.holes.append((at, "value", Sent(name), ""))

    # ---- names and their values

    def put(self, target: Tokens, value: Value) -> None:
        """Gives a name, or the names of a pattern, their part of the value."""
        if not target:
            return
        first = target[0]
        if is_mark(first, "..."):
            self.put(target[1:], value)
        elif first.kind == NAME:
            self._name(first.text, value)
        elif first.kind == "[":
            for n, item in enumerate(items(first)):
                part = value if value.keys is None else self._member(value, str(n))
                self.put(item, part)
        elif first.kind == "{":
            for item in items(first):
                if not item or is_mark(item[0], "..."):
                    self.put(item[1:], value)
                    continue
                equals = find(item, "=")
                plain = item[:equals] if equals >= 0 else item
                part = self._member(value, item[0].text)
                if equals >= 0:
                    part = one_of([part, self.value(item[equals + 1 :])])
                renamed = len(plain) > 2 and is_mark(plain[1], ":")
                self.put(plain[2:] if renamed else plain[:1], part)

    def _name(self, name: str, value: Value) -> None:
        self.known.pop(name, None)
        self.known.pop(f"{name}.*", None)
        bare = name_of(value)
        if not bare:
            if value.parts or value.text:
                self.known[name] = value
        # Of another value only its own name counts: `user = getUser()`. But `r = ctx.request`,
        # and `name = quote(name)`.
        elif is_from_the_code(bare) or js.is_holder(bare):
            self.known[name] = value
        elif js.is_holder(name):  # a `request` that is no visitor's
            self.known[name] = unknown(js.OWN_NAME + name)

    def _assign(self, target: Tokens, value: Value, source: Tokens) -> None:
        if target[0].kind in ("{", "["):
            self.put(target, value)
            return
        names = [token.text for token in target if token.kind == NAME]
        if not names:
            return
        full = ".".join(names)
        if source and is_name(source[0], "new") and len(source) > 1:
            self.file.made_of[full] = source[1].text
        if len(names) == 1:
            self._name(full, value)
        elif value.parts or value.text and not name_of(value):
            self.known[full] = value
            whole = f"{names[0]}.*"  # the object holds it from now on
            self.known[whole] = one_of([self.known.get(whole, NOTHING), value])
        else:
            self.known.pop(full, None)

    def _declare(self, tokens: Tokens) -> None:
        """`const a = 1, { b } = c`"""
        for part in split(tokens, ","):
            equals = find(part, "=")
            self.own.update(names_of(part[0]) if part else ())
            if equals <= 0:
                if part and part[0].kind == NAME:
                    self._name(part[0].text, NOTHING)
                continue
            source = part[equals + 1 :]
            while len(source) == 1 and source[0].kind == "(":
                source = source[0].inner
            if found := function_at(source, 0) if source else None:
                found[0].name = part[0].text
                self.file.functions.setdefault(("", part[0].text), found[0])
                self.known.pop(part[0].text, None)
                self.file.walk(found[0], dict(self.known), self)
                continue
            self._expression(source)
            self._assign(part[:1], self.value(source), source)

    # ---- statements

    def run(self, tokens: Tokens) -> bool:
        """Follows the statements of a block, and says whether the last one leaves it."""
        at, left = 0, False
        while at < len(tokens):
            end = max(statement_end(tokens, at), at + 1)
            try:
                left = self._statement(tokens[at:end])
            except RecursionError:  # too deep for something that a person wrote
                left = False
            at = end
        return left

    def _statement(self, tokens: Tokens) -> bool:
        while tokens and (
            is_name(tokens[0], "export", "default", "declare", "abstract", "else")
            or is_mark(tokens[0], ";")
        ):
            tokens = tokens[1:]
        if not tokens:
            return False
        first = tokens[0]
        word = first.text if first.kind == NAME else ""
        if first.kind == "{":
            return self.run(first.inner)
        if word in ("const", "let", "var"):
            self._declare(without_end(tokens[1:]))
        elif word == "if":
            return self._if(tokens)
        elif word in ("for", "while", "do", "with"):
            self._loop(tokens)
        elif word == "switch":
            self._switch(tokens)
        elif word == "try":
            return self._try(tokens)
        elif word in ("return", "throw"):
            given = without_end(tokens[1:])
            self._expression(given)
            if word == "return" and given:
                self._gives(given)
            return True
        elif word in ("break", "continue"):
            return True
        elif word == "class" or is_mark(first, "@"):
            at = next((n for n, token in enumerate(tokens) if is_name(token, "class")), -1)
            if at >= 0:
                self._class(tokens[at:])
        elif word in ("import", "interface", "type", "enum", "namespace", "module") and (
            len(tokens) > 1 and tokens[1].kind not in ("(", MARK)
        ):
            return False
        else:
            self._simple(without_end(tokens))
        return False

    def _simple(self, tokens: Tokens) -> None:
        self._expression(tokens)
        if tokens and is_name(tokens[0], "await"):
            tokens = tokens[1:]
        called = len(tokens) > 1 and tokens[-1].kind == "(" and tokens[-2].kind == NAME
        if called and js.VALIDATES.search(tokens[-2].text):
            self._checked(None, Args(items(tokens[-1]), self.value))

    def _gives(self, tokens: Tokens) -> None:
        value = self.value(tokens)
        if value.parts:
            self.returned.append(value)

    def _if(self, tokens: Tokens) -> bool:
        if len(tokens) < 3:
            return False
        test = tokens[1].inner
        self._expression(test)
        self.check(test)
        end = statement_end(tokens, 2)
        return self._ways(tokens[2:end], tokens[end + 1 :], test=test)

    def _ways(self, *bodies: Tokens, test: Tokens | None = None) -> bool:
        """The code goes one of these ways. A value is the visitor's when it is so after one."""
        before, after = self.known, []
        settled, kept = self.settled, []
        # After `if (!url)` there is no url in the first way, after `if (url)` in the second.
        absent = bool(test) and is_mark(test[0], "!")
        name = test[-1].text if test and len(test) == 1 + absent and test[-1].kind == NAME else ""
        for n, body in enumerate(bodies):
            self.known = dict(before)
            self.settled = settled | (self._equal(test, not n) if test else frozenset())
            if name and n != absent:
                self.known.pop(name, None)
            if not self.run(body):
                after.append(self.known)
                kept.append(self.settled)
        self.settled = frozenset.intersection(*kept) if kept else settled
        self.known = {}
        for known in after or [before]:
            for name, value in known.items():
                if value.parts or name not in self.known:
                    self.known[name] = value
        return not after

    def _loop(self, tokens: Tokens) -> None:
        at = next((n for n, token in enumerate(tokens) if token.kind == "("), -1)
        if at < 0:
            self.run(tokens[1:])
            return
        head = tokens[at].inner
        between = next((n for n, token in enumerate(head) if n and is_name(token, "of", "in")), -1)
        if is_name(tokens[0], "for") and between > 0 and find(head, ";") < 0:
            pattern = head[1:between] if is_name(head[0], "const", "let", "var") else head[:between]
            source = head[between + 1 :]
            self._expression(source)
            self.put(pattern[:1], self.value(source))
        elif is_name(tokens[0], "for"):
            for part in split(head, ";"):
                self._statement(part)
        else:
            self._expression(head)
            self.check(head)
        body = tokens[1:at] if is_name(tokens[0], "do") else tokens[at + 1 :]
        self._ways(body, [])

    def _switch(self, tokens: Tokens) -> None:
        groups = [token for token in tokens if token.kind in ("(", "{")]
        if len(groups) < 2:
            return
        self._mark(self.value(groups[0].inner))
        body = groups[1].inner
        at = 0
        while at < len(body):
            if is_name(body[at], "case", "default"):
                colon = find(body[at:], ":")
                at += max(colon, 0) + 1
                continue
            end = max(statement_end(body, at), at + 1)
            self._statement(body[at:end])
            at = end

    def _try(self, tokens: Tokens) -> bool:
        blocks: dict[str, Tokens] = {}
        word = ""
        for token in tokens:
            if is_name(token, "try", "catch", "finally"):
                word = token.text
            elif token.kind == "{":
                blocks[word] = token.inner
        ways = [blocks[word] for word in ("try", "catch") if word in blocks]
        left = self._ways(*ways)
        return self.run(blocks.get("finally", [])) or left

    def _class(self, tokens: Tokens) -> None:
        name = tokens[1].text if len(tokens) > 1 and tokens[1].kind == NAME else ""
        body = next((token for token in reversed(tokens) if token.kind == "{"), None)
        for member in members(self.file.source, body.inner) if body else ():
            if isinstance(member, Function):
                self.file.walk(member, dict(self.known), self, owner=name)
            elif found := function_at(member.value, 0) if member.value else None:
                found[0].name = member.name
                self.file.walk(found[0], dict(self.known), self, owner=name)
            else:
                self._expression(member.value)


def _holder(on: Value) -> str:
    """The name of what a method is called on. Of a long chain the end is enough."""
    if on.parts and on.parts[0].given and on.text == f"\0{on.parts[0].name}\0":
        return on.parts[0].name
    return name_of(on)[-LONG:] or "(value)"  # `/a/.exec(text)` is no `exec(text)`


def _text_in(group: Token) -> str:
    """`["name"]`, `[0]`"""
    inner = group.inner
    return inner[0].text if len(inner) == 1 and inner[0].kind in (TEXT, NUMBER) else ""


def _is_constant(tokens: Tokens) -> bool:
    """`"name"`, `10`, `-1`, `null`"""
    if len(tokens) != 1:
        return len(tokens) == 2 and is_mark(tokens[0], "-") and tokens[1].kind == NUMBER
    return tokens[0].kind in (TEXT, NUMBER) or is_name(
        tokens[0], "null", "undefined", "true", "false"
    )


def _returns(body: Tokens) -> Iterator[Tokens]:
    """What the statements of a function give back, without those in its loops and conditions."""
    at = 0
    while at < len(body):
        end = max(statement_end(body, at), at + 1)
        if is_name(body[at], "return"):
            yield without_end(body[at + 1 : end])
        at = end


# ---- files


class _File(ScriptFile):
    """A file whose functions are followed."""

    def __init__(self, text: str, path: str = "", project: Project | None = None) -> None:
        super().__init__(text, path, project)
        self._reach: dict[Function, Reach] = {}

    def constant(self, name: str, walk: _Walk) -> Value | None:
        """A text or a number that the file gives a name at its top."""
        given = self.values.get(name)
        if given and len(given) == 1 and given[0].kind in (TEXT, NUMBER, TEMPLATE):
            return walk._first(given[0], False)
        return None

    def reach(self, function: Function, owner: str, deep: int) -> Reach:
        """What the function does with each of its arguments, looked up once."""
        if function not in self._reach:
            self._reach[function] = Reach()  # it may call itself
            walk = _Walk(self, {}, owner, deep + 1)
            for one in self.parameters(function):
                for name in names_of(one.pattern[0]):
                    is_fixed = _is_number(one, name) or _is_choice(one, name, self.source.text)
                    walk.known[name] = A_NUMBER if is_fixed else walk._given(name)
            self._follow(walk, function)
            told = [(harm, sent) for _, harm, sent, _ in walk.holes]
            self._reach[function] = reach_of(told, walk.returned)
        return self._reach[function]

    @staticmethod
    def _follow(walk: _Walk, function: Function) -> None:
        if function.short:
            walk._expression(function.body)
            walk._gives(function.body)
        else:
            walk.run(function.body)

    def walk(self, function: Function, known: dict[str, Value], outer: _Walk, owner: str = "",
             given: dict[int, Value] | None = None) -> _Walk:  # fmt: skip
        walk = _Walk(self, known, owner or outer.owner, outer.deep, outer)
        roles = self._roles(function)
        values = []
        for n, one in enumerate(self.parameters(function)):
            value = (given or {}).get(n) or self._from_outside(one, walk) or roles.get(n)
            values.append((one, value or _own_type(one)))
        first = self.parameters(function)[:1]
        if roles or given or first and js.is_request(first[0].pattern[0].text):
            # Another request: only the checks that stand before its function count for it.
            walk.sent = {
                key: value
                for key, value in walk.sent.items()
                if given and (value.parts[0].checked or value.parts[0] in walk.schemas)
            }
        for one, value in values:
            walk.own.update(names_of(one.pattern[0]))
            walk.put(one.pattern, value or NOTHING)
            if value is None and one.pattern[0].kind == NAME:
                walk.known.pop(one.pattern[0].text, None)
            for name in names_of(one.pattern[0]):
                # A visitor can send any text, whatever the type says: `sort: "asc" | "desc"`.
                if (
                    _is_number(one, name)
                    or value is None
                    and _is_choice(one, name, self.source.text)
                ):
                    walk.known[name] = A_NUMBER
            if one.kind and one.pattern[0].kind == NAME:
                self.made_of.setdefault(one.pattern[0].text, one.kind)
        self._follow(walk, function)
        outer.holes += walk.holes
        return walk

    def _from_outside(self, one: Parameter, walk: _Walk) -> Value | None:
        """What a framework gives an argument, told by its decorator or its type."""
        for mark, given in one.marks:
            if mark in js.DECORATORS:
                text = self.source.words(given)
                if "Pipe" in text or js.A_VALIDATOR.search(text):
                    return NOTHING
                name = one.pattern[0].text if one.pattern[0].kind == NAME else mark.lower()
                name = given[0].text if given and given[0].kind == TEXT else name
                sent = walk._sent(name, js.OWN if mark in js.OWN_DECORATORS else js.ALL)
                return replace(sent, clean=frozenset({"operator"})) if one.kind else sent
        if one.kind == "FormData":
            return walk._sent("formData")
        for kind, role in js.TYPES:
            if kind.search(one.kind):
                return unknown(role)
        return None

    def _roles(self, function: Function) -> dict[int, Value]:
        """What a framework gives a function, told by the name of its file and by its own."""
        name, path = function.name, self.path
        given = self.parameters(function)
        if js.ROUTE_FILE.search(path):
            page = {1: unknown(js.PAGE)} if len(given) > 1 else {}
            return page | {0: unknown(js.REQUEST)} if name in js.METHODS else page
        is_page = name == self.default or name in ("generateMetadata", "Page", "Layout")
        if is_page and js.PAGE_FILE.search(path) and not self.in_browser:
            return {0: unknown(js.PAGE)}
        if js.SVELTE_FILE.search(path) and given:
            keys = {key for key, _ in entries(given[0].pattern[0])}  # an action: `{ request }`
            if name in js.METHODS or name in ("load", "handle") or keys and keys <= js.SVELTE_KEYS:
                return {0: unknown(js.EVENT)}
        if name in ("loader", "action", "getServerSideProps") and given:
            return {0: unknown(js.EVENT if name != "getServerSideProps" else js.CONTEXT)}
        action = function.body[:1] and _is_use_server(function.body[0])
        if action or self.actions and name in self.shared:
            top = {n: one.pattern[0] for n, one in enumerate(given)}
            return {n: Value((s := Sent(t.text),), (s,), f"\0{t.text}\0")
                    for n, t in top.items() if t.kind == NAME}  # fmt: skip
        if self.graphql and len(given) > 1:
            first, second = given[0].pattern[0], given[1].pattern[0]
            if js.FIRST_OF_RESOLVER.search(first.text) and (
                second.kind == "{" or js.SECOND_OF_RESOLVER.search(second.text)
            ):
                sent = Sent("args")
                return {1: Value((sent,), (sent,), "\0args\0")}  # GraphQL
        return {}

    def holes(self) -> set[Hole]:
        top = _Walk(self, {})
        top.run(self.source.tokens)
        line = self.source.line
        return {Hole(line(at), harm, sent.name, where) for at, harm, sent, where in top.holes}


def _is_use_server(token: Token) -> bool:
    """A function that starts so is one that the browser can call: a server action."""
    return token.kind == TEXT and token.text == "use server"


def _own_type(one: Parameter) -> Value | None:
    """A `request` whose type is the project's own is nobody's request."""
    name = one.pattern[0].text
    if one.kind and js.is_holder(name) and not js.OUTSIDE_TYPE.search(one.kind):
        return unknown(js.OWN_NAME + name)
    return None


def _type_of(one: Parameter, name: str) -> str:
    """The type of a parameter, or of one name in its pattern."""
    if one.pattern[0].kind != "{":
        return one.kind
    found = re.search(rf"\b{re.escape(name)}\??\s*:\s*([^;,{{}}\n]+)", one.kind)
    return found[1].strip() if found else ""


def _is_number(one: Parameter, name: str) -> bool:
    return bool(js.NUMBER_TYPE.search(_type_of(one, name)))


def _is_choice(one: Parameter, name: str, text: str) -> bool:
    """`sort: "asc" | "desc"`, also with a name: `type Sort = "asc" | "desc"`"""
    kind = _type_of(one, name).strip()
    if re.fullmatch(r"[A-Z]\w*", kind) and (
        found := re.search(rf"\btype\s+{kind}\s*=\s*([^;={{}}()]+?)\s*(?:;|\n\s*\n|\n\w|\Z)", text)
    ):
        kind = found[1]
    return bool(js.CHOICE_TYPE.fullmatch(kind))


def holes(text: str, path: str = "", project: Project | None = None) -> set[Hole]:
    if not (
        js.MAY_READ.search(text)
        or js.MAY_SHOW.search(text)
        or SQL_TEXT.search(text)
        and A_QUERY.search(text)
    ):
        return set()
    return _File.of(text, path, project).holes()
