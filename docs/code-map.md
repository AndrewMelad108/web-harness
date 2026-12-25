# The code map and code intelligence

Agents spend most of their tokens finding code: they search, open a file, open the next
one. Two tools cut that down:

- **The code map** (every agent CLI): a graph of your code that agents ask where things
  are, built by [Graphify](https://github.com/Graphify-Labs/graphify) on your computer.
- **Code intelligence** (Claude Code only): Anthropic's language server plugins, so
  Claude sees the errors its edits cause right after each edit, before any build.

## The code map

Graphify reads your code with tree-sitter, in about 40 languages (TypeScript, JavaScript and
Python among them), and records every class and function, the calls
between them, the imports and the tests. Agents ask it short questions and open only the
files it points to:

```bash
web-harness map def OrderList        # the file and line where it is defined
web-harness map callers formatPrice  # every place that calls it
```

A lookup answers in tens of tokens; opening a file costs hundreds or thousands.

### What stays on your computer

- **Code only.** The map is built with `--code-only`: Graphify skips docs, PDFs and
  images, which it would otherwise send to an AI model to read.
- **No AI at all.** Every AI backend is turned off (`GRAPHIFY_BACKEND=none`), whatever API
  keys your computer has. Without that, Graphify could also call `claude -p` to name the
  map's groups.
- **No logs, no telemetry.** Graphify sends no telemetry. Its local log of questions is
  turned off (`GRAPHIFY_QUERY_LOG_DISABLE=1`).
- **Hidden from git.** The map lives in `.web-harness/map/`, which git ignores.

### Turning it on

`web-harness setup project` offers it. Later:

```bash
web-harness map on        # installs Graphify if needed, builds the map, turns it on
web-harness map           # on or off, its size and age, and the lookups
web-harness map update    # bring it up to date now (the team's turns do it on their own)
web-harness map off       # turn it off and delete the map
web-harness map install   # install or reinstall the reviewed Graphify version
```

Graphify is installed with `uv tool install graphifyy==0.9.129` (or pipx when uv is
missing). The PyPI package is **graphifyy**, with two y's: other `graphify*` packages are
not Graphify. It needs Python 3.11.5 to 3.14; uv brings its own. The doctor shows when the
installed version is not the reviewed one.

When the Lead runs `map on`, `map off` or `map install`, the guard asks you first.

### How the team uses it

Before each turn of the Planner, the Implementer and QA, the harness brings the map up to
date (only the files that changed are read again, in a second or two) and adds a short
section to the agent's instructions:

- **Planner**: find every place the request touches before planning.
- **Implementer**: look up a function's callers before changing its signature.
- **QA**: look up the callers and tests of each changed class or function.

The Lead is told about the map in `AGENTS.md`, for the questions you ask it directly.

### Lookups

| Command | Gives |
|---|---|
| `web-harness map def <Name>` | where a class or function is defined (file:line) |
| `web-harness map callers <Name>` | every place that calls it (`--depth 2`: callers of callers) |
| `web-harness map callees <Name>` | what it calls |
| `web-harness map tests <Name>` | the tests that exercise it |
| `web-harness map importers <file>` | the files that import a file or module |
| `web-harness map outline <file>` | a file's classes and functions, with line numbers |
| `web-harness map chain <from> <to>` | the call path from one function to another |
| `web-harness map path <from> <to>` | how two things connect |
| `web-harness map explain <Name>` | one thing and what it touches |
| `web-harness map affected <Name>` | what a change to it can break |
| `web-harness map query "<question>"` | the code around a question (`--budget` caps its tokens) |

Graphify's exit codes pass through: 0 found, 3 the name is ambiguous (the candidates are
listed; use `path::Name`), 4 not found.

### The guard

- Every agent, team agents included, may run the lookups and `web-harness map`: they
  only read the map. A name that starts with `-` is refused, so it cannot pass as one of
  Graphify's options.
- Only the Lead may run `map update`. `map on`, `map off` and `map install` ask you.
- `graphify` itself: its lookups are allowed; every other Graphify command asks you,
  because it changes Graphify's setup, writes files or can send files to an AI service
  (`graphify install`, `extract`, `add <url>`, `hook install`...).

### Limits

- The map is built from the code's syntax, not by compiling it. It can miss a link: a
  component used only in a template, a module loaded by a computed name, dependency injection
  or generated code. When ripgrep is installed, `callers` also searches the text and says
  when it shows a call the map lacks. Agents are told to read the file before they rely
  on an answer.
- Docs, designs and images are not in the map, by design.

## Code intelligence for Claude Code

Anthropic's official marketplace has a language server plugin per language. With the
plugin and its server installed, Claude Code:

- gets the errors and warnings of each file right after it edits it: a type error, a
  missing import, a wrong argument, before any build;
- can look up definitions, references and implementations by symbol, through its
  read-only `LSP` tool.

| Plugin | For | Server you install | Recommended |
|---|---|---|---|
| `typescript-lsp` | Next.js, React, Vue, Svelte, Angular, Node.js, plain web | `npm install -g typescript-language-server typescript@5` | yes |
| `pyright-lsp` | Python | `npm install -g pyright` | yes |

The TypeScript server reads `.ts`, `.tsx`, `.js` and `.jsx` files. Errors inside Vue and
Svelte templates come from the checks (`vue-tsc`, `svelte-check`) after each change.

```bash
web-harness lsp                     # the plugins that fit, and what is missing
web-harness lsp add typescript-lsp  # install a plugin for this project (asks you)
web-harness lsp remove typescript-lsp
```

`setup project` offers the plugins whose server is already installed. Plugins are
installed for this project only, with
`claude plugin install <plugin>@claude-plugins-official --scope local`. That writes
`.claude/settings.local.json`, your own settings for this project, which web-harness
hides from git on your computer. If Claude Code was never opened in a terminal on this
computer, its official marketplace is added first. Team agents (`claude -p`) load the
plugins too. The server starts the first time Claude edits a file of its language in a
session. The guard checks `LSP` calls like reads: secret files stay closed.

Codex and Antigravity have no such plugins; they get their errors from the checks the
harness runs after each change.
