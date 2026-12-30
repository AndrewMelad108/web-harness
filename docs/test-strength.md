# Test strength

Passing tests prove little when they would pass on broken code too. After the checks pass,
the harness makes small mistakes in the lines the change added, one at a time, and runs the
tests that reach them. A mistake that no test notices is a hole in the tests. This is known
as mutation testing. It uses no agent and no tokens, and installs nothing.

```bash
web-harness check --mutation     # on your own changes, without a task
```

```text
Test strength: the tests noticed 11 of 13 deliberate mistakes (14 s).
  Not noticed: src/notes/notes.ts:29: `… note.text.toLowerCase().includes(needle)` changed to `… note.text.includes(needle)`
```

## When it runs

| `checks.mutation` | |
|---|---|
| `auto` (default) | on medium and large tasks, when every other check passed |
| `always` | on small tasks too, and with `web-harness check` |
| `never` | only when you ask with `--mutation` |

It stops after `checks.mutation_minutes` (3 by default) and says how many mistakes it tried,
24 at most, spread over the change.

## What happens with a hole

The Implementer gets the list once and strengthens the tests, not the code. The harness then
measures again. What is still not noticed never blocks the task, because some mistakes
change nothing that a test could see: QA is told, and the review pack lists it. After each
change you ask for in the review, the Implementer may get the list once more.

## The mistakes

- `<` for `<=`, `==` for `!=`, `and` for `or`, a missing `not`, `+` for `-`
- one side of an `and` or an `or` ignored, an `if` that is always true or always false
- a call left out: `.toLowerCase()`, `.trim()`, `.filter(...)`, `.sort(...)`, `.exclude(...)`
- a Django lookup one step off (`__lt` for `__lte`), a login or permission decorator removed
- a call removed when nothing uses its result, a function that returns nothing

Tests, generated files, migrations, settings, imports, logging and error texts are left alone.

## Does the test show the bug?

In a bug fix, the new test must fail with the bug. The harness runs the new and changed tests on
the code from before the fix, in the same kind of copy:

| On the old code | |
|---|---|
| a test fails | the test shows the bug |
| every test passes | the test says nothing about the bug: it goes back to the Implementer once |
| the test cannot run, or it uses something the old code does not have | nothing is decided, and the report says so |

A bug fix without any test goes back once too when the task is medium or large, and is only noted
when it is small. Neither one blocks the task. Browser tests are not run, and old recorded
snapshots are left out. `checks.proof = false` turns it off, and `checks.mutation_minutes` limits
its time.

## Your files stay as they are

The mistakes are made in a temporary copy of the project, removed afterwards. What git
ignores (`node_modules`, `.venv`, `.env`) is linked into the copy, not copied.

## Limits

- The tests really run on the wrong code. Tests that reach a real service or delete real
  files do that with a mistake in the code too, so keep such tests on test data.
- When one run of the tests takes more than a quarter of the time limit, it says so and does
  not measure. A Django suite that builds a large test database is often that slow.
- Playwright and Cypress tests are not used, and neither are templates (`.html`, or the
  template part of a Vue or Svelte file).
- In a workspace, a changed package is measured with its own tests only.
- A high count is not proof: it says that the tests notice these mistakes, not every one.
