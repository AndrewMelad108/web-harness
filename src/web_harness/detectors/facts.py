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
    r"_?variables\.(?:scss|sass|less|css)$|design-system/)"
)
SKIP = re.compile(r"(?:^|/)(?:node_modules|dist|build|vendor|\.next)/")


@dataclass
class Facts:
    ctx: DiffContext

    @cached_property
    def files(self) -> list[str]:
        """Every path of the project after the change."""
        gone = {c.path for c in self.ctx.changes if c.status == "D"}
        here = set(self.ctx.base_files) | {c.path for c in self.ctx.changes}
        return sorted(p for p in here - gone if not SKIP.search(p))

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
        found = [p for p in self.files if p.rsplit("/", 1)[-1] == "package.json"]
        return "\n".join(text for _, text in self.texts(found[:40]))

    @cached_property
    def locales(self) -> set[str]:
        """The languages the project has translations for."""
        from ..platforms.js.project import locale_of

        found = {locale_of(p) for p in self.files if p.endswith(".json")}
        found |= {m.group(1) for p in self.files if (m := re.search(r"/([\w-]+)/LC_MESSAGES/", p))}
        for path in self.files:
            if match := re.search(r"(?:^|/)(?:locales?|i18n|lang|messages)/([\w-]+)\.\w+$", path):
                found.add(match.group(1))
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
        return any(TOKEN_FILES.search(p) for p in self.files)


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
