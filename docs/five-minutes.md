# Start in five minutes

This is the smallest useful setup: you keep working with Claude Code as you do now, and
web-harness adds two things to it.

- **The guard** stops the agent before it reads a secret, deploys, touches a production
  database or pushes.
- **The checks** read a change and find what the agent missed. They use no tokens.

There is no team of agents here. The team costs about 3 to 4 times the tokens, and in the
[first evals](evals.md#agent-evals) it was not better than one agent on two small tasks. You
can [add it later](#when-you-want-the-team).

You need Python 3.11 or later, git, and Claude Code, signed in. Codex and Antigravity work
too, except for step 5.

## 1. Install

```bash
git clone https://github.com/AndrewMelad108/web-harness.git
pipx install ./web-harness
# or: uv tool install ./web-harness
```

## 2. Set up your computer, once

```bash
web-harness setup global
```

Press Enter at each question to take its default. The first question is how you want to
work, and its default is "Guard and checks". The last question installs the guard in Claude
Code (`~/.claude/settings.json`, with a backup). Say yes to that one.

If you set up your computer before this question existed, the default is the whole team:
pick "Guard and checks" yourself.

With Codex, open `codex` once afterwards, run `/hooks` and trust the web-harness hook.

## 3. Set up your project, once

```bash
cd path/to/your/app
web-harness setup project
```

The guard acts only in projects you set up, so do not skip this step. Press Enter at each
question here too. "How do you want to work in this project?" starts from the answer you gave
for the computer. With "Guard and checks", setup does not ask about the team, and it adds
nothing to your `AGENTS.md` or `CLAUDE.md`.

`web-harness doctor` then shows whether everything is wired.

## 4. Work as usual, then check

```bash
claude
> Add an empty state to the orders page.
```

When the change is done, and before you commit it:

```bash
web-harness check
```

It runs your project's own types, lint, formatting and related tests on what changed, and
then the detectors:

```text
1 changed file(s).
JavaScript: Nothing to check.
Findings:
- [critical] src/a.js:2: This line looks like it contains a secret (key, token or password).
- [warning] src/a.js:3: `forEach` does not wait for async work, and its errors are lost.
```

Give the findings to Claude, or fix them yourself. A critical finding or a failed check ends
with exit code 1.

| Command | What it reads |
|---|---|
| `web-harness check` | The changes that are not committed |
| `web-harness check --detectors-only` | The same, without running your types, lint, tests or build |
| `web-harness check --base origin/main` | Everything since your branch left main |
| `web-harness check --mutation` | The same as the first, and it makes mistakes on purpose to see if your tests notice |

## 5. Let the check run by itself (optional)

```bash
web-harness config set checks.on_stop true --scope project
```

Now the detectors read the change each time Claude Code says it is done, and a critical
finding goes back to it once. Warnings still wait for `web-harness check`. The same checks
can also run [on every pull request](ci.md#on-a-pull-request).

## What you will see from the guard

| Claude tries to | What happens |
|---|---|
| read `.env`, a private key or `~/.ssh` | Refused, and Claude is told why |
| run `git push --force` or `sudo` | Refused |
| push, deploy, or add a package | Claude Code asks you first |
| edit `tsconfig.json`, a Dockerfile or a CI workflow | Claude Code asks you first |
| run `npm test`, `git diff` or `ls` | Nothing: it runs |

The full list, and what the guard cannot do, is in [Safety](safety.md).

## When you want the team

For a large or risky change, a plan you approve and a review by another vendor can be worth
the tokens. Turn the team on with:

```bash
web-harness config set team.enabled true --scope project
```

This adds the Lead's instructions to `AGENTS.md` and `CLAUDE.md`, and Claude Code is now the
Lead in this project. Go on with the [quickstart](quickstart.md#your-first-tasks). The same
command with `false` turns the team off and takes the instructions out.

To choose the models and the vendors of each role, run `web-harness setup global` again and
pick the whole team.

## Taking it out

```bash
web-harness uninstall --purge     # this project: also deletes its .web-harness/ folder
web-harness uninstall --hooks     # this computer: takes the guard out of your CLIs
pipx uninstall web-harness        # the program itself
```

`.web-harness/` holds this project's settings and its task history, so `--purge` deletes those
too.
