"""What the Python side is made of, for the understanding file every agent reads."""

from __future__ import annotations

import re
from pathlib import Path

from ...sources import Sources, plural
from .graph import is_test
from .project import PyService

LIBRARIES = (
    ("djangorestframework", "Django REST framework"),
    ("django-ninja", "Django Ninja"),
    ("graphene-django", "Graphene"),
    ("celery", "Celery"),
    ("sqlalchemy", "SQLAlchemy"),
    ("sqlmodel", "SQLModel"),
    ("alembic", "Alembic"),
    ("flask-sqlalchemy", "Flask-SQLAlchemy"),
    ("pydantic", "Pydantic"),
    ("marshmallow", "Marshmallow"),
    ("redis", "Redis"),
    ("channels", "Django Channels"),
    ("factory-boy", "factory_boy"),
)


def version(service: PyService, name: str) -> str:
    match = re.search(
        rf"^[\s\"']*{name}(?:\[[\w,-]+\])?\s*[=~><]=\s*([\d.]+)", service.requirements, re.I | re.M
    )
    return match.group(1) if match else ""


def describe(root: Path, services: list[PyService], sources: Sources) -> list[str]:
    lines = ["", "## Python"]
    for service in services:
        where = f"{service.rel}/" if service.rel else "The project's root"
        label = service.framework or "Python package"
        number = version(service, service.framework.lower()) if service.framework else ""
        lines.append(f"- {where}: {label}{f' {number}' if number else ''} [detected]")
        tools = [
            name
            for name, on in (
                ("Ruff", service.ruff),
                ("Flake8", service.flake8 and not service.ruff),
                ("isort", service.isort),
                ("Black", service.black),
                ("mypy", service.mypy),
                ("manage.py check", service.manage),
                ("pytest", service.pytest),
                ("manage.py test", service.manage and not service.pytest),
            )
            if on
        ]
        if tools:
            lines.append(f"  - Checks: {', '.join(tools)} [detected]")
        found = [
            text
            for name, text in LIBRARIES
            if re.search(rf"^[\s\"']*{re.escape(name)}\b(?!-)", service.requirements, re.I | re.M)
        ]
        if found:
            lines.append(f"  - Libraries: {', '.join(found)}: use them as the app does [detected]")
        if service.framework == "Django":
            apps = sorted(
                {
                    f.rel.rsplit("/", 1)[0]
                    for f in sources.files(".py")
                    if f.name == "apps.py" and service.owns(f.rel)
                }
            )
            if apps:
                shown = ", ".join(a.removeprefix(f"{service.rel}/") for a in apps[:20])
                lines.append(f"  - Django apps ({len(apps)}): {shown} [detected]")
            lines.append(
                "  - A model change needs its migration in the same change "
                "(`manage.py makemigrations`); never edit a migration that is already merged"
            )
    tests = [f for f in sources.files(".py") if is_test(f.rel)]
    if tests:
        lines.append(f"- Tests: {plural(len(tests), 'test file')} [detected]")
    return lines
