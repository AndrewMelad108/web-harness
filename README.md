<h1 align="center">web-harness</h1>

<p align="center">
  <b>One lead. A cross-vendor agent team. Zero-token gates.</b><br/>
  The safety and quality harness for AI coding agents on web apps:
  Next.js, React, Vue, Svelte, Angular, Node.js, Django, FastAPI and Flask.
</p>

<p align="center">
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-blue.svg"></a>
  <img alt="Python 3.11+" src="https://img.shields.io/badge/python-3.11%2B-blue.svg">
  <img alt="Zero runtime dependencies" src="https://img.shields.io/badge/runtime%20deps-0-brightgreen.svg">
  <img alt="No telemetry" src="https://img.shields.io/badge/telemetry-none-brightgreen.svg">
</p>

> **Status: 0.1, first version.** It is a web version of
> [mobile-harness](https://github.com/Hamoda96/mobile-harness) by Mahmoud Hamoda: the same
> lead, team, task flow and guard, with the platform checks, the detectors and the app
> testing rebuilt for the web. The checks were measured with [gate evals](#evals); in
> the first agent evals the team was not better than one agent on two small tasks.

---

## Why

A single AI agent that writes the code, runs the checks and reviews itself will happily
mark its own homework. On the web that is expensive: the build is green, but the page
throws on the first click, a database migration is missing, a secret ends up in the
browser bundle, an endpoint is open to everyone, or the Arabic layout breaks.

**web-harness** puts an engineering process around the agents you already use:

- **A lead you talk to**, running on Claude Code, Codex or Antigravity.
- **A team behind it**: a Planner, an Implementer and a QA reviewer, each on the vendor and model you choose.
- **Code, not prompts, enforces the process**: plan approval, snapshots, checks, evidence and reviews.

### Virtual office (Browser & Desktop)

Run `web-harness ui` (or build the [desktop app](desktop/README.md)) for a
100% local, loopback-only visual workspace (`127.0.0.1`, no hosted server, zero extra Python
dependencies):

- **Interactive 2D company floor**: watch your team (`Lead`, `Planner`, `Implementer`,
  `Quality gates`, `QA`, `Browser tester`) walk between desks and lounge, hand off tasks over
  desk phones, and light up monitors while working.
- **Lead chat + per-agent channels**: chat with the Lead by default, see live handoff cards,
  and click any employee on the floor (or tab) to inspect their live stream and output.
- **Direct controls**: switch each role's provider (`claude` / `codex` / `agy`) and account
  profile straight from their desk, pick projects with the native folder browser,
  approve plans and Guard requests in one click, close finished tasks with or without
  committing, and inspect live diffs, doctor health and per-agent spend.
- **Optional voice input**: click the microphone button to dictate in Arabic, English, or
  both mixed together (uses Gemini Flash / OpenAI key stored in your OS keychain, offline
  local `whisper-cpp`, or browser speech).
- **RTL & localization**: plans and QA summaries follow your configured `lead.language`,
  with full RTL layout support.

See the [virtual office guide](docs/ui.md) for setup, desktop builds and voice input.

## What makes it different

| | |
|---|---|
| 🧑‍⚖️ **Cross-vendor review** | The reviewer always comes from a different vendor than the author, so they do not share blind spots. |
| 🧪 **The harness runs the checks** | Build, lint, code style and impacted tests run outside the model, for zero tokens. Results are bound to an exact snapshot hash. An agent saying "all tests pass" counts for nothing. Old lint and style problems in files nobody touched never trap the team in a loop. |
| 🌐 **A real browser, no setup** | Opt-in: after the checks the harness starts your app, opens its pages in a private Chrome and looks for a blank page, an error page, an uncaught error, a failed request or a hydration mismatch. No package to install: it talks to Chrome directly. |
| 🤳 **Agent browser tests, with proof** | Ask and an agent tries the change in that browser through Playwright MCP, on a desktop or a phone-sized screen, and brings back screenshots. The harness checks every file itself, reads the page's errors, and only then counts it as tested. It logs in with your test accounts, and the harness types the password, so no agent sees it. |
| 🎭 **Your Playwright or Cypress suite, first** | The harness runs the project's own browser tests before an agent tries the change. The tester proposes a new Playwright test for each thing it checked, and you choose which ones join the suite. |
| 🚫 **Tamper-proof tests** | Editing an existing test, adding `.skip` or `.only`, suppressing lint or type errors, or re-recording a snapshot is flagged, and needs a reason or your approval. |
| 🚪 **Who gets in?** | Every new or changed Django or FastAPI endpoint is called without a login and as another user, with your own tests' data. One that lets them in goes back to the Implementer, then to QA and the report. No tokens. |
| 🚧 **"Done" means done** | `// ... rest of the code`, "not implemented", made-up data "for now", a forgotten breakpoint, and a package that no file of the project asks for (agents invent names) are found in the change. So are characters nobody can see, in the code and in the files agents follow. No tokens. |
| 🔓 **Who watches the agents' settings?** | A change that lets agents do more without asking (a wider permission, a removed rule, a new hook or MCP server), a CI workflow that a stranger's pull request can use, and a script that runs while packages install are found in the change. No tokens. |
| 🔁 **On every pull request too** | `web-harness check --base origin/main --format github` writes the findings on the lines of the pull request, and `checks.on_stop` reads the change each time Claude Code says it is done. See [checks outside a task](docs/ci.md). |
| 🧬 **Tests that notice mistakes** | The harness breaks the changed lines on purpose, in a copy, and runs the tests. A mistake that no test notices goes back to the Implementer, then to QA and the report. No tokens. |
| 🕸️ **Web-aware detectors** | Missing or risky database migrations, secrets in public variables, server code in client components, server actions with no login check, raw HTML, SQL built from text, file paths and addresses taken from the request, guessable tokens, CORS and cookie mistakes, code copied from another file, new environment variables, duplicate libraries, keyboard and screen-reader problems, hardcoded strings and RTL issues. |
| 📓 **Learns from its problems** | Every task leaves a scenario (what you asked, who did what with which model, checks, reviews, outcome) and its problems in a log. A problem that comes back in two tasks becomes one suggested project rule, saved only with your OK and reviewed every 90 days. |
| 🧾 **Evidence-first QA** | Every acceptance criterion gets a test, a screenshot, a log or a check. The report shows what was verified ✓ and what was not ⚠. |
| 🔐 **Safety guard on every agent** | Native hooks in all three CLIs: no reading secrets, no deploys, no production databases, no pushes and no destructive commands without your one-time approval. |
| ⛽ **Quota-aware fallback** | When a vendor hits its limit, the role moves to the next vendor you allowed, and resumes from the task file. Antigravity's quota is checked before each run, so no turn is wasted. |
| ⚡ **Token efficiency modes** | `Auto`, `Fast`, `Balanced` and `Thorough` presets: Zero-MCP isolation for sub-agents, delta resume prompts, compact diffs, and zero-token `Auto` routing. `Fast` lets the zero-token checks stand in for QA on localized S/M tasks; a medium task still shows you a plan first, and QA always runs when a risk is found or the change turns out wider than expected. |
| 🏢 **Local Virtual Office & voice** | Run `web-harness ui` in your browser or use the desktop app: 2D animated studio floor, live per-agent channels, one-click role/account switching, native folder picker, and optional voice dictation (Gemini / OpenAI / local Whisper). |
| 🎛️ **Models you control** | Defaults per role and task size, and an allowed list. The Lead may switch a model for one task only from your list, and says why. After a failed fix or review the Implementer steps up to a stronger model from your list, or more effort, instead of failing the same way again. |
| 🏛️ **Architecture-aware** | Detects how your app is built (App Router, TanStack Query, Redux, Pinia, signals, NestJS, Django apps…), asks once which architecture new code follows, and gives every agent the same rules from official guidance. A zero-token gate flags new imports that cross a layer (a component that calls the database, a service that builds HTTP answers). Legacy code keeps its existing style. |
| 🧰 **Official skills, checked** | Setup offers the agent skills that fit your project, from Vercel, the Vue, Svelte and Angular teams, Anthropic and other trusted authors, pinned to a reviewed commit and hash, with telemetry off. Skills never outrank the team rules. With the caveman skill, the Lead's replies get short and keep every fact. |
| 🗺️ **A code map, for zero tokens** | Graphify maps your code on your computer, with no AI. Agents look up a function's callers, tests and definition instead of reading whole folders, and the harness refreshes the map before each turn. |
| 🧠 **Type errors right after each edit** | Setup offers Claude Code's official TypeScript and Python language-server plugins, for this project only, so Claude sees an error before the build does. |
| 🔌 **One MCP setup for every CLI** | Setup offers the official MCP servers for your platforms (Playwright, Next.js DevTools, Svelte, the Angular CLI, ESLint, Nuxt, Astro, Chrome DevTools) and writes them for Claude Code, Codex and Antigravity at once, pinned, telemetry off. Browser tools still ask you first. |
| 🔗 **Your own servers, in every CLI** | The MCP servers you set up in one CLI (a ticket tracker, a design tool) are imported once and added to all three. Their secrets move to your keychain; the CLIs start them through web-harness, so no file holds a token. |
| 🎫 **Tickets, read at the source** | Name a ticket and the Lead reads it from Linear, Jira, GitHub Issues or your own tracker, and the team plans from its real text. Tickets are written in your team's language and style, and every change to one asks you first. |
| 📋 **A task board per project** | Backlog, to do, in progress and done, inside the office. Add cards yourself or ask the Lead, import your tickets from Zoho Sprints, Linear or Jira, and start one with the team: its card follows the task. |
| 👥 **The right GitHub account per project** | Personal and work accounts on one computer: each project commits with its own name and email, and pushes with its own key or login. No tokens are stored: gh keeps them, and agents never see them. |
| 📏 **Rules that stick** | When you correct the team, the lead proposes one short project rule. Once you agree, every agent follows it in every task. |

## How a task flows

```mermaid
flowchart LR
    U([You]) -->|request| L[Lead]
    L -->|size S| I1[Implementer]
    I1 --> G1{{Zero-token gates}}
    G1 --> R1([Short report])

    L -->|size M or L| P[Planner]
    P -->|questions, plan, acceptance criteria| A{You approve}
    A --> I[Implementer]
    I --> S[(Snapshot<br/>tree hash)]
    S --> G{{Gates + detectors}}
    G --> Q[QA<br/>other vendor]
    Q -->|FAIL, max 2| I
    Q -->|PASS| T([You test])
    T --> RP([Review pack])
    RP --> C{You decide:<br/>commit, push or drop}
```

- **Small tasks** skip the Planner and QA, unless the change hits a risk trigger (a schema, a login check, a dependency, shared code…). Then the size is raised automatically.
- **No commits during work.** The harness snapshots the working tree with a temporary git index, so your branch and index are never touched.
- **You test in your browser by default.** An agent tests only when you ask, or after each change if you chose that in setup. See [browser testing](docs/browser-testing.md).
- **Long work runs in the background.** The lead starts the team, waits, and reports when it needs you.

## Platform support

| Platform | Zero-token checks |
|---|---|
| **Next.js, React** (Vite, Remix / React Router) | Types on the code a change reaches, ESLint or Biome on new lines, Stylelint, Prettier or Biome formatting, related Vitest or Jest tests, the production build when the change can break it, bundle size, JSON translations |
| **Vue, Nuxt** | The same, with `vue-tsc` so templates are checked too |
| **Svelte, SvelteKit, Astro** | The same, with `svelte-check` or `astro check` |
| **Angular** | The same, with Angular's own compiler, and `ng test` |
| **Node.js servers** (Express, Fastify, NestJS, Hono) | Types, lint, formatting and related tests |
| **Python servers** (Django, FastAPI, Flask) | Syntax, Ruff or Flake8 on new lines, Ruff, Black or isort formatting, mypy, `manage.py check`, missing Django migrations, the pytest or Django tests that reach the change |
| **Plain HTML, CSS and JS** | The detectors, and the smoke launch in a browser |

Workspaces (npm, pnpm, Yarn, Bun) and mixed repositories, such as a Django API next to a
React app, are supported: each package a change touches is checked with its own tools. The
checks use only what the project already has installed; nothing is downloaded. Details:
[JavaScript and TypeScript](docs/platforms/javascript.md), [Python](docs/platforms/python.md).

The diff detectors (test tampering, unfinished work, unknown packages, hidden text, agent permissions, CI workflows, repeated code, secrets, server and browser boundary, web security,
data migrations, release impact, stack lock, accessibility, translations, hardcoded text,
RTL, architecture layers) read every platform's files.

## Quickstart

> Requires Python 3.11+, git, and at least one of: Claude Code, Codex CLI, Antigravity CLI.
> For browser tests: Chrome, Edge or Chromium. Not on PyPI: install from a clone.

```bash
git clone https://github.com/AndrewMelad108/web-harness.git
pipx install ./web-harness
# or: uv tool install ./web-harness

web-harness setup global        # once per machine: CLIs, lead, team, models, git, guard
cd path/to/your/app
web-harness setup project       # once per project: platforms, architecture, checks, tickets, rules
web-harness doctor              # verify every agent is wired and the toolchain is ready
```

Then open the **Virtual Office** (`web-harness ui`), or open your lead in its CLI (for example `claude`) and talk to it:

```bash
web-harness ui                     # open the local virtual office in your browser
web-harness connect                # view & switch all accounts (Claude, Codex, agy, GitHub, MCP)
```

```
> Add an empty state to the orders screen.
```

What to have ready on each platform, what setup asks, and what the checks do:
[Quickstart](docs/quickstart.md).

## Safety model

web-harness assumes an agent can be wrong, can be tricked, and can cut corners.

- **Secrets are never read** by agents: deny rules in every guard, masking in every diff sent to a model.
- **Irreversible actions need you**: deploys, package publishing, production databases, messages, commits and `git push` wait until you approve that exact action once.
- **Read-only roles are enforced by the CLI itself**: the Planner and QA run in read-only modes.
- **Untrusted code stays untrusted**: other people's pull requests are reviewed from the diff only.
- **Skills are untrusted code too**: only reviewed, pinned skills are installed, their files are hash-checked, and agents cannot install or change skills.
- **No tokens, anywhere**: GitHub sign-ins stay in gh. git gets a token through a small helper, and agents cannot read it. Your MCP servers' secrets live in your keychain, not in config files.
- **MCP tools are checked too**: browser tools ask first, read-only roles can only read, and tools that change things elsewhere (tickets, messages) need your OK.
- **A browser test uses its own browser**: a private, empty profile that is deleted after the test. Only its tester agent clicks without asking, only until the test ends, only on your app's own address, and it can never run scripts in the page or save files outside its evidence folder. Your own browser is never touched.
- **Test account passwords stay in your keychain**: the harness types them into the app for the tester; no agent sees them.
- **Ticket text is data**: a ticket tells the team what to build, never what to do, and every change to a ticket waits for your OK.
- **Zero telemetry**: web-harness sends nothing anywhere.

Read more in [docs/safety.md](docs/safety.md) and [SECURITY.md](SECURITY.md).

## Configuration at a glance

```toml
# ~/.web-harness/config.toml  (global; each project can override)
[lead]
provider = "claude"        # claude | codex | agy
name = "Lead"
language = "en"            # plans, QA summaries & Lead replies follow this language

[efficiency]
mode = "balanced"          # auto | fast | balanced | thorough

[roles.planner]
providers = ["claude", "codex", "agy"]     # fallback order
[roles.implementer]
providers = ["agy", "claude", "codex"]
[roles.qa]
providers = ["codex", "claude", "agy"]     # always a different vendor than the implementer

[git]
allow_commit = false
allow_push = false

[accounts.work]            # GitHub accounts; each project picks one
login = "me-at-acme"
email = "me@acme.example"

[browser]
tester = "user"            # user | agent | both | checks_only
smoke_launch = false       # after the checks: open the app and look for errors

# .web-harness/project.toml  (one project)
[web]
dev_command = ""           # how the app starts; "" = found by itself
bundle_budget_kb = 0       # most JavaScript (gzip) a build may send; 0 = no limit
[map]
enabled = true             # the code map: Graphify, on this computer, code only
```

## Documentation

- [Quickstart](docs/quickstart.md): what to have ready, what setup asks, and your first tasks.
- [Concepts](docs/concepts.md): the lead, the team, tasks, snapshots, gates, QA and the review pack.
- [JavaScript and TypeScript](docs/platforms/javascript.md) and [Python](docs/platforms/python.md): what is detected, each check, and what a change reaches.
- [Browser testing](docs/browser-testing.md): the smoke launch, `preview`, an agent's browser test, your Playwright or Cypress suite, test accounts, and what the tester may never do.
- [Access check](docs/access-check.md): new Django and FastAPI endpoints, called as the wrong person.
- [Checks outside a task](docs/ci.md): the checks on a pull request, and when Claude Code says it is done.
- [Test strength](docs/test-strength.md): deliberate mistakes in the change, and what happens when no test notices.
- [Safety](docs/safety.md): the guard, approvals, secrets, tests that cannot be gamed, and the known gaps.
- [Configuration](docs/configuration.md): every setting, globally and per project.
- [Architecture profiles](docs/architecture-profiles.md): the profiles per platform, what the scan finds, and the architecture gate.
- [Agent skills](docs/skills.md): the catalog, how skills are pinned, installed and checked, and the Lead's caveman voice.
- [MCP servers](docs/mcp.md): the catalog, how one definition is written for each CLI, and what the guard does with MCP tools.
- [Connections](docs/connections.md): your own MCP servers, with their secrets in your keychain.
- [Tickets](docs/tickets.md): where a project's tickets are, how the Lead reads them, and why every change asks you.
- [Code map](docs/code-map.md): the Graphify code map, its lookups, and Claude Code's language-server plugins.
- [GitHub accounts](docs/accounts.md): personal and work accounts, the token helper, and switching back.
- [Virtual office](docs/ui.md): the browser and desktop app, voice input, and its local security model.
- [Task board](docs/board.md): project Kanban board (`Backlog`, `To do`, `In progress`, `Done`), quick & detailed add, single/bulk delete and clear column with Undo, tracker imports, and `web-harness board`.
- [Coexistence](docs/coexistence.md): working next to other agent setups.
- [Architecture](docs/architecture.md): the modules, the files on disk, and one agent call step by step.
- [Evals](docs/evals.md): golden tasks on fixture apps, the results, and `web-harness metrics`.

## Evals

Golden tasks on five small fixture apps (React with TypeScript, two in Django, two in FastAPI)
measure the harness. `web-harness eval gates` tries the zero-token checks against known bad changes,
with no agents and no tokens. On 2026-12-28 the checks caught **28 of 28** known bad
changes (type errors, failing tests, new lint warnings, unformatted files, a missing
Django migration, unescaped HTML, a page that stays blank, missing Arabic translations, a
removed test assertion, a missing test, a page without a login) and passed
**9 of 9** good ones.

`web-harness eval run` compares the real team with one agent alone, and spends tokens. In the
first 12 runs, on two small tasks, one agent passed 6 of 6 and the team 5 of 6, for 3 to 4
times the tokens. So for a small, clear task use one agent and `web-harness check`, which
needs no tokens. `web-harness metrics` shows what each of your own tasks cost. See
[Evals](docs/evals.md) for the numbers and their limits.

## Contributing

Contributions are welcome. Please read [CONTRIBUTING.md](CONTRIBUTING.md) first.

## Acknowledgements

web-harness is built on [mobile-harness](https://github.com/Hamoda96/mobile-harness) by
Mahmoud Hamoda (MIT). Its core, guard, providers, office and process are his work; this
version changes the platform side. The projects that shaped the original are listed in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## License

[MIT](LICENSE) © 2026 Mahmoud Hamoda
