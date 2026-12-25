"""Stack lock: warns when a change brings in a second library for a job the project
already does with another one (two state libraries, two date libraries, ...)."""

from __future__ import annotations

import re

from .base import DiffContext, Finding, Severity

NAME = "stack-lock"

# job -> {library name: pattern in the files that list dependencies}
GROUPS: dict[str, dict[str, str]] = {
    "state": {
        "Redux Toolkit": r"\"@reduxjs/toolkit\"",
        "Zustand": r"\"zustand\"",
        "MobX": r"\"mobx\"",
        "Jotai": r"\"jotai\"",
        "Recoil": r"\"recoil\"",
        "Pinia": r"\"pinia\"",
        "Vuex": r"\"vuex\"",
        "NgRx": r"\"@ngrx/(?:store|signals)\"",
    },
    "server data": {
        "TanStack Query": r"\"@tanstack/(?:react|vue|svelte|angular)-query",
        "SWR": r"\"swr\"",
        "Apollo": r"\"@apollo/client\"",
        "urql": r"\"urql\"|\"@urql/",
    },
    "HTTP requests": {
        "axios": r"\"axios\"",
        "ky": r"\"ky\"",
        "got": r"\"got\"",
        "superagent": r"\"superagent\"",
    },
    "styling": {
        "Tailwind CSS": r"\"tailwindcss\"",
        "styled-components": r"\"styled-components\"",
        "Emotion": r"\"@emotion/(?:react|styled)\"",
        "UnoCSS": r"\"unocss\"",
        "vanilla-extract": r"\"@vanilla-extract/css\"",
    },
    "UI components": {
        "MUI": r"\"@mui/material\"",
        "Ant Design": r"\"antd\"",
        "Chakra UI": r"\"@chakra-ui/react\"",
        "Mantine": r"\"@mantine/core\"",
        "Bootstrap": r"\"(?:react-)?bootstrap\"",
        "HeroUI": r"\"@heroui/react\"",
    },
    "forms": {
        "React Hook Form": r"\"react-hook-form\"",
        "Formik": r"\"formik\"",
        "TanStack Form": r"\"@tanstack/react-form\"",
        "VeeValidate": r"\"vee-validate\"",
    },
    "validation": {
        "Zod": r"\"zod\"",
        "Yup": r"\"yup\"",
        "Valibot": r"\"valibot\"",
        "Joi": r"\"joi\"",
    },
    "dates": {
        "date-fns": r"\"date-fns\"",
        "Day.js": r"\"dayjs\"",
        "Moment": r"\"moment(?:-timezone)?\"",
        "Luxon": r"\"luxon\"",
    },
    "database access": {
        "Prisma": r"\"@prisma/client\"",
        "Drizzle": r"\"drizzle-orm\"",
        "TypeORM": r"\"typeorm\"",
        "Sequelize": r"\"sequelize\"",
        "Mongoose": r"\"mongoose\"",
        "Knex": r"\"knex\"",
    },
    "unit tests": {
        "Vitest": r"\"vitest\"",
        "Jest": r"\"jest\"",
        "Mocha": r"\"mocha\"",
    },
    "browser tests": {
        "Playwright": r"\"@playwright/test\"",
        "Cypress": r"\"cypress\"",
    },
    "Python HTTP requests": {
        "requests": r"^\s*[\"']?requests\b(?!-)",
        "httpx": r"^\s*[\"']?httpx\b",
        "aiohttp": r"^\s*[\"']?aiohttp\b",
    },
    "background jobs": {
        "Celery": r"^\s*[\"']?celery\b",
        "RQ": r"^\s*[\"']?(?:django-)?rq\b",
        "Dramatiq": r"^\s*[\"']?dramatiq\b",
        "BullMQ": r"\"bullmq\"",
    },
}
BUILD_FILES = re.compile(
    r"(?:^|/)(?:package\.json|pyproject\.toml|Pipfile|requirements[\w.-]*\.(?:txt|in)|"
    r"requirements/[\w.-]+\.(?:txt|in))$"
)


def detect(ctx: DiffContext) -> list[Finding]:
    build_changes = [c for c in ctx.changes if BUILD_FILES.search(c.path) and c.added]
    if not build_changes:
        return []
    base_text = "\n".join(
        text for path in ctx.base_files if BUILD_FILES.search(path) if (text := ctx.base_text(path))
    )
    findings: list[Finding] = []
    for job, libraries in GROUPS.items():
        present = {
            name for name, pattern in libraries.items() if re.search(pattern, base_text, re.M)
        }
        if not present:
            continue
        for change in build_changes:
            for number, text in change.added:
                for name, pattern in libraries.items():
                    if name not in present and re.search(pattern, text, re.M):
                        findings.append(
                            Finding(
                                NAME,
                                Severity.WARNING,
                                change.path,
                                f"Adds {name} for {job}, but the project already uses "
                                f"{', '.join(sorted(present))}.",
                                line=number,
                                hint="Use the existing library unless the user decided to switch.",
                                escalate=True,
                            )
                        )
    return findings
