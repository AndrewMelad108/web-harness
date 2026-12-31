"""What the project already has, so a detector only asks for what the project does: no
"use the translations" in an app with one language, no right-to-left advice without a
right-to-left language."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from functools import cached_property

from .base import DiffContext

RTL_LANGUAGES = frozenset({"ar", "he", "fa", "ur", "ckb", "ps", "yi", "dv"})
I18N_PACKAGES = re.compile(
    r'"(?:i18next|react-i18next|next-i18next|next-intl|vue-i18n|@nuxtjs/i18n|react-intl|'
    r'@lingui/\w+|svelte-i18n|@angular/localize|@ngx-translate/core|@inlang/paraglide-js)"'
)
TOKEN_FILES = re.compile(
    r"(?:^|/)(?:tailwind\.config\.\w+|components\.json|tokens?(?:/|\.\w+$)|theme(?:/|\.\w+$)|"
    r"_?variables\.(?:scss|sass|less|css)$|design-system/)",
    re.M,
)
LOCALE_FILE = re.compile(
    r"/([\w-]+)/LC_MESSAGES/|(?:^|/)(?:locales?|i18n|lang|messages)/([\w-]+)\.\w+$", re.M
)
SKIPPED = ("node_modules/", "dist/", "build/", "vendor/", ".next/")


def _skipped(paths: list[str]) -> set[str]:
    """The paths in folders of tools. One search in all of them is much quicker than one in each."""
    listing = "\n".join(paths)
    found = set()
    for folder in SKIPPED:
        at = listing.find(folder)
        while at >= 0:
            end = listing.find("\n", at)
            end = len(listing) if end < 0 else end
            if at == 0 or listing[at - 1] in "/\n":
                found.add(listing[listing.rfind("\n", 0, at) + 1 : end])
                at = listing.find(folder, end)
            else:
                at = listing.find(folder, at + 1)
    return found


@dataclass
class Facts:
    ctx: DiffContext

    @cached_property
    def files(self) -> list[str]:
        """Every path of the project after the change."""
        gone = {c.path for c in self.ctx.changes if c.status == "D"}
        here = set(self.ctx.base_files) | {c.path for c in self.ctx.changes}
        paths = sorted(here - gone)
        skipped = _skipped(paths)
        return [p for p in paths if p not in skipped] if skipped else paths

    @cached_property
    def _by_name(self) -> dict[str, list[str]]:
        found: dict[str, list[str]] = {}
        for path in self.files:
            found.setdefault(path.rsplit("/", 1)[-1], []).append(path)
        return found

    def named(self, *names: str) -> list[str]:
        """The files with one of these names, in any folder."""
        return sorted(path for name in names for path in self._by_name.get(name, ()))

    def names_like(self, pattern: re.Pattern[str]) -> list[str]:
        """The files whose whole name has this form, in any folder."""
        return self.named(*(name for name in self._by_name if pattern.fullmatch(name)))

    @cached_property
    def _listing(self) -> str:
        """The paths as one text: one search in it is much quicker than one in each path."""
        return "\n".join(self.files)

    def text(self, path: str) -> str:
        for change in self.ctx.changes:
            if change.path == path:
                return change.new_text or ""
        return self.ctx.base_text(path) or ""

    def texts(self, paths: list[str]) -> Iterator[tuple[str, str]]:
        """The same for many files, read together."""
        changed = {c.path for c in self.ctx.changes}
        yield from ((p, self.text(p)) for p in paths if p in changed)
        same = [p for p in paths if p not in changed]
        yield from self.ctx.base_texts(same)

    @cached_property
    def manifests(self) -> str:
        """Every package.json, joined."""
        return "\n".join(text for _, text in self.texts(self.named("package.json")[:40]))

    @cached_property
    def locales(self) -> set[str]:
        """The languages the project has translations for."""
        from ..platforms.js.project import locale_of

        found = {locale_of(p) for p in self.files if p.endswith(".json")}
        found |= {one or other for one, other in LOCALE_FILE.findall(self._listing)}
        return {re.split(r"[-_]", name)[0].lower() for name in found if name}

    @cached_property
    def i18n(self) -> bool:
        return bool(I18N_PACKAGES.search(self.manifests)) or len(self.locales & _LANGUAGES) > 1

    @cached_property
    def rtl(self) -> bool:
        return bool(self.locales & RTL_LANGUAGES)

    @cached_property
    def tokens(self) -> bool:
        """The project keeps its colours in one place."""
        if '"tailwindcss"' in self.manifests:
            return True
        return bool(TOKEN_FILES.search(self._listing))


_LANGUAGES = RTL_LANGUAGES | frozenset(
    [
        "en",
        "fr",
        "de",
        "es",
        "it",
        "pt",
        "nl",
        "sv",
        "da",
        "nb",
        "no",
        "fi",
        "pl",
        "cs",
        "sk",
        "hu",
        "ro",
        "bg",
        "ru",
        "uk",
        "tr",
        "el",
        "ja",
        "ko",
        "zh",
        "vi",
        "th",
        "id",
        "ms",
        "hi",
        "bn",
        "ta",
        "te",
        "sr",
        "hr",
        "sl",
        "et",
        "lv",
        "lt",
        "ca",
        "eu",
        "gl",
        "ka",
        "hy",
        "az",
        "kk",
        "uz",
        "sw",
    ]
)


def facts(ctx: DiffContext) -> Facts:
    """The facts of this change's project, read once per change."""
    found = ctx.__dict__.get("_facts")
    if not isinstance(found, Facts):
        found = Facts(ctx)
        ctx.__dict__["_facts"] = found
    return found
