"""What the JavaScript side is made of, for the understanding file every agent reads."""

from __future__ import annotations

import re
from pathlib import Path

from ...sources import Sources, plural
from .checks import type_checker
from .project import (
    ADD,
    JsPackage,
    JsProject,
    has_any,
    locale_of,
    package_version,
    translation_files,
)

LIBRARIES = (
    (
        "State",
        (
            ("@reduxjs/toolkit", "Redux Toolkit"),
            ("zustand", "Zustand"),
            ("mobx", "MobX"),
            ("jotai", "Jotai"),
            ("pinia", "Pinia"),
            ("vuex", "Vuex"),
            ("@ngrx/store", "NgRx"),
        ),
    ),
    (
        "Data",
        (
            ("@tanstack/react-query", "TanStack Query"),
            ("@tanstack/vue-query", "TanStack Query"),
            ("@tanstack/svelte-query", "TanStack Query"),
            ("swr", "SWR"),
            ("@apollo/client", "Apollo"),
            ("urql", "urql"),
            ("@trpc/client", "tRPC"),
            ("axios", "axios"),
        ),
    ),
    (
        "Routing",
        (
            ("react-router", "React Router"),
            ("react-router-dom", "React Router"),
            ("@tanstack/react-router", "TanStack Router"),
            ("vue-router", "Vue Router"),
        ),
    ),
    (
        "UI",
        (
            ("tailwindcss", "Tailwind CSS"),
            ("@mui/material", "MUI"),
            ("antd", "Ant Design"),
            ("@chakra-ui/react", "Chakra UI"),
            ("@mantine/core", "Mantine"),
            ("bootstrap", "Bootstrap"),
            ("vuetify", "Vuetify"),
            ("@angular/material", "Angular Material"),
            ("styled-components", "styled-components"),
            ("@emotion/react", "Emotion"),
        ),
    ),
    (
        "Forms and validation",
        (
            ("react-hook-form", "React Hook Form"),
            ("formik", "Formik"),
            ("zod", "Zod"),
            ("yup", "Yup"),
            ("valibot", "Valibot"),
        ),
    ),
    (
        "Database",
        (
            ("prisma", "Prisma"),
            ("@prisma/client", "Prisma"),
            ("drizzle-orm", "Drizzle"),
            ("typeorm", "TypeORM"),
            ("mongoose", "Mongoose"),
            ("@supabase/supabase-js", "Supabase"),
            ("knex", "Knex"),
        ),
    ),
    (
        "Login",
        (
            ("next-auth", "Auth.js"),
            ("@auth/core", "Auth.js"),
            ("better-auth", "Better Auth"),
            ("@clerk/nextjs", "Clerk"),
            ("passport", "Passport"),
        ),
    ),
)
I18N = ("next-intl", "react-i18next", "i18next", "vue-i18n", "@angular/localize", "react-intl")


def router(package: JsPackage) -> str:
    """Next.js: the App Router, the Pages Router, or both."""
    folders = {
        name
        for name in ("app", "pages")
        if (package.dir / name).is_dir() or (package.dir / "src" / name).is_dir()
    }
    if folders == {"app", "pages"}:
        return "App Router and Pages Router: put new pages where the nearest ones are"
    if folders == {"app"}:
        return "App Router: components are server components unless they start with 'use client'"
    return "Pages Router" if folders else ""


def _package_lines(package: JsPackage) -> list[str]:
    label, _ = package.framework
    names = {
        "Next.js": "next",
        "Nuxt": "nuxt",
        "SvelteKit": "@sveltejs/kit",
        "Angular": "@angular/core",
        "React": "react",
        "Vue": "vue",
        "Astro": "astro",
        "NestJS": "@nestjs/core",
    }
    version = package_version(package.dir, names[label]) if label in names else None
    if label in names and not version:
        version = package.deps.get(names[label])
    title = f"{label} {version}".strip() if version else label or "JavaScript package"
    if label in ("Next.js", "React Router", "Remix", "Gatsby") and "react" in package.deps:
        react = package_version(package.dir, "react") or package.deps["react"]
        title += f", React {react}"
    where = f"{package.rel}/ ({package.name})" if package.rel else package.name
    lines = [f"- {where}: {title}{', TypeScript' if package.typescript else ''} [detected]"]
    if label == "Next.js" and (kind := router(package)):
        lines.append(f"  - {kind} [detected]")
    checker = type_checker(package)[0]
    tools = [
        name
        for name, on in (
            (checker, bool(checker)),
            ("ESLint", package.eslint),
            ("Biome", package.biome),
            ("Prettier", package.prettier),
            ("Stylelint", package.stylelint),
            (package.test_runner.capitalize(), package.test_runner),
            (f"{package.e2e.capitalize()} (browser tests)", package.e2e),
        )
        if on
    ]
    if tools:
        lines.append(f"  - Checks: {', '.join(tools)} [detected]")
    libraries = []
    for job, options in LIBRARIES:
        found = list(dict.fromkeys(text for name, text in options if name in package.deps))
        if found:
            libraries.append(f"{job}: {', '.join(found)}")
    if libraries:
        lines.append(f"  - {'; '.join(libraries)}. Follow how the app already uses them [detected]")
    return lines


def describe(root: Path, project: JsProject, sources: Sources) -> list[str]:
    lines = ["", "## JavaScript and TypeScript"]
    shown = [p for p in project.packages if p.rel or p.framework[0] or not project.workspace]
    if project.workspace:
        lines.append(
            f"- A workspace of {plural(len(shown), 'package')}. Change the package that owns "
            "the code, not a copy of it [detected]"
        )
    for package in shown[:15]:
        lines += _package_lines(package)
    if len(shown) > 15:
        lines.append(f"- and {len(shown) - 15} more packages")
    lines.append(
        f"- Dependencies: add a package with `{ADD[project.manager]}` so the lock file is part "
        "of the change; a new package needs the user's OK [detected]"
    )
    files = [p.relative_to(root).as_posix() for p in _json_files(root)]
    groups = translation_files(files)
    if groups:
        first = sorted(groups.values(), key=len, reverse=True)[0]
        locales = sorted({locale_of(path) for path in first})
        folder = first[0].rsplit("/", 1)[0] if "/" in first[0] else "."
        library = next((n for n in I18N if any(n in p.deps for p in project.packages)), "")
        using = f" with {library}" if library else ""
        lines.append(
            f"- Translations{using}: JSON files in {folder} ({', '.join(locales)}). A new "
            "string goes in every language [detected]"
        )
    if design := design_system(root, project):
        lines.append(f"- Design system: {design} [detected]")
    tests = [f for f in sources.files(".ts", ".tsx", ".js", ".jsx") if f.is_test]
    if tests:
        lines.append(f"- Tests: {plural(len(tests), 'test file')} [detected]")
    return lines


def design_system(root: Path, project: JsProject) -> str:
    """Where the project's own UI pieces and tokens are, "" when there are none."""
    found = []
    for package in project.packages:
        if has_any(package.dir, ("components.json",)):
            found.append(f"shadcn/ui ({package.path('components.json')})")
        for folder in ("src/components/ui", "components/ui", "app/components/ui", "src/ui"):
            if (package.dir / folder).is_dir():
                found.append(f"components in {package.path(folder)}/")
                break
    if not found:
        return ""
    return f"{', '.join(found[:4])}: use these before writing a new control"


def _json_files(root: Path) -> list[Path]:
    from ..detect import source_files

    return [
        path
        for path in source_files(root, (".json",), limit=2000)
        if not re.search(r"package(?:-lock)?\.json$", path.name)
    ]
