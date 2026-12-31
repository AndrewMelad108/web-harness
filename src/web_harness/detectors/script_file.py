"""A file of JavaScript or TypeScript by its names: what it imports, which functions and values it
has, and where the project keeps the function that a call means.
"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Iterator
from typing import Self

from . import script_frameworks as js
from .follow import Project
from .script_tree import (
    NAME,
    Function,
    Parameter,
    Source,
    Token,
    Tokens,
    entries,
    find,
    function_at,
    is_mark,
    is_name,
    items,
    members,
    method_at,
    parameters,
    split,
    statement_end,
    without_end,
)

_IMPORT = re.compile(
    r"\bimport\s+(?:type\s+)?(?:([\w$]+)\s*,?\s*)?(?:\*\s*as\s+([\w$]+)|\{([^}]*)\})?\s*"
    r"from\s*['\"]([^'\"\n]+)['\"]"
)
_REQUIRE = re.compile(
    r"\b(?:const|let|var)\s+(?:([\w$]+)|\{([^}]*)\})\s*=\s*(?:await\s+)?(?:require|import)\s*"
    r"\(\s*['\"]([^'\"\n]+)['\"]\s*\)(?:\.([\w$]+))?"
)
_AGAIN = re.compile(r"\bexport\s+(?:(\*)|\{([^}]*)\})\s*from\s*['\"]([^'\"\n]+)['\"]")
_SCRIPT = re.compile(r"<script\b[^>]*>([\s\S]*?)(?:</script>|\Z)", re.I)
_FRONT = re.compile(r"\A\s*---\n([\s\S]*?)\n---")
_ENDINGS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts")


def _names_in(text: str) -> Iterator[tuple[str, str]]:
    """The names between the braces of an import: (name there, name here)."""
    for part in text.split(","):
        there, _, here = re.sub(r"\s+as\s+|\s*:\s*", "\n", part.strip()).partition("\n")
        there = there.removeprefix("type ").strip()
        if there:
            yield there, here.strip() or there


class ScriptFile:
    def __init__(self, text: str, path: str = "", project: Project | None = None) -> None:
        self.path = path
        self.project = project or Project()
        self.source = Source(text)
        self.imports: dict[str, tuple[str, str]] = {}  # name here: (module, name there)
        self.again: dict[str, tuple[str, str]] = {}  # what it exports from other files
        self.all_of: list[str] = []
        self.functions: dict[tuple[str, str], Function] = {}  # by class and name
        self.shared: set[str] = set()  # names that it exports
        self.values: dict[str, Tokens] = {}
        self.made_of: dict[str, str] = {}  # variables and the class that made them
        self.default = ""
        self._parameters: dict[Function, list[Parameter]] = {}
        self._read_imports(text)
        self._collect(self.source.tokens)
        self.shell = bool(js.SHELL_MODULES.search(text))
        self.sockets = bool(re.search(r"socket\.io|['\"]ws['\"]", text))
        self.next_router = bool(js.NEXT_ROUTER.search(text))
        self.in_browser = bool(re.match(r"\s*['\"]use client['\"]", text))
        self.actions = bool(re.match(r"\s*['\"]use server['\"]", text))
        self.graphql = bool(js.GRAPHQL.search(text))
        self._mongo: bool | None = None

    @classmethod
    def of(cls, text: str, path: str = "", project: Project | None = None) -> Self:
        return cls(_script(text, path), path, project)

    def find(self, module: str) -> str:
        """The file of the project that an import means, or ""."""
        return _find(self.project, module, self.path)

    def other(self, path: str) -> Self:
        return self.project.file(path, type(self).of)

    def _read_imports(self, text: str) -> None:
        for whole, space, some, module in _IMPORT.findall(text):
            if whole:
                self.imports[whole] = (module, "default")
            if space:
                self.imports[space] = (module, "*")
            for there, here in _names_in(some):
                self.imports[here] = (module, there)
        for whole, some, module, member in _REQUIRE.findall(text):
            if whole:
                self.imports[whole] = (module, member or "default")
            for there, here in _names_in(some):
                self.imports[here] = (module, there)
        for everything, some, module in _AGAIN.findall(text):
            if everything:
                self.all_of.append(module)
            for there, here in _names_in(some):
                self.again[here] = (module, there)

    @property
    def mongo(self) -> bool:
        """Whether it talks to MongoDB, itself or through a model."""
        if self._mongo is None:
            self._mongo = ".collection(" in self.source.text
            for module, _ in self.imports.values():
                if self._mongo or js.MONGO_MODULE.search(module):
                    self._mongo = True
                elif js.MODELS.search(module) and (path := self.find(module)):
                    self._mongo = bool(js.MONGO_MODULE.search(self.project.read(path) or ""))
                if self._mongo:
                    break
        return self._mongo

    def imported(self, name: str) -> tuple[str, str]:
        """The module of a function, and its name there: `import { escapeHtml as h } from "a"`.

        `const run = promisify(exec)` is `exec` too.
        """
        given = self.values.get(name, [])
        if len(given) > 1 and is_name(given[-2], "promisify") and given[-1].inner:
            start, end = given[-1].inner[0], given[-1].inner[-1]
            if start is not end:  # `promisify(child_process.exec)`
                return self.imports.get(start.text, ("", ""))[0], end.text
            name = end.text
        module, there = self.imports.get(name, ("", ""))
        return module, name if there in ("", "default", "*") else there

    def value_of(self, name: str) -> Tokens | None:
        """What the file, or the one that it imports the name from, writes after `name =`."""
        if name in self.values:
            return self.values[name]
        if name in self.imports:
            module, there = self.imports[name]
            if path := self.find(module):
                return self.other(path).values.get(there)
        return None

    # ---- its functions

    def _collect(self, tokens: Tokens) -> None:
        at = 0
        while at < len(tokens):
            end = max(statement_end(tokens, at), at + 1)
            self._keep(without_end(tokens[at:end]))
            at = end

    def _keep(self, tokens: Tokens) -> None:
        words = set()
        while tokens and is_name(tokens[0], "export", "default", "declare", "abstract"):
            words.add(tokens[0].text)
            tokens = tokens[1:]
        if not tokens:
            return
        default = "default" in words
        if "export" in words:  # `export { a, b }`, `export async function a()`
            given = tokens[0].inner if tokens[0].kind == "{" else tokens[:3]
            self.shared.update(token.text for token in given if token.kind == NAME)
        if any(is_name(token, "class") for token in tokens[:8]):
            at = next(n for n, token in enumerate(tokens) if is_name(token, "class"))
            name = self._keep_class(tokens[at:])
            self.default = name if default else self.default
        elif is_name(tokens[0], "const", "let", "var"):
            for part in split(tokens[1:], ","):
                equals = find(part, "=")
                if equals > 0 and part[0].kind == NAME:
                    self._keep_value(part[0].text, part[equals + 1 :])
        elif found := function_at(tokens, 0):
            name = found[0].name or "default"
            self._keep_function(name, found[0])
            self.default = name if default else self.default
        elif default:
            self.default = self._keep_value("default", tokens)
        elif (equals := find(tokens, "=")) > 0:
            names = [token.text for token in tokens[:equals] if token.kind == NAME]
            if names[-2:] == ["module", "exports"]:
                self.default = self._keep_value("default", tokens[equals + 1 :])
            elif "exports" in names[:-1]:
                self._keep_value(names[-1], tokens[equals + 1 :])
            elif "prototype" in names[1:-1]:
                self._keep_method(names[0], names[-1], tokens[equals + 1 :])

    def _keep_value(self, name: str, tokens: Tokens) -> str:
        """Remembers what stands after `name =`, and says under which name it is found."""
        while len(tokens) == 1 and tokens[0].kind == "(":
            tokens = tokens[0].inner
        if not tokens:
            return name
        if found := function_at(tokens, 0):
            found[0].name = found[0].name or name
            self._keep_function(name, found[0])
        elif is_name(tokens[0], "class"):
            return self._keep_class(tokens, name)
        elif tokens[0].kind == "{" and len(tokens) == 1:
            self._keep_object(name, tokens[0])
        elif is_name(tokens[0], "new") and len(tokens) > 1:
            self.made_of[name] = tokens[1].text
            return tokens[1].text
        elif len(tokens) == 1 and tokens[0].kind == NAME:
            return tokens[0].text
        elif tokens[-1].kind == "(":  # `cache(async (id) => …)`
            self._keep_method("", name, tokens[-1].inner)
        self.values[name] = tokens
        return name

    def _keep_function(self, name: str, function: Function) -> None:
        """A function; and its methods, when it is a class of the old kind: `this.find = …`."""
        self.functions[("", name)] = function
        body = function.body
        for n in range(len(body) - 4):
            if is_name(body[n], "this") and is_mark(body[n + 3], "="):
                self._keep_method(name, body[n + 2].text, body[n + 4 :])

    def _keep_method(self, owner: str, name: str, tokens: Tokens) -> bool:
        """Remembers a function that stands here, under the name that it is given."""
        found = function_at(tokens, 0) if tokens else None
        if found:
            found[0].name = name
            self.functions[(owner, name)] = found[0]
        return found is not None

    def _keep_object(self, name: str, group: Token) -> None:
        for item in items(group):
            if method := method_at(item, 0) if item else None:
                self.functions[(name, method[0].name)] = method[0]
            elif len(item) > 2 and is_mark(item[1], ":"):
                self._keep_method(name, item[0].text, item[2:])

    def _keep_class(self, tokens: Tokens, name: str = "") -> str:
        if len(tokens) > 1 and tokens[1].kind == NAME and tokens[1].text != "extends":
            name = tokens[1].text
        body = next((token for token in reversed(tokens) if token.kind == "{"), None)
        for member in members(self.source, body.inner) if body else ():
            if isinstance(member, Function):
                self.functions[(name, member.name)] = member
                for one in self.parameters(member) if member.name == "constructor" else ():
                    if one.kept and one.kind:
                        self.made_of[f"this.{one.pattern[0].text}"] = one.kind
                continue
            self._keep_method(name, member.name, member.value)
            kind = member.kind
            if member.value and is_name(member.value[0], "new") and len(member.value) > 1:
                kind = member.value[1].text
            if kind:
                self.made_of[f"this.{member.name}"] = kind
        return name

    def parameters(self, function: Function) -> list[Parameter]:
        if function not in self._parameters:
            self._parameters[function] = parameters(self.source, function.given)
        return self._parameters[function]

    def function(self, name: str, owner: str) -> tuple[Self, Function, str] | None:
        """The function that a call means, with the file and the class that it is in."""
        head, _, last = name.rpartition(".")
        if head == "this":
            own = self.functions.get((owner, last))
            return (self, own, owner) if own else None
        head = self.made_of.get(head, head)
        if own := self.functions.get((head, last)):
            return self, own, head
        start, *rest = [*head.split("."), last] if head else [last]
        if start not in self.imports:
            return None
        module, there = self.imports[start]
        path = self.find(module)
        if not path or path == self.path:
            return None
        return self.other(path).exported([there, *rest])

    def exported(self, names: list[str], deep: int = 0) -> tuple[Self, Function, str] | None:
        """The function that another file finds under these names: ["Users", "find"]."""
        if names[0] in ("*", "default") and len(names) > 1:
            if own := self.functions.get((self.default, names[1])):
                return self, own, self.default
            names = names[1:]
        elif names == ["default"]:
            names = [self.default]
        first, last = names[0], names[-1]
        owner = "" if len(names) == 1 else self.made_of.get(first, first)
        # `module.exports = { find() {…} }` is also `const { find } = require(…)`.
        for holder in (owner, *([self.default] if len(names) == 1 else ())):
            if own := self.functions.get((holder, last)):
                return self, own, holder
        if deep < 3:
            modules = [self.again[first]] if first in self.again else []
            modules += [(module, first) for module in self.all_of]
            for module, there in modules:
                path = self.find(module)
                if not path or path == self.path:
                    continue
                if found := self.other(path).exported([there, *names[1:]], deep + 1):
                    return found
        return None


def names_of(pattern: Token) -> list[str]:
    """Every name that a pattern gives."""
    if pattern.kind == NAME:
        return [pattern.text]
    if pattern.kind == "[":
        return [name for item in items(pattern) if item for name in names_of(item[-1])]
    if pattern.kind != "{":  # `let` in a text that is no code
        return []
    return [n for _, item in entries(pattern) if item for n in names_of(item[0])]


def _find(project: Project, module: str, path: str) -> str:
    """The file of the project that an import means, or ""."""
    key = (module, path.rpartition("/")[0])
    if key not in project.found:
        project.found[key] = next(
            (
                name
                for base in _bases(module, key[1])
                for name in _tries(base)
                if name in project.paths
            ),
            "",
        )
    return project.found[key]


def _bases(module: str, folder: str) -> Iterator[str]:
    if module.startswith("."):
        yield posixpath.normpath(posixpath.join(folder, module))
        return
    lib = module.startswith("$lib")
    rest = f"src/lib{module[4:]}" if lib else re.sub(r"^[@~#]/", "", module)
    parts = folder.split("/") if folder else []
    for n in range(len(parts), -1, -1):
        for inside in ("", "src", "app"):
            yield "/".join([*parts[:n], *([inside] if inside else []), rest])


def _tries(base: str) -> Iterator[str]:
    yield base
    for ending in _ENDINGS:
        yield base + ending
    for ending in _ENDINGS:
        yield f"{base}/index{ending}"
    stem, ending = posixpath.splitext(base)
    if ending in (".js", ".jsx", ".mjs"):  # TypeScript's "./x.js" means x.ts
        yield from (stem + other for other in (".ts", ".tsx", ".mts"))


def _script(text: str, path: str) -> str:
    """Only the code of a component, with every line where it was."""
    if not path.endswith((".vue", ".svelte", ".astro", ".html")):
        return text
    kept = [match.span(1) for match in _SCRIPT.finditer(text)]
    if path.endswith(".astro") and (front := _FRONT.match(text)):
        kept.insert(0, front.span(1))
    out, last = [], 0
    for start, end in kept:
        out.append(re.sub(r"[^\n]", " ", text[last:start]) + text[start:end])
        last = max(end, last)
    return "".join(out)
