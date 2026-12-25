+++
id = "layered"
platform = "node"
name = "Routes, services and data access"
summary = "Thin routes that check input, services with the business rules, and data access behind functions of its own."
fits = "Express, Fastify, Hono and similar servers."
recommended = true
order = 1
sources = [
  "https://github.com/goldbergyoni/nodebestpractices",
  "https://expressjs.com/en/advanced/best-practice-security/",
]
checked = "2026-12-24"
+++

## Folders

```text
src/
  <feature>/     routes, service, data access and schema of one feature together
  middleware/    auth, errors, limits
  lib/           config, logger, database client
  server.ts      builds the app; index.ts starts it
```

## Rules for agents

- A route parses and validates the request, calls a service, and returns the response. No database queries in routes.
- Services hold the rules and know nothing about `req` and `res`.
- Validate every body, query and parameter with the project's schema library before using it.
- Every route that touches private data checks who is asking and whether this record is theirs.
- Errors go to the central error handler. Never send a stack trace or a database error to the client.
- Queries are parameterized. Never build SQL or shell commands from input.
- Read configuration in one place, at the start, and stop when something is missing.
- Writes that belong together use one transaction. Do not call other services inside it.
- Test routes over HTTP (supertest, `inject`), and services as plain functions.

## How the scan recognizes it

- Route files (`app.get`, `router.post`) beside service or repository files.
