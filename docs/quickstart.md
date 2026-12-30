# Quickstart

The whole team, in the same five steps for every web project. If you only want the guard and
the checks around Claude Code, read [Start in five minutes](five-minutes.md) instead: it is
what we suggest for everyday work and small tasks.

```bash
# 1. Install (Python 3.11+, git)
git clone https://github.com/AndrewMelad108/web-harness.git
pipx install ./web-harness

# 2. Once per computer: your CLIs, the Lead, the team, models, GitHub accounts, the guard
web-harness setup global

# 3. Once per project, from its folder
cd path/to/your/app
web-harness setup project

# 4. Check that everything is wired
web-harness doctor

# 5. Talk to your Lead in its CLI (claude, codex or agy)
claude
> Add an empty state to the orders page.
```

The first question of both setups is how you want to work. Pick **the whole team** in the
global one: its default on a new computer is the guard and the checks only. Each project then
starts from that answer and can choose again.

Setup asks every question once, with a default you can take by pressing Enter. You can
change any answer later with `web-harness config` or by asking the Lead.

You need at least one of Claude Code, Codex CLI and Antigravity CLI, signed in. With two or
three vendors, QA always comes from a different vendor than the code's author.

## What to have ready

| Your project | Have ready |
|---|---|
| Any JavaScript or TypeScript project | Packages installed with the project's own package manager (`npm ci`, `pnpm install`, `yarn` or `bun install`), and the Node version the project asks for |
| Any Python project | A virtual environment in `.venv` or `venv` with the project's packages, or `python.interpreter` set to the one you use; the test database reachable if your tests need one |
| Browser tests, `preview` and the smoke launch | Chrome, Edge or Chromium. Agent browser tests also need Node.js 20+ for Playwright MCP |

The harness never installs packages, never downloads tools and never runs migrations on
your database. When something is missing, the check says so and `doctor` shows how to fix it.

## What project setup asks

- whether the whole team works here, or only the guard and the checks. Without the team, setup
  skips the questions about the backend, the code map, test accounts, tickets and the Lead's
  instructions;
- which platforms it found (Next.js, React, Vue, Svelte, Angular, a Node.js server, a
  Python server, or plain HTML), and whether that is right;
- which architecture new code follows, or it says the one it found when the code is clean;
- whether the linters it found run in the checks, on the lines a change adds;
- which app browser tests open, when there are several, and the path of its login page;
- whether to open the app after the checks and look for errors (the smoke launch, off by
  default);
- the backend agents may use (never production) and which vendors may see the code;
- the GitHub account, the [Claude or Codex account](cli-accounts.md), the code map, the agent skills and MCP servers that fit, test
  accounts, where the tickets are, and the Lead's instructions in `AGENTS.md` and
  `CLAUDE.md`.

Who tries a finished change (you, an agent, or both) is a global question.

## What you get

- **JavaScript and TypeScript**: types on the code a change reaches, lint on new lines,
  formatting, related tests, the production build when the change can break it, and
  translations that exist in every language. See
  [JavaScript and TypeScript](platforms/javascript.md).
- **Python**: syntax, lint on new lines, formatting, mypy, Django's own checks, missing
  migrations, and the tests that reach the change. See [Python](platforms/python.md).
- **Everywhere**: the detectors (web security, server and browser boundary, migrations,
  test tampering, secrets, accessibility, duplicate libraries and more).

Try the checks on your own changes, without any agent:

```bash
web-harness check
```

The same checks can run [on every pull request](ci.md#on-a-pull-request), and
[each time Claude Code finishes](ci.md#when-claude-code-says-it-is-done).

## Your first tasks

- **Small** ("fix the typo on the login page"): one agent changes it, the checks run, and
  you get a short report.
- **Medium or large** ("add search to the orders list"): the Planner may ask questions,
  then shows a short plan with acceptance criteria. Approve it, and the Implementer, the
  checks and QA (another vendor) run in the background. You get a review pack with what was
  verified and what was not.
- **Test it** in your browser (the default): `web-harness preview` starts the app, opens it
  in a private browser and notes its errors while you click. Or ask the Lead: "try it in a
  browser and send screenshots". See [browser testing](browser-testing.md).
- **Decide**: close it, ask for a change, or roll it back. Commits and pushes happen only if
  you allowed them in setup and say so.

After a few tasks, `web-harness metrics` shows what each one cost and how often the work
came back. See [Evals](evals.md).
