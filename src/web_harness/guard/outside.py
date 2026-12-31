"""What a web project's own commands reach outside this computer, or never finish.

`npm run release` can deploy, `prisma migrate reset` empties a database, and `next dev`
never ends. The names of scripts say little, so the guard also reads what a script runs:
a program behind npx, `pnpm exec`, `uv run` or package.json is judged like the program
itself."""

from __future__ import annotations

import re
from typing import Any

from .commands import options

MANAGERS = frozenset({"npm", "yarn", "pnpm", "bun"})
RUN = ("run", "run-script", "rum", "urn")
# Programs that npx may run without asking: the project's own checkers and builders.
SAFE_NPX = frozenset(
    {
        "jest", "vitest", "tsc", "vue-tsc", "svelte-check", "svelte-kit", "eslint", "prettier",
        "biome", "@biomejs/biome", "stylelint", "astro", "next", "nuxt", "nuxi", "vite", "ng",
        "react-router", "playwright", "cypress", "prisma", "drizzle-kit", "turbo", "nx", "nest",
        "storybook", "tsup", "rollup", "webpack", "esbuild", "knip", "depcheck", "madge",
        "publint", "size-limit", "tsx", "ts-node", "graphql-codegen", "typescript",
    }
)  # fmt: skip
# The same for uvx, `pipx run` and `uv run --with`.
SAFE_UVX = frozenset(
    {"ruff", "black", "isort", "flake8", "mypy", "pyright", "basedpyright", "ty", "pytest",
     "djlint", "bandit", "pre-commit"}
)  # fmt: skip
CLOUD = frozenset(
    {
        "gcloud", "aws", "az", "kubectl", "terraform", "tofu", "helm", "pulumi", "heroku",
        "vercel", "vc", "netlify", "ntl", "wrangler", "fly", "flyctl", "railway", "render",
        "sst", "cdk", "serverless", "sls", "amplify", "doctl", "surge", "gh-pages", "dokku",
        "eb", "sam", "cap", "kamal", "ansible", "ansible-playbook", "np", "semantic-release",
        "release-it", "lerna-publish", "rclone", "gsutil", "bq", "s3cmd", "eksctl",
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
    "rclone": {"ls", "lsd", "lsf", "lsl", "size", "tree", "version", "help", "listremotes"},
    "gsutil": {"ls", "du", "stat", "version", "help"},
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
    "rails": {"db:", "console", "c", "dbconsole", "runner"},
    "rake": {"db:"},
    "flask": {"db upgrade", "db downgrade", "db stamp", "shell"},
}  # fmt: skip
# Programs that stop or schedule what runs on this computer, and the words that only look.
SERVICES = {
    "systemctl": {"status", "show", "cat", "is-active", "is-enabled", "is-failed", "list-units",
                  "list-unit-files", "list-timers"},
    "service": set(),
    "launchctl": {"list", "print", "blame"},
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
_VALUE_FLAGS = {
    "--prefix", "-c", "--cwd", "--filter", "-f", "-w", "--workspace", "--dir", "-p", "--loglevel",
    "--cache", "--registry", "--userconfig", "--globalconfig", "--reporter",
}  # fmt: skip
# Options that make a package manager download from somewhere else, or run something else.
_SOURCE = re.compile(
    r"^--(?:reg|@?[^=]*:registry|userc|globalc|script-sh|index|default-index|extra-index|"
    r"find-links|pip-args|config-file)",
    re.IGNORECASE,
)
# npm, yarn, pnpm and bun know only these. `bun run cypress run --config-file x` tells Cypress.
_NODE_SOURCE = re.compile(r"^--(?:reg|@?[^=]*:registry|userc|globalc|script-sh)", re.IGNORECASE)
SOURCE_VARIABLE = re.compile(
    r"^(?:npm_config_(?:.*registry|userconfig|globalconfig|script_shell)|"
    r"(?:YARN|BUN_CONFIG|COREPACK_NPM|YARN_NPM)_REGISTRY|YARN_NPM_REGISTRY_SERVER|"
    r"(?:UV|PIP)_(?:.*INDEX.*|FIND_LINKS|CONFIG_FILE))(?:=|$)",
    re.IGNORECASE,
)
# Programs that run the rest of their line as it is.
RUNNERS = [
    ("poetry", ["run"]), ("pipenv", ["run"]), ("pdm", ["run"]), ("hatch", ["run"]),
    ("bundle", ["exec"]),
]  # fmt: skip
# The options of npx, and of uvx and `uv run`, that change nothing about what they run.
_NPX_PLAIN = {
    "-y", "--yes", "--no", "--no-install", "-q", "--quiet", "-s", "--silent", "--bun", "-v",
    "--version", "-h", "--help", "--ignore-existing", "--offline", "--prefer-offline",
    "--prefer-online", "--workspaces", "-ws", "--include-workspace-root", "-r", "--recursive",
    "--parallel", "--if-present", "--no-color", "--color", "--verbose", "--loglevel", "--cache",
}  # fmt: skip
_UV_PLAIN = {
    "-q", "--quiet", "-v", "--verbose", "-h", "--help", "-V", "--version", "-n", "--no-cache",
    "--frozen", "--locked", "--isolated", "--no-sync", "--no-project", "--all-extras", "--dev",
    "--no-dev", "--only-dev", "--offline", "--refresh", "--active", "--exact", "--inexact",
    "--all-groups", "--all-packages", "--no-default-groups", "--no-progress", "--no-config",
    "-s", "--script", "-U", "--upgrade", "--reinstall", "--native-tls", "--no-env-file",
    "--no-editable", "--no-build", "--managed-python", "--no-managed-python",
    "--no-python-downloads", "--no-extra",
}  # fmt: skip
_UV_VALUES = {
    "--with", "--with-editable", "--with-requirements", "--python", "--extra", "--group",
    "--only-group", "--no-group", "--package", "--project", "--directory", "--env-file", "--index",
    "--index-url", "--default-index", "--extra-index-url", "--from", "--spec", "--pip-args",
    "--find-links", "--config-file", "--cache-dir", "--color", "--no-extra",
}  # fmt: skip
# A package from the registry, with or without a version. Anything else (github:me/x, a
# URL, a folder) can hold any code, whatever its last word is.
_REGISTRY = re.compile(
    r"^((?:@[\w.-]+/)?[\w.-]+)(?:\[[\w,-]*\])?(?:(?:@|[=~<>!]=?)[\w.^~<>=*+-]*)?$"
)
_OUR_MODULE = re.compile(r"(?:^|/)web_harness(?:/(?:__main__\.py)?)?$")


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


def _package(spec: str) -> str:
    """The package's name, or the whole text when it does not come from the registry."""
    match = _REGISTRY.match(spec)
    return match[1].lower() if match else spec


def _npx(rest: list[str]) -> tuple[list[str], list[str]]:
    """What npx runs, and the packages it may download. An option that may change where
    they come from stands with them: it is no known package."""
    packages = []
    strange = []
    while rest and rest[0].startswith("-"):
        flag, equals, value = rest.pop(0).partition("=")
        if flag == "--":
            break
        if flag in ("-p", "--package", "-c", "--call"):
            value = value if equals else (rest.pop(0) if rest else "")
            packages.append(value)  # what -c runs is a command line: never a known package
        else:
            if flag.lower() in _VALUE_FLAGS and not equals and rest:
                rest.pop(0)
            if _SOURCE.match(flag) or flag.lower() not in _NPX_PLAIN | _VALUE_FLAGS:
                strange.append(flag)
    return rest, strange + (packages or rest[:1])


def _python_tool(rest: list[str], named: bool) -> tuple[list[str], list[str]]:
    """The same for `uv run`, uvx and `pipx run`; the packages are only the named ones."""
    packages = []
    strange = []
    module = False
    while rest and rest[0].startswith("-"):
        flag, equals, value = rest.pop(0).partition("=")
        if flag == "--":
            break
        if flag in ("-m", "--module"):
            module = True
        elif flag in _UV_VALUES or flag in ("-p", "-w"):
            value = value if equals else (rest.pop(0) if rest else "")
            if flag in ("--with", "-w", "--with-editable", "--from", "--spec"):
                packages += value.split(",")
            elif _SOURCE.match(flag):
                strange.append(flag)
        elif flag not in _UV_PLAIN:
            strange.append(flag)
    if named:  # the program itself is a package
        packages = packages or rest[:1]
    return (["python", "-m", *rest] if module else rest), strange + packages


def _leading(args: list[str]) -> tuple[list[str], list[str]]:
    """The options before the command of uv, pipx, poetry..., and the command."""
    rest = list(args)
    while rest and rest[0].startswith("-"):
        flag = rest.pop(0)
        if flag in _UV_VALUES or flag in ("-C", "-P", "-p", "-e", "--env"):
            rest = rest[1:]
    return args[: len(args) - len(rest)], rest


def _python(rest: list[str]) -> list[str] | None:
    """The module or the known script that Python runs."""
    while rest and rest[0].startswith("-"):
        flag = rest.pop(0)
        if flag.startswith("--"):
            continue
        for index, letter in enumerate(flag[1:], 2):
            if letter == "c":
                return None
            if letter == "m":
                return [flag[index:], *rest] if flag[index:] else rest
            if letter in "WXQ":
                if index == len(flag) and rest:
                    rest.pop(0)
                break
    script = rest[0].replace("\\", "/") if rest else ""
    if script.endswith("manage.py"):
        return ["manage.py", *rest[1:]]
    return ["web_harness", *rest[1:]] if _OUR_MODULE.search(script) else None


def manager_words(args: list[str]) -> list[str]:
    """A package manager's arguments without the options before its command."""
    rest = list(args)
    while rest and rest[0].startswith("-"):
        flag = rest.pop(0)
        if flag.lower() in _VALUE_FLAGS and rest:
            rest.pop(0)
    if rest[:1] == ["workspace"] and len(rest) > 2:  # yarn workspace web build
        rest = rest[2:]
    return rest


def unwrap(program: str, args: list[str]) -> tuple[str, list[str], str]:
    """The program that really runs, its arguments, and the package that may be downloaded
    for it, when it is not one of the known ones."""
    unknown = ""
    for _ in range(5):
        inner: list[str] | None = None
        rest = list(args)
        packages: list[str] = []
        safe = SAFE_NPX
        own = rest[: rest.index("--")] if "--" in rest else rest
        if program in MANAGERS and (source := next(filter(_NODE_SOURCE.match, own), "")):
            unknown = unknown or source
        words = manager_words(rest) if program in MANAGERS else rest
        leading: list[str] = []
        if program in ("uv", "pipx", "poetry", "pipenv", "pdm", "hatch"):
            leading, words = _leading(rest)
            if program == "uv" and words[:1] == ["tool"]:
                more, words = _leading(words[1:])
                leading, words = [*leading, "tool", *more], words
        if program in ("npx", "bunx", "pnpx"):
            inner, packages = _npx(rest)
        elif program in MANAGERS and words and words[0] in ("exec", "dlx", "x"):
            inner, packages = _npx(words[1:])
            if words[0] == "exec" and program != "npm":  # only what is installed
                packages = []
        elif program == "uvx" or program in ("uv", "pipx") and words[:1] == ["run"]:
            safe = SAFE_UVX
            named = program != "uv" or "tool" in leading
            inner, packages = _python_tool(words[program != "uvx" :], named)
            packages = [*filter(_SOURCE.match, leading), *packages]
        elif (program, words[:1]) in RUNNERS:
            inner = words[1:]
        elif _PYTHON.match(program):
            inner = _python(rest)
        elif program in ("cross-env", "cross-env-shell", "dotenv", "dotenvx", "env-cmd"):
            while rest and (rest[0].startswith("-") or "=" in rest[0] or rest[0] == "run"):
                if SOURCE_VARIABLE.match(word := rest.pop(0)):
                    packages.append(word)
            inner = rest
        unknown = unknown or next((p for p in packages if _package(p) not in safe), "")
        if not inner:
            break
        name = inner[0].replace("\\", "/")
        name = name if name.startswith("@") else name.rsplit("/", 1)[-1]
        program, args = re.sub(r"(?<=.)@[^/]*$", "", name).lower(), inner[1:]
    return program, args, unknown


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
    if why := _this_computer(program, args, first):
        return why
    if program == "playwright" and first in ("install", "install-deps", "codegen", "open"):
        return f"`playwright {first}` downloads browsers or opens one."
    if program == "playwright" and (shown := {"--headed", "--ui", "--debug"} & set(lowered)):
        return f"`playwright {first} {min(shown)}` opens a browser on your screen."
    if program in ("cypress",) and first in ("open", "install"):
        return f"`cypress {first}` opens a browser or downloads it."
    if program in ("shadcn", "shadcn-ui") and first not in ("", "diff", "view", "search", "info"):
        return f"`shadcn {first}` downloads components and can add dependencies."
    if program in ("lerna", "changeset", "nx") and "publish" in words[:2]:
        return "Publishing a package needs your approval."
    if program == "twine" and first == "upload":
        return "Publishing a package needs your approval."
    return None


def _this_computer(program: str, args: list[str], first: str) -> str | None:
    """Commands that delete in passing, stop what others started, or open a way out."""
    flags = [a for a in args if a.startswith("-")]
    short = "".join(f[1:] for f in flags if not f.startswith("--"))
    if program == "rsync" and any(f.startswith(("--del", "--remove-s")) for f in flags):
        return "This rsync deletes files, not only copies them."
    if program == "tar" and "--remove-files" in flags:
        return "This tar deletes the files it packs."
    if program in ("pkill", "killall", "skill") or program == "fuser" and "k" in short:
        return "It stops every program that matches, also ones the agent did not start."
    if program == "kill" and args[-1:] == ["-1"] and len(args) > 1:
        return "It stops every program you have running."
    if program in SERVICES and first not in SERVICES[program] | {""}:
        return f"`{program}` starts, stops or changes services on this computer."
    if program == "crontab" and "-l" not in flags or program in ("at", "batch"):
        return "It changes what runs on this computer later, when nobody is looking."
    if program in ("nc", "ncat", "netcat", "socat") and not ("z" in short and "e" not in short):
        return f"`{program}` opens a raw connection that can send anything."
    if program in ("mail", "mailx", "sendmail", "mutt", "msmtp", "swaks"):
        return "It sends an email."
    return None


def _docker(program: str, words: list[str], lowered: list[str]) -> str | None:
    if words[:1] == ["compose"] or program == "docker-compose":
        words = words[1:] if words[:1] == ["compose"] else words
        if "down" in words and {"-v", "--volumes"} & set(lowered):
            return "Removing volumes deletes the databases in them."
        # `docker compose -f dev.yml exec db`: the file's name comes first.
        if hit := next((w for w in words[:3] if w in ("push", "exec", "run", "rm")), None):
            return f"`docker compose {hit}` changes or runs things inside containers."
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


def started(args: list[str]) -> list[tuple[str, list[str]]]:
    """What yarn, pnpm or bun starts, with its arguments: `yarn vercel --prod` and also `yarn run
    vercel --prod`. A script of package.json comes first; without one it is the program with that
    name. Two answers when the first word can be the value of an option: `run --cwd web vercel`."""
    words = manager_words(args)
    if words[:1] and words[0] not in RUN:
        return [(words[0], words[1:])]
    found = []
    may_be_a_value = False
    for index, word in enumerate(words[1:], 2):
        if word.startswith("-"):
            may_be_a_value = "=" not in word
            continue
        if re.match(r"@?\w", word):
            found.append((word, words[index:]))
        if not may_be_a_value:
            break
        may_be_a_value = False
    return found


def script_name(program: str, args: list[str]) -> str:
    """The package.json script a package manager command runs, or ""."""
    rest = manager_words(args)
    if not rest:
        return ""
    if rest[0] in RUN:
        return next(iter(options(rest[1:], "w", ("--workspace", "--filter"))[1]), "")
    if rest[0] in ("test", "t", "tst"):
        return "test"
    if rest[0] in ("start", "stop", "restart") or program in ("yarn", "pnpm", "bun"):
        return rest[0]
    return ""


def packages_named(args: list[str]) -> set[str]:
    """The packages a package manager command names: -w web, --filter web, workspace web."""
    found, words = options(args, "wF", ("--workspace", "--filter"))
    named = {v for name, v in found if name in ("-w", "-F", "--workspace", "--filter")}
    return named | set(words[1:2] if words[:1] == ["workspace"] else [])


def scripts_named(packages: list[Any], name: str) -> list[tuple[set[str], list[str]]]:
    """(the package's names, what the script runs) for every package that has the script."""
    found = []
    for package in packages:
        if name in package.scripts:
            hooked = (f"pre{name}", name, f"post{name}")
            names = {package.name, package.rel, f"./{package.rel}"}
            found.append((names, [package.scripts[h] for h in hooked if h in package.scripts]))
    return found
