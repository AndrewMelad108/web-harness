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

For your own project there are two more, and both cost nothing:
[`web-harness eval history`](#your-own-project-web-harness-eval-history) says how loud the checks
are on your last commits, and `web-harness metrics` shows what each finished task cost.

## The golden tasks

```
evals/
  fixtures/
    react-notes/          Vite, React, TypeScript, Vitest, ESLint, Prettier; English and Arabic
    django-tickets/       Django, pytest-django, Ruff, SQLite
    django-orders/        Django REST framework, pytest-django, Ruff, SQLite
    fastapi-orders/       FastAPI, SQLAlchemy, pytest, Ruff, SQLite
    fastapi-lessons/      the same tools; lessons, holds, packages and a wallet in several files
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
| `django-orders-cancel` | Django | feature, M | an API where each customer may touch only their own orders |
| `fastapi-orders-cancel` | FastAPI | feature, M | the same request, on FastAPI |
| `fastapi-lessons-hold-limit` | FastAPI | feature, M | a limit that must hold on two ways to book, and must not count what only looks like a hold |
| `fastapi-lessons-cancel` | FastAPI | feature, M | money: what was paid goes back once, to the wallet or the package it came from |
| `fastapi-lessons-zoom-links` | FastAPI | feature, M | a web address check that lookalike sites get past, two ways to save a link, and bad links saved before |

The three `fastapi-lessons` tasks are written to be harder: the request says what the user
wants, and the README and the code say where else it must hold. Agents have not run on them
yet, so how often one agent fails them is not known.

A fixture with a bugfix task has a planted bug, named in the fixture's README.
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

## Your own project: `web-harness eval history`

Run it in any git project, set up or not. It takes the last commits of the branch you are on and
runs the checks on each of them, as a change of its own. A merge counts as one change. Nothing in
the project is touched, and no model is called.

```bash
web-harness eval history                    # the last 50 commits
web-harness eval history --commits 200 --json
```

```
50 commits checked. A critical finding stops 2 of them (4%), and one has 0.2 warnings on average.
Half of them take 0.1s or less, and 4257b2ec95 takes the longest: 0.9s.

| Check | Critical | Warnings | Commits |
|---|---|---|---|
| test-tampering | 2 | 9 | 9 |
| release-impact | 0 | 1 | 1 |

Critical:
- 7b6f2c5a1b hc/integrations/telegram/tests/test_add.py: An existing test lost assertions (34 -> 19).
- 6c05a7adf2 hc/integrations/email/tests/test_notify.py: An existing test lost assertions (92 -> 87).
```

This is what it says about [Healthchecks](https://github.com/healthchecks/healthchecks).

Somebody accepted these commits. So a check that stops many of them is too strict for your project,
or found something that nobody saw: read its findings, which are listed below the table. It runs
only the detectors, not the types, the lint or the tests, because old commits need their old
packages for that.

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

### Gate evals

Run on 2026-12-27 on Linux with Node 22 (TypeScript 6.0.3, ESLint 10.17.0, Prettier 3.10.3,
Vitest 5.1.2) and Python (Django 5.2.9, FastAPI 0.168.5, SQLAlchemy 2.1.10):

| Task | Known bad changes caught | Good change passed |
|---|---|---|
| `react-notes-search` | 7 of 7 | yes |
| `react-notes-sort-bug` | 1 of 1 | yes |
| `django-tickets-priority` | 5 of 5 | yes |
| `django-tickets-overdue-bug` | 2 of 2 | yes |
| `django-orders-cancel` | 3 of 3 | yes |
| `fastapi-orders-cancel` | 3 of 3 | yes |
| `fastapi-lessons-hold-limit` | 1 of 1 | yes |
| `fastapi-lessons-cancel` | 3 of 3 | yes |
| `fastapi-lessons-zoom-links` | 3 of 3 | yes |

The bad changes: a type error, two changes that fail their own test, an unused variable, an
unused import, two unformatted files, new texts without their Arabic translation, a page
that stays blank while types, lint and unit tests pass (caught by the smoke launch), a model
field without its migration, a title printed without escaping, two removed test
assertions, two changes whose tests miss what they should prove, and, in Django and in
FastAPI, an API that needs no login, one that lets a customer cancel the order of another,
and one without any test.

On the lessons app: any student cancels any lesson, three changes whose tests miss a limit, a
last moment or a package, and three checks of a web address that another site gets past.

A missed place is not in this list, because no check sees it: when the limit on holds is left out
of the waiting list, or a refund is given twice, only the hidden tests of `eval run` fail.

These are small apps and bad changes written for them, so they show that the checks work,
not how they do on your project.

### The checks on real projects

Run on 2026-12-31 with the zero-token detectors only: no types, lint or tests of the projects, and
no model. "Before" is the commit before this work, on the same commits and the same fixes.

| | Before | Now |
|---|---|---|
| Real commits that a critical finding stops (1,787 commits, 45 projects) | 9.8% | 5.1% |
| Warnings for each commit, on average | 3.1 | 1.9 |
| Published security fixes that are noticed when they are taken away again (1,073 fixes, 131 projects) | 14% | 42% |
| The same, only in the 50 projects that nobody read while the rules were written (475 fixes) | 11% | 39% |
| The hole noticed when its code is written as new | 3.4% | 4.5% |
| The same, only in those 50 projects | 2.5% | 2.7% |

The commits are the last ones of large projects such as Sentry, Zulip, Saleor, n8n, Cal.com and
Superset. Somebody accepted them, so most of what stops them is a false alarm or a choice that the
project made on purpose, such as a test that lost assertions.

**How often a finding is right.** The rules were then frozen and run on 14 other projects that they
had never seen (11,939 files, 1.68 million lines), with every file read as new code. They gave 148
findings. Of 50 picked at random and read by hand, 36 (72%) said something true about the code. True
does not mean that it must change: many are deliberate there. The clear causes among the 14 wrong
ones were corrected afterwards, and that was not measured again on new projects.

What this does not show:

- **A new hole is mostly not found.** The checks are good at seeing that a protection goes away, and
  weak at seeing that one was never there. Most published holes are in the project's own rules,
  such as who may see what, and no general check knows those. The [access check](access-check.md)
  tries some of them on your running code. Keep reviewing.
- Every fix here was taken back exactly. A real change that loses a protection may look different.
- The 50 findings were read by the AI agent that also wrote the rules, not by the people of those
  projects.
- These are well-known projects, with careful reviews. Try your own with
  [`web-harness eval history`](#your-own-project-web-harness-eval-history).

### Agent evals

Run on 2026-12-27: two size M tasks, each three times with the full team and three times with
one agent alone (`bare`: no plan, no checks, no QA). 12 runs, 634k tokens. Claude Code planned
and wrote the code, Codex was the QA, and the setup was `--setup minimal`, so skills, MCP
servers and the code map were not part of it.

| Task | Variant | Passed the hidden checks | Tokens, mean (range) | Minutes |
|---|---|---|---|---|
| `react-notes-search` | `bare` | 3 of 3 | 25k (20k to 34k) | 0.5 to 1.4 |
| `react-notes-search` | `team` | 3 of 3 | 80k (57k to 110k) | 5.3 to 10.7 |
| `django-orders-cancel` | `bare` | 3 of 3 | 20k (19k to 21k) | 0.5 to 1.7 |
| `django-orders-cancel` | `team` | 2 of 3 | 86k (40k to 147k) | 3.4 to 9.5 |

**On these tasks the team was not better than one agent, and cost 3 to 4 times the tokens.**
The team's one lost run had working code: its hidden tests passed, but QA failed it three
times, so the task stopped and waited for the user. The zero-token checks, run
afterwards on what the lone agent wrote, found nothing wrong there either.

What this does not show: both tasks are small and clear, and one agent already gets all of
them right, so there was nothing for the team to improve. Three runs are too few to tell
small differences apart. Harder tasks, where one agent fails some of the time, are still to
be written.

Before that, `react-notes-search` was done once by hand on 2026-12-25 with the same team: 165k
tokens and 9 minutes, with two changes asked for after the review.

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
