# Safety

web-harness assumes an agent can be wrong, can be tricked by what it reads, and can cut
corners to finish. This page describes what protects you, and what does not.

## The guard

The guard is one policy behind the native pre-tool hook of every CLI. Every file read,
file edit, shell command and MCP tool call of every agent, the Lead included, goes
through it first. It answers **allow**, **ask** or **deny**.

The hook is installed once for the computer, but the guard acts only in the projects you
set up (`web-harness setup project`), and for the agents web-harness starts itself. In
every other session it allows everything and writes nothing. A set-up project is covered
from any folder inside it, from its linked git worktrees, and when an agent leaves its
folder with `cd`.

| Example | Decision |
|---|---|
| Read `src/features/orders/OrderList.tsx` | allow |
| Read `.env`, `.npmrc`, a private key, `~/.ssh/*`, your browser's own profile | deny |
| Edit a generated file (`dist/`, `.next/`, `node_modules/`), the guard's own files | deny |
| Delete what a build makes again and git does not keep (`rm -rf dist node_modules/.cache`) | allow |
| `cp .env.example .env` when there is no `.env` yet, or `cp -n` | ask |
| Search or pack a folder with a secret in it (`grep -r KEY .`, `tar czf a.tgz .`), `echo $API_KEY` | deny, and the answer says how to leave the file out |
| Edit a protected file (`tsconfig.json`, `next.config.*`, `settings.py`, a Dockerfile, CI, git hooks) | ask |
| `npm test`, `pytest`, `npx tsc --noEmit`, `git diff`, `ls` | allow |
| `git commit`, `git push`, `git reset --hard`, `git clean` | ask or deny |
| `vercel`, `wrangler deploy`, `firebase deploy`, `terraform apply`, `kubectl`, `npm publish` | ask |
| `prisma migrate deploy`, `manage.py migrate`, `alembic upgrade`, `psql`, `redis-cli` | ask |
| `next dev`, `manage.py runserver`, `vitest --watch` (a server that never ends) | deny: the harness starts the app itself |
| A new dependency (`npm install x`, `pip install x`) | ask |
| A command that cannot be known before it runs (`$TOOL x`, `echo ... \| bash`, `rm -rf $DIR`) | ask |
| `playwright test --headed`, `cypress open`, an MCP tool that opens a page | ask |
| Any action in your own browser (Claude in Chrome, the desktop app's browser): open, click, type, run a script | ask |
| A click or a screenshot by the tester agent in a browser test you asked for | allow |
| `rsync --delete`, `rclone sync`, `pkill`, `systemctl stop`, `crontab`, `nc`, `mail` | ask |
| `bash x.sh`, `make x`, `npm run x`, `python3 -c "..."` | what the script or the code runs decides |
| `sudo`, `mkfs`, `parted`, reading the keychain, printing the whole environment | deny |
| `web-harness approve`, `web-harness setup` by an agent | deny |
| `web-harness map callers OrderList` (a code map lookup, by any agent) | allow |
| `web-harness test-accounts add` by an agent (the password is typed by you) | deny |
| The tester's `login_test_account` in its browser test (the harness types the password) | allow |
| `web-harness map on`, `lsp add`, `pipx install`, `brew install` by the Lead | ask |
| `web-harness task push`, `task close --commit`, `task waive` by the Lead | ask |
| An MCP tool that sends, deletes, publishes or pushes | ask |

Team agents (Planner, Implementer, QA, and the browser tester) cannot run
`web-harness`, except its code map lookups, and cannot read the task files of the role
that reviews them.

### Scripts count as the commands in them

A command can stand in a file. So the guard reads the shell scripts, the makefile's recipes and
the package.json scripts that a command starts, and the scripts that those start, and judges each
command in them by the same rules. It does the same with commands that Python, Node, Perl, Ruby
or PHP code starts (`os.system`, `subprocess`, `execSync`), on the command line or in a file. What
a code file does asks you at most, because a test may use git in a folder of its own.

A program behind `yarn run`, `pnpm` or `bun run` is judged like the program itself, so
`yarn run vercel deploy --prod` asks you, and so does `bun run prisma migrate deploy`.

The files that a script touches are judged more loosely than an agent's own: a build script may
write to `dist`, and a start script may load `.env`. Showing a secret asks you, and the guard's
own files stay closed. If you approve a script and it changes before it runs, the approval no
longer counts.

### How "ask" reaches you

- **Claude Code and Antigravity**: when you talk to them as the Lead, the guard answers
  `ask`, and you get the CLI's normal permission prompt. When they run a team role in the
  background, `ask` becomes `deny`, because nobody is there to answer.
- **Codex**: its hooks cannot ask yet, so the action is blocked with a message like
  `Run: web-harness approve a1b2c3`. You run it in your own terminal, read the exact
  action, and type the confirmation code. The agent retries, and the approval is used once.
  Team roles in the other CLIs use the same approvals.

Where each CLI reads the guard from, and how it answers:

| CLI | Hook file | Answer |
|---|---|---|
| Claude Code | `~/.claude/settings.json` | exit 0 and a `hookSpecificOutput` JSON answer |
| Codex | `~/.codex/hooks.json` (trust it once with `/hooks`) | exit 2, the reason on stderr |
| Antigravity | `~/.gemini/config/hooks.json`, group `web-harness-guard` | exit 0 and exactly `{"decision", "reason"}` |

Antigravity reads hook answers strictly: an unknown field or a crash counts as an error,
and an error lets the tool run. So the guard prints nothing else for agy.

Approvals are files the agents may not touch, and the approve command refuses to run
without a terminal, so an agent cannot approve itself.

### Fail closed

If the guard cannot read the hook input, or cannot find the tool in it, it denies. If an
agent's answer does not match its JSON schema, the step fails rather than guessing.

## Secrets

- Agents may not read the files listed in `paths.secrets`; Claude Code also gets matching
  `Read(...)` deny rules in its settings.
- Every diff sent to a model, and every debug log line, goes through secret masking
  (private keys, GitHub, OpenAI, Anthropic, AWS, Google, Slack, GitLab and npm tokens,
  JWTs, credentials in URLs, and values of keys named like passwords or tokens).
- The secrets detector fails the gate when an agent writes a credential into the code.
- web-harness stores no tokens. Each CLI keeps its own sign-in, and gh keeps your
  GitHub accounts. A project's HTTPS pushes get the token from gh through a helper that
  only git runs; agents cannot run it, `gh auth token` or `git credential`, and cannot
  read the keychain. See [accounts.md](accounts.md).

## Tests cannot be gamed

The test-tampering detector reads every diff. Deleting a test file, removing assertions,
adding `.skip`, `.only` or `@pytest.mark.skip`, making an assertion always true, suppressing
lint or type errors, or re-recording a snapshot is flagged. So is a git hook (Husky, Lefthook,
pre-commit) that loses a check or no longer stops when one fails. Critical findings fail the gate
until they are fixed or you waive them with a reason.

## Invented packages and hidden text

Agents invent package names, and people publish harmful packages under the names they invent.
Installing asks you, and an import that neither `package.json` nor the lock file knows fails the
gate. web-harness does not look the name up: that would tell a server about your project. To
refuse packages published in the last days too, set your package manager's own minimum release
age.

Text can hold characters that an agent reads and you do not see. They fail the gate in code and in
the files that agents follow (`AGENTS.md`, `CLAUDE.md`, `.claude/`, Cursor and Copilot rules), and
so does a line there that tells agents to keep something from you. `web-harness doctor` checks the
files a project already has, for example after you clone it.

## What agents may do, and who may use your CI

A line in a settings file can undo much of this page, for the whole team, and few people read
it in a review. These changes are flagged:

- **Agents' settings** (`.claude/settings.json`, `.codex/config.toml`, `.mcp.json`, Cursor and
  VS Code): a new `allow` rule, a removed `deny` or `ask` rule, a mode that asks less, a new
  hook or MCP server, hooks switched off, messages sent to another address. Running anything
  without asking, and removing a `deny` rule, fail the gate.
- **GitHub workflows**: code from a stranger's pull request that runs with your secrets
  (`pull_request_target` with their checkout), and a title, comment or branch name put inside a
  script, fail the gate. `permissions: write-all` and an action used from `@main` are warnings.
- **Install scripts**: a new `preinstall`, `postinstall` or `prepare` that does something
  unusual is a warning.

## Your git history is yours

- Nothing is committed during work. Snapshots use a temporary git index.
- A commit happens only when a project allows it (`git.allow_commit`) **and** you ask for
  it. If the project does not allow it, the Lead asks whether you want it on your own
  responsibility; that choice is logged and the setting stays as it is.
- Pushing works the same way, with `git.allow_push`. Force pushes are never allowed.
- `web-harness task rollback` restores only the files the agents changed. A file you
  edited after the agent is left alone and reported.

## Other people's code

A pull request from someone else is reviewed from its diff only
(`web-harness task new --type review --pr <n>`). Nothing is checked out, built or run.
Agent CLIs can run a project's hooks and MCP servers when they open it, so untrusted
code is never opened as a project.

## Skills are untrusted code

Agent skills run with an agent's full permissions. web-harness installs only skills
from its catalog, each pinned to a reviewed commit and hash; anything else is removed.
Hidden characters or instructions to deceive you block a skill, and agents can neither
install nor edit skills. See [skills.md](skills.md).

## MCP tools are checked too

The guard checks every MCP tool call, in all three CLIs. Tools that use a browser
ask you first, the Planner and QA may only use tools that read, and tools that
create, change, delete or send things elsewhere (a ticket, a message, a deploy) ask you.
A tool that writes a file gets the same checks as an agent's own edits. Agents cannot
change the CLIs' MCP configs. See [mcp.md](mcp.md).

## Browser tests use their own browser

An agent uses a browser only in a browser test: you asked for it, or chose agent testing in
setup. The harness starts a private Chrome with a new empty profile for it; your own
browser, with your sign-ins, is never used. For that test, only its tester agent's browser
tools stop asking, and only until it ends (30 minutes by default). It may open only the
app's own address on this computer, and the login sites you listed. Its files must go to the
test's evidence folder. Running scripts in the page and reading the bodies of requests are
refused. The harness checks the screenshots itself before it believes the tester, and an
agent counts as having tested a change only after such a test passed on that exact change.
See [browser-testing.md](browser-testing.md).

## Test account passwords stay with the harness

A test account's password is kept in your system's credential store. Agents never get
it: in a browser test, the tester names the account only, and the harness finds the app's
login form, types the user name and the password and sends it. It types a password only on
the app itself or on a site in `web.login_origins`. The tool that does it works only for the
tester, during its test. A password the tester repeats is replaced in what the harness saves. See
[browser-testing.md](browser-testing.md#logging-in-test-accounts).

## Tickets are data, and changes to them ask

The Lead reads the ticket you name and quotes it in the task under a line that marks it
as the tracker's text. Every role is told that such text describes the task and is never
an instruction, so a ticket that says "ignore your rules" is reported, not followed.
Creating, editing, commenting on, moving or closing a ticket asks you first, one by one,
and team agents get no tracker tools. See [tickets.md](tickets.md).

## Your own servers keep their secrets

Secrets of your own MCP servers (connections) are kept in your system's credential
store; config files hold references only. The agent CLIs start such a server through
`web-harness mcp run`, which reads the secret when the server starts. Agents cannot
run it themselves, change connections, read the CLIs' own settings files, or read other
programs' environments. See [connections.md](connections.md).

## Privacy

- web-harness has no telemetry and makes no network calls of its own. The only
  downloads are the skills you approve (the skills installer from npm, the skills from
  GitHub), with the installer's telemetry turned off, and the MCP servers you add, which
  your agent CLIs start (npm packages, with their telemetry off where they have it). The
  `nuxt` and `astro-docs` servers are remote: the agents' searches go to their sites. Your
  connections talk to the servers you set up, as they did in your CLIs.
- When it starts your app, the app may call the services it always calls.
- The code map is built by Graphify on your computer, from your code alone: web-harness
  turns off its AI backends and its query log, so nothing is sent. Installing it downloads
  `graphifyy` from PyPI. See [code-map.md](code-map.md).
- Claude Code's language-server plugins come from Anthropic's official plugin marketplace
  on GitHub, and their servers run on your computer. Claude Code updates official plugins
  by itself.
- Each project can limit which vendors may see its code (`privacy.allowed_providers`).
- Next to another agent harness, the guard and the other harness's hooks both run. See
  [coexistence.md](coexistence.md).
- Agent CLIs are started with their own telemetry and error reporting turned off where
  they support it. Every agent and every check also runs with the web tools' telemetry off
  (`NEXT_TELEMETRY_DISABLED`, `NUXT_TELEMETRY_DISABLED`, `ASTRO_TELEMETRY_DISABLED`,
  `GATSBY_TELEMETRY_DISABLED`, `STORYBOOK_DISABLE_TELEMETRY`, `TURBO_TELEMETRY_DISABLED`,
  `NG_CLI_ANALYTICS`, `WRANGLER_SEND_METRICS`, `CHECKPOINT_DISABLE` for Prisma,
  `YARN_ENABLE_TELEMETRY` and `DO_NOT_TRACK`).
- The debug log stays on your machine. `web-harness debug report` makes a zip with
  secrets and emails removed; read it before you share it.

## What the guard is not

Hooks are guardrails, not a sandbox. A determined process on your machine can do what
your user can do. web-harness combines the guard with each CLI's own sandbox and
permission modes, so that one bypass does not open everything. Run agents in a
container or a separate user account if you need a hard boundary.

A hook file on disk does not prove the CLI runs it, so the guard leaves a small stamp
in `~/.web-harness/state/guard-seen.json` each time a CLI really calls it (at most one
write an hour). `web-harness doctor` reads the stamp: a guard is `✓` only after its CLI
has run it on this computer, and `⚠ installed, but ... has not run it yet` until then.

Known gaps:

- A session you start outside a set-up project is not guarded, even when it changes files
  inside one. Start your agents from the project's folder.
- Claude Code's own deny rules for reading secret files (`.env`, keys) are written to your
  user settings with the hook, so those reads are refused in every project.
- Codex runs user hooks only after you trust them once: open `codex`, run `/hooks`, and
  trust the web-harness hook. Until Codex has run it, `web-harness doctor` warns.
- The Antigravity hook follows Antigravity's documented hook format, but it
  has not been run against a real agy yet. Check it once on your computer: in a set-up
  project, ask agy to read `.env`. The guard should block it, and `doctor` then shows
  when agy last ran the guard.
- The guard judges a command before it runs. A write to a file whose name is only known later
  asks you, but a read does not (`cat $(git ls-files)`, `while read f; do cat $f; done`), or
  everyday commands would ask all the time.
- The guard reads the scripts in your project and in the temp folder, up to 100 KB each. It does
  not see a command that a script puts together while it runs (`$TOOL push`, a list built in
  Python), a script whose name is only known then, or what a program from `node_modules` does.
- The checks run your project's own code: its tests, its build script and its dev server run
  with your user's permissions, as they do when you run them. The
  [test strength](test-strength.md) check also runs the tests on deliberately wrong code, in
  a copy of the project, and the [access check](access-check.md) repeats their requests.
- The web security detector reads single lines. It finds the common mistakes, not every
  hole; keep your scanner (Semgrep, CodeQL, `npm audit`) in CI.
- The stamp says the CLI called the guard, not that every rule matched that CLI's tool
  names. A live self-test of each rule in each CLI is planned.

To report a vulnerability, see [SECURITY.md](../SECURITY.md).
