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
> testing rebuilt for the web.

---

## Why

A single AI agent that writes the code, runs the checks and reviews itself will happily
mark its own homework. On the web that is expensive: the build is green, but the page
throws on the first click, a database migration is missing, a secret ends up in the
browser bundle, an endpoint is open to everyone, or the Arabic layout breaks.

**web-harness** puts an engineering process around the agents you already use. It has three
parts:

- **The guard** stops an agent before it reads a secret, deploys, touches a production
  database or pushes. It works in Claude Code, Codex and Antigravity.
- **The checks** run your types, lint, tests and build on what changed, and then read the
  change for what agents often get wrong. They are code, not prompts, and use no tokens.
- **The team** is optional: a Lead you talk to, a Planner, an Implementer, and a QA reviewer
  from another vendor, with a plan that you approve first.

## Which way is for you

| | Guard and checks | The whole team |
|---|---|---|
| You talk to | Claude Code, as you do now | A Lead, in your CLI or in the [virtual office](docs/ui.md) |
| Good for | Everyday work and small, clear tasks | Large or risky changes that need a plan and a review |
| Tokens | None on top of your agent's own | About 3 to 4 times one agent alone |
| Start with | [Start in five minutes](docs/five-minutes.md) | [Quickstart](docs/quickstart.md) |

Start with the guard and the checks. In the [first evals](#evals) the team was not better than
one agent on two small tasks.

## Install

> Requires Python 3.11+, git, and at least one of: Claude Code, Codex CLI, Antigravity CLI.
> For browser tests: Chrome, Edge or Chromium. Not on PyPI: install from a clone.

```bash
git clone https://github.com/AndrewMelad108/web-harness.git
pipx install ./web-harness
# or: uv tool install ./web-harness

web-harness setup global        # once per computer: your CLIs, models, accounts and the guard
cd path/to/your/app
web-harness setup project       # once per project: platforms, checks and rules
web-harness doctor              # is everything wired?
```

Then work with your agent as usual, and before you commit:

```bash
web-harness check
```

For the team, open your Lead in its CLI (for example `claude`) or in the office
(`web-harness ui`), and ask:

```
> Add an empty state to the orders screen.
```

Setup asks first which of the two you want: the guard and the checks, or the whole team. Each
project can choose for itself, and you can
[change it later](docs/five-minutes.md#when-you-want-the-team) with one command.

## What it catches

- **Broken work**: type errors, new lint warnings, failing related tests, a production build
  that breaks, a missing Django migration, a translation that one language lacks.
- **Security mistakes**: what a visitor sends, followed across functions and files to the
  query, the shell or the page where it does harm; a secret in the browser bundle; an endpoint or
  a server action without a login check; a check that nobody waits for (`if (isAdmin(user))`,
  when it is async); a protection that the change took away.
- **Tests that prove nothing**: a weakened or skipped test, a bug fix whose test also passes
  on the old code, a deliberate mistake that no test notices.
- **Unfinished or invented work**: `// ... rest of the code`, made-up data, a package that does
  not belong to the project, a deleted file that something still imports.
- **Pages that do not work**: with a browser check you turn on, a blank page, an uncaught
  error or a failed request.
- **Agents with too much power**: a wider permission, a new hook, a CI workflow that a stranger
  can use.

The same checks run [on every pull request](docs/ci.md). Everything it does, with the full
list of checks per platform, is in [Features](docs/features.md).

## Platforms

- **JavaScript and TypeScript**: Next.js, React, Vue, Nuxt, Svelte, SvelteKit, Astro, Angular,
  and Node.js servers (Express, Fastify, NestJS, Hono). See
  [the checks](docs/platforms/javascript.md).
- **Python**: Django, FastAPI and Flask. See [the checks](docs/platforms/python.md).
- **Plain HTML, CSS and JS**: the detectors, and a launch in a browser.

Workspaces and mixed repositories are supported. The checks use only what your project already
has installed; nothing is downloaded.

## Safety

web-harness assumes an agent can be wrong, can be tricked, and can cut corners.

- **Secrets are never read** by agents, and are masked in every diff sent to a model.
- **Irreversible actions need you**: deploys, package publishing, production databases,
  messages, commits and `git push` wait until you approve that exact action once.
- **Passwords and tokens stay in your keychain**, or in gh. No agent sees them.
- **What agents read is data**: tickets, web pages and other people's pull requests never
  give orders.
- **Zero telemetry**: web-harness sends nothing anywhere.

What the guard stops, and what it cannot, is in [Safety](docs/safety.md). To report a problem,
see [SECURITY.md](SECURITY.md).

## Evals

Golden tasks on five small fixture apps measure the harness.

- **The checks** caught **28 of 28** known bad changes and passed **9 of 9** good ones, with no
  tokens (`web-harness eval gates`).
- **On real projects**, a critical finding stops 5% of 1,787 accepted commits, and 42% of 1,073
  published security fixes are noticed when they are taken away again. A hole in new code is mostly
  not found (4.5%), so keep reviewing.
- **The team** passed 5 of 6 runs on two small tasks, and one agent alone passed 6 of 6, for a
  third to a quarter of the tokens (`web-harness eval run`).

`web-harness metrics` shows what each of your own tasks cost. See [Evals](docs/evals.md) for
the numbers and their limits.

## Documentation

[The documentation index](docs/README.md) lists every page by what you want to do. The ones
most people need:

- [Start in five minutes](docs/five-minutes.md): the guard and the checks, without the team.
- [Quickstart](docs/quickstart.md): the whole team, what setup asks, and your first tasks.
- [Features](docs/features.md): everything it does.
- [Checks outside a task](docs/ci.md): on a pull request, and when Claude Code finishes.
- [Configuration](docs/configuration.md): every setting.
- [Safety](docs/safety.md): the guard, approvals, secrets and the known gaps.
- [Concepts](docs/concepts.md): the ideas behind the team.

## Contributing

Contributions are welcome. Please read [CONTRIBUTING.md](CONTRIBUTING.md) first.

## Acknowledgements

web-harness is built on [mobile-harness](https://github.com/Hamoda96/mobile-harness) by
Mahmoud Hamoda (MIT). Its core, guard, providers, office and process are his work; this
version changes the platform side. The projects that shaped the original are listed in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## License

[MIT](LICENSE) © 2026 Mahmoud Hamoda
