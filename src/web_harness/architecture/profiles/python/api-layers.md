+++
id = "api-layers"
platform = "python"
name = "FastAPI or Flask: routers, services, data access"
summary = "Routers (or blueprints) per feature, typed schemas at the edge, services for the rules, and data access behind them."
fits = "FastAPI and Flask servers."
recommended = false
order = 3
sources = [
  "https://fastapi.tiangolo.com/tutorial/bigger-applications/",
  "https://fastapi.tiangolo.com/tutorial/dependencies/",
  "https://flask.palletsprojects.com/en/stable/blueprints/",
]
checked = "2026-12-24"
+++

## Folders

```text
app/
  main.py          builds the app and includes the routers
  routers/         one per feature (Flask: blueprints)
  schemas/         request and response models
  services/        the rules
  models/, db.py   tables and the session
  dependencies.py  the current user, the session, settings
tests/
```

## Rules for agents

- A route declares its input and output schemas, calls a service and returns the result.
- Shared needs (session, current user, settings) come through dependencies, not globals.
- Never return a database model: the response schema decides which fields leave the server.
- Do not block the event loop: in an `async def` route, use async libraries only.
- One session per request, closed by its dependency. Writes that belong together share a transaction.
- Raise HTTP errors in routes. Services raise their own errors.
- A table change comes with its Alembic migration, when the project uses Alembic.
- Queries are parameterized. Every route checks access.
- Test with the framework's test client, and override dependencies instead of patching.

## How the scan recognizes it

- `APIRouter` or `Blueprint` objects.
