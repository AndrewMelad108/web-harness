# Checks outside a task

The zero-token checks also work without the team: on a pull request, and when Claude Code
finishes something you asked for directly.

## On a pull request

```bash
web-harness check --base origin/main                   # everything since the branch left main
web-harness check --base origin/main --format github   # and on the lines of the pull request
```

A critical finding ends with exit code 1, so the job fails. In GitHub Actions:

```yaml
name: web-harness
on: pull_request
permissions:
  contents: read
jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
        with:
          fetch-depth: 0          # the point where the branch left main is needed
      - uses: actions/setup-python@v7
        with:
          python-version: "3.12"
      - run: pip install "git+https://github.com/AndrewMelad108/web-harness@COMMIT"
      - run: web-harness check --detectors-only --base "origin/$GITHUB_BASE_REF" --format github
```

Put a real commit in place of `COMMIT`, so that a later change here does not change your
checks. It needs no secret and calls no model. GitHub shows the first ten errors and ten
warnings of a step on the page; the log has more.

`--detectors-only` reads the diff and runs none of its code. Without it, the types, lint,
tests and build run too, so install the project's packages first (`npm ci`).

`.web-harness/` stays on your computer, so in CI the checks use the default settings.

To see first how loud the checks would be on your project, run
[`web-harness eval history`](evals.md#your-own-project-web-harness-eval-history).

## When Claude Code says it is done

Small work that is no task gets no check by itself. Turn this on and it does:

```bash
web-harness config set checks.on_stop true --scope project
```

When Claude Code finishes a turn, the detectors read the changes that are not committed. A
critical finding goes back to it once, to fix or to tell you about; the same finding is never
sent again. Warnings are left to `web-harness check`. During a task nothing extra runs,
because the task has its own checks, and an error in the check never holds Claude Code back.

It uses the `Stop` hook next to the guard's. If you installed the guard with an older
version, install it again: `web-harness rules sync --hooks`. `web-harness doctor` says when it is
missing. Codex and Antigravity do not have this yet.

Inside a project with the team on, `rules sync` also writes the Lead's instructions to
`AGENTS.md` and `CLAUDE.md`. [Without the team](five-minutes.md) (`team.enabled = false`) it
leaves them out.
