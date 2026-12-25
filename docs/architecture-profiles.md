# Architecture profiles

New code should look like it belongs in your app. web-harness reads how the project is
built, asks you once which architecture new code follows, and gives every agent the same
short rules. Code that already exists keeps its own style: agents do not refactor it unless
the task asks.

## The profiles

Each platform has a few profiles. One is recommended for new projects, based on the
platform's official guidance.

| Platform | Profiles |
|---|---|
| Next.js | **App Router with a data access layer** (recommended), Pages Router |
| React | **Feature folders with a query library** (recommended), Redux Toolkit and RTK Query |
| Vue | **Composition API with Pinia** (recommended), Options API |
| Svelte | **Runes with load functions** (recommended) |
| Angular | **Standalone components with signals** (recommended), NgRx store |
| Node.js server | **Routes, services and data access** (recommended), NestJS modules |
| Python server | **Django: rules in models and querysets** (recommended), Django: services and selectors, FastAPI or Flask: routers, services, data access |
| HTML, CSS, JS | **HTML first, small scripts** (recommended) |

You can also choose **the project's own pattern**. Then there is no profile: agents follow
the nearest existing code.

A profile is a short Markdown file in
[`src/web_harness/architecture/profiles/`](../src/web_harness/architecture/profiles/).
It has three parts:

- **Folders**: where the files of a new feature go.
- **Rules for agents**: 7 to 12 one-line rules. These are what the team is told.
- **How the scan recognizes it**: the signs the detector looks for.

Its header lists the official pages and well-known guides it is based on, and the date
they were last checked. To read one in full:

```bash
web-harness architecture list
web-harness architecture profile react/redux-toolkit
```

## What the scan finds

`web-harness setup project` and `web-harness scan` count the routes, components
or state units of each platform and match them to the profiles.

| Platform | What is counted |
|---|---|
| Next.js | Routes in `app/` and in `pages/`. |
| React | Redux Toolkit slices, and files that load data with TanStack Query, SWR or route loaders. MobX is found but has no profile. |
| Vue | Components with `<script setup>` and with the Options API. |
| Svelte | Components with runes. Svelte 4 syntax is found but has no profile. |
| Angular | NgRx reducers, effects and signal stores, and components with signals. Older components are found but have no profile. |
| Node.js server | NestJS classes, and route files: with their queries inside, or without. |
| Python server | Django apps, with or without `services.py` and `selectors.py`; FastAPI routers and Flask blueprints. |
| HTML, CSS, JS | HTML and Astro pages. |

The result is one of five states:

| State | Meaning | What setup asks |
|---|---|---|
| Clean | One pattern covers at least 80% of the code. | "New code follows *it*, like the existing code. OK?" |
| Mixed | Two or more patterns. | Which one new code follows. Old code keeps its own style either way. |
| Other | Mostly a pattern with no profile, for example MobX. | Keep the project's own pattern, or pick a profile. |
| New | Almost no code yet. | Which profile, with the recommended one first. |
| Unclear | Plenty of code, but no known pattern. | Keep the project's own pattern, or pick a profile. |

The scan also writes notes that help agents avoid the old mistakes, for example:

- Pages that start with `'use client'` in a Next.js app.
- React components that fetch inside `useEffect`, and small local stores (Zustand, Jotai).
- Shared state that is still in Vuex, Angular code that still uses NgModules.
- Database queries inside route files of a Node.js server.
- Files over 1,000 lines, and how many test files there are.

## Changing the choice

Run `web-harness setup project` again, or set it directly:

```bash
web-harness config set architecture.react redux-toolkit
web-harness config set architecture.python existing      # the project's own pattern
```

The choice is saved in `.web-harness/project.toml`:

```toml
[architecture]
react = "redux-toolkit"
python = "existing"
```

Doctor shows the choice for each platform, and warns when a platform has none.

## What the agents get

- **The Planner and the Implementer** get the rules of the chosen profile after the project
  rules. If the two conflict, your project rules win.
- **QA** gets the same rules. New code that breaks them is a finding: major when it puts
  data access or business rules in the UI, otherwise minor. Old code is not judged by
  them.
- **The Lead's instructions** in `AGENTS.md`, which every CLI reads, name the choice in one
  line.

The order, when instructions disagree: your words in the task, then the project rules, then
the architecture profile, then skills, then the defaults.

To see exactly what the agents are told:

```bash
web-harness architecture
```

## The architecture gate

Rules in a prompt can be ignored, so the most common mistakes are also checked on the
diff, for zero tokens, every time the gates run:

| Files | What the lines a change adds may not do |
|---|---|
| Components (in a `ui`, `components`, `views`, `widgets` or `templates` folder) | Import a database client (Prisma, Drizzle, TypeORM, Mongoose, `pg`, Redis...), or call the network by themselves (`fetch(`, axios, ky, got) |
| Domain (in a `domain`, `usecases`, `use-cases` or `entities` folder) | Import a framework: React, Next.js, Vue, Svelte, Angular, Express, Fastify, NestJS |
| A feature (`features/<name>/`) | Import the inside of another feature |
| Python services (`services.py`, `selectors.py`, or a folder with that name) | Import the web layer: `django.http`, `django.shortcuts`, REST framework views and responses, FastAPI, Flask |
| Django views (`views.py`, `apis.py`, `viewsets.py`, or a folder with that name) | Run SQL by themselves: `cursor()`, `.raw(`, `connection.execute(` |

Only new lines are read, so code that already breaks a rule does not fail the gate:
the existing code is the baseline. Test files are skipped.

A finding is **critical** (the gate fails and the Implementer fixes it) when you picked a
profile for that platform, and a **warning** (QA and the reviewer see it) when the
project follows its own pattern. When a line is right anyway, waive it with a reason:

```bash
web-harness task waive architecture:src/features/orders/components/OrderList.tsx:12 --reason "..."
```

## The project understanding file

`web-harness scan` writes `.web-harness/understanding.md`, the summary every agent
reads first. Each fact is tagged:

- **[confirmed]**: you chose it.
- **[detected]**: read from build files or code.
- **[unsure]**: a guess. Agents check it before relying on it.

Its sections:

| Section | What it holds |
|---|---|
| Platforms | The platforms found, and why. |
| Architecture | The choice for new code, what the scan found, and its notes. |
| JavaScript and TypeScript | The packages with their framework and version, the tools the checks use, the libraries already chosen, the package manager, translations and tests. |
| Python | The services with their framework, the tools the checks use, the libraries already chosen and the tests. |
| Conventions | The commit style, recent examples, branch prefixes, and the pull request and commit templates. |

Scan again after big changes: `web-harness scan`.

## The suggested commit message

web-harness never commits during work. When a task ends, the review pack suggests a
commit message in the project's own style, learned from the last 100 commits:

| Style found | Suggestion |
|---|---|
| Conventional Commits | `feat: add an empty state to orders`, or `feat(SR-12): ...` when tickets are used as scopes |
| Ticket first | `SR-12 Add an empty state to orders`, keeping the project's brackets or colon |
| Free text | `Add an empty state to orders` |

A ticket key is used only when your request names one with the project's prefix. If the
project puts tickets first and the request names none, the message shows where it goes, for
example `SR-<number> Add an empty state to orders`. The Lead offers this message when you
decide to commit, and you can change it.
