"""Which JavaScript and TypeScript files a change reaches: the changed files and every
file that imports them, directly or through others. Type errors in those files are the
change's; errors elsewhere were there before.

Imports are read with a regular expression, from relative paths, each package's tsconfig
`paths` aliases (`@/components/Button`), the aliases frameworks set up by themselves
(`$lib`, `~/`) and the names of the workspace's own packages. Packages from node_modules
are not followed.
"""

from __future__ import annotations

import posixpath
import re
from collections import deque
from pathlib import Path

from ..detect import source_files
from .project import JsPackage, JsProject, read_json

SCRIPTS = (".tsx", ".ts", ".jsx", ".js", ".mjs", ".cjs", ".mts", ".cts")
COMPONENTS = (".vue", ".svelte", ".astro")
SUFFIXES = (*SCRIPTS, *COMPONENTS)
PLATFORMS = ("ios", "android", "native", "web")  # React Native: Button.ios.tsx
PLATFORM_FILE = re.compile(rf"\.(?:{'|'.join(PLATFORMS)})\.\w+$")
IMPORT = re.compile(
    r"""(?:\bfrom\s*|\bimport\s*\(?\s*|\brequire\s*\(\s*|\b(?:jest|vi)\.mock\(\s*)"""
    r"""['"]([^'"\n]+)['"]"""
)
MAX_READ = 256 * 1024
Aliases = list[tuple[str, list[str]]]


def _tsconfig_options(folder: Path, name: str = "tsconfig.json", depth: int = 0) -> Aliases:
    """`paths` of a tsconfig, or of the ones it extends or references (Vite's template
    keeps them in tsconfig.app.json)."""
    data = read_json(folder / name)
    if data is None or depth > 3:
        return []
    options = data.get("compilerOptions")
    if isinstance(options, dict) and isinstance(options.get("paths"), dict):
        base = posixpath.join(posixpath.dirname(name), str(options.get("baseUrl") or "."))
        return [
            (str(pattern), [posixpath.normpath(posixpath.join(base, str(t))) for t in targets])
            for pattern, targets in options["paths"].items()
            if isinstance(targets, list)
        ]
    linked = data.get("extends")
    names = [linked] if isinstance(linked, str) else list(linked or [])
    names += [r.get("path") for r in data.get("references") or [] if isinstance(r, dict)]
    for other in names:
        if isinstance(other, str) and other.startswith("."):
            target = posixpath.normpath(posixpath.join(posixpath.dirname(name), other))
            if not target.endswith(".json"):
                target += ".json" if (folder / f"{target}.json").is_file() else "/tsconfig.json"
            if found := _tsconfig_options(folder, target, depth + 1):
                return found
    return []


def aliases(package: JsPackage) -> Aliases:
    """("@/*", ["src/*"]) pairs, folders from the package."""
    found = _tsconfig_options(package.dir)
    known = {pattern for pattern, _ in found}
    defaults: Aliases = []
    if "@sveltejs/kit" in package.deps:
        defaults = [("$lib/*", ["src/lib/*"]), ("$lib", ["src/lib/index"])]
    elif "nuxt" in package.deps:
        defaults = [("~/*", ["app/*", "*"]), ("@/*", ["app/*", "*"])]
    elif "vite" in package.deps:
        defaults = [("@/*", ["src/*"]), ("~/*", ["app/*", "src/*"])]
    return found + [pair for pair in defaults if pair[0] not in known]


class ImportGraph:
    def __init__(self, project: JsProject, files: list[str] | None = None) -> None:
        self.root = project.root
        self.project = project
        if files is None:
            files = [p.relative_to(self.root).as_posix() for p in source_files(self.root, SUFFIXES)]
        self.files = set(files)
        self._platforms = any(PLATFORM_FILE.search(path) for path in self.files)
        self._aliases = {package.rel: aliases(package) for package in project.packages}
        self.users: dict[str, set[str]] = {}
        for path in sorted(self.files):
            for target in self.imports(path):
                self.users.setdefault(target, set()).add(path)

    def _text(self, path: str) -> str:
        try:
            with open(self.root / path, encoding="utf-8", errors="replace") as handle:
                return handle.read(MAX_READ)
        except OSError:
            return ""

    def _candidates(self, base: str) -> list[str]:
        """The files an import of `base` may mean: ./Button is also Button.ios.tsx."""
        found = self._plain_candidates(base)
        if self._platforms:
            base = posixpath.normpath(base)
            found += [
                name
                for target in (base, f"{base}/index")
                for platform in PLATFORMS
                for suffix in SUFFIXES
                if (name := f"{target}.{platform}{suffix}") in self.files
            ]
        return found

    def _plain_candidates(self, base: str) -> list[str]:
        base = posixpath.normpath(base)
        if base in self.files:
            return [base]
        for target in (base, f"{base}/index"):
            for suffix in SUFFIXES:
                if f"{target}{suffix}" in self.files:
                    return [f"{target}{suffix}"]
        stem, ext = posixpath.splitext(base)
        if ext in (".js", ".jsx", ".mjs", ".cjs"):  # TypeScript's "./x.js" means x.ts
            return self._candidates(stem)
        return []

    def _package_entry(self, spec: str) -> list[str]:
        """An import of another package of the workspace: `@acme/ui` or `@acme/ui/button`."""
        parts = spec.split("/")
        size = 2 if spec.startswith("@") else 1
        package = self.project.by_name.get("/".join(parts[:size]))
        if package is None:
            return []
        rest = "/".join(parts[size:])
        if rest:
            tries = [rest, f"src/{rest}"]
        else:
            tries = [str(package.package.get(k)) for k in ("source", "types", "module", "main")]
            tries += ["src/index", "index", "src/main"]
        for item in tries:
            if found := self._candidates(package.path(item)):
                return found
        return []

    def resolve(self, source: str, spec: str) -> list[str]:
        if spec.startswith("."):
            return self._candidates(posixpath.join(posixpath.dirname(source), spec))
        package = self.project.package_for(source)
        if package is None:
            return []
        for pattern, targets in self._aliases.get(package.rel, []):
            if pattern.endswith("*") and spec.startswith(pattern[:-1]):
                rest = spec[len(pattern) - 1 :]
                for target in targets:
                    if found := self._candidates(package.path(target.replace("*", rest, 1))):
                        return found
            elif spec == pattern:
                for target in targets:
                    if found := self._candidates(package.path(target)):
                        return found
        return self._package_entry(spec)

    def imports(self, path: str) -> set[str]:
        found: set[str] = set()
        for match in IMPORT.finditer(self._text(path)):
            found.update(self.resolve(path, match.group(1)))
        found.discard(path)
        return found

    def reached(self, changed: set[str]) -> set[str]:
        seen = {path for path in changed if path.endswith(SUFFIXES)}
        queue = deque(seen)
        while queue:
            for user in self.users.get(queue.popleft(), ()):
                if user not in seen:
                    seen.add(user)
                    queue.append(user)
        return seen
