"""Default settings, merging rules and validation for global and project config."""

from __future__ import annotations

import copy
import re
from typing import Any
from urllib.parse import urlsplit

SCHEMA_VERSION = 1
PROVIDERS = ("claude", "codex", "agy")
ROLES = ("planner", "implementer", "qa")
SIZES = ("S", "M", "L")
EFFICIENCY_MODES = ("auto", "fast", "balanced", "thorough")
TESTERS = ("user", "agent", "both", "checks_only")

# Vendors behind each provider CLI. Cross-vendor review compares vendors, not CLIs.
VENDOR = {"claude": "anthropic", "codex": "openai", "agy": "google"}

DEFAULT_SECRETS = [
    ".env",
    ".env.*",
    "**/.env",
    "**/.env.*",
    ".dev.vars",
    "**/.dev.vars",
    ".npmrc",
    "**/.npmrc",
    ".pypirc",
    ".netrc",
    "**/*.pem",
    "**/*.key",
    "**/*.p12",
    "**/*.pfx",
    "**/id_rsa*",
    "**/id_ed25519*",
    "**/serviceAccount*.json",
    "**/service-account*.json",
    "**/*-credentials.json",
    "**/credentials.json",
    "**/local_settings.py",
    ".vercel/**",
    ".netlify/**",
    ".wrangler/**",
    "**/*.tfstate",
    "**/*.tfvars",
    "**/playwright/.auth/**",
    "**/.auth/**",
]

# Examples of the files above that hold names and no values: agents may read them.
SECRET_EXAMPLES = (".env.example", ".env.sample", ".env.template", ".env.dist", ".env.defaults")

# Files with what git runs before a commit or a push.
GIT_HOOKS = (
    "**/.husky/**",
    "**/.githooks/**",
    "**/lefthook.y*ml",
    "**/.lefthook.y*ml",
    "**/.pre-commit-config.yaml",
    "**/.lintstagedrc*",
    "**/lint-staged.config.*",
)
# What an install resolved. A name without a slash matches in every folder.
LOCK_FILES = (
    "package-lock.json",
    "npm-shrinkwrap.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "bun.lock",
    "bun.lockb",
    "poetry.lock",
    "uv.lock",
    "pdm.lock",
    "Pipfile.lock",
)
DEFAULT_PROTECTED = [
    "**/package.json",
    "pnpm-workspace.yaml",
    "turbo.json",
    "nx.json",
    "**/tsconfig*.json",
    "**/eslint.config.*",
    "**/.eslintrc*",
    "**/biome.json",
    "**/biome.jsonc",
    "**/next.config.*",
    "**/nuxt.config.*",
    "**/vite.config.*",
    "**/vitest.config.*",
    "**/jest.config.*",
    "**/svelte.config.*",
    "**/astro.config.*",
    "**/webpack.config.*",
    "**/playwright.config.*",
    "**/cypress.config.*",
    "**/angular.json",
    "**/schema.prisma",
    "**/middleware.ts",
    "**/middleware.js",
    "pyproject.toml",
    "**/pyproject.toml",
    "**/requirements*.txt",
    "**/requirements/*.txt",
    "**/setup.cfg",
    "**/tox.ini",
    "**/pytest.ini",
    "**/settings.py",
    "**/settings/*.py",
    "**/Dockerfile*",
    "**/docker-compose*.yml",
    "**/compose*.yaml",
    "**/nginx*.conf",
    "vercel.json",
    "netlify.toml",
    "**/wrangler.*",
    "fly.toml",
    "**/*.tf",
    ".github/**",
    ".gitlab-ci.yml",
    *GIT_HOOKS,
    "**/robots.txt",
]

DEFAULT_GENERATED = [
    "**/node_modules/**",
    "**/dist/**",
    "**/build/**",
    "**/out/**",
    "**/.next/**",
    "**/.nuxt/**",
    "**/.output/**",
    "**/.svelte-kit/**",
    "**/.astro/**",
    "**/.angular/**",
    "**/.turbo/**",
    "**/coverage/**",
    "**/storybook-static/**",
    "**/playwright-report/**",
    "**/test-results/**",
    "**/generated/**",
    "**/__generated__/**",
    "**/*.gen.ts",
    "**/*.generated.ts",
    "**/*.min.js",
    "**/next-env.d.ts",
    "**/__pycache__/**",
    "**/staticfiles/**",
    "**/*_pb2.py",
]

DEFAULT_GLOBAL: dict[str, Any] = {
    "schema_version": SCHEMA_VERSION,
    # false: the guard and the checks only. The Lead's instructions stay out of the project.
    "team": {"enabled": True},
    "lead": {"provider": "claude", "name": "Lead", "language": "en"},
    "roles": {
        "planner": {"providers": ["claude", "codex", "agy"]},
        "implementer": {"providers": ["agy", "claude", "codex"]},
        "qa": {"providers": ["codex", "claude", "agy"]},
    },
    # models.<provider>.<role>.<size> = model name. Empty means "the CLI's default".
    "models": {
        provider: {role: {size: "" for size in SIZES} for role in ROLES} for provider in PROVIDERS
    },
    # allowed_models.<provider> = the models the Lead may pick for a role, with a reason.
    "allowed_models": {provider: [] for provider in PROVIDERS},
    # router.step_up: after a failed fix or QA the Implementer moves one step up (a
    # stronger allowed model on router.ladder.<provider>, weakest first, or more effort).
    "router": {"step_up": True, "ladder": {}},
    # Token budget caps are off by default (spend is still tracked and shown per agent).
    # Set budget.enabled = true to enforce a hard stop when budget.<S|M|L> (> 0) is reached.
    "budget": {"enabled": False, "S": 60000, "M": 400000, "L": 1200000},
    # Token efficiency preset:
    # - auto: analyzes task size, scope & risk (0 tokens) to pick fast / balanced / thorough
    # - fast: zero-token gates instead of QA on S and M while no risk is found (lowest
    #   tokens). A medium task still shows you a plan first, and a risk always gets QA.
    # - balanced: Zero-MCP sub-agents + delta resume + compact diffs + Planner/QA on M/L
    # - thorough: full cross-vendor QA + full diffs + high/default effort
    "efficiency": {"mode": "balanced"},
    "limits": {
        "qa_rounds": 2,
        "build_fix_attempts": 3,
        "question_rounds": 3,
        "agent_timeout_min": 30,
        "build_timeout_min": 20,
    },
    "browser": {
        "tester": "user",
        "smoke_launch": False,  # after the checks: start the app, open it, look for errors
        "smoke_paths": ["/"],  # the pages it opens
        "accessibility": False,  # with the smoke launch: axe-core, when the project has it
        "headless": True,  # false: watch the browser while an agent tests
        "executable": "",  # Chrome, Edge or Chromium ("" = the first one found)
        "port": 9377,  # the test browser's debugging port, on this computer only
        "session_minutes": 30,  # how long an agent's browser test may take
        "e2e_regression": True,  # run the project's Playwright or Cypress tests first
        "e2e_account": "",  # the test account those tests use ("" = the first)
    },
    # git.account: the GitHub account a project uses ("" = the computer's own git identity).
    "git": {"allow_commit": False, "allow_push": False, "account": ""},
    "debug": {"enabled": True, "retention_days": 14},
    "privacy": {"allowed_providers": list(PROVIDERS)},
    # accounts.<id> = {login, name, email, host, ssh_key}. No tokens: gh keeps them.
    "accounts": {},
    # provider_profiles.<provider>.<id> = {dir, email}. Tokens stay in each CLI, never here.
    "provider_profiles": {provider: {} for provider in PROVIDERS},
    # providers.<provider> = default profile id for that CLI ("" = CLI default).
    "providers": {provider: "" for provider in PROVIDERS},
    # connections.<name> = your own MCP server; secrets are references (secret:<name>).
    "connections": {},
}

# The zero-token checks a change must pass before QA. Each runs only when the project has
# the tool set up.
DEFAULT_DONE = ("compile", "lint", "impacted_tests", "style", "detectors")

DEFAULT_PROJECT: dict[str, Any] = {
    "schema_version": SCHEMA_VERSION,
    "project": {"platforms": [], "backend_env": "staging"},
    "paths": {
        "secrets": list(DEFAULT_SECRETS),
        "protected": list(DEFAULT_PROTECTED),
        "generated": list(DEFAULT_GENERATED),
    },
    "locales": {"supported": ["en"]},
    "checks": {
        "definition_of_done": list(DEFAULT_DONE),
        # Deliberate mistakes in the changed lines, to see if the tests notice them:
        # auto (medium and large tasks), always, never.
        "mutation": "auto",
        "mutation_minutes": 3,  # the most time it may take
        # Call every new or changed endpoint without a login and as another user.
        "access": True,
        # Bug fixes: run the new tests on the old code, where one of them must fail.
        "proof": True,
        "access_public": [],  # addresses open on purpose, like "/api/shops/*"
        # Work outside a task: when Claude Code says it is done, the detectors read the
        # change, and critical findings go back to it once.
        "on_stop": False,
    },
    "web": {
        # The app a browser test opens. Empty values are found by themselves.
        "app": "",  # the package or folder, in a workspace with several apps
        "dev_command": "",  # how it starts; {port} is replaced with a free port
        "dev_url": "",  # a server that you run yourself, instead of dev_command
        "backend_command": "",  # another server the app needs, started before it
        "backend_url": "",  # where that server answers when it is ready
        "login_path": "",  # the page with the login form ("" = where the browser is)
        "login_origins": [],  # other sites that show your login form (a hosted login page)
        # The production build in the checks: auto (when the change can break it), always, never.
        "build": "auto",
        "bundle_budget_kb": 0,  # most JavaScript (gzip) a build may send; 0 = no limit
        "extra_checks": [],  # your own commands; each must end with exit code 0
    },
    "python": {
        "interpreter": "",  # the project's python ("" = its .venv or venv)
        "test_args": [],  # extra arguments for pytest or manage.py test
    },
    # Only for eval runs (web-harness eval run sets it): parts of the team to turn off,
    # to measure what each one is worth: planner, qa, checks, skills, code_map.
    "eval": {"off": []},
    # architecture.<platform> = a profile id, or "existing" for the project's own pattern.
    "architecture": {},
    # Where this project's tickets are and how they are written (see docs/tickets.md).
    "tickets": {
        "tool": "",  # linear, jira, zoho-sprints, github, youtrack, other; "" = none
        "server": "",  # the MCP server the Lead reads them with ("" = gh, or you paste them)
        "key": "",  # the ticket key prefix, like SR in SR-123
        "language": "english",  # english, mixed (title English), native, custom
        "native": "",  # the other language, for mixed and native
        "custom": "",  # your own rule, for custom
        "style": "",  # how the team writes tickets, summed up by the Lead with your OK
    },
    # The code map (Graphify, on this computer, code only, no AI): see docs/code-map.md.
    "map": {"enabled": False},
}


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Return a new dict: `override` wins; nested tables are merged key by key."""
    out = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def team_on(cfg: dict[str, Any]) -> bool:
    """Whether a Lead and a team work here, or only the guard and the checks."""
    return cfg.get("team", {}).get("enabled", True) is not False


def is_local(url: str) -> bool:
    """A server on this computer: the only kind a browser test opens."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    return parts.scheme in ("http", "https") and (
        host in ("localhost", "127.0.0.1", "::1") or host.endswith((".localhost", ".test"))
    )


def _web_problems(web: dict[str, Any], python: dict[str, Any]) -> list[str]:
    problems = []
    if web.get("build", "auto") not in ("auto", "always", "never"):
        problems.append("web.build must be auto, always or never")
    budget = web.get("bundle_budget_kb", 0)
    if not isinstance(budget, int) or isinstance(budget, bool) or budget < 0:
        problems.append("web.bundle_budget_kb must be 0 (no limit) or a positive whole number")
    for key in ("dev_url", "backend_url"):
        if web.get(key) and not is_local(str(web[key])):
            problems.append(f"web.{key} must be on this computer (localhost)")
    for origin in web.get("login_origins") or []:
        if not re.fullmatch(r"https?://[\w.-]+(?::\d+)?", str(origin)):
            problems.append(f"web.login_origins: {origin} is not an origin like https://host")
    for table, key, value in (
        ("web", "extra_checks", web.get("extra_checks", [])),
        ("web", "login_origins", web.get("login_origins", [])),
        ("python", "test_args", python.get("test_args", [])),
    ):
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            problems.append(f"{table}.{key} must be a list of texts")
    return problems


def validate(cfg: dict[str, Any]) -> list[str]:
    """Return human-readable problems. An empty list means the config is valid."""
    problems: list[str] = []
    lead = cfg.get("lead", {})
    if lead.get("provider") not in PROVIDERS:
        problems.append(f"lead.provider must be one of {', '.join(PROVIDERS)}")
    allowed = cfg.get("privacy", {}).get("allowed_providers", list(PROVIDERS))
    for name in allowed:
        if name not in PROVIDERS:
            problems.append(f"privacy.allowed_providers has an unknown provider: {name}")
    for role in ROLES:
        chain = cfg.get("roles", {}).get(role, {}).get("providers", [])
        if not chain:
            problems.append(f"roles.{role}.providers is empty")
        for name in chain:
            if name not in PROVIDERS:
                problems.append(f"roles.{role}.providers has an unknown provider: {name}")
        if chain and not any(name in allowed for name in chain):
            problems.append(f"roles.{role}: none of its providers is allowed for this project")
    tester = cfg.get("browser", {}).get("tester", "user")
    if tester not in TESTERS:
        problems.append(f"browser.tester must be one of {', '.join(TESTERS)}")
    minutes = cfg.get("browser", {}).get("session_minutes", 30)
    if not isinstance(minutes, int) or isinstance(minutes, bool) or not 1 <= minutes <= 120:
        problems.append("browser.session_minutes must be a whole number from 1 to 120")
    port = cfg.get("browser", {}).get("port", 9377)
    if not isinstance(port, int) or isinstance(port, bool) or not 1024 <= port <= 65535:
        problems.append("browser.port must be a whole number from 1024 to 65535")
    checks = cfg.get("checks", {})
    if checks.get("mutation", "auto") not in ("auto", "always", "never"):
        problems.append("checks.mutation must be auto, always or never")
    minutes = checks.get("mutation_minutes", 3)
    if not isinstance(minutes, int) or isinstance(minutes, bool) or not 1 <= minutes <= 60:
        problems.append("checks.mutation_minutes must be a whole number from 1 to 60")
    for key in ("access", "proof", "on_stop"):
        if not isinstance(checks.get(key, False), bool):
            problems.append(f"checks.{key} must be true or false")
    public = checks.get("access_public", [])
    if not isinstance(public, list) or not all(isinstance(item, str) for item in public):
        problems.append("checks.access_public must be a list of texts")
    problems += _web_problems(cfg.get("web", {}), cfg.get("python", {}))
    for part in cfg.get("eval", {}).get("off") or []:
        if part not in ("planner", "qa", "checks", "skills", "code_map"):
            problems.append(f"eval.off has an unknown part: {part}")
    if not isinstance(cfg.get("team", {}).get("enabled", True), bool):
        problems.append("team.enabled must be true or false")
    if not isinstance(cfg.get("map", {}).get("enabled", False), bool):
        problems.append("map.enabled must be true or false")
    budget_cfg = cfg.get("budget", {})
    if not isinstance(budget_cfg.get("enabled", False), bool):
        problems.append("budget.enabled must be true or false")
    eff_mode = cfg.get("efficiency", {}).get("mode", "balanced")
    if eff_mode not in EFFICIENCY_MODES:
        problems.append(f"efficiency.mode must be one of {', '.join(EFFICIENCY_MODES)}")
    for size in SIZES:
        value = budget_cfg.get(size)
        if value is not None and (
            not isinstance(value, int) or isinstance(value, bool) or value < 0
        ):
            problems.append(f"budget.{size} must be 0 (no limit) or a positive whole number")
    # Late: the guard loads this module before every tool call, and never validates.
    from .. import architecture

    problems += architecture.problems(cfg)
    from .. import accounts, tickets  # late: they import the core, which imports this module
    from ..mcp import connections

    problems += accounts.problems(cfg)
    problems += connections.problems(cfg)
    problems += tickets.problems(cfg)
    from ..providers import models, profiles  # late: the providers package imports this module

    problems += models.problems(cfg)
    problems += profiles.problems(cfg)
    return problems


def warnings(cfg: dict[str, Any]) -> list[str]:
    """Things that are allowed but deserve attention."""
    notes: list[str] = []
    if not team_on(cfg):
        return notes
    allowed = cfg.get("privacy", {}).get("allowed_providers", list(PROVIDERS))
    roles = cfg.get("roles", {})
    impl = [n for n in roles.get("implementer", {}).get("providers", []) if n in allowed]
    qa = [n for n in roles.get("qa", {}).get("providers", []) if n in allowed]
    if impl and qa and VENDOR.get(impl[0]) == VENDOR.get(qa[0]):
        notes.append(
            "The first QA provider has the same vendor as the first implementer. "
            "Reviews are stronger when the vendors differ."
        )
    return notes
