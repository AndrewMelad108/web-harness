# MCP servers

MCP servers give agents extra tools, such as a browser, or the errors of a
running Next.js app. Each agent CLI keeps its own list of servers in its
own format, so a server you add to one CLI is missing from the others.

web-harness keeps one definition per server and writes it into the project config of
every agent CLI the project allows:

| CLI | Project file | Notes |
|---|---|---|
| Claude Code | `.mcp.json` | `claude -p` loads it without asking; an interactive session asks you once. |
| Codex | `.codex/config.toml` | Codex reads it only in projects you trust. web-harness writes one marked block and leaves the rest of the file alone. |
| Antigravity | `.agents/mcp_config.json` | Tools from servers that are not configured run in Ask mode. |

Ticket trackers have their own page: [tickets.md](tickets.md). Other servers that are
not in the catalog are [connections](connections.md): import them once, then `web-harness mcp add <name>`
writes them for every CLI of a project the same way.

## What fits your project

`web-harness setup project` offers the core servers for your platforms, and adds them
when you say yes. `web-harness mcp` shows them at any time:

```text
Recommended for this project:
  playwright (Microsoft, Apache-2.0): lets an agent use your app in the harness's private browser (click, type, look) and save screenshots as evidence, in a browser test you approved
    added for claude, codex, agy
Optional for this project:
  eslint (the ESLint team, Apache-2.0): lints files with your project's own ESLint and rules
    not added
```

## The catalog

| Server | From | Platforms | When |
|---|---|---|---|
| `playwright` | [Playwright MCP](https://github.com/microsoft/playwright-mcp) (Microsoft, Apache-2.0), Node.js 20 or newer | every platform | core: [browser tests](browser-testing.md) |
| `next-devtools` | [Next.js DevTools MCP](https://github.com/vercel/next-devtools-mcp) (Vercel, MIT) | Next.js; reading a running app needs Next.js 16 or newer | core |
| `svelte` | [Svelte MCP](https://svelte.dev/docs/mcp/overview) (the Svelte team, MIT) | Svelte, SvelteKit | core |
| `angular-cli` | [the Angular CLI's MCP server](https://angular.dev/ai/mcp) (the Angular team, MIT), started read-only | Angular | core |
| `eslint` | [ESLint MCP](https://eslint.org/docs/latest/use/mcp) (the ESLint team, Apache-2.0) | JavaScript frameworks and Node.js | optional: the harness already runs ESLint on every change |
| `nuxt` | [Nuxt MCP](https://nuxt.com/docs/guide/ai/mcp) (remote, the Nuxt team) | Vue with Nuxt | optional |
| `astro-docs` | [the Astro documentation server](https://docs.astro.build/en/guides/build-with-ai/) (remote, the Astro team) | plain web, Astro | optional |
| `chrome-devtools` | [Chrome DevTools MCP](https://github.com/ChromeDevTools/chrome-devtools-mcp) (the Chrome DevTools team, Apache-2.0) | every platform with pages | optional: performance traces and Lighthouse; every use of a page asks |
| `web-harness` | web-harness itself (`web-harness mcp serve`) | every platform | added by `web-harness test-accounts add`: its one tool logs the tester in with a [test account](browser-testing.md#logging-in-test-accounts) |
| `linear` | [Linear's MCP server](https://linear.app/docs/mcp) (remote, OAuth) | every platform: a ticket tracker | `web-harness tickets` |
| `atlassian` | [Atlassian Rovo MCP](https://github.com/atlassian/atlassian-mcp-server) (remote, OAuth), Jira and Confluence Cloud | every platform: a ticket tracker | `web-harness tickets` |

- Every local server is pinned (`npx -y @playwright/mcp@0.0.88`, never `@latest`). A newer
  version comes with a new web-harness release, after its tools are reviewed again.
- Telemetry is off where a server has it: Next.js DevTools (`NEXT_TELEMETRY_DISABLED=1`), the
  Angular CLI (`NG_CLI_ANALYTICS=false`) and Chrome DevTools (`--no-usage-statistics`,
  and `--no-performance-crux`, so your pages' addresses are not sent to the Chrome UX report).
- `playwright` connects only to the browser the harness starts for a browser test
  (`--cdp-endpoint http://127.0.0.1:9377`, or your `browser.port`), never to your own. When
  no test runs, there is nothing for it to connect to.
- `chrome-devtools` opens its own empty Chrome profile (`--isolated`).
- `nuxt` and `astro-docs` are remote: the agents' searches go to nuxt.com and
  docs.astro.build.
- A server you already added yourself, under its name or a common other name such as
  `playwright-mcp`, is found and left alone instead of being added twice.

## Commands

```bash
web-harness mcp                       # the catalog for this project, and what is added
web-harness mcp add --recommended     # the core servers for your platforms
web-harness mcp add eslint            # one server by name
web-harness mcp remove eslint
web-harness mcp check                 # is everything still in place?
```

`add` and `remove` print the exact change to each file as a diff and ask first (`--yes`
skips the question). They wait until no task is open. When the Lead runs them for you,
the guard asks for your approval first. Start a new agent session afterwards: CLIs load
their MCP servers when a session starts.

## How your files are kept safe

- Only the CLIs in `privacy.allowed_providers` get the servers.
- A file web-harness cannot read safely (broken JSON or TOML, an unexpected shape, or a
  change that would leave Codex unable to read its config) is not touched, and you are
  told why.
- Your own servers and settings stay as they are. An entry you edit after it was added
  becomes yours: web-harness no longer changes or removes it.
- Before each change the old file is copied to `.web-harness/backups/mcp-<time>/`.
- A file web-harness creates stays on your computer (`.git/info/exclude`). A file your
  team keeps in git is changed like any other file, and you decide whether to commit it;
  `mcp add` says so first.
- `mcp remove`, and `web-harness uninstall`, take out only what web-harness added.
  A file it created is deleted again; your own file is given back as it was, byte for
  byte, when nothing else changed in it.
- Doctor reports a server that another tool removed from a file, for example after an
  update of another agent kit rewrote `.agents/mcp_config.json`.

## What the guard does with MCP tools

In a project you set up, the guard checks every MCP tool call in all three CLIs, whatever
the server:

- **Browsers ask first.** Opening a page, clicking, typing, screenshots, page snapshots,
  performance traces: agents use a browser only when you ask. Reading documentation and
  linting do not ask. In your own browser (Claude in Chrome, the desktop app's browser)
  every tool asks, except the ones that only read the page that is open.
- **Read-only roles only read.** The Planner and QA may use tools that list, read or
  search. Anything else is refused.
- **Changes elsewhere ask first.** For servers outside the catalog, a tool that creates,
  updates, deletes, sends, posts or merges (a ticket, a message, a pull request) asks
  you, and so does anything that deploys, publishes, uploads or installs software. For
  the ticket trackers in the catalog, every tool that does not only read asks.
- **Files follow the file rules.** A tool that writes a file gets the same checks as an
  agent's own edits: no secrets, no guard files, no generated files, nothing for read-only
  roles.
- **The harness's own tool is the tester's.** `login_test_account` works only for the
  browser tester, during its browser test; everyone else is refused.
- **Catalog tools are known by name.** Every tool of the pinned Playwright, Next.js and
  Chrome DevTools versions is listed as read, browser or ask. Tools that run a script in
  the page or show what a request sent always ask. For other servers the guard reads the
  words of the tool's name, and when in doubt it does not count a tool as read-only.

Antigravity calls most MCP tools through one tool, `call_mcp_tool`, with the server and
tool in its arguments; the guard reads those, so the rules are the same in every CLI.

When the Planner, Implementer and QA run on Claude Code, they may use the reading tools of
the catalog servers without a prompt. Browser tools are never on that list, and neither
are the ticket trackers: the Lead reads the ticket and gives the team its text.

Outside a browser test, each browser action asks on its own. A
[browser test](browser-testing.md) you ask for covers its tester agent's clicks, typing and
screenshots on your app's own address, and nothing else: opening another site, running a
script in the page, reading the body of a request, and saving a file outside the test's
evidence folder are still refused.
