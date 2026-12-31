"""Things that a change deletes and the project still names.

A deleted file that another one imports, an export that is gone but still imported, a script
of package.json that the README tells people to run, a variable that no code reads any more.
Type checkers find some of it; plain JavaScript, Python and the documents have nobody.
"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Iterable

from ..sources import short_list
from .base import JS, DiffContext, FileChange, Finding, Severity, json_object
from .facts import Facts, facts
from .release import ENV_EXAMPLE, ENV_READS
from .tampering import is_test

NAME = "still-used"
MOST_FILES = 4000  # that are read to look for a name
FROM = re.compile(
    r"""(?:\bimport\b|\bexport\b)(?P<names>[^;'"`]*?)\bfrom\s*['"](?P<a>[^'"\n]+)['"]|"""
    r"""\b(?:import|require)\s*\(?\s*['"](?P<b>[^'"\n]+)['"]"""
)
PY_FROM = re.compile(
    r"^\s*from\s+([\w.]+)\s+import\s+(\([^)]*\)|[^\n#]+)|^\s*import\s+([\w., ]+)", re.M
)
EXPORT = re.compile(
    r"^\s*export\s+(?:declare\s+)?(?:async\s+)?(?:function\*?|const|let|class|abstract class|type|"
    r"interface|enum)\s+(\w+)"
)
PY_TOP = re.compile(r"^(?:async\s+def|def|class)\s+(\w+)|^([A-Z][A-Z0-9_]+)\s*[:=]")
ALIAS = re.compile(r"^(?:@|~|\$lib|src|@@|~~)/")
DOCS = re.compile(
    r"(?:^|/)(?:README|CONTRIBUTING|AGENTS|CLAUDE|GEMINI|DEVELOPMENT|SETUP)[\w.-]*$|\.mdx?$|"
    r"^\.github/|(?:^|/)(?:Dockerfile[\w.-]*|Makefile|docker-compose[\w.-]*|compose[\w.-]*\.ya?ml|"
    r"package\.json|vercel\.json|netlify\.toml|Procfile)$|\.sh$",
    re.IGNORECASE,
)
PAST = re.compile(
    r"(?:^|/)(?:CHANGELOG|HISTORY|RELEASES?)[\w.-]*$|(?:^|/)(?:adr|changelogs?)/", re.I
)
ASSET = re.compile(r"\.(?:png|jpe?g|gif|svg|webp|avif|ico|css|scss|woff2?|mp4|json)$", re.I)


def _finding(change: FileChange, message: str, hint: str) -> Finding:
    return Finding(NAME, Severity.WARNING, change.path, message, hint=hint, escalate=True)


def _places(found: list[str]) -> str:
    return short_list(list(dict.fromkeys(found)))


def _bare(path: str) -> str:
    """The path as an import writes it: no ending, no /index."""
    path = re.sub(r"\.d\.ts$|\.(?:[cm]?[jt]sx?)$", "", path)
    return re.sub(r"/index$", "", path)


def _points_to(source: str, spec: str, path: str) -> bool:
    """Whether an import in `source` means the file at `path`."""
    spec = spec.split("?")[0]
    if spec.startswith("."):
        there = posixpath.normpath(posixpath.join(posixpath.dirname(source), spec))
        return there == path or _bare(there) == _bare(path)
    if match := ALIAS.match(spec):
        rest = spec[match.end() :]
        return any(f"/{p}".endswith(f"/{rest}") for p in (path, _bare(path)))
    return False


def _module(path: str) -> str:
    """shop/orders/views.py is shop.orders.views."""
    name = re.sub(r"(?:/__init__)?\.py$", "", path).removeprefix("src/")
    return name.replace("/", ".")


def _script_users(path: str, name: str = "", *, sources: list[tuple[str, str]]) -> list[str]:
    """The files that import this one, or this name from it."""
    stem = _bare(path).rsplit("/", 1)[-1]
    found = []
    for source, text in sources:
        if source == path or stem not in text or name not in text:
            continue
        for match in FROM.finditer(text):
            if not _points_to(source, match["a"] or match["b"], path):
                continue
            line = text[text.rfind("\n", 0, match.start()) + 1 : match.start()]
            if line.lstrip().startswith(("//", "*")):
                continue
            if not name or re.search(rf"\b{re.escape(name)}\b", match["names"] or ""):
                found.append(source)
                break
    return found


def _python_users(path: str, name: str = "", *, sources: list[tuple[str, str]]) -> list[str]:
    module = _module(path)
    parent, _, last = module.rpartition(".")
    found = []
    for source, text in sources:
        if source == path or last not in text or name not in text:
            continue
        package = _module(source).split(".")
        package = package if source.endswith("__init__.py") else package[:-1]
        for match in PY_FROM.finditer(text):
            if match[3]:
                if not name and module in re.split(r"[\s,]+", match[3]):
                    found.append(source)
                    break
                continue
            place = match[1]
            if place.startswith("."):
                dots = len(place) - len(place.lstrip("."))
                base = package[: len(package) - dots + 1]
                place = ".".join([*base, *filter(None, [place.lstrip(".")])])
            names = set(re.findall(r"(\w+)(?:\s+as\s+\w+)?", match[2]))
            if place == module and (not name or name in names):
                found.append(source)
                break
            if not name and parent and place == parent and last in names:
                found.append(source)
                break
    return found


def _replaced(known: Facts, path: str) -> bool:
    """Whether another file answers to the same import: a.js became a.ts, or a/index.ts."""
    if path.endswith(".py"):
        return any(
            p != path and p.endswith(".py") and _module(p) == _module(path) for p in known.files
        )
    return any(p != path and p.endswith(JS) and _bare(p) == _bare(path) for p in known.files)


def _deleted(
    known: Facts, change: FileChange, scripts: list[tuple[str, str]], python: list[tuple[str, str]]
) -> list[Finding]:
    path = change.path
    if _replaced(known, path):
        return []
    if path.endswith(".py"):
        users = _python_users(path, sources=python)
    else:
        users = _script_users(path, sources=scripts)
    if not users:
        return []
    return [
        _finding(
            change,
            f"This file is deleted, but still imported in {_places(users)}.",
            "Change those files too, or keep this one.",
        )
    ]


def _gone_names(change: FileChange) -> list[str]:
    """What the file no longer offers to others."""
    new = change.new_text or ""
    pattern = PY_TOP if change.path.endswith(".py") else EXPORT
    names = []
    for _, text in change.removed:
        if match := pattern.match(text):
            name = next(group for group in match.groups() if group)
            if change.path.endswith(".py"):
                here = re.search(
                    rf"^(?:async\s+def\s+|def\s+|class\s+)?{name}\b|"
                    rf"^\s*(?:from|import)\b.*\b{name}\b|^\s+{name},?$",
                    new,
                    re.M,
                )
            else:
                here = re.search(rf"\bexport\b[^;=]*\b{name}\b|\bexport\s+\*", new)
            if not here:
                names.append(name)
    return list(dict.fromkeys(names))


def _exports(change: FileChange, names: list[str], sources: list[tuple[str, str]]) -> list[Finding]:
    python = change.path.endswith(".py")
    users_of = _python_users if python else _script_users
    # Who imports this file names it, so the other files are read once and not for each name.
    stem = re.split(r"[/.]", _module(change.path) if python else _bare(change.path))[-1]
    sources = [item for item in sources if stem in item[1]]
    findings = []
    for name in names[:20]:
        users = users_of(change.path, name, sources=sources)
        if users:
            findings.append(
                _finding(
                    change,
                    f"`{name}` is gone from this file, but still imported in {_places(users)}.",
                    "Change those files too, or keep it.",
                )
            )
    return findings


def _scripts(change: FileChange, docs: list[tuple[str, str]]) -> list[Finding]:
    """Removed scripts of package.json that a document or the CI still runs."""
    old, new = (json_object(t).get("scripts") for t in (change.old_text, change.new_text))
    gone = set(old if isinstance(old, dict) else {}) - set(new if isinstance(new, dict) else {})
    if not gone:
        return []
    others = "\n".join(
        text for path, text in docs if path.endswith("package.json") and path != change.path
    )
    findings = []
    for name in sorted(gone):
        if re.search(rf'"{re.escape(name)}"\s*:', others):
            continue  # another package has a script with this name
        runs = re.compile(
            rf"\b(?:npm run|pnpm(?: run)?|yarn(?: run)?|bun run)\s+{re.escape(name)}(?![\w:-])"
        )
        if users := [path for path, text in docs if runs.search(text)]:
            findings.append(
                _finding(
                    change,
                    f"The script `{name}` is gone, but still named in {_places(users)}.",
                    "Change those files too, or keep the script.",
                )
            )
    return findings


def _gone_variables(code: Iterable[FileChange]) -> dict[str, FileChange]:
    """The variables in the removed lines, each with the first file that read it."""
    first: dict[str, FileChange] = {}
    for change in code:
        for _, text in change.removed:
            for name in (n for pattern in ENV_READS for n in pattern.findall(text)):
                first.setdefault(name, change)
    return first


def _env(first: dict[str, FileChange], known: Facts, texts: list[tuple[str, str]]) -> list[Finding]:
    """Variables that no code reads any more, but that people are still told to set."""
    named = re.compile(rf"\b(?:{'|'.join(map(re.escape, first))})\b")
    in_use = {name for _, text in texts for name in named.findall(text)}
    findings = []
    told = [
        p for p in known.files if (ENV_EXAMPLE.search(p) or DOCS.search(p)) and not PAST.search(p)
    ]
    found = list(known.texts(told[:MOST_FILES]))
    for name in sorted(set(first) - in_use):
        if users := [path for path, text in found if re.search(rf"\b{name}\b", text)]:
            findings.append(
                _finding(
                    first[name],
                    f"No code reads {name} any more, but it is still named in {_places(users)}.",
                    "Remove it there too.",
                )
            )
    return findings


def detect(ctx: DiffContext) -> list[Finding]:
    code = [c for c in ctx.written if c.path.endswith((*JS, ".py")) and not is_test(c.path)]
    deleted = [
        c
        for c in ctx.written
        if c.status == "D" and (c.path.endswith((*JS, ".py")) or ASSET.search(c.path))
    ]
    names = [(c, gone) for c in code if c.status == "M" and (gone := _gone_names(c))]
    manifests = [
        c
        for c in ctx.written
        if c.name == "package.json" and c.status == "M" and '"scripts"' in (c.old_text or "")
    ]
    env = _gone_variables(code)
    if not (deleted or names or manifests or env):
        return []
    known = facts(ctx)
    texts: list[tuple[str, str]] = []
    if deleted or names or env:
        texts = list(known.texts([p for p in known.files if p.endswith((*JS, ".py"))][:MOST_FILES]))
    scripts = [item for item in texts if not item[0].endswith(".py")]
    python = [item for item in texts if item[0].endswith(".py")]
    findings: list[Finding] = []
    for change in deleted[:200]:
        findings += _deleted(known, change, scripts, python)
    for change, gone in names:
        findings += _exports(change, gone, python if change.path.endswith(".py") else scripts)
    if manifests:
        docs = [p for p in known.files if DOCS.search(p) and not PAST.search(p)]
        found = list(known.texts(docs[:MOST_FILES]))
        for change in manifests:
            findings += _scripts(change, found)
    if env:
        findings += _env(env, known, texts)
    return findings
