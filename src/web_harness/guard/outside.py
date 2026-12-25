"""What a web project's own commands reach outside this computer, or never finish.

`npm run release` can deploy, `prisma migrate reset` empties a database, and `next dev`
never ends. The names of scripts say little, so the guard also reads what a script runs:
a program behind npx, `pnpm exec`, `uv run` or package.json is judged like the program
itself."""

from __future__ import annotations

import re
from pathlib import Path

MANAGERS = frozenset({"npm", "yarn", "pnpm", "bun"})
# Programs that npx may run without asking: the project's own checkers and builders.
SAFE_NPX = frozenset(
    {
        "jest", "vitest", "tsc", "vue-tsc", "svelte-check", "svelte-kit", "eslint", "prettier",
        "biome", "@biomejs/biome", "stylelint", "astro", "next", "nuxt", "nuxi", "vite", "ng",
        "react-router", "playwright", "cypress", "prisma", "drizzle-kit", "turbo", "nx", "nest",
        "storybook", "tsup", "rollup", "webpack", "esbuild", "knip", "depcheck", "madge",
        "publint", "size-limit", "tsx", "ts-node", "graphql-codegen",
    }
)  # fmt: skip
CLOUD = frozenset(
    {
        "gcloud", "aws", "az", "kubectl", "terraform", "tofu", "helm", "pulumi", "heroku",
        "vercel", "vc", "netlify", "ntl", "wrangler", "fly", "flyctl", "railway", "render",
        "sst", "cdk", "serverless", "sls", "amplify", "doctl", "surge", "gh-pages", "dokku",
        "eb", "sam", "cap", "kamal", "ansible", "ansible-playbook", "np", "semantic-release",
        "release-it", "lerna-publish",
    }
)  # fmt: skip
# Words that keep a cloud tool on this computer.
CLOUD_LOCAL = {
    "wrangler": {"dev", "types", "--version", "-v", "help"},
    "vercel": {"dev", "--version", "-v", "help"},
    "netlify": {"dev", "--version", "-v", "help"},
    "amplify": {"--version", "help"},
    "sst": {"version", "help"},
    "cdk": {"synth", "ls", "list", "diff", "--version"},
    "terraform": {"fmt", "validate", "version"},
    "tofu": {"fmt", "validate", "version"},
}
DATABASE_CLIENTS = frozenset(
    {"psql", "mysql", "mariadb", "mongosh", "mongo", "redis-cli", "sqlite3", "pg_restore",
     "pg_dump", "mysqldump", "mongodump", "mongorestore", "dropdb", "createdb", "sqlcmd"}
)  # fmt: skip
_DB = "It changes a database, and the one it reaches is whichever your settings name."
_CLOUD = "It changes something that runs outside this computer."
# program -> the first words that touch a database.
DATABASE = {
    "prisma": {
        "migrate deploy", "migrate reset", "migrate dev", "migrate resolve", "db push",
        "db seed", "db execute", "studio",
    },
    "drizzle-kit": {"push", "migrate", "drop", "studio"},
    "typeorm": {"migration:run", "migration:revert", "schema:sync", "schema:drop", "query"},
    "typeorm-ts-node-commonjs": {"migration:run", "migration:revert", "schema:sync"},
    "sequelize": {"db:"},
    "sequelize-cli": {"db:"},
    "knex": {"migrate:", "seed:run"},
    "mikro-orm": {"migration:up", "migration:down", "schema:"},
    "manage.py": {
        "migrate", "flush", "loaddata", "dbshell", "shell", "shell_plus", "createsuperuser",
        "changepassword", "sqlflush", "reset_db",
    },
    "django-admin": {"migrate", "flush", "loaddata", "dbshell", "shell"},
    "alembic": {"upgrade", "downgrade", "stamp"},
    "aerich": {"upgrade", "downgrade"},
    "flask": {"db upgrade", "db downgrade", "db stamp", "shell"},
}  # fmt: skip
SUPABASE_LOCAL = {"start", "stop", "status", "gen", "init", "--version", "help"}
DEV_NAMES = re.compile(r"^(?:dev|develop|start|serve|preview|watch|storybook)(?:[:-].+)?$")
RISKY_SCRIPT = re.compile(
    r"(?:^|[:_-])(?:deploy|publish|release|submit|upload|promote|rollout|"
    r"(?:db|database|prisma|drizzle)[:_-](?:migrate|push|reset|seed|drop)|migrate|seed)"
    r"(?:$|[:_-])"
)
# program -> first words with which it serves until someone stops it ("" is no words).
SERVERS = {
    "next": {"dev", "start"},
    "vite": {"", "dev", "serve", "preview"},
    "nuxt": {"dev", "preview", "start"},
    "nuxi": {"dev", "preview", "start"},
    "astro": {"dev", "preview"},
    "ng": {"serve"},
    "react-router": {"dev"},
    "remix": {"dev", "vite:dev"},
    "react-scripts": {"start"},
    "gatsby": {"develop", "serve"},
    "webpack": {"serve"},
    "storybook": {"dev"},
    "nest": {"start"},
    "flask": {"run"},
    "fastapi": {"dev", "run"},
    "manage.py": {"runserver"},
    "wrangler": {"dev"},
    "vercel": {"dev"},
    "netlify": {"dev"},
}
ALWAYS_SERVE = frozenset(
    {"uvicorn", "gunicorn", "hypercorn", "daphne", "nodemon", "webpack-dev-server", "serve",
     "http.server", "http-server", "json-server", "live-server"}
)  # fmt: skip
_PYTHON = re.compile(r"^(?:python(?:\d(?:\.\d+)?)?|py)$")
_VALUE_FLAGS = {"--prefix", "-c", "--cwd", "--filter", "-f", "-w", "--workspace", "--dir", "-p"}


def _plain(args: list[str]) -> list[str]:
    return [a.lower() for a in args if not a.startswith("-")]


def _starts(args: list[str], phrases: set[str]) -> str | None:
    words = _plain(args)
    for phrase in phrases:
        parts = phrase.split()
        if words[: len(parts)] == parts:
            return phrase
        if phrase.endswith(":") and words[:1] and words[0].startswith(phrase):
            return words[0]
    return None


def unwrap(program: str, args: list[str]) -> tuple[str, list[str], bool]:
    """The program that really runs, its arguments, and whether npx may download it."""
    downloads = False
    for _ in range(4):
        inner: list[str] | None = None
        rest = list(args)
        if program in ("npx", "bunx", "pnpx"):
            while rest and rest[0] in ("-y", "--yes", "--no", "--no-install", "--bun", "--"):
                rest.pop(0)
            inner, downloads = rest, True
        elif program in MANAGERS and rest and rest[0] in ("exec", "dlx", "x"):
            downloads = downloads or rest[0] != "exec" or program == "npm"
            inner = [a for a in rest[1:2] if a != "--"] + rest[2:]
        elif program in ("uv", "poetry", "pipenv", "pdm", "hatch") and rest[:1] == ["run"]:
            inner = rest[1:]
        elif _PYTHON.match(program):
            if rest[:1] == ["-m"]:
                inner = rest[1:]
            elif rest and rest[0].replace("\\", "/").endswith("manage.py"):
                inner = ["manage.py", *rest[1:]]
        elif program in ("cross-env", "cross-env-shell", "dotenv", "dotenvx", "env-cmd"):
            while rest and (rest[0].startswith("-") or "=" in rest[0] or rest[0] == "run"):
                rest.pop(0)
            inner = rest
        if not inner:
            break
        name = inner[0].replace("\\", "/")
        name = name if name.startswith("@") else name.rsplit("/", 1)[-1]
        program, args = re.sub(r"(?<=.)@[^/]*$", "", name).lower(), inner[1:]
    return program, args, downloads


def reason(program: str, args: list[str]) -> str | None:
    """Why this command needs your approval, or None. `program` is already unwrapped."""
    words = _plain(args)
    first = words[0] if words else ""
    lowered = [a.lower() for a in args]
    if program in CLOUD:
        local = CLOUD_LOCAL.get(program, set())
        return None if first in local or lowered[:1] and lowered[0] in local else (
            f"`{program}` reaches a hosting or cloud account. {_CLOUD}"
        )  # fmt: skip
    if program == "supabase" and first not in SUPABASE_LOCAL and "--version" not in lowered:
        return f"`supabase {first}` can change your database or project. {_CLOUD}"
    if program == "firebase" and (
        first.startswith(("deploy", "hosting:", "remoteconfig", "appdistribution", "auth:import"))
        or first.endswith((":delete", ":set", ":unset"))
        or first == "functions:config:set"
    ):
        return "This Firebase command changes a live project."
    if program in DATABASE and (phrase := _starts(args, DATABASE[program])):
        return f"`{program} {phrase}`: {_DB}"
    if program in DATABASE_CLIENTS and not {"--version", "--help"} & set(lowered):
        return f"`{program}` opens a database directly. {_DB}"
    if program in ("docker", "podman", "docker-compose"):
        return _docker(program, words, lowered)
    if program in ("ssh", "scp", "sftp", "rsync", "ftp", "lftp") and (
        program != "rsync" or any(re.match(r"^[^/\s]+:", a) for a in args)
    ):
        return f"`{program}` reaches another computer."
    if program == "playwright" and first in ("install", "install-deps", "codegen", "open"):
        return f"`playwright {first}` downloads browsers or opens one."
    if program in ("cypress",) and first in ("open", "install"):
        return f"`cypress {first}` opens a browser or downloads it."
    if program in ("shadcn", "shadcn-ui") and first not in ("", "diff", "view", "search", "info"):
        return f"`shadcn {first}` downloads components and can add dependencies."
    if program in ("lerna", "changeset", "nx") and "publish" in words[:2]:
        return "Publishing a package needs your approval."
    if program == "twine" and first == "upload":
        return "Publishing a package needs your approval."
    return None


def _docker(program: str, words: list[str], lowered: list[str]) -> str | None:
    if words[:1] == ["compose"] or program == "docker-compose":
        words = words[1:] if words[:1] == ["compose"] else words
        if "down" in words and {"-v", "--volumes"} & set(lowered):
            return "Removing volumes deletes the databases in them."
        if words[:1] and words[0] in ("push", "exec", "run", "rm"):
            return f"`docker compose {words[0]}` changes or runs things inside containers."
        return None
    risky = {"push", "login", "logout", "rm", "rmi", "prune", "exec", "run", "kill"}
    if hit := next((w for w in words[:2] if w in risky), None):
        return f"`docker {hit}` changes or runs things inside containers, or publishes an image."
    return None


def never_ends(program: str, args: list[str]) -> bool:
    """Whether the command serves or watches until someone stops it."""
    lowered = [a.lower() for a in args]
    if {"--help", "--version", "-h"} & set(lowered):
        return False
    words = _plain(args)
    if program in ALWAYS_SERVE or program in SERVERS and (words[:1] or [""])[0] in SERVERS[program]:
        return True
    if program in ("turbo", "nx") and any(DEV_NAMES.match(w.split(":")[-1]) for w in words[:3]):
        return True
    return "--watch" in lowered or "--watchall" in lowered or "--watch=true" in lowered


def script_name(program: str, args: list[str]) -> str:
    """The package.json script a package manager command runs, or ""."""
    rest = list(args)
    while rest and rest[0].startswith("-"):
        flag = rest.pop(0)
        if flag.lower() in _VALUE_FLAGS and rest:
            rest.pop(0)
    if not rest:
        return ""
    if rest[0] in ("workspace",) and len(rest) > 2:  # yarn workspace web build
        rest = rest[2:]
    if rest[0] in ("run", "run-script"):
        following = [a for a in rest[1:] if not a.startswith("-")]
        return following[0] if following else ""
    if rest[0] in ("test", "start", "stop", "restart") or program in ("yarn", "pnpm", "bun"):
        return rest[0]
    return ""


def scripts_named(root: Path, name: str) -> list[str]:
    """What the script runs, in every package of the project that has it."""
    from ..platforms.js import project as js_project

    project = js_project.load(root)
    if project is None:
        return []
    found: list[str] = []
    for package in project.packages:
        for hooked in (f"pre{name}", name, f"post{name}"):
            body = package.scripts.get(hooked)
            if body and body not in found:
                found.append(body)
    return found
