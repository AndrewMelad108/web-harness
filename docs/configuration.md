# Configuration

Settings live in two TOML files. Project settings override global ones, key by key.

| File | Scope | Written by |
|---|---|---|
| `~/.web-harness/config.toml` | Every project on this machine | `web-harness setup global` |
| `.web-harness/project.toml` | One project | `web-harness setup project` |

Change a value without editing files:

```bash
web-harness config show                       # the effective settings
web-harness config get budget.M
web-harness config set budget.M 600000 --scope project
web-harness config set git.allow_commit true  # global by default
```

`team.enabled` works for one project or for all of them. When you change it inside a project,
the Lead's instructions there are added or taken out right away.

Invalid values are refused with the reason. When an agent asks to change a setting, the
guard asks you first.

## Global settings

```toml
[team]
enabled = true          # false: the guard and the checks only, and no Lead's instructions

[lead]
provider = "claude"     # who you talk to: claude | codex | agy
name = "Lead"           # how it introduces itself
language = "en"         # the language of its replies, in your words

[roles.planner]
providers = ["claude", "codex", "agy"]   # tried in this order
[roles.implementer]
providers = ["agy", "claude", "codex"]
[roles.qa]
providers = ["codex", "claude", "agy"]   # a different vendor than the implementer is tried first

# models.<provider>.<role>.<size>; empty means the CLI's default model.
# "We pick" in setup fills these for Claude; Codex and agy keep their own default.
[models.claude.planner]
S = "sonnet"
M = "opus"
L = "opus"

[allowed_models]        # the models the Lead may pick for one task, with a reason
claude = ["haiku", "sonnet", "opus"]
codex = ["gpt-6.2-sol", "gpt-6.1-terra"]   # see `web-harness models` for each CLI's list
agy = []                # empty: the Lead keeps the defaults

[router]
step_up = true          # after a failed fix or QA: a stronger allowed model, or more effort
[router.ladder]         # weakest first; Claude Code's is haiku, sonnet, opus, fable
codex = []              # empty: Codex steps up in effort only

[budget]                # tokens per task (input + output + cache writes)
enabled = false         # true: stop a task that passes its size's number
S = 60000
M = 400000
L = 1200000

[efficiency]
mode = "balanced"       # auto | fast | balanced | thorough

[limits]
question_rounds = 3     # rounds of Planner questions before it must assume
build_fix_attempts = 3  # fixes after failed checks
qa_rounds = 2           # fixes after a failed review
agent_timeout_min = 30  # one agent turn
build_timeout_min = 20  # one build check

[browser]               # see browser-testing.md
tester = "user"         # who tries a finished change: user | agent | both | checks_only
smoke_launch = false    # after the checks: start the app, open it and look for errors
smoke_paths = ["/"]     # the pages the smoke launch opens (8 at most)
accessibility = false   # with the smoke launch: axe-core, when the project has it
headless = true         # false: watch the browser while an agent tests
executable = ""         # Chrome, Edge or Chromium; "" = the first one found
port = 9377             # the test browser's debugging port, on this computer only
session_minutes = 30    # how long an agent's browser test may take (1 to 120)
e2e_regression = true   # run the project's Playwright or Cypress tests before the agent
e2e_account = ""        # the test account those tests use; "" = the first one

[git]
allow_commit = false    # may a finished task be committed when you ask?
allow_push = false      # may it be pushed when you ask?
account = ""            # set per project: the GitHub account it uses (see accounts.md)

[provider_profiles.claude.work]     # a second account for one CLI (see cli-accounts.md)
dir = "~/.claude-profiles/work"     # its own CLAUDE_CONFIG_DIR or CODEX_HOME; not for agy
email = "me@acme.example"           # the account you expect to be signed in there

[providers]             # which profile each CLI uses; a project can pick another
claude = ""             # "" = the CLI's own sign-in

[connections.zoho]      # your own MCP servers (see connections.md)
transport = "http"      # http (remote) or stdio (local)
url = "secret:zoho/url" # secret:<name> lives in your credential store; env:<VAR> also works

[accounts.work]         # your GitHub accounts; no tokens, gh keeps them
login = "me-at-acme"    # the GitHub user
name = "My Name"        # the name on commits
email = "me@acme.example"
host = "github.com"
ssh_key = ""            # the private key for SSH remotes, if any

[debug]
enabled = true          # a local log, secrets removed
retention_days = 14

[privacy]
allowed_providers = ["claude", "codex", "agy"]
```

## Project settings

```toml
[project]
platforms = ["next"]      # next, react, vue, svelte, angular, node, python, web;
                          # empty means detect each time
backend_env = "staging"   # agents never point the app at production

[web]                     # empty values are found by themselves
app = ""                  # the package or folder, when the project has several apps
dev_command = ""          # how the app starts; {port} is replaced with a free port
dev_url = ""              # a server you run yourself, instead of dev_command
backend_command = ""      # another server the app needs, started before it
backend_url = ""          # where that server answers when it is ready
login_path = ""           # the page with the login form, for example "/login"
login_origins = []        # other sites that show your login form
build = "auto"            # the production build in the checks: auto | always | never
bundle_budget_kb = 0      # most JavaScript (gzip) a build may send; 0 = no limit
extra_checks = []         # your own commands; each must end with exit code 0

[python]
interpreter = ""          # the project's python; "" = its .venv or venv
test_args = []            # extra arguments for pytest or manage.py test

[paths]
secrets = [".env", "**/.env.*", "**/*.pem", ".vercel/**", "..."]            # never read
protected = ["**/tsconfig*.json", "**/next.config.*", ".github/**", "..."]  # edits ask you
generated = ["**/node_modules/**", "**/dist/**", "**/.next/**", "..."]      # never edited

[architecture]            # what new code follows, per platform; see architecture-profiles.md
next = "app-router"       # a profile id, or "existing" for the project's own pattern

[locales]
supported = ["en", "ar"]  # new strings must exist in each

[checks]                  # remove a value to skip that check
definition_of_done = ["compile", "lint", "impacted_tests", "style", "detectors"]
mutation = "auto"         # do the tests notice mistakes? auto (M and L), always, never
mutation_minutes = 3      # the most time that may take; see test-strength.md
access = true             # call new endpoints as the wrong person; see access-check.md
proof = true              # bug fixes: the new test must fail on the old code
access_public = []        # addresses open on purpose, like "/api/shops/*"
on_stop = false           # read the change when Claude Code says it is done; see ci.md

[privacy]
allowed_providers = ["claude"]   # only these vendors may see this project's code

[git]
account = "work"          # set by `web-harness account use work`

[tickets]                 # see tickets.md
tool = "jira"             # linear, jira, zoho-sprints, github, youtrack, other; "" = none
server = "atlassian"      # the MCP server the Lead reads them with ("" = gh, or you paste)
key = "SR"                # the ticket key prefix
language = "mixed"        # english, mixed (title in English), native, custom
native = "Arabic"         # the other language, for mixed and native
custom = ""               # your own rule, for custom
style = ""                # how your team writes tickets, saved with your OK

[map]                     # see code-map.md
enabled = false           # the code map: Graphify, on this computer, code only, no AI

[eval]                    # only for eval runs; see evals.md. Never set it in a real project
off = []                  # parts a task runs without: planner, qa, checks, skills, code_map
```

Any global key can also be set per project, for example `[budget]` or `[git]`.

## Environment variables

| Variable | Meaning |
|---|---|
| `WEB_HARNESS_HOME` | Use another folder instead of `~/.web-harness` |
| `WEB_HARNESS_ROLE` | Set by web-harness for team agents; tells the guard who is acting |
| `WEB_HARNESS_TASK` | Set by web-harness for team agents; the task id |
