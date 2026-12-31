"""Follows what a visitor sends through Python code, function by function.

The syntax tree tells what a value is made of. A value from the request keeps its mark through
assignments, f-strings and calls that only change its form, and into the project's own functions,
also when they are in another file. The mark goes when the code turns the value into a number,
cleans it, or looks at it in a condition. What this can not see, such as the inside of a package,
has no mark: it says less than there is, and what it says is so.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterable, Iterator
from contextlib import suppress
from dataclasses import replace

from .follow import (
    A_NUMBER,
    DEEP,
    EMPTY,
    LOGS,
    LONGEST,
    NOTHING,
    SQL_TEXT,
    STARTS_AS_SQL,
    Hole,
    Project,
    Reach,
    Sent,
    Value,
    clean,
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
    sents,
    unknown,
    without,
    written_value,
)
from .names import CLEANING, protects, word_set
from .source import python_tree

# What a framework gives the code of a visitor's request.
FIELDS = word_set(
    "GET POST FILES COOKIES body args form json values data files cookies query_params path_params "
    "query match_info view_args query_string stream"
)
# These a visitor can write too, but only for one's own requests: no trap for others.
HEADERS = word_set(
    "headers META environ url base_url url_root full_path referrer user_agent host remote_addr"
)
OF_A_HEADER = "sql shell path code template"
READERS = word_set("get_json get_data json form body post text read")
ARGUMENTS = word_set("get_argument get_query_argument get_body_argument get_arguments")
FORMS = word_set("cleaned_data validated_data")
OF_A_FORM = "sql shell path address redirect code"
JSON = word_set("json data get_json")  # may hold an object where the code expects a text
WHOLE = FIELDS | HEADERS | READERS | FORMS  # names of everything, not of one thing in it
REQUEST = re.compile(r"(?:^|\.)_?(?:request|req)$")
ROUTE = re.compile(r"\.(?:route|get|post|put|patch|delete|api_route|websocket)$")
NUMBER = re.compile(r"(?:^|_)(?:id|pk|page|limit|offset|size|count|year|month|day|num\w*)$")
# `<path:name>` and `{name:path}` may hold a "/", `<name>` and `{name}` may not.
FLASK_PART = re.compile(r"<(?:(\w+)(?:\([^)]*\))?:)?(\w+)>")
FASTAPI_PART = re.compile(r"\{(\w+)(?::(\w+))?\}")
TEXT_TYPE = re.compile(r"\bstr\b|\bbytes\b|\bAny\b")
NUMBER_TYPE = re.compile(
    r"^(?:(?:int|float|bool|UUID|uuid\.UUID|date|datetime|Decimal)\b|(?:\w+\.)?Literal\[)"
)
NOT_SENT = re.compile(
    r"\b(?:Depends|Security|Request|Response|WebSocket|BackgroundTasks|Session)\b"
)
GIVEN = word_set("self cls request response req res db session info context event root")

# Calls that give back the same text in another form.
SAME = word_set(
    "str repr list dict tuple set sorted unquote unquote_plus urljoin join normpath abspath "
    "realpath expanduser Path PurePath PosixPath loads b64decode urlsafe_b64decode cast smart_str "
    "force_str force_bytes bytes BytesIO StringIO fromhex dedent reversed next iter deepcopy copy "
    "urlparse urlsplit parse_qs parse_qsl _ gettext gettext_lazy ugettext ugettext_lazy"
)
SAME_METHODS = word_set(
    "strip lstrip rstrip lower upper casefold title capitalize get getlist getall get_list pop "
    "items values keys decode encode replace split rsplit splitlines partition rpartition format "
    "join copy dict to_dict multi_items removeprefix removesuffix expandtabs setdefault popitem "
    "resolve absolute joinpath with_suffix as_posix read readlines model_dump get_all first"
)
NUMBERS = word_set("int float bool len abs round sum max min hash ord UUID uuid4 count time")
# Attributes that only have the harmless part of an address or a path.
PARTS = word_set("path query fragment name stem suffix scheme port content_type size")
CLEANERS = {
    "quote": "path address redirect html shell", "quote_plus": "path address redirect html shell",
    "urlencode": "path address redirect html shell", "secure_filename": "path",
    "basename": "path", "escape": "html pattern", "conditional_escape": "html",
    "dumps": "path address redirect pattern code template operator", "shlex_join": "shell",
}  # fmt: skip
NO_CHECK = word_set(
    "isinstance len exists isfile is_file isdir is_dir hasattr getattr bool endswith type print "
    "any all"
)
WEAK_START = re.compile(r"/|https?(?::(?://)?)?")
ONLY_AN_ADDRESS = re.compile(r"^(?:is_?)?(?:an?_?)?(?:https?_?)?(?:url|uri)$", re.I)

DATABASE = re.compile(
    r"(?:^|[._])(?:cur|cursor|conn|connection|db|database|engine|session|c)$", re.I
)
QUERIES = word_set("execute executemany executescript raw RawSQL text extra")
MONGO = word_set("find find_one update_one update_many delete_one delete_many count_documents")
HTTP = re.compile(r"(?:^|[._])(?:requests|httpx|aiohttp|http|\w*client|\w*session|urllib3?)$", re.I)
NOT_HTTP = re.compile(r"redis|cache|db|mongo|s3|storage|boto|test", re.I)
OPENS = word_set("urlopen urlretrieve")
OPENS_ADDRESS = word_set("get post put patch delete head options request stream")
FILES = word_set(
    "open remove unlink rmdir rmtree rename listdir scandir makedirs mkdir walk copy copyfile "
    "copytree copy2 move send_file FileResponse"
)
FILE_HOLDERS = word_set("os shutil io codecs aiofiles zipfile flask pathlib")
PATH_METHODS = word_set(
    "open read_text read_bytes write_text write_bytes unlink rmdir iterdir glob rglob mkdir touch"
)
SHELLS = word_set("system popen getoutput getstatusoutput create_subprocess_shell")
PROCESSES = word_set("run call check_call check_output Popen")
RUNS = re.compile(
    r"^(?:eval|exec|compile|__import__|importlib\.import_module|(?:c?pickle|dill|cloudpickle|"
    r"marshal)\.loads?|jsonpickle\.decode|yaml\.(?:unsafe_|full_)?load|joblib\.load|torch\.load)$",
    re.I,
)
TEMPLATES = word_set("render_template_string Template")
ENGINE = re.compile(r"env|engine|jinja|template", re.I)  # `from_string` is also a key's own way
REDIRECTS = word_set("redirect HttpResponseRedirect HttpResponsePermanentRedirect RedirectResponse")
RAW_PAGES = word_set("mark_safe Markup SafeString SafeText")
PAGES = RAW_PAGES | word_set("HttpResponse make_response HTMLResponse")
PATTERNS = word_set("compile search match fullmatch findall finditer sub split")
ADDS = word_set("append appendleft extend insert add")

# `sp.run` after `import subprocess as sp`, and `run` after `from subprocess import run`, are
# `subprocess.run`. Of a function of another module only its own name counts.
MODULES = word_set(
    "asyncio cloudpickle cPickle dill httpx importlib io joblib jsonpickle marshal os pickle re "
    "requests shutil subprocess torch urllib urllib3 yaml"
)

# The marks in a text for the values that are put into it.
PERCENT = re.compile(r"%(?:\((\w+)\))?[-#0 +]*\d*(?:\.\d+)?([srdifxXeEgGou])")
BRACES = re.compile(r"\{(\w*)(?:![rsa])?(?::\w*)?\}")

Function = ast.FunctionDef | ast.AsyncFunctionDef
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
LEAVES = (ast.Return, ast.Raise, ast.Continue, ast.Break)


def dotted(node: ast.AST | None) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        before = dotted(node.value)
        return f"{before}.{node.attr}" if before else node.attr
    if isinstance(node, ast.Call):
        return dotted(node.func)
    if isinstance(node, (ast.Await, ast.Subscript)):
        return dotted(node.value)
    return ""


def _constant(node: ast.AST | None) -> str:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else ""


def _unknown(node: ast.AST | None) -> Value:
    return unknown(dotted(node))


def _sent(name: str, *, whole: bool = True, only: str = "") -> Value:
    sent = Sent(name, whole, only)
    return Value((sent,), (sent,), f"\0{name}\0")


def _module(project: Project, module: str, level: int, path: str) -> str:
    """The file of a module that `path` imports, or ""."""
    folders = path.split("/")[:-1]
    inside = module.replace(".", "/")
    if level:
        places = [folders[: len(folders) - level + 1]]
    else:
        places = [folders[:n] for n in range(len(folders), -1, -1)]
        places += [["src"], ["app"], ["backend"]]
    for place in places:
        start = "/".join([*place, inside]).strip("/")
        for name in (f"{start}.py", f"{start}/__init__.py"):
            if name in project.paths:
                return name
    return ""


class _Walk:
    """One function, from its first line to its last."""

    def __init__(
        self, file: _File, known: dict[str, Value], owner: str = "", deep: int = 0
    ) -> None:
        self.file = file
        self.known = known
        self.owner = owner  # the class that the function is in
        self.deep = deep
        self.holes: list[tuple[int, str, Sent, str]] = []
        self.returned: list[Value] = []
        self.page = False  # what it returns is shown as HTML
        self.sent: dict[tuple[str, str], Value] = {}
        self.told: set[str] = set()  # texts of queries
        self.seen: set[str] = set()  # other names that the code checked
        self.settled: frozenset[Sent] = frozenset()  # what equals a text of the code here

    def _sent(self, name: str, *, whole: bool = True, only: str = "") -> Value:
        """What the visitor sent under this name: a check of one reading is a check of all."""
        if (name, only) not in self.sent:
            self.sent[name, only] = _sent(name, whole=whole, only=only)
        return self.sent[name, only]

    # ---- what a value is made of

    def value(self, node: ast.AST | None) -> Value:
        method = getattr(self, f"_{type(node).__name__}", None)
        return method(node) if method else NOTHING

    def _Constant(self, node: ast.Constant) -> Value:
        return EMPTY if node.value == "" else Value(text=str(node.value))

    def _Name(self, node: ast.Name) -> Value:
        return self.known.get(node.id) or _unknown(node)

    def _Attribute(self, node: ast.Attribute) -> Value:
        if node.attr in FIELDS | HEADERS and REQUEST.search(dotted(node.value)):
            return self._sent(node.attr, only=OF_A_HEADER if node.attr in HEADERS else "")
        if node.attr in FORMS:
            return self._sent(node.attr, only=OF_A_FORM)
        value = self.value(node.value)
        if not value.parts:
            return self.known.get(dotted(node)) or _unknown(node)
        if node.attr in PARTS:
            return replace(value, clean=value.clean | {"path", "address", "redirect"})
        return self._sent("filename") if node.attr == "filename" else value

    def _Subscript(self, node: ast.Subscript) -> Value:
        if dotted(node.value).endswith("self.kwargs") and (key := _constant(node.slice)):
            return NOTHING if NUMBER.search(key) else self._sent(key, whole=False)
        value = self.value(node.value)
        if value.keys and (key := _constant(node.slice)):
            return value.keys.get(key) or unknown(key)
        if value.parts:
            return self._named(value, node.slice)
        key = _constant(node.slice)
        return unknown(f"{dotted(node)}.{key}") if key else _unknown(node)

    def _named(self, value: Value, key: ast.AST | None) -> Value:
        """`request.GET["next"]` is called next."""
        name = _constant(key)
        if not name or len(value.parts) != 1 or value.parts[0].name not in WHOLE:
            return value
        sent = self._sent(name, only=value.parts[0].only)
        if value.parts[0].name in JSON:
            return replace(sent, clean=value.clean)
        return replace(sent, clean=value.clean | {"operator"})

    def _Await(self, node: ast.Await | ast.Starred | ast.FormattedValue) -> Value:
        return self.value(node.value)

    _Starred = _FormattedValue = _Await

    def _NamedExpr(self, node: ast.NamedExpr) -> Value:
        value = self.value(node.value)
        self._put(node.target, value)
        return value

    def _JoinedStr(self, node: ast.JoinedStr) -> Value:
        values = []
        for part in node.values:
            shown = part.format_spec if isinstance(part, ast.FormattedValue) else None
            form = (
                _constant(shown.values[0])
                if isinstance(shown, ast.JoinedStr) and shown.values
                else ""
            )
            values.append(A_NUMBER if form[-1:] in tuple("dfxn") else self.value(part))
        return joined(values)

    def _BinOp(self, node: ast.BinOp) -> Value:
        left, right = self.value(node.left), self.value(node.right)
        if isinstance(node.op, ast.Mod) and "%" in left.text:
            kinds = [match[2] for match in PERCENT.finditer(left.text)]
            given = node.right.elts if isinstance(node.right, ast.Tuple) else [node.right]
            values = [
                A_NUMBER if len(kinds) == len(given) and kinds[n] not in ("s", "r") else value
                for n, value in enumerate(map(self.value, given))
            ]
            named = {}
            if isinstance(node.right, ast.Dict):
                keys = map(_constant, node.right.keys)
                named = dict(zip(keys, map(self.value, node.right.values), strict=True))
            return self._filled(left, PERCENT, values, named)
        if isinstance(node.op, ast.Div):
            left = replace(left, text=left.text + "/")
        if isinstance(node.op, (ast.Add, ast.Div)):
            return joined([left, right])
        return A_NUMBER

    def _BoolOp(self, node: ast.BoolOp) -> Value:
        if isinstance(node.op, ast.And):
            for item in node.values[:-1]:
                self.check(item)
            return self.value(node.values[-1])
        return self._each(node.values)

    def _each(self, nodes: Iterable[ast.AST | None]) -> Value:
        return one_of([self.value(node) for node in nodes])

    def _IfExp(self, node: ast.IfExp) -> Value:
        self.check(node.test)
        ways = ((node.body, True), (node.orelse, False))
        return one_of([without(self.value(n), self._equal(node.test, is_so)) for n, is_so in ways])

    def _List(self, node: ast.List | ast.Tuple | ast.Set) -> Value:
        return self._each(node.elts) if node.elts else EMPTY

    _Tuple = _Set = _List

    def _Dict(self, node: ast.Dict) -> Value:
        values = [self.value(value) for value in node.values]
        names = [_constant(key) for key in node.keys]
        keys = dict(zip(names, values, strict=True)) if all(names) else None
        return replace(one_of(values), first=(), keys=keys)

    def _ListComp(self, node: ast.ListComp | ast.GeneratorExp | ast.SetComp) -> Value:
        for part in node.generators:
            self._put(part.target, self.value(part.iter))
            for test in part.ifs:
                self.check(test)
        return self.value(node.elt)

    _GeneratorExp = _SetComp = _ListComp

    def _Compare(self, node: ast.AST) -> Value:
        return A_NUMBER

    def _Call(self, node: ast.Call) -> Value:
        name = self.file.called(node.func)
        last = name.rsplit(".", 1)[-1]
        on = node.func.value if isinstance(node.func, ast.Attribute) else None
        if on is not None:
            if last in READERS and REQUEST.search(dotted(on)):
                return self._sent(last)
            if last in ARGUMENTS:
                return self._sent(_constant(node.args[0]) if node.args else last)
            if last == "get" and dotted(on).endswith("self.kwargs") and node.args:
                key = _constant(node.args[0])
                return NOTHING if NUMBER.search(key) else self._sent(key, whole=False)
        if last in NUMBERS:
            return A_NUMBER
        if name == "re.compile" and node.args:
            return Value(text=self.value(node.args[0]).text)
        if last in ("sub", "subn") and (found := self._substituted(node, name, on)):
            return found
        if harms := CLEANERS.get(last):
            return cleaned(self._each(node.args), harms.split())
        if what := protects(name):
            if what != CLEANING:
                self._checked(node)
            return unknown(name)
        if on is not None and last in SAME_METHODS:
            return self._method(node, last, self.value(on))
        if last in SAME:
            values = [self.value(arg) for arg in node.args]
            found = one_of(values) if last in ("list", "dict", "set", "tuple") else joined(values)
            if last == "urljoin":  # an absolute second part replaces the first
                found = replace(found, first=sents(values, first=True))
            return replace(found, clean=found.clean | {"operator"}) if last == "str" else found
        return self._own(node) or unknown(name)

    def _substituted(self, node: ast.Call, name: str, on: ast.AST | None) -> Value | None:
        """What `re.sub("[^a-z]", "", name)`, or `SIGNS.sub("", name)`, leaves of the name."""
        given = node.args
        if name in ("re.sub", "re.subn"):
            on, given = given[0] if given else None, given[1:]
        pattern = self.value(on).text
        if len(given) < 2 or not pattern or "\0" in pattern:
            return None
        return replaced(self.value(given[1]), pattern)

    def _method(self, node: ast.Call, last: str, value: Value) -> Value:
        given = [*node.args, *(k.value for k in node.keywords)]
        if last in ("format", "join", "joinpath") and given:
            rest = self._each(given)
            if last == "format":
                named = {k.arg: self.value(k.value) for k in node.keywords if k.arg}
                return self._filled(value, BRACES, list(map(self.value, node.args)), named)
            first = value.first if last == "joinpath" else rest.first
            text = (value.text + rest.text)[:LONGEST]
            return Value(sents([value, rest]), first, text, clean([value, rest]))
        if last in ("get", "pop") and node.args:
            if value.keys and (key := _constant(node.args[0])):
                return value.keys.get(key) or unknown(key)
            if value.parts:
                return self._named(value, node.args[0])
        if last == "replace" and node.args[1:] and (taken := _constant(node.args[0])):
            left, new = replaced(value, taken), self.value(node.args[1])
            return joined([left, new]) if new.parts else left  # `page.replace("{name}", name)`
        return value if value.parts or last in ("strip", "lower", "upper") else _unknown(node)

    @staticmethod
    def _filled(
        text: Value, mark: re.Pattern[str], values: list[Value], named: dict[str, Value]
    ) -> Value:
        """A text with marks for the values that are put into it."""
        rest = iter(values)

        def put(match: re.Match[str]) -> str:
            name = match[1] or ""
            value = values[int(name)] if name.isdigit() and int(name) < len(values) else None
            value = value or named.get(name) or (None if name else next(rest, None))
            return value.text if value and value.text else f"\0{name}\0"

        parts = [text, *values, *named.values()]
        starts = mark.match(text.text)
        first = sents(parts[1:], first=True) if starts else text.first
        filled = mark.sub(put, text.text)
        if name_of(text):  # a text that stands elsewhere: `TEMPLATE.format(name)`
            filled = " ".join(value.text for value in parts)
        return Value(sents(parts), first, filled[:LONGEST], clean(parts))

    # ---- the project's own functions

    def _own(self, node: ast.Call) -> Value | None:
        """A call of a function of this file, or of one that it imports."""
        if self.deep >= DEEP or not (node.args or node.keywords):
            return None
        given = [*node.args, *(k.value for k in node.keywords)]
        if not any(self.value(arg).parts for arg in given):
            return None
        found = self.file.function(dotted(node.func), self.owner)
        if found is None:
            return None
        file, function, owner = found
        pairs = list(zip(_parameters(function), node.args, strict=False))
        pairs += [(k.arg, k.value) for k in node.keywords if k.arg]
        values = {key: v for key, arg in pairs if (v := self.value(arg)).parts}
        reach = file.reach(function, owner, self.deep)
        where = "" if file is self.file else f"{function.name} in {file.path}"
        for parameter, harm in reach.holes:
            if parameter in values:
                first = harm in ("address", "redirect")
                self._harm(node, harm, values[parameter], first=first, where=where)
        back = [value for one in reach.returned if (value := given_back(one, values)).parts]
        return one_of(back) if back else None

    # ---- conditions

    def check(self, test: ast.AST) -> None:
        """A condition that says something about a value, and not only whether there is one."""
        if isinstance(test, ast.BoolOp):
            for item in test.values:
                self.check(item)
        elif isinstance(test, ast.UnaryOp):
            self.check(test.operand)
        elif isinstance(test, ast.Compare):
            if isinstance(test.ops[0], (ast.In, ast.NotIn)):
                if re.fullmatch(r"[\w-]+", _constant(test.left)):
                    return  # `"next" in request.GET` asks whether there is one
            elif any(isinstance(c, ast.Constant) for c in (test.left, *test.comparators)):
                return  # what it says counts in one of the ways: see `_equal`
            for item in (test.left, *test.comparators):
                if dotted(item).rsplit(".", 1)[-1] != "len":
                    self._mark(self.value(item))
        elif isinstance(test, ast.Call):
            on = test.func.value if isinstance(test.func, ast.Attribute) else None
            if isinstance(on, ast.Call):  # `Allowed.objects.filter(url=url).exists()`
                self._checked(on)
            last = dotted(test.func).rsplit(".", 1)[-1]
            if last in NO_CHECK or ONLY_AN_ADDRESS.search(last):
                return
            start = _constant(test.args[0]) if test.args else ""
            if last == "startswith" and start and WEAK_START.fullmatch(start):
                return
            self._checked(test)
        elif isinstance(test, ast.NamedExpr):
            self.check(test.value)
            self.value(test)

    def _equal(self, test: ast.AST, is_so: bool) -> frozenset[Sent]:
        """What equals a text of the code when this condition is so, or when it is not."""
        if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
            return self._equal(test.operand, not is_so)
        if isinstance(test, ast.BoolOp):
            each = [self._equal(item, is_so) for item in test.values]
            every = isinstance(test.op, ast.And) == is_so
            return frozenset.union(*each) if every else frozenset.intersection(*each)
        if not isinstance(test, ast.Compare) or not isinstance(test.comparators[0], ast.Constant):
            return frozenset()
        if isinstance(test.ops[0], ast.Eq if is_so else ast.NotEq):
            return frozenset(self.value(test.left).parts)
        return frozenset()

    def _checked(self, call: ast.Call) -> None:
        if isinstance(call.func, ast.Attribute):
            self._mark(self.value(call.func.value))
        for arg in (*call.args, *(k.value for k in call.keywords)):
            self._mark(self.value(arg))

    def _mark(self, value: Value) -> None:
        for sent in value.parts:
            sent.checked = True
        if name := name_of(value):
            self.seen.add(name)

    # ---- where it does harm

    def _harm(
        self, node: ast.AST, harm: str, value: Value, *, first: bool = False, where: str = "",
        raw: bool = False,
    ) -> None:  # fmt: skip
        line = getattr(node, "lineno", 0)
        if sent := reaches(value, harm, first, self.settled):
            self.holes.append((line, harm, sent, where))
        elif raw and not value.parts and (name := raw_markup(value.text)) is not None:
            self.holes.append((line, "markup", Sent(name), ""))

    def _call(self, node: ast.Call) -> None:
        name = self.file.called(node.func)
        holder, _, last = name.rpartition(".")
        if isinstance(node.func, ast.Attribute) and not holder:
            holder, name = "(value)", f"(value).{last}"  # `(folder / name).unlink()`
        first = node.args[0] if node.args else None
        named = {k.arg: k.value for k in node.keywords if k.arg}
        if last in QUERIES:
            self._query(node, holder, last, self.value(first))
        elif last in SHELLS and holder in ("os", "subprocess", "commands", "asyncio"):
            self._harm(node, "shell", self.value(first))
        elif last in PROCESSES and holder in ("subprocess", "sp"):
            shell = named.get("shell")
            words = [_constant(e) for e in first.elts] if isinstance(first, ast.List) else []
            if isinstance(shell, ast.Constant) and shell.value or words[1:2] == ["-c"]:
                self._harm(node, "shell", self.value(first or named.get("args")))
        elif RUNS.search(name):
            code = ast.unparse(node)
            if "Safe" not in code and "weights_only=True" not in code:
                self._harm(node, "code", self.value(first))
        elif last in TEMPLATES or last == "from_string" and ENGINE.search(holder):
            self._harm(node, "template", self.value(first))
        elif last in REDIRECTS:
            self._harm(node, "redirect", self.value(first or named.get("url")), first=True)
        elif last in PAGES or last == "Response" and self._is_page(named):
            kind = _constant(named.get("content_type")) or _constant(named.get("mimetype"))
            if not kind or "html" in kind:
                self._harm(node, "html", self.value(first), raw=last in RAW_PAGES)
        elif last in FILES and (not holder or holder.split(".")[0] in FILE_HOLDERS):
            self._harm(node, "path", self.value(first or named.get("path")))
        elif last in MONGO and self.file.mongo and isinstance(first, ast.Dict):
            self._harm(node, "operator", self.value(first))
        elif last in OPENS or (
            last in OPENS_ADDRESS and HTTP.search(holder) and not NOT_HTTP.search(holder)
        ):
            url = node.args[1] if last == "request" and node.args[1:] else first
            self._harm(node, "address", self.value(named.get("url") or url), first=True)
        elif last in PATTERNS and holder == "re":
            self._harm(node, "pattern", self.value(first))
        elif (
            first and STARTS_AS_SQL.match(text := self.value(first).text) and not LOGS.search(name)
        ):
            self._written(node, text)  # `query_db(f"SELECT ...")`
        elif isinstance(node.func, ast.Attribute):
            if last == "save" and self.value(node.func.value).parts:
                # `file.save(os.path.join(folder, file.filename))`
                self._harm(node, "path", self.value(first))
            elif last in PATH_METHODS:
                self._harm(node, "path", self._as_path(node.func.value))

    def _query(self, node: ast.Call, holder: str, last: str, value: Value) -> None:
        known = SQL_TEXT.search(value.text)
        if value.parts:
            if known or last not in ("raw", "extra") and DATABASE.search(holder):
                self._harm(node, "sql", value)
        elif known or last == "text":
            self._written(node, value.text)

    def _written(self, node: ast.Call, text: str) -> None:
        """A value that stands in the text of a query, wherever it comes from."""
        if text not in self.told and (name := written_value(text, self.seen)) is not None:
            self.told.add(text)
            self.holes.append((node.lineno, "value", Sent(name), ""))

    def _as_path(self, node: ast.AST) -> Value:
        """`Path(folder) / name` and what was made so, but not an uploaded file."""
        if isinstance(node, ast.Name) and node.id not in self.file.path_names:
            return NOTHING
        text = ast.unparse(node)
        return self.value(node) if re.search(r"\bPath\(| / ", text) or "." not in text else NOTHING

    @staticmethod
    def _is_page(named: dict[str, ast.expr]) -> bool:
        kinds = ("content_type", "mimetype", "media_type")
        return any("html" in _constant(named.get(kind)) for kind in kinds)

    # ---- the statements

    def run(self, body: list[ast.stmt]) -> None:
        for statement in body:
            with suppress(RecursionError):  # too deep for something that a person wrote
                self._statement(statement)

    def _ways(self, *bodies: list[ast.stmt], test: ast.AST | None = None) -> None:
        """The code goes one of these ways. A value is the visitor's when it is so after one."""
        before, after = self.known, []
        settled, kept = self.settled, []
        # After `if not url:` there is no url in the first way, after `if url:` in the second.
        absent = isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not)
        asked = test.operand if isinstance(test, ast.UnaryOp) and absent else test
        for n, body in enumerate(bodies):
            self.known = dict(before)
            self.settled = settled | (self._equal(test, not n) if test else frozenset())
            if isinstance(asked, ast.Name) and n != absent:
                self.known.pop(asked.id, None)
            self.run(body)
            if not (body and isinstance(body[-1], LEAVES)):
                after.append(self.known)
                kept.append(self.settled)
        self.settled = frozenset.intersection(*kept) if kept else settled
        self.known = {}
        for known in after or [before]:
            for name, value in known.items():
                if value.parts or name not in self.known:
                    self.known[name] = value

    def _expressions(self, *nodes: ast.AST | None) -> None:
        for node in nodes:
            for item in ast.walk(node) if node else ():
                if isinstance(item, ast.Call):
                    self._call(item)
                    self.value(item)
                elif isinstance(item, ast.NamedExpr):  # `if (name := get("name")) is not None:`
                    self.value(item)

    def _statement(self, node: ast.stmt) -> None:
        if isinstance(node, FUNCTIONS):
            self.file.walk(node, dict(self.known), self)
        elif isinstance(node, (ast.If, ast.While)):
            self._expressions(node.test)
            self.check(node.test)
            self._ways(node.body, node.orelse, test=node.test)
        elif isinstance(node, (ast.For, ast.AsyncFor)):
            self._expressions(node.iter)
            self._put(node.target, self.value(node.iter))
            self.run([*node.body, *node.orelse])
        elif isinstance(node, (ast.With, ast.AsyncWith)):
            for item in node.items:
                self._expressions(item.context_expr)
                self._put(item.optional_vars, NOTHING)
            self.run(node.body)
        elif isinstance(node, ast.Try):
            self._ways([*node.body, *node.orelse], *(handler.body for handler in node.handlers))
            self.run(node.finalbody)
        elif isinstance(node, ast.Match):
            self._mark(self.value(node.subject))
            self._ways(*(case.body for case in node.cases))
        elif isinstance(node, ast.Assert):
            self.check(node.test)
        else:
            self._simple(node)

    def _simple(self, node: ast.stmt) -> None:
        self._expressions(node)
        if isinstance(node, ast.Assign):
            value = self.value(node.value)
            for target in node.targets:
                self._assign(target, node.value, value)
        elif isinstance(node, ast.AnnAssign) and node.value:
            self._assign(node.target, node.value, self.value(node.value))
        elif isinstance(node, ast.AugAssign):
            self._put(node.target, joined([self.value(node.target), self.value(node.value)]))
        elif isinstance(node, ast.Return) and node.value:
            value = self.value(node.value)
            if value.parts:
                self.returned.append(value)
                if self.page and re.search(r"<\w", value.text):
                    self._harm(node, "html", value)
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            on, _, last = dotted(node.value.func).rpartition(".")
            if re.match(r"_*(?:check|validate|assert|ensure|verify|require|reject|guard)", last):
                self._checked(node.value)
            elif last in ADDS and node.value.args and (old := self.known.get(on)):
                both = one_of([old, self.value(node.value.args[-1])])
                self.known[on] = both if old is EMPTY else replace(both, first=old.first)

    def _assign(self, target: ast.AST, source: ast.expr, value: Value) -> None:
        if (
            isinstance(target, ast.Tuple)
            and isinstance(source, ast.Tuple)
            and len(target.elts) == len(source.elts)
        ):
            for one, other in zip(target.elts, source.elts, strict=True):
                self._put(one, self.value(other))
            return
        name = dotted(target)
        if name and re.search(r"\bPath\(| / ", ast.unparse(source)):
            self.file.path_names.add(name)
        if name and isinstance(source, ast.Call):
            self.file.made_of.setdefault(name, dotted(source.func))
        self._put(target, value)

    def _put(self, target: ast.AST | None, value: Value) -> None:
        if isinstance(target, (ast.Tuple, ast.List)):
            for item in target.elts:
                self._put(item, value)
        elif isinstance(target, ast.Starred):
            self._put(target.value, value)
        elif isinstance(target, ast.Name):
            # Of another value only its own name counts: `user = get_user()`. But
            # `name = quote(name)`.
            self.known.pop(target.id, None)
            bare = name_of(value)
            if is_from_the_code(bare) if bare else value.parts or value.text:
                self.known[target.id] = value
        elif isinstance(target, ast.Attribute) and (value.parts or value.text):
            self.known[dotted(target)] = value


def _parameters(function: Function) -> list[str]:
    names = [a.arg for a in (*function.args.posonlyargs, *function.args.args)]
    return names[1:] if names[:1] in (["self"], ["cls"]) else names


class _File:
    def __init__(self, tree: ast.Module, path: str = "", project: Project | None = None) -> None:
        self.path = path
        self.project = project or Project()
        self.path_names: set[str] = set()  # variables that hold a Path
        self.made_of: dict[str, str] = {}  # variables and the class that made them
        self.found: set[Hole] = set()
        self.imports: dict[str, tuple[str, int, str]] = {}
        self._functions: dict[tuple[str, str], Function] = {}
        self._reach: dict[ast.AST, Reach] = {}
        for node, owner in self._all(tree, ""):
            self._functions.setdefault((owner, node.name), node)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for name in node.names:
                    self.imports[name.asname or name.name] = (name.name, 0, "")
            elif isinstance(node, ast.ImportFrom):
                for name in node.names:
                    where = (node.module or "", node.level, name.name)
                    self.imports[name.asname or name.name] = where
        self.mongo = any(re.search(r"mongo|motor", m) for m, _, _ in self.imports.values())
        self.top = [node for node in tree.body if not isinstance(node, (*FUNCTIONS, ast.ClassDef))]

    def _all(self, tree: ast.AST, owner: str) -> Iterator[tuple[Function, str]]:
        for node in ast.iter_child_nodes(tree):
            if isinstance(node, FUNCTIONS):
                yield node, owner
            elif isinstance(node, ast.ClassDef):
                yield from self._all(node, node.name)
            elif isinstance(node, (ast.If, ast.Try, ast.With)):
                yield from self._all(node, owner)

    def called(self, node: ast.AST) -> str:
        """What a function is called where it was written, and not only in this file."""
        name = dotted(node)
        start, _, rest = name.partition(".")
        module, level, item = self.imports.get(start, ("", 0, ""))
        if not level and module.split(".")[0] in MODULES:
            return ".".join(filter(None, (module, item, rest)))
        return ".".join(filter(None, (item, rest))) if item else name

    def function(self, name: str, owner: str) -> tuple[_File, Function, str] | None:
        """The function that a call means, with the file and the class that it is in."""
        head, _, last = name.rpartition(".")
        if head in ("self", "cls"):
            own = self._functions.get((owner, last))
            return (self, own, owner) if own else None
        head = self.made_of.get(head, head)  # `users = UserService(db)`, `users.find(name)`
        if own := self._functions.get((head, last)):
            return self, own, head
        full = f"{head}.{last}".strip(".")
        start = next((i for i in (head, full, full.split(".")[0]) if i in self.imports), "")
        if not start:
            return None
        module, level, item = self.imports[start]
        rest = full.removeprefix(start).strip(".")
        tries = [(module, ".".join(filter(None, (item, rest))))]
        if item:  # `from core import helpers`
            tries.append((f"{module}.{item}".strip("."), rest))
        for where, what in tries:
            path = _module(self.project, where, level, self.path)
            file = self.project.file(path, file_of) if path and what and path != self.path else None
            owner, _, last = what.rpartition(".")
            if file and (found := file._functions.get((owner, last))):
                return file, found, owner
        return None

    def reach(self, function: Function, owner: str, deep: int) -> Reach:
        """What the function does with each of its arguments, looked up once."""
        if function not in self._reach:
            self._reach[function] = Reach()  # it may call itself
            sent = {name: Sent(name, given=True) for name in _parameters(function)}
            start = {k: Value((v,), (v,), f"\0{k}\0") for k, v in sent.items()}
            walk = _Walk(self, start, owner, deep + 1)
            before = set(self.found)
            walk.run(function.body)
            self.found = before
            told = [(harm, sent) for _, harm, sent, _ in walk.holes]
            self._reach[function] = reach_of(told, walk.returned)
        return self._reach[function]

    def walk(self, function: Function, known: dict[str, Value], outer: _Walk | None = None,
             owner: str = "") -> None:  # fmt: skip
        sent, page = _from_request(function)
        for argument in (*function.args.args, *function.args.kwonlyargs):
            known.pop(argument.arg, None)
            kind = ast.unparse(argument.annotation) if argument.annotation else ""
            if kind:
                self.made_of[argument.arg] = kind
            if NUMBER_TYPE.search(kind):
                known[argument.arg] = A_NUMBER
        walk = _Walk(
            self, known | sent, outer.owner if outer else owner, outer.deep if outer else 0
        )
        walk.page = page
        walk.sent = outer.sent if outer else {}
        walk.seen = set(outer.seen) if outer else set()
        walk.run(function.body)
        self._tell(walk)
        if outer:
            outer.holes += walk.holes

    def _tell(self, walk: _Walk) -> None:
        self.found |= {Hole(line, harm, s.name, where) for line, harm, s, where in walk.holes}

    def holes(self) -> set[Hole]:
        top = _Walk(self, {})
        top.run(self.top)
        self._tell(top)
        for (owner, _), function in self._functions.items():
            self.walk(function, dict(top.known), owner=owner)
        return self.found


def _from_request(function: Function) -> tuple[dict[str, Value], bool]:
    """The arguments that a web framework fills from the address or the body, and whether the
    framework shows a returned text as a page."""
    names = [argument.arg for argument in function.args.args]
    if names[:2] == ["event", "context"]:  # AWS Lambda
        return {"event": _sent("event")}, False
    if "info" in names[:2] and re.match(r"resolve_|mutate", function.name):  # graphene
        return {n: _sent(n) for n in names[2:] if not NUMBER.search(n)}, False
    sent: dict[str, Value] = {}
    flask = False
    for decorator in function.decorator_list:
        name = dotted(decorator)
        if name.startswith("strawberry."):
            sent |= _typed(function, {})
        if not isinstance(decorator, ast.Call) or not ROUTE.search(name):
            continue
        route = _constant(decorator.args[0]) if decorator.args else ""
        parts = {m[2]: m[1] or "string" for m in FLASK_PART.finditer(route)}
        flask = flask or bool(parts) or name.endswith(".route")
        for part, kind in parts.items():
            if kind in ("string", "path", "default"):
                sent[part] = _sent(part, whole=kind == "path")
        if not flask and (route.startswith("/") or not route):
            sent |= _typed(function, {m[1]: m[2] or "" for m in FASTAPI_PART.finditer(route)})
    return sent, flask


def _typed(function: Function, route: dict[str, str]) -> dict[str, Value]:
    """The arguments that FastAPI or strawberry reads from the request as a text or a file."""
    arguments = function.args
    given = [*([None] * (len(arguments.args) - len(arguments.defaults))), *arguments.defaults]
    pairs = [*zip(arguments.args, given, strict=True),
             *zip(arguments.kwonlyargs, arguments.kw_defaults, strict=True)]  # fmt: skip
    sent = {}
    for argument, default in pairs:
        name = argument.arg
        kind = ast.unparse(argument.annotation) if argument.annotation else ""
        if name in GIVEN or NOT_SENT.search(kind + (ast.unparse(default) if default else "")):
            continue
        if TEXT_TYPE.search(kind) or "UploadFile" in kind or not kind and name in route:
            sent[name] = _sent(name, whole=name not in route or route[name] == "path")
    return sent


def file_of(text: str, path: str, project: Project | None) -> _File | None:
    tree = python_tree(text)
    return _File(tree, path, project) if tree else None


def holes(text: str, path: str = "", project: Project | None = None) -> set[Hole]:
    file = file_of(text, path, project)
    return file.holes() if file else set()
