"""Find the architecture a project already follows, for each platform, and how consistently.

Each analyzer counts units (a route, a component, a slice, an app) and labels each one
with the profile it follows. The report then says whether the project is clean (one
pattern in 80% of the units or more), mixed, on a pattern that has no profile, new, or
unclear. Nothing runs: it only reads source files.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from ..sources import Sources, plural, short_list
from . import profiles

CLEAN, MIXED, OTHER, NEW, UNCLEAR = "clean", "mixed", "other", "new", "unclear"
CONSISTENT = 80  # percent of the units on one pattern
SMALL_PROJECT = 30  # source files: fewer than this and no units means a new project
BIG_FILE_LINES = 1000


@dataclass
class Report:
    platform: str
    unit: str  # what was counted, in plural: "routes", "components"
    counts: dict[str, int] = field(default_factory=dict)  # profile id -> units
    others: dict[str, int] = field(default_factory=dict)  # a pattern with no profile -> units
    examples: dict[str, list[str]] = field(default_factory=dict)  # pattern -> file names
    notes: list[str] = field(default_factory=list)
    files: int = 0  # source files read
    evidence: str = ""  # when one fact decides it: why

    def add(self, key: str, file_name: str, *, profile: bool = True, count: int = 1) -> None:
        table = self.counts if profile else self.others
        table[key] = table.get(key, 0) + count
        names = self.examples.setdefault(key, [])
        if file_name not in names and len(names) < 3:
            names.append(file_name)

    @property
    def total(self) -> int:
        return sum(self.counts.values()) + sum(self.others.values())

    def _merged(self) -> dict[str, int]:
        return {k: v for k, v in {**self.counts, **self.others}.items() if v}

    @property
    def dominant(self) -> str | None:
        merged = self._merged()
        if not merged:
            return None
        order = {p.id: p.order for p in profiles.for_platform(self.platform)}
        return max(merged, key=lambda key: (merged[key], -order.get(key, 99)))

    @property
    def consistency(self) -> int:
        dominant = self.dominant
        if dominant is None:
            return 0
        return round(100 * self._merged()[dominant] / self.total)

    @property
    def status(self) -> str:
        if not self.total:
            return NEW if self.files < SMALL_PROJECT else UNCLEAR
        consistent = self.consistency >= CONSISTENT
        if self.dominant in self.counts:
            return CLEAN if consistent else MIXED
        return OTHER if consistent else MIXED

    def label(self, key: str) -> str:
        profile = profiles.get(self.platform, key)
        return profile.name if profile else key

    def ranked(self) -> list[str]:
        """Patterns found, most used first."""
        merged = self._merged()
        dominant = self.dominant
        rest = sorted((k for k in merged if k != dominant), key=lambda k: -merged[k])
        return ([dominant] if dominant else []) + rest

    def found(self) -> str:
        """One line for people: what the scan found."""
        if self.evidence and self.dominant:
            return f"{self.label(self.dominant)} ({self.evidence})"
        if not self.total:
            return f"no {self.unit} found in {self.files} source files"
        merged = self._merged()
        first, *rest = self.ranked()
        parts = [
            f"{self.label(first)} in {merged[first]} of {self.total} {self.unit} "
            f"({self.consistency}%)"
        ]
        parts += [f"{self.label(key)} in {merged[key]}" for key in rest]
        return "; ".join(parts)


def _big_files(report: Report, files: list) -> None:
    big = sorted(((f.lines, f.name) for f in files if f.lines > BIG_FILE_LINES), reverse=True)
    if big:
        listed = short_list([f"{name} ({lines:,} lines)" for lines, name in big])
        report.notes.append(f"{plural(len(big), 'file')} over {BIG_FILE_LINES:,} lines: {listed}.")


# ---- JavaScript frameworks -------------------------------------------------------------

JS = (".ts", ".tsx", ".js", ".jsx")
EFFECT_FETCH = re.compile(
    r"\buse(?:Layout)?Effect\s*\((?:(?!\buseEffect\b).){0,400}?\bfetch\s*\(", re.S
)
NEXT_ROUTE = re.compile(r"(?:^|/)app/(?:.+/)?(?:page|route)\.[jt]sx?$")
NEXT_PAGE = re.compile(r"(?:^|/)pages/.+\.[jt]sx?$")
USE_CLIENT = re.compile(r"^\s*['\"]use client['\"]", re.M)


def _tests_note(report: Report, sources: Sources, *suffixes: str) -> None:
    if report.total:
        report.notes.append(f"Tests: {plural(len(sources.tests(*suffixes)), 'test file')}.")


def next_js(root: Path, sources: Sources | None = None) -> Report:
    sources = sources or Sources(root)
    main = sources.main(*JS)
    report = Report("next", "routes", files=len(main))
    client_pages = []
    for f in main:
        if NEXT_ROUTE.search(f.rel):
            report.add("app-router", f.rel)
            if USE_CLIENT.search(f.text[:600]):
                client_pages.append(f.rel)
        elif NEXT_PAGE.search(f.rel) and not f.name.startswith("_"):
            report.add("pages-router", f.rel)
    if client_pages:
        report.notes.append(
            f"'use client' on a whole page in {plural(len(client_pages), 'route')} "
            f"({short_list(client_pages)}). New pages stay on the server."
        )
    _big_files(report, main)
    _tests_note(report, sources, *JS)
    return report


REDUX = re.compile(r"\bcreateSlice\s*\(|\bcreateApi\s*\(")
QUERY = re.compile(
    r"\buse(?:Suspense)?(?:Infinite)?Query\s*\(|\buseMutation\s*\(|\bqueryOptions\s*\(|"
    r"\buseSWR\w*\s*\(|\buseLoaderData\s*[<(]"
)
MOBX = re.compile(r"\bmake(?:Auto)?Observable\s*\(")
ZUSTAND = re.compile(r"from\s+['\"]zustand(?:/[\w-]+)?['\"]")
JOTAI = re.compile(r"from\s+['\"]jotai['\"]")


def react(root: Path, sources: Sources | None = None) -> Report:
    sources = sources or Sources(root)
    main = sources.main(*JS)
    report = Report("react", "state units", files=len(main))
    effects, stores = [], []
    for f in main:
        if hits := len(REDUX.findall(f.text)):
            report.add("redux-toolkit", f.name, count=hits)
        if QUERY.search(f.text):
            report.add("feature-query", f.name)
        if hits := len(MOBX.findall(f.text)):
            report.add("MobX", f.name, profile=False, count=hits)
        if ZUSTAND.search(f.text) or JOTAI.search(f.text):
            stores.append(f.name)
        if EFFECT_FETCH.search(f.text):
            effects.append(f.name)
    if stores:
        report.notes.append(f"Local stores in {plural(len(stores), 'file')}: {short_list(stores)}.")
    if effects:
        report.notes.append(
            f"Fetching inside useEffect in {plural(len(effects), 'file')} ({short_list(effects)}). "
            "Keep it there; new code uses the data library."
        )
    if any("/features/" in f"/{f.rel}" for f in main):
        report.notes.append("Code is grouped in feature folders.")
    _big_files(report, main)
    _tests_note(report, sources, *JS)
    return report


SCRIPT_SETUP = re.compile(r"<script[^>]*\bsetup\b")
OPTIONS_API = re.compile(
    r"export default (?:defineComponent\(\s*)?\{(?:(?!\bsetup\s*\().)*?"
    r"\b(?:data\s*\(|methods\s*:|computed\s*:)",
    re.S,
)


def vue(root: Path, sources: Sources | None = None) -> Report:
    sources = sources or Sources(root)
    components = sources.main(".vue")
    report = Report("vue", "components", files=len(components))
    for f in components:
        if SCRIPT_SETUP.search(f.text):
            report.add("composition-pinia", f.name)
        elif OPTIONS_API.search(f.text):
            report.add("options-api", f.name)
    scripts = sources.main(".ts", ".js")
    if stores := [f.name for f in scripts if "defineStore(" in f.text]:
        report.notes.append(f"Pinia stores: {short_list(stores)}.")
    elif any("createStore(" in f.text and "vuex" in f.text for f in scripts):
        report.notes.append("Shared state is in Vuex. Keep it there unless the task moves it.")
    _big_files(report, components)
    _tests_note(report, sources, ".ts", ".js")
    return report


RUNES = re.compile(r"\$(?:state|derived|props|effect|bindable)\b")
LEGACY_SVELTE = re.compile(r"^\s*export let \w+|^\s*\$:\s", re.M)


def svelte(root: Path, sources: Sources | None = None) -> Report:
    sources = sources or Sources(root)
    components = sources.main(".svelte")
    report = Report("svelte", "components with state", files=len(components))
    for f in components:
        if RUNES.search(f.text):
            report.add("runes-load", f.rel)
        elif LEGACY_SVELTE.search(f.text):
            report.add("Svelte 4 syntax", f.rel, profile=False)
    _big_files(report, components)
    _tests_note(report, sources, ".ts", ".js")
    return report


NGRX = re.compile(r"\bcreateReducer\s*\(|\bcreateEffect\s*\(|\bsignalStore\s*\(")
NG_COMPONENT = re.compile(r"@Component\s*\(")
NG_SIGNALS = re.compile(r"\b(?:signal|computed|input|output|toSignal|inject)(?:\.required)?\s*[<(]")


def angular(root: Path, sources: Sources | None = None) -> Report:
    sources = sources or Sources(root)
    main = sources.main(".ts")
    report = Report("angular", "state units", files=len(main))
    modules = []
    for f in main:
        if NGRX.search(f.text):
            report.add("ngrx", f.name)
        elif NG_COMPONENT.search(f.text):
            if NG_SIGNALS.search(f.text):
                report.add("standalone-signals", f.name)
            else:
                report.add("classic components", f.name, profile=False)
        if "@NgModule(" in f.text:
            modules.append(f.name)
    if modules:
        report.notes.append(f"NgModules: {short_list(modules)}. Declare new code as they do.")
    _big_files(report, main)
    _tests_note(report, sources, ".ts")
    return report


# ---- servers ---------------------------------------------------------------------------

NEST = re.compile(r"@(?:Module|Controller|Injectable)\s*\(")
ROUTE = re.compile(
    r"\b(?:app|router|server|fastify|api|route)\.(?:get|post|put|patch|delete|route)\s*(?:<[^>]*>)?\("
)
QUERY_IN_ROUTE = re.compile(
    r"\bprisma\.\w+\.|\bdb\.(?:select|insert|update|delete|query)\b|\bpool\.query\s*\(|\bknex\s*\("
)


def node(root: Path, sources: Sources | None = None) -> Report:
    sources = sources or Sources(root)
    main = sources.main(".ts", ".js", ".mjs", ".cjs")
    report = Report("node", "server units", files=len(main))
    direct = []
    for f in main:
        if NEST.search(f.text):
            report.add("nestjs", f.name)
        elif ROUTE.search(f.text):
            if QUERY_IN_ROUTE.search(f.text):
                direct.append(f.name)
                report.add("queries in routes", f.name, profile=False)
            else:
                report.add("layered", f.name)
    if direct:
        report.notes.append(
            f"Database queries inside {plural(len(direct), 'route file')}: {short_list(direct)}."
        )
    _big_files(report, main)
    _tests_note(report, sources, ".ts", ".js")
    return report


def python(root: Path, sources: Sources | None = None) -> Report:
    sources = sources or Sources(root)
    main = sources.main(".py")
    report = Report("python", "apps", files=len(main))
    folders = {f.rel.rsplit("/", 1)[0] for f in main if f.name == "models.py" and "/" in f.rel}
    django = {f.rel.rsplit("/", 1)[0] for f in main if f.name == "apps.py" and "/" in f.rel}
    django |= {folder for folder in folders if any(f.name == "manage.py" for f in main)}
    with_services = {
        folder
        for folder in django
        for f in main
        if f.rel in (f"{folder}/services.py", f"{folder}/selectors.py")
        or f.rel.startswith((f"{folder}/services/", f"{folder}/selectors/"))
    }
    for folder in sorted(django):
        key = "django-services" if folder in with_services else "django-apps"
        report.add(key, folder)
    if not django:
        report.unit = "route files"
        for f in main:
            if re.search(r"\bAPIRouter\s*\(|\bBlueprint\s*\(|\bFastAPI\s*\(|\bFlask\s*\(", f.text):
                report.add("api-layers", f.rel)
    _big_files(report, main)
    _tests_note(report, sources, ".py")
    return report


def web(root: Path, sources: Sources | None = None) -> Report:
    sources = sources or Sources(root)
    pages = sources.main(".astro", ".html")
    scripts = sources.main(*JS)
    report = Report("web", "pages", files=len(pages) + len(scripts))
    for f in pages:
        report.add("html-first", f.rel)
    _big_files(report, scripts)
    return report


ANALYZERS: dict[str, Callable[[Path, Sources | None], Report]] = {
    "next": next_js,
    "react": react,
    "vue": vue,
    "svelte": svelte,
    "angular": angular,
    "node": node,
    "python": python,
    "web": web,
}


def analyze(root: Path, platforms: list[str], sources: Sources | None = None) -> dict[str, Report]:
    sources = sources or Sources(root)
    return {p: ANALYZERS[p](root, sources) for p in platforms if p in ANALYZERS}
