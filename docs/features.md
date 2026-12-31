# Features

Everything web-harness does, by theme, with the page that explains each part. "No tokens"
means the harness does it with code, without asking a model.

## Checks on every change

The harness runs these outside the model. An agent saying "all tests pass" counts for nothing.

| | |
|---|---|
| 🧪 **The harness runs the checks** | Build, lint, code style and impacted tests run outside the model, for zero tokens. Results are bound to an exact snapshot hash. Old lint and style problems in files nobody touched never trap the team in a loop. See [gates](concepts.md#gates). |
| 🕸️ **Web-aware detectors** | Missing or risky database migrations, secrets in public variables, server code in client components, server actions with no login check, raw HTML, SQL built from text, file paths and addresses taken from the request, guessable tokens, CORS and cookie mistakes, code copied from another file, new environment variables, duplicate libraries, keyboard and screen-reader problems, hardcoded strings and RTL issues. |
| 🧵 **From the visitor to the harm** | What a visitor sends is followed through variables, helpers and the project's own files, to the query, the shell, the file or the page where it does harm. A value that the code checks or cleans on its way is left alone. No tokens. See [JavaScript](platforms/javascript.md#the-detectors-that-matter-here) and [Python](platforms/python.md#the-detectors-that-matter-here). |
| 🚫 **Tamper-proof tests** | Editing an existing test, adding `.skip` or `.only`, suppressing lint or type errors, or re-recording a snapshot is flagged, and needs a reason or your approval. See [Safety](safety.md#tests-cannot-be-gamed). |
| 🐞 **A bug fix that is proven** | The new test also runs on the code from before the fix, in a copy. If it passes there too, it does not show the bug and goes back to the Implementer. No tokens. See [Test strength](test-strength.md#does-the-test-show-the-bug). |
| 🧬 **Tests that notice mistakes** | The harness breaks the changed lines on purpose, in a copy, and runs the tests. A mistake that no test notices goes back to the Implementer, then to QA and the report. No tokens. See [Test strength](test-strength.md). |
| 🕳️ **What is not there any more** | A login check, a validation or an error's handling that a change only takes away, and a deleted file, export, script or variable that something still names. It knows the checks that your project wrote itself, by the words in their names. No tokens. |
| 🚪 **Who gets in?** | Every new or changed Django or FastAPI endpoint is called without a login and as another user, with your own tests' data. One that lets them in goes back to the Implementer, then to QA and the report. No tokens. See [Access check](access-check.md). |
| 🚧 **"Done" means done** | `// ... rest of the code`, "not implemented", made-up data "for now", a forgotten breakpoint, and a package that no file of the project asks for (agents invent names) are found in the change. So are characters nobody can see, in the code and in the files agents follow. No tokens. See [Safety](safety.md#invented-packages-and-hidden-text). |
| 🔓 **Who watches the agents' settings?** | A change that lets agents do more without asking (a wider permission, a removed rule, a new hook or MCP server), a CI workflow that a stranger's pull request can use, and a script that runs while packages install are found in the change. No tokens. See [Safety](safety.md#what-agents-may-do-and-who-may-use-your-ci). |
| 🔁 **On every pull request too** | `web-harness check --base origin/main --format github` writes the findings on the lines of the pull request, and `checks.on_stop` reads the change each time Claude Code says it is done. See [Checks outside a task](ci.md). |

### What runs on each platform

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
[JavaScript and TypeScript](platforms/javascript.md), [Python](platforms/python.md).

The diff detectors read every platform's files: test tampering, unfinished work, unknown
packages, hidden text, agent permissions, CI workflows, repeated code, secrets, server and
browser boundary, web security, what a visitor sends (followed to the query, the shell or the file
where it does harm), endpoints, removed protection, things still used, hidden failures, async
mistakes, generated files, data migrations, release impact, stack lock, accessibility,
translations, hardcoded text, RTL and architecture layers. How they do on real projects is in
[Evals](evals.md#the-checks-on-real-projects).

## The guard

| | |
|---|---|
| 🔐 **Safety guard on every agent** | Native hooks in all three CLIs: no reading secrets, no deploys, no production databases, no pushes and no destructive commands without your one-time approval. It reads the scripts that a command starts too. See [Safety](safety.md). |

## Trying it in a browser

| | |
|---|---|
| 🌐 **A real browser, no setup** | Opt-in: after the checks the harness starts your app, opens its pages in a private Chrome and looks for a blank page, an error page, an uncaught error, a failed request or a hydration mismatch. No package to install: it talks to Chrome directly. |
| 🤳 **Agent browser tests, with proof** | Ask and an agent tries the change in that browser through Playwright MCP, on a desktop or a phone-sized screen, and brings back screenshots. The harness checks every file itself, reads the page's errors, and only then counts it as tested. It logs in with your test accounts, and the harness types the password, so no agent sees it. |
| 🎭 **Your Playwright or Cypress suite, first** | The harness runs the project's own browser tests before an agent tries the change. The tester proposes a new Playwright test for each thing it checked, and you choose which ones join the suite. |

All three are in [Browser testing](browser-testing.md).

## The team

| | |
|---|---|
| 🧑‍⚖️ **Cross-vendor review** | The reviewer comes from a different vendor than the author whenever you allow more than one, so they do not share blind spots. |
| 🧾 **Evidence-first QA** | Every acceptance criterion gets a test, a screenshot, a log or a check. The report shows what was verified ✓ and what was not ⚠. See [QA](concepts.md#qa). |
| 🎛️ **Models you control** | Defaults per role and task size, and an allowed list. The Lead may switch a model for one task only from your list, and says why. After a failed fix or review the Implementer steps up to a stronger model from your list, or more effort, instead of failing the same way again. See [Models](concepts.md#models). |
| ⛽ **Quota-aware fallback** | When a vendor hits its limit, the role moves to the next vendor you allowed, and resumes from the task file. Antigravity's quota is checked before each run, so no turn is wasted. See [limits and fallback](concepts.md#budgets-limits-and-fallback). |
| ⚡ **Token efficiency modes** | `Auto`, `Fast`, `Balanced` and `Thorough` presets: Zero-MCP isolation for sub-agents, delta resume prompts, compact diffs, and zero-token `Auto` routing. `Fast` lets the zero-token checks stand in for QA on localized S/M tasks; a medium task still shows you a plan first, and QA always runs when a risk is found or the change turns out wider than expected. |
| 📓 **Learns from its problems** | Every task leaves a scenario (what you asked, who did what with which model, checks, reviews, outcome) and its problems in a log. A problem that comes back in two tasks becomes one suggested project rule, saved only with your OK and reviewed every 90 days. See [Scenarios and problems](concepts.md#scenarios-and-problems). |
| 📏 **Rules that stick** | When you correct the team, the lead proposes one short project rule. Once you agree, every agent follows it in every task. See [Lessons become rules](concepts.md#lessons-become-rules). |

### How a task flows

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

- **Small tasks** skip the Planner and QA, unless the change hits a risk trigger (a schema, a
  login check, a dependency, shared code…). Then the size is raised automatically.
- **No commits during work.** The harness snapshots the working tree with a temporary git
  index, so your branch and index are never touched.
- **You test in your browser by default.** An agent tests only when you ask, or after each
  change if you chose that in setup. See [browser testing](browser-testing.md).
- **Long work runs in the background.** The lead starts the team, waits, and reports when it
  needs you.

## Your project and your tools

| | |
|---|---|
| 🏛️ **Architecture-aware** | Detects how your app is built (App Router, TanStack Query, Redux, Pinia, signals, NestJS, Django apps…), asks once which architecture new code follows, and gives every agent the same rules from official guidance. A zero-token gate flags new imports that cross a layer (a component that calls the database, a service that builds HTTP answers). Legacy code keeps its existing style. See [Architecture profiles](architecture-profiles.md). |
| 🗺️ **A code map, for zero tokens** | Graphify maps your code on your computer, with no AI. Agents look up a function's callers, tests and definition instead of reading whole folders, and the harness refreshes the map before each turn. See [Code map](code-map.md). |
| 🧠 **Type errors right after each edit** | Setup offers Claude Code's official TypeScript and Python language-server plugins, for this project only, so Claude sees an error before the build does. See [Code intelligence](code-map.md#code-intelligence-for-claude-code). |
| 🧰 **Official skills, checked** | Setup offers the agent skills that fit your project, from Vercel, the Vue, Svelte and Angular teams, Anthropic and other trusted authors, pinned to a reviewed commit and hash, with telemetry off. Skills never outrank the team rules. With the caveman skill, the Lead's replies get short and keep every fact. See [Agent skills](skills.md). |
| 🔌 **One MCP setup for every CLI** | Setup offers the official MCP servers for your platforms (Playwright, Next.js DevTools, Svelte, the Angular CLI, ESLint, Nuxt, Astro, Chrome DevTools) and writes them for Claude Code, Codex and Antigravity at once, pinned, telemetry off. Browser tools still ask you first. See [MCP servers](mcp.md). |
| 🔗 **Your own servers, in every CLI** | The MCP servers you set up in one CLI (a ticket tracker, a design tool) are imported once and added to all three. Their secrets move to your keychain; the CLIs start them through web-harness, so no file holds a token. See [Connections](connections.md). |
| 🎫 **Tickets, read at the source** | Name a ticket and the Lead reads it from Linear, Jira, GitHub Issues or your own tracker, and the team plans from its real text. Tickets are written in your team's language and style, and every change to one asks you first. See [Tickets](tickets.md). |
| 📋 **A task board per project** | Backlog, to do, in progress and done, inside the office and in `web-harness board`. Add cards yourself (quick or detailed) or ask the Lead, delete one, several or a whole column with Undo, import your tickets from Zoho Sprints, Linear or Jira, and start one with the team: its card follows the task. See [Task board](board.md). |
| 👥 **The right GitHub account per project** | Personal and work accounts on one computer: each project commits with its own name and email, and pushes with its own key or login. No tokens are stored: gh keeps them, and agents never see them. See [GitHub accounts](accounts.md). |
| 🪪 **The right CLI account per project** | Two Claude or Codex subscriptions on one computer: each project picks one. See [Claude, Codex and Antigravity accounts](cli-accounts.md). |

## The virtual office

Run `web-harness ui` (or build the [desktop app](../desktop/README.md)) for a 100% local,
loopback-only visual workspace (`127.0.0.1`, no hosted server, zero extra Python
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

See the [virtual office guide](ui.md) for setup, desktop builds and voice input.
