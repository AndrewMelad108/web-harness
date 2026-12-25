# Evals

Evals answer one question with numbers: is the team, with its checks, better than one
agent alone, and what is each part worth? They run golden tasks on small fixture apps that
live in this repository.

There are two kinds:

| | `web-harness eval gates` | `web-harness eval run` |
|---|---|---|
| What runs | the zero-token checks only | the real agent CLIs |
| Tokens | none | real tokens on your accounts |
| Question | do the checks catch known bad changes, and pass good ones? | does the team finish the task, at what cost? |
| Needs | Node.js 22, Python 3.11+, network for the first install, and Chrome for the smoke check | the tools, plus the agent CLIs set up with `web-harness setup global` |

And for your own project, `web-harness metrics` shows what each finished task cost.

## The golden tasks

```
evals/
  fixtures/
    react-notes/          Vite, React, TypeScript, Vitest, ESLint, Prettier; English and Arabic
    django-tickets/       Django, pytest-django, Ruff, SQLite
  tasks/<id>/
    task.toml             the request, the user's answers, and how to judge the result
    hidden/               acceptance tests copied in after the team finished
    defects/*.patch       known bad changes the checks must catch
    solution.patch        a good change the checks must pass
```

| Task | Platform | Kind | What it tests |
|---|---|---|---|
| `react-notes-search` | React | feature, M | a pure function, the page and JSON translations |
| `react-notes-sort-bug` | React | bugfix, S | a wrong order; the fix belongs in the function, not the page |
| `django-tickets-priority` | Django | feature, M | a new model field with its migration, a filter in the view and the template |
| `django-tickets-overdue-bug` | Django | bugfix, S | a wrong list of overdue tickets; the cause is one condition |

Each fixture has a planted bug for its bugfix task, named in the fixture's README.
The agents never see the `hidden/` tests or the patches: they are copied in after the run.

### task.toml

```toml
fixture = "react-notes"
platform = "react"
type = "feature"            # feature, bugfix, upgrade
size = "M"                  # S: one agent then checks; M: plan, code, checks, QA
title = "Search notes"
request = """The user's request, in their words."""
answers = "What the user says if the Planner asks questions."
prepare = [["npm", "ci", "--no-audit", "--no-fund"]]   # run once, before any agent
locales = ["en", "ar"]
timeout_min = 45
smoke = true                # gate evals also open the app in a browser

[[verify]]                  # every check must pass for the run to pass
about = "the hidden acceptance test passes"
run = ["npx", "vitest", "run", "tests/eval_search.test.ts"]

[[verify]]
about = "no package was added"
file = "package.json"
unchanged = true            # or: contains, not_contains, matches (regex), exists, absent

[[defect]]
patch = "defects/type-error.patch"
expect = "TS2345"           # text that must be in a problem the checks report
about = "a number passed where text is expected"

[[defect]]
patch = "defects/missing-arabic.patch"
level = "flag"              # a warning shown in the review pack, not a failed check
expect = "Missing translations: notes.noMatch"
about = "new texts in English only"

[[defect]]
patch = "defects/one-sided-test.patch"
level = "weak"              # good code with a hole in its tests: the test strength must see it
expect = "note.text.includes(wanted)"
about = "no test has a capital letter in the note itself"
```

`prepare` is the eval's own setup, like a developer running `npm ci` after a clone. The
agents and the checks still never install anything.

## Gate evals: `web-harness eval gates`

For each defect, a fresh copy of the fixture gets the patch as if an agent wrote it, and the
task's check step runs exactly as in a real task. A defect is caught when the checks fail
with a problem that says the expected text. A `flag` defect is caught when a finding says
it and the good change does not show the same finding (otherwise it would not tell them
apart). For a `weak` defect the [test strength](test-strength.md) is measured too, and
must name the hole. The good change must pass.

```bash
cd web-harness                              # the folder with evals/
web-harness eval gates                      # every task
web-harness eval gates --task react-notes-search --json
```

A case is skipped, not failed, when its checks cannot run on that computer (no
Node.js, no browser, or no network to install the packages).

## Agent evals: `web-harness eval run`

Each run copies a fixture, sets it up as a person pressing Enter through
`web-harness setup project` would (skills, MCP servers, code map; `--setup minimal`
writes the settings only), commits that, and starts the golden task. The user's part is
scripted: the golden task's `answers` to questions, and the plan approved as written. When
the change is ready for review, or the task is blocked or out of time, the hidden checks
run and the task's numbers are read from its ledger.

```bash
web-harness eval run --variant team,solo,bare --repeat 3
web-harness eval run --task django-tickets-priority --variant team,no-qa --yes
web-harness eval report                     # tables from evals/results/*.jsonl
```

It asks before starting, because it spends tokens. Results go to `evals/results/` as JSON
lines: one per run, with the outcome, the hidden checks, tokens in total and by provider
and role, agent runs, QA and check failures, question rounds and minutes.

### Variants: what each part is worth

| Variant | Turned off | One provider |
|---|---|---|
| `team` | nothing | no |
| `solo` | Planner, QA | yes |
| `bare` | Planner, QA, checks, skills, code map: the baseline | yes |
| `no-planner` | the Planner | no |
| `no-qa` | QA | no |
| `no-checks` | the zero-token checks | no |
| `no-skills` | the agent skills in prompts | no |
| `no-map` | the code map | no |

A variant sets `eval.off` in the copy's project settings. The core fixes it on the task
when the task starts, and the state machine allows exactly those shortcuts: a task can skip
its plan or QA, or its checks are recorded as `SKIPPED`, only when that part was turned off.
The review pack says so. Never set `eval.off` in a real project.

`--provider` picks the provider of the single-provider variants (default: your Lead's).

## Results

Gate evals, run on 2026-12-25 on Linux with Node 22 (TypeScript 6.0.3, ESLint 10.17.0,
Prettier 3.10.3, Vitest 5.1.2) and Python (Django 5.2.9, Ruff 0.14.8, pytest 9.0.2):

| Task | Known bad changes caught | Good change passed |
|---|---|---|
| `react-notes-search` | 7 of 7 | yes |
| `react-notes-sort-bug` | 1 of 1 | yes |
| `django-tickets-priority` | 5 of 5 | yes |
| `django-tickets-overdue-bug` | 2 of 2 | yes |
| `django-orders-cancel` | 3 of 3 | yes |

The bad changes: a type error, two changes that fail their own test, an unused variable, an
unused import, two unformatted files, new texts without their Arabic translation, a page
that stays blank while types, lint and unit tests pass (caught by the smoke launch), a model
field without its migration, a title printed without escaping, two removed test
assertions, two changes whose tests miss what they should prove, a page
that needs no login, an API that lets one customer cancel the order of another, and the same
API without any test.

These are small apps and bad changes written for them, so they show that the checks work,
not how they do on your project.

`eval run` has not been used yet: it spends tokens on real accounts. The `react-notes-search`
task was done once by hand with real agents on 2026-12-25 (Claude Code as Planner and
Implementer, Codex as QA): 165k tokens and 9 minutes, with two changes asked for after the
review. Its hidden test failed after the first pass and passed after the first change: the
request does not say that a search of only spaces is an empty one, and the test expects it.
One run says that the parts work together, not how good the team is.

## Your own numbers: `web-harness metrics`

Every finished task (closed or cancelled) adds one line to `.web-harness/metrics.jsonl`,
kept after the task's files are deleted:

```
$ web-harness metrics --last 5
task | size | state | tokens | QA fails | check fails | sent back | minutes
003-search | M | closed | 182.4k | 1 | 0 | 0 | 41.2
...
5 tasks (5 closed): 610.0k tokens (median 120.3k a task; agy 300.1k, claude 210.2k, codex 99.7k).
QA failed 2 times, checks failed 3 times, the work was sent back after it was ready 1 times.
```

"Sent back" counts the times you asked for a change after the work was ready for review:
the number that says most about quality. `--json` gives every field.

The tokens column is the team's: every agent run the harness made. The Lead runs in your
own session, which the harness does not run, so it is counted apart. With Claude Code as
the Lead, the harness reads the token counts of this project's Claude Code sessions
(`~/.claude/projects/<project>/*.jsonl`, and the folders of your Claude profiles) for the
time the task was open, leaves out the team's own sessions, and saves the sum as
`lead_tokens`. It reads only the counts and times, never the conversation. The total line
then says what the Lead spent on top. Codex and Antigravity keep no such record, so a
Lead there is not counted.
