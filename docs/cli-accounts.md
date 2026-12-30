# Claude, Codex and Antigravity accounts

You may have two subscriptions to one CLI, for example a personal Claude account and one
from work. A **profile** gives each of them a short name, and each project picks one.

This page is about the accounts of the agent CLIs. For the GitHub account that commits and
pushes, see [GitHub accounts](accounts.md).

No token is stored: each CLI keeps its own sign-in, and web-harness only asks it who is
signed in.

## Add a second account

```bash
# Claude Code: a folder of its own for the second sign-in
web-harness profiles add claude work --dir ~/.claude-profiles/work --email me@acme.example
CLAUDE_CONFIG_DIR=~/.claude-profiles/work claude auth login

# Codex works the same way
web-harness profiles add codex work --dir ~/.codex-profiles/work
CODEX_HOME=~/.codex-profiles/work codex login
```

Without `--dir` the profile is the CLI's default sign-in (`~/.claude` or `~/.codex`).
`--email` is the account you expect there: web-harness warns you when another one is signed
in. When the guard is installed in the CLI, it is installed in the new folder too.

Antigravity has one sign-in at a time and no folder option. Its profile is only the email
you expect, and you switch with `agy logout && agy login`.

`web-harness setup global` finds the accounts you are already signed in to and offers to save
them. `web-harness setup project` asks which one the project uses.

## Pick one

```bash
web-harness claude work             # this project uses the work account
web-harness claude default          # back to the global default
web-harness claude work --global    # the default for every project that picked none
web-harness claude                  # no name: a menu to see, add, switch or sign in
```

`web-harness codex` and `web-harness agy` do the same for their CLI. `web-harness connect`
shows the CLI accounts, GitHub and your MCP servers in one menu.

You cannot switch while the team is running. When a task is open but waiting, its next step
uses the new account.

A profile decides which account web-harness uses when it starts the CLI: for the team, and
for the chat in the office. The `claude` or `codex` you open yourself in a terminal still uses
its own sign-in. To open it with the other account, set the folder:

```bash
CLAUDE_CONFIG_DIR=~/.claude-profiles/work claude
```

## All the commands

| Command | What it does |
|---|---|
| `web-harness profiles` or `profiles list` | Your profiles, the global default, and the one this project uses |
| `web-harness profiles add <cli> <id> [--dir] [--email] [--default]` | Adds or updates a profile. `--default` also makes it the global default. |
| `web-harness profiles use <cli> <id> [--scope project\|global]` | The same as `web-harness <cli> <id>`. The id `default` or `none` removes the choice. |
| `web-harness profiles check` | Is each profile signed in, with the account you expect? |
| `web-harness profiles remove <cli> <id>` | Forgets a profile. Its folder and its sign-in stay. |

`<cli>` is `claude`, `codex` or `agy`. An id has lowercase letters, digits, `-` and `_`.

Agents may list and check profiles. Adding, removing or picking one asks you first.

## When a CLI rests

When a CLI hits a usage limit, an outage or a sign-in problem, web-harness lets it rest and
gives the role to the next vendor you allowed. Each profile rests on its own.

```bash
web-harness providers                               # version, sign-in, and who rests until when
web-harness providers claude                        # one CLI only
web-harness providers reset claude                  # use it again now
web-harness providers reset claude --profile work   # only this profile
```

Use `reset` when you know the limit is over, or after you signed in again. Without a name it
clears all of them. If the limit is still there, the CLI only rests again. See
[limits and fallback](concepts.md#budgets-limits-and-fallback).

## Settings

```toml
# ~/.web-harness/config.toml
[provider_profiles.claude.personal]
email = "me@example.com"            # no dir: the CLI's own default folder

[provider_profiles.claude.work]
dir = "~/.claude-profiles/work"     # CLAUDE_CONFIG_DIR, or CODEX_HOME for Codex
email = "me@acme.example"

[providers]                         # the global default for each CLI; "" = no profile
claude = "personal"
```

```toml
# .web-harness/project.toml
[providers]
claude = "work"
```
