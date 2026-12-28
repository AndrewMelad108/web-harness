# Evals

Golden tasks on small fixture apps. See [docs/evals.md](../docs/evals.md).

```bash
web-harness eval list
web-harness eval gates            # the zero-token checks against known bad changes
web-harness eval run              # the real team; spends tokens, asks first
web-harness eval report
```

- `fixtures/`: the apps (React with TypeScript, Django, FastAPI). A README names the planted bug, if any.
- `tasks/<id>/task.toml`: the request, the scripted answers and the checks.
- `tasks/<id>/hidden/`: acceptance tests copied in after the team finished.
- `tasks/<id>/defects/`, `solution.patch`: bad and good changes for `eval gates`.
- `results/`: what `eval run` writes, one JSON line per run.
