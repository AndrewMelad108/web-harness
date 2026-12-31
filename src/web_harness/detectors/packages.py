"""Packages that no file of the project asks for. Agents invent package names, and people
publish harmful packages under the names they invent. An import that neither package.json
nor the lock file knows is stopped before anybody installs it. Nothing is looked up on the
internet: the project's own files answer."""

from __future__ import annotations

import ast
import posixpath
import re
import sys
from functools import cached_property

from ..core import snapshot
from .base import JS, DiffContext, FileChange, Finding, Severity, json_object
from .facts import facts
from .release import DEP_GROUPS, JS_LOCKS, PY_LOCKS, holds
from .source import python_tree

NAME = "unknown-package"
JS_IMPORT = re.compile(
    r"""(?:^\s*(?:import|export)\b[^'"`]*\bfrom\s*|^\s*\}?\s*from\s*|^\s*import\s*|"""
    r"""\brequire\(\s*|\bimport\(\s*)(?P<quote>['"])(?P<spec>[^'"\n]+)(?P=quote)"""
)
NPM_NAME = re.compile(r"^(?:@[a-z0-9][\w.-]*/)?[a-z0-9][\w.-]*$")
NODE = frozenset(
    {"assert", "async_hooks", "buffer", "child_process", "cluster", "console", "constants",
     "crypto", "dgram", "diagnostics_channel", "dns", "domain", "events", "fs", "http", "http2",
     "https", "inspector", "module", "net", "os", "path", "perf_hooks", "process", "punycode",
     "querystring", "readline", "repl", "stream", "string_decoder", "sys", "timers", "tls",
     "trace_events", "tty", "url", "util", "v8", "vm", "wasi", "worker_threads", "zlib", "bun",
     "deno"}
)  # fmt: skip
# Names that a framework answers itself.
GIVEN = {"server-only": "next", "client-only": "next", "estree": "", "geojson": ""}
CONFIGS = re.compile(
    r"[tj]sconfig[\w.-]*\.json|[\w.-]+\.config\.[cm]?[jt]s|\.babelrc(?:\.\w+)?|"
    r"angular\.json|deno\.jsonc?|import_map\.json"
)
PY_FILES = re.compile(
    r"pyproject\.toml|Pipfile|setup\.(?:py|cfg)|environment\.ya?ml|"
    r"[\w.-]*requirements[\w.-]*\.(?:txt|in)"
)
PY_IMPORT = re.compile(r"\s*(?:import|from)\s|.*;\s*import\s")
# Modules whose package has another name.
PY_PACKAGE = {
    "attr": "attrs", "bs4": "beautifulsoup4", "corsheaders": "django-cors-headers",
    "crypto": "pycryptodome", "cv2": "opencv", "dateutil": "python-dateutil",
    "debug_toolbar": "django-debug-toolbar", "docx": "python-docx", "dotenv": "python-dotenv",
    "environ": "django-environ", "fitz": "pymupdf", "git": "gitpython", "github": "pygithub",
    "jose": "python-jose", "jwt": "pyjwt", "ldap": "python-ldap", "magic": "python-magic",
    "mysqldb": "mysqlclient", "openssl": "pyopenssl", "pil": "pillow",
    "pkg_resources": "setuptools",
    "rest_framework": "djangorestframework", "serial": "pyserial", "sklearn": "scikit-learn",
    "slugify": "python-slugify", "yaml": "pyyaml", "zmq": "pyzmq",
}  # fmt: skip


class _Npm:
    def __init__(self, ctx: DiffContext) -> None:
        self.ctx = ctx
        self.known = facts(ctx)
        found = self.known.named("package.json")
        texts = dict(self.known.texts(found))
        self.manifests = {posixpath.dirname(p): json_object(texts.get(p)) for p in found}
        self.own = {str(data.get("name")) for data in self.manifests.values()}
        self.locks = self.known.named(*JS_LOCKS)

    @cached_property
    def configs(self) -> str:
        return "\n".join(t for _, t in self.known.texts(self.known.names_like(CONFIGS)))

    @cached_property
    def names(self) -> set[str]:
        """The folders and the files of the project, without their endings."""
        folders = {p.rpartition("/")[0] for p in self.known.files}
        names = {part for folder in folders for part in folder.split("/")}
        return names | {p.rpartition("/")[2].split(".")[0] for p in self.known.files}

    def above(self, path: str) -> list[dict]:
        """The package.json files that a file's imports are looked up in."""
        found, folder = [], posixpath.dirname(path)
        while True:
            if folder in self.manifests:
                found.append(self.manifests[folder])
            if not folder:
                return found
            folder = posixpath.dirname(folder)

    def unknown(self, path: str, spec: str) -> str:
        """The package an import names, when no package.json above the file has it."""
        if ":" in spec or spec.startswith((".", "/", "#", "~", "$", "@/")):
            return ""
        first = spec.split("/")[0]
        name = "/".join(spec.split("/")[: 2 if spec.startswith("@") else 1])
        manifests = self.above(path)
        if not manifests or not NPM_NAME.match(name) or name in NODE or name in self.own:
            return ""
        types = "@types/" + name.removeprefix("@").replace("/", "__")
        for data in manifests:
            deps = {d for group in DEP_GROUPS if isinstance(data.get(group), dict)
                    for d in data[group]}  # fmt: skip
            if name in deps or types in deps or GIVEN.get(name) in {"", *deps}:
                return ""
        # An alias of the project (`components/Button`, `@app/utils`) is no package.
        aliased = re.search(rf"['\"]?{re.escape(first)}(?:/[^'\"\n]*)?['\"]?\s*:", self.configs)
        return "" if aliased or first in self.names else name

    def finding(self, change: FileChange, number: int, name: str) -> Finding | None:
        quoted = [f"{q}{name}{end}" for q in "'\"" for end in (q, "/")]
        if snapshot.git(
            self.ctx.root, "grep", "-qF", *(p for q in quoted for p in ("-e", q)), self.ctx.base,
            "--", *(f"*{suffix}" for suffix in JS), check=False,
        ).ok:  # fmt: skip
            return None  # the project imported it before this change
        locked = [f'node_modules/{name}"', f"{name}@", f'"{name}"', f"'{name}'"]
        if self.locks and not holds(self.ctx, self.ctx.head, locked, self.locks):
            return Finding(
                NAME, Severity.CRITICAL, change.path,
                f"`{name}` is not in package.json or in the lock file.", line=number,
                hint="Check that this package exists and is the one you mean. Use what the "
                "project has, or ask the user before adding it.", escalate=True,
            )  # fmt: skip
        why = ", only there because another package needs it" if self.locks else ""
        return Finding(
            NAME, Severity.WARNING, change.path, f"`{name}` is not in package.json{why}.",
            line=number, hint="Add it to package.json with the user's OK, or use what the "
            "project has.", escalate=True,
        )  # fmt: skip


def _plain(text: str) -> str:
    return re.sub(r"[-_.]+", "-", text.lower())


def _optional(tree: ast.AST) -> set[ast.AST]:
    """Imports that may fail, or that only a type checker reads."""
    found: set[ast.AST] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Try)
            and any(
                h.type is None
                or re.search(r"ImportError|ModuleNotFound|Exception", ast.unparse(h.type))
                for h in node.handlers
            )
            or isinstance(node, ast.If)
            and "TYPE_CHECKING" in ast.unparse(node.test)
        ):
            found |= {n for item in node.body for n in ast.walk(item)}
    return found


def _python(ctx: DiffContext, changes: list[FileChange]) -> list[Finding]:
    changes = [c for c in changes if any(PY_IMPORT.match(text) for _, text in c.added)]
    if not changes:
        return []
    known = facts(ctx)
    listed = known.names_like(PY_FILES)
    listed += [p for p in known.files if "requirements/" in p and p.endswith((".txt", ".in"))]
    if not listed:
        return []
    asked = _plain("\n".join(text for _, text in known.texts(listed)))
    locks = known.named(*PY_LOCKS)
    local = {part for p in known.files if p.endswith(".py") for part in p[:-3].split("/")}
    findings: list[Finding] = []
    seen: set[str] = set()
    for change in changes:
        tree = python_tree(change.new_text or "")
        if tree is None:
            continue
        added, optional = {number for number, _ in change.added}, _optional(tree)
        for node in ast.walk(tree):
            if node in optional or getattr(node, "lineno", 0) not in added:
                continue
            if isinstance(node, ast.Import):
                modules = [alias.name.split(".")[0] for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
                modules = [node.module.split(".")[0]]
            else:
                continue
            for module in modules:
                if module in seen or module in sys.stdlib_module_names or module in local:
                    continue
                seen.add(module)
                name = _plain(PY_PACKAGE.get(module.lower(), module))
                # `x` may come from python-x, x-python, django-x or pyx.
                if re.search(rf"(?<![a-z0-9]){re.escape(name)}(?![a-z0-9])|py{name}\b", asked):
                    continue
                before = [f"import {module}", f"from {module}"]
                if holds(ctx, ctx.base, before, ["*.py"]):
                    continue
                inside = holds(ctx, ctx.head, [f'"{name}"'], locks)
                findings.append(
                    Finding(
                        NAME, Severity.WARNING, change.path,
                        f"No file of the project asks for a package with `{module}`"
                        + (", which is only there for another package." if inside else "."),
                        line=node.lineno,
                        hint="Check that the package exists and is the one you mean, and add it "
                        "with the user's OK.", escalate=True,
                    )
                )  # fmt: skip
    return findings


def detect(ctx: DiffContext) -> list[Finding]:
    findings: list[Finding] = []
    here = [c for c in ctx.written if c.status != "D" and not c.binary and c.added]
    scripts = [c for c in here if c.suffix in JS]
    if scripts:
        npm = _Npm(ctx)
        seen: set[str] = set()
        for change in scripts:
            for number, text in change.added:
                if len(text) > 1000 or text.lstrip().startswith(("//", "*", "/*")):
                    continue
                for match in JS_IMPORT.finditer(text):
                    name = npm.unknown(change.path, match["spec"])
                    if name and name not in seen:
                        seen.add(name)
                        if found := npm.finding(change, number, name):
                            findings.append(found)
    return findings + _python(ctx, [c for c in here if c.suffix == ".py"])
