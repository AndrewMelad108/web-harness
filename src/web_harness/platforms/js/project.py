"""The JavaScript and TypeScript side of a web project: its packages (one, or a
workspace of many), the package manager, the framework, and the tools it has set up.
Tools are found in node_modules, never downloaded. Read from files only: nothing here
runs Node."""

from __future__ import annotations

import json
import os
import re
import shutil
from collections.abc import Iterable
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Any

LOCKS = (
    ("pnpm-lock.yaml", "pnpm"),
    ("yarn.lock", "yarn"),
    ("bun.lock", "bun"),
    ("bun.lockb", "bun"),
    ("package-lock.json", "npm"),
    ("npm-shrinkwrap.json", "npm"),
)
LOCK_NAMES = tuple(lock for lock, _ in LOCKS)
INSTALL = {"npm": "npm ci", "yarn": "yarn install", "pnpm": "pnpm install", "bun": "bun install"}
ADD = {"npm": "npm install", "yarn": "yarn add", "pnpm": "pnpm add", "bun": "bun add"}
TSCONFIG = "tsconfig.json"
_JS_ENDINGS = ("js", "mjs", "cjs", "ts", "mts", "cts")


def _configs(stem: str, *extra: str) -> tuple[str, ...]:
    return (*(f"{stem}.{ending}" for ending in _JS_ENDINGS), *extra)


ESLINT_CONFIGS = _configs(
    "eslint.config",
    ".eslintrc",
    ".eslintrc.js",
    ".eslintrc.cjs",
    ".eslintrc.json",
    ".eslintrc.yml",
    ".eslintrc.yaml",
)
BIOME_CONFIGS = ("biome.json", "biome.jsonc", ".biome.json", ".biome.jsonc")
_RC = ("", ".json", ".json5", ".yml", ".yaml", ".toml", *(f".{e}" for e in _JS_ENDINGS))
PRETTIER_CONFIGS = _configs("prettier.config", *(f".prettierrc{end}" for end in _RC))
STYLELINT_CONFIGS = _configs(
    "stylelint.config", *(f".stylelintrc{end}" for end in _RC if end not in (".toml", ".json5"))
)
JEST_CONFIGS = _configs("jest.config", "jest.config.json")
VITEST_CONFIGS = _configs("vitest.config", *_configs("vitest.workspace", "vitest.workspace.json"))
VITE_CONFIGS = _configs("vite.config")
BUILD_CONFIGS = (
    *VITE_CONFIGS,
    *_configs("next.config"),
    *_configs("nuxt.config"),
    *_configs("astro.config"),
    *_configs("svelte.config"),
    *_configs("react-router.config"),
    *_configs("remix.config"),
    *_configs("webpack.config"),
    *_configs("rollup.config"),
    *_configs("postcss.config"),
    *_configs("tailwind.config"),
    *_configs("babel.config", "babel.config.json", ".babelrc"),
    "angular.json",
    "nest-cli.json",
    ".browserslistrc",
)
PLAYWRIGHT_CONFIGS = _configs("playwright.config")
CYPRESS_CONFIGS = _configs("cypress.config")

# The framework a package is built with, the first match wins: (dependency, label, platform).
FRAMEWORKS = (
    ("next", "Next.js", "next"),
    ("nuxt", "Nuxt", "vue"),
    ("@sveltejs/kit", "SvelteKit", "svelte"),
    ("astro", "Astro", "web"),
    ("@angular/core", "Angular", "angular"),
    ("@react-router/dev", "React Router", "react"),
    ("@remix-run/react", "Remix", "react"),
    ("@tanstack/react-start", "TanStack Start", "react"),
    ("gatsby", "Gatsby", "react"),
    ("svelte", "Svelte", "svelte"),
    ("vue", "Vue", "vue"),
    ("@solidjs/start", "SolidStart", "web"),
    ("solid-js", "Solid", "web"),
    ("@nestjs/core", "NestJS", "node"),
    ("expo", "Expo", ""),  # checked like a library: no browser opens it, no build runs
    ("react-native", "React Native", ""),
    ("react-dom", "React", "react"),
    ("preact", "Preact", "react"),
    ("lit", "Lit", "web"),
    ("fastify", "Fastify", "node"),
    ("express", "Express", "node"),
    ("hono", "Hono", "node"),
    ("koa", "Koa", "node"),
    ("@hapi/hapi", "hapi", "node"),
    ("alpinejs", "Alpine.js", "web"),
    ("htmx.org", "htmx", "web"),
    ("vite", "Vite", "web"),
)
WEB_BUNDLERS = ("vite", "webpack", "react-scripts", "parcel", "@rspack/core", "@rsbuild/core")
NATIVE = ("Expo", "React Native")  # the labels above of apps that run on a phone
# Mobile frameworks: a different harness's job, so they are named and left alone.
MOBILE = ("@capacitor/core", "@ionic/core")

# en, ar, en-US, pt_BR, zh-Hant-TW
LOCALE = re.compile(r"^[a-z]{2}(?:[-_](?:[A-Za-z]{2}|[A-Z][a-z]{3}|\d{3}))*$")
NOT_LOCALES = {"app", "tsconfig", "package", "babel", "ng", "ci", "db", "ui", "js", "ts", "id"}
MAX_PACKAGES = 60
MAX_DEPTH = 4


def read_json(path: Path) -> dict[str, Any] | None:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
        try:
            data = json.loads(text)
        except ValueError:
            data = json.loads(strip_comments(text))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def strip_comments(text: str) -> str:
    """tsconfig.json and .jsonc files allow comments and trailing commas."""
    out, i, quoted = [], 0, False
    while i < len(text):
        ch = text[i]
        if quoted:
            out.append(ch)
            if ch == "\\" and i + 1 < len(text):
                out.append(text[i + 1])
                i += 1
            elif ch == '"':
                quoted = False
        elif ch == '"':
            quoted = True
            out.append(ch)
        elif text.startswith("//", i):
            while i < len(text) and text[i] != "\n":
                i += 1
            continue
        elif text.startswith("/*", i):
            end = text.find("*/", i + 2)
            i = len(text) if end < 0 else end + 2
            continue
        else:
            out.append(ch)
        i += 1
    return re.sub(r",(\s*[}\]])", r"\1", "".join(out))


def has_any(folder: Path, names: Iterable[str]) -> bool:
    return any((folder / name).is_file() for name in names)


@dataclass
class JsPackage:
    """One package.json and what it uses. In a workspace, configuration files are also
    looked up in the folders above it, as the tools themselves do."""

    root: Path  # the project's root
    rel: str  # the package's folder from the root, "" for the root itself
    package: dict[str, Any]

    @cached_property
    def dir(self) -> Path:
        return self.root / self.rel if self.rel else self.root

    @property
    def name(self) -> str:
        return str(self.package.get("name") or self.rel or self.root.name)

    def path(self, name: str) -> str:
        """A file of this package, as a path from the project's root."""
        return f"{self.rel}/{name}" if self.rel else name

    def owns(self, path: str) -> bool:
        return not self.rel or path == self.rel or path.startswith(self.rel + "/")

    @cached_property
    def deps(self) -> dict[str, str]:
        found: dict[str, str] = {}
        for key in ("dependencies", "devDependencies", "peerDependencies"):
            section = self.package.get(key)
            if isinstance(section, dict):
                found.update({str(k): str(v) for k, v in section.items()})
        return found

    @property
    def scripts(self) -> dict[str, str]:
        scripts = self.package.get("scripts")
        if not isinstance(scripts, dict):
            return {}
        return {str(k): str(v) for k, v in scripts.items()}

    @cached_property
    def framework(self) -> tuple[str, str]:
        """(label, platform) of the framework, ("", "") for a plain package."""
        for dependency, label, platform in FRAMEWORKS:
            if dependency in self.deps and (label != "React Native" or self._on_a_phone):
                return label, platform
        return "", ""

    @property
    def native(self) -> bool:
        return self.framework[0] in NATIVE

    @property
    def _on_a_phone(self) -> bool:
        """Whether react-native means a phone app: not in a web app that uses its components
        through react-native-web, and not when it is only an optional peer."""
        if "react-dom" in self.deps and any(name in self.deps for name in WEB_BUNDLERS):
            return False
        meta = (self.package.get("peerDependenciesMeta") or {}).get("react-native") or {}
        own = {**(self.package.get("dependencies") or {})}
        own.update(self.package.get("devDependencies") or {})
        return "react-native" in own or not meta.get("optional")

    @property
    def mobile(self) -> bool:
        return any(name in self.deps for name in MOBILE)

    def config_dir(self, names: Iterable[str], key: str = "") -> Path | None:
        """The nearest folder, from the package up to the project's root, with one of
        these files (or with `key` in its package.json)."""
        names = tuple(names)
        folder = self.dir
        while True:
            if has_any(folder, names):
                return folder
            if key:
                data = self.package if folder == self.dir else read_json(folder / "package.json")
                if data and key in data:
                    return folder
            if folder == self.root or folder.parent == folder:
                return None
            folder = folder.parent

    @cached_property
    def eslint(self) -> Path | None:
        return self.config_dir(ESLINT_CONFIGS, "eslintConfig")

    @cached_property
    def biome(self) -> Path | None:
        return self.config_dir(BIOME_CONFIGS)

    @cached_property
    def prettier(self) -> Path | None:
        return self.config_dir(PRETTIER_CONFIGS, "prettier")

    @cached_property
    def stylelint(self) -> Path | None:
        return self.config_dir(STYLELINT_CONFIGS, "stylelint")

    @property
    def typescript(self) -> bool:
        return (self.dir / TSCONFIG).is_file()

    @cached_property
    def test_runner(self) -> str:
        """jest, vitest, angular, script (the package's own test script) or ""."""
        test = self.scripts.get("test", "")
        if has_any(self.dir, VITEST_CONFIGS) or re.search(r"\bvitest\b", test):
            return "vitest"
        if (
            has_any(self.dir, JEST_CONFIGS)
            or "jest" in self.package
            or re.search(r"\bjest\b", test)
        ):
            return "jest"
        if (self.dir / "angular.json").is_file() and re.search(r"\bng test\b", test):
            return "angular"
        if "vitest" in self.deps and has_any(self.dir, VITE_CONFIGS):
            return "vitest"
        return "script" if _runnable_test(test) else ""

    @cached_property
    def e2e(self) -> str:
        """playwright, cypress or ""."""
        if has_any(self.dir, PLAYWRIGHT_CONFIGS):
            return "playwright"
        return "cypress" if has_any(self.dir, CYPRESS_CONFIGS) else ""


def _runnable_test(script: str) -> bool:
    """A test script that ends by itself and needs no browser suite or workspace runner."""
    if not script or "no test specified" in script:
        return False
    return not re.search(
        r"--watch\b(?!=false)|\b(?:playwright|cypress|turbo|lerna|nx|storybook)\b|"
        r"--workspaces\b|--filter\b|(?:pnpm|yarn)\s+-r\b|\be2e\b",
        script,
    )


@dataclass
class JsProject:
    root: Path
    packages: list[JsPackage]  # the root package first when there is one
    manager: str  # npm, yarn, pnpm or bun
    pnp: bool  # Yarn Plug'n'Play: no node_modules folder
    skipped_mobile: list[str] = field(default_factory=list)

    @property
    def workspace(self) -> bool:
        return len(self.packages) > 1

    def package_for(self, path: str) -> JsPackage | None:
        owners = [p for p in self.packages if p.owns(path)]
        return max(owners, key=lambda p: len(p.rel)) if owners else None

    @cached_property
    def by_name(self) -> dict[str, JsPackage]:
        return {str(p.package["name"]): p for p in self.packages if p.package.get("name")}

    def dependents(self, package: JsPackage) -> list[JsPackage]:
        """The packages of the workspace that use this one, directly or through others."""
        found: list[JsPackage] = []
        queue = [package]
        while queue:
            name = str(queue.pop(0).package.get("name") or "")
            for other in self.packages:
                if name and name in other.deps and other not in found and other is not package:
                    found.append(other)
                    queue.append(other)
        return found


def _ignored_dirs() -> set[str]:
    from ..detect import SKIP_DIRS

    return SKIP_DIRS


def _manifests(root: Path) -> list[Path]:
    """package.json files from the root down, never inside dependencies or build output."""
    skip = _ignored_dirs() | {"fixtures", "__fixtures__", "templates", "examples"}
    found: list[Path] = []
    start = len(str(root).rstrip(os.sep))
    for folder, dirs, files in os.walk(root):
        depth = folder[start:].rstrip(os.sep).count(os.sep)
        dirs[:] = (
            sorted(d for d in dirs if d not in skip and not d.startswith("."))
            if depth < MAX_DEPTH
            else []
        )
        if "package.json" in files:
            found.append(Path(folder) / "package.json")
            if len(found) >= MAX_PACKAGES:
                break
    return found


def load(root: Path) -> JsProject | None:
    """The project's packages, or None when it has no JavaScript package."""
    packages: list[JsPackage] = []
    mobile: list[str] = []
    for manifest in _manifests(root):
        data = read_json(manifest)
        if data is None:
            continue
        rel = manifest.parent.relative_to(root).as_posix()
        rel = "" if rel == "." else rel
        parts = ("name", "dependencies", "devDependencies", "scripts")
        if rel and not any(data.get(key) for key in parts):
            continue  # a stray {"type": "module"}
        package = JsPackage(root, rel, data)
        if package.mobile:
            mobile.append(rel or ".")
            continue
        packages.append(package)
    if not packages:
        return None
    packages.sort(key=lambda p: (p.rel.count("/") + bool(p.rel), p.rel))
    # The web app's lock file counts before a phone app's.
    lock_dirs = [root, *(p.dir for p in sorted(packages, key=lambda p: p.native) if p.rel)]
    manager = next(
        (name for folder in lock_dirs for lock, name in LOCKS if (folder / lock).is_file()), ""
    )
    wanted = str((read_json(root / "package.json") or {}).get("packageManager", ""))
    if not manager and "@" in wanted:
        manager = wanted.split("@", 1)[0]
    if manager not in INSTALL:
        manager = "npm"
    pnp = (root / ".pnp.cjs").is_file() and not (root / "node_modules").is_dir()
    return JsProject(root, packages, manager, pnp, mobile)


def _up(folder: Path) -> list[Path]:
    """This folder and the ones above it, to the repository's root."""
    found = []
    for parent in (folder, *folder.parents):
        found.append(parent)
        if (parent / ".git").exists():
            break
    return found


def node_modules(folder: Path) -> Path | None:
    """The nearest node_modules folder, the package's own or a workspace root's."""
    return next((p / "node_modules" for p in _up(folder) if (p / "node_modules").is_dir()), None)


def package_version(folder: Path, name: str) -> str | None:
    for parent in _up(folder):
        data = read_json(parent / "node_modules" / name / "package.json")
        if data and data.get("version"):
            return str(data["version"])
    return None


def tool(folder: Path, package: str, command: str | None = None) -> Path | None:
    """The JavaScript file of an installed tool's command, run as `node <file>`: the same
    on every OS, with no .cmd wrapper and no download."""
    for parent in _up(folder):
        manifest = parent / "node_modules" / package / "package.json"
        if not manifest.is_file():
            continue
        data = read_json(manifest) or {}
        bin_field = data.get("bin")
        if isinstance(bin_field, str):
            rel: Any = bin_field
        elif isinstance(bin_field, dict):
            rel = bin_field.get(command or package) or next(iter(bin_field.values()), None)
        else:
            return None
        path = manifest.parent / str(rel)
        return path if path.is_file() else None
    return None


def node() -> str | None:
    return shutil.which("node")


def wanted_node(root: Path) -> str | None:
    """The Node version the project asks for: .nvmrc, .node-version or engines.node."""
    for name in (".nvmrc", ".node-version"):
        try:
            text = (root / name).read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if text:
            return text.splitlines()[0].strip().removeprefix("v")
    engines = (read_json(root / "package.json") or {}).get("engines")
    if isinstance(engines, dict) and engines.get("node"):
        return str(engines["node"])
    return None


def major(version: str) -> int | None:
    match = re.search(r"(\d+)", version)
    return int(match.group(1)) if match else None


def satisfies(have: str, wanted: str) -> bool | None:
    """Whether a Node version meets what the project asks for. Only the common forms
    (18, 20.11.1, >=18, ^20, 20.x, lts/*) are judged; None when unsure."""
    have_major = major(have)
    if have_major is None:
        return None
    wanted = wanted.strip()
    if wanted.startswith("lts") or wanted in ("node", "*", "latest", "stable"):
        return True
    if "||" in wanted:
        answers = [satisfies(have, part) for part in wanted.split("||")]
        return True if any(answers) else (None if None in answers else False)
    if match := re.fullmatch(r">=?\s*v?(\d+)(?:\.\d+)*(?:\s*<\s*v?(\d+).*)?", wanted):
        low, high = int(match.group(1)), match.group(2)
        return have_major >= low and (high is None or have_major < int(high))
    if match := re.fullmatch(r"[\^~]?v?(\d+)(?:\.(?:\d+|x|\*))*", wanted):
        return have_major == int(match.group(1))
    return None


# ---- translations ------------------------------------------------------------------------


def locale_of(path: str) -> str:
    """The locale a translation file is for, from its name (en.json, messages.en.json) or
    its folder (en/common.json); "" when it is not a translation file."""
    if not path.endswith(".json"):
        return ""
    parts = path.split("/")
    stem = parts[-1][: -len(".json")]
    last = stem.rsplit(".", 1)[-1]
    if last not in NOT_LOCALES and LOCALE.match(last):
        return last
    if len(parts) > 1 and LOCALE.match(parts[-2]) and parts[-2] not in NOT_LOCALES:
        return parts[-2]
    return ""


def is_english(locale: str) -> bool:
    return re.split(r"[-_]", locale)[0] == "en"


def translation_files(paths: list[str]) -> dict[str, list[str]]:
    """Translation files by group: files of the same group hold the same strings in
    different languages. A group needs two languages, one of them English."""
    groups: dict[str, dict[str, str]] = {}
    for path in paths:
        if "node_modules/" in path:
            continue
        locale = locale_of(path)
        if not locale:
            continue
        parts = path.split("/")
        if parts[-1].endswith(f"{locale}.json"):  # locales/en.json, messages.en.json
            key = "/".join([*parts[:-1], parts[-1][: -len(f"{locale}.json")] + "*.json"])
        else:  # locales/en/common.json
            key = "/".join([*parts[:-2], "*", parts[-1]])
        groups.setdefault(key, {})[locale] = path
    return {
        key: sorted(files.values())
        for key, files in groups.items()
        if len(files) > 1 and any(is_english(locale) for locale in files)
    }


def project_locales(root: Path) -> list[str]:
    """The languages the project has translation files for (JSON or gettext)."""
    from ..detect import source_files

    files = [p.relative_to(root).as_posix() for p in source_files(root, (".json", ".po"))]
    found = {locale_of(p) for group in translation_files(files).values() for p in group}
    found |= {m.group(1) for p in files if (m := re.search(r"([\w-]+)/LC_MESSAGES/", p))}
    return sorted(name for name in found if name)
