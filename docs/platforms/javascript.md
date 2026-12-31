# JavaScript and TypeScript

Next.js, React (Vite, Remix, React Router, Gatsby), Vue and Nuxt, Svelte and SvelteKit,
Angular, Astro, and Node.js servers (Express, Fastify, NestJS, Hono...), alone or in a
workspace.

The checks use the project's **own** tools, from its `node_modules`, with its own
configuration. A tool the project has not set up does not run. Nothing is downloaded and no
package is installed.

## What is detected

- **Packages**: one `package.json`, or every package of an npm, pnpm, Yarn or Bun workspace.
  Each package has its own framework and tools.
- **The package manager**, from the lock file or `packageManager`.
- **React Native and Expo apps** get the same type, lint, formatting and test checks. They
  are not built or opened on a phone, whatever `web.build` says: use
  [mobile-harness](https://github.com/Hamoda96/mobile-harness) for that.
- **Capacitor and Ionic packages** are left alone; doctor says so.

`web-harness detect` shows what was found and why. `web-harness check` runs the checks on
your current changes.

## The checks

For each package a change touches:

| Check | Tool | What counts |
|---|---|---|
| Types | `tsc`, `vue-tsc`, `svelte-check`, `astro check` or Angular's `ngc` | an error in code the change **reaches**: the changed files and every file that imports them, directly or through others. An error elsewhere was there before: it is only mentioned |
| Syntax | `node --check`, only when the project has no linter | a `.js` file that does not parse. Files with JSX, Flow or template tags are named as not checked |
| Lint | ESLint or Biome, and Stylelint | a problem on a line the change **added**, and a file that no longer parses |
| Formatting | Prettier or Biome | a new file must be formatted; an old file must stay formatted if it was |
| Tests | Vitest `related`, Jest `--findRelatedTests`, `ng test`, or the package's own `test` script | a failing test |
| Production build | the package's own `build` script | a failed build, see below |
| Your own | `web.extra_checks` | a command that does not end with exit code 0 |
| Translations | the JSON files of each language | a new key that is missing in another language (a finding for the review, not a failure) |

When `package.json`, a lock file or a tool's configuration changes, every type error counts
and the whole test suite of that package runs. The packages of a workspace that use a
changed package are type checked too.

Playwright and Cypress tests are not unit tests: the harness runs them before an agent's
[browser test](../browser-testing.md#your-playwright-or-cypress-suite), and
`web-harness e2e run` runs them at any time.

### The production build

Some mistakes only appear in `next build` or `vite build`: a server-only module in a client
component, a page that cannot be prerendered, a missing export. A build is slow, so with
`web.build = "auto"` it runs only when the change can break it: dependencies or the build's
configuration changed, a route was added or removed (in Next.js, changed too), or a file with
`"use client"` or `"use server"` changed. `"always"` and `"never"` are the other choices.

The build does not run, and the report says why, when its script also deploys, publishes or
migrates, or when its output folder is not ignored by git. A build that stops because of the
network or a missing environment variable is reported as not checked, not as a failure.

After a build, the harness measures the JavaScript sent to browsers (gzip) and compares it
with the last one. Set `web.bundle_budget_kb` to fail a build that sends more.

### Your own commands

```toml
[web]
extra_checks = ["npm run check:i18n", "npx knip"]
```

## The detectors that matter here

They read the lines a change adds, for zero tokens:

- **Server and browser**: server code or a private environment variable in a client
  component, a secret behind a public prefix (`NEXT_PUBLIC_`, `VITE_`...), a server action
  that neither checks the user nor its input, a whole page turned into a client component,
  SvelteKit's `$env/static/private` in browser code.
- **From the visitor to the harm**: a value from the request, followed through variables,
  helpers and the project's own files to the place where it does harm: a query, a shell, `eval`,
  a file, an address that the server opens, a redirect, the page's HTML, a MongoDB operator or a
  regular expression. It knows Express, Fastify, Koa, Hono, NestJS, Next.js, Remix, SvelteKit,
  Nuxt, Astro, tRPC, GraphQL and Socket.IO. A value that the code checks against a list, passes
  through a schema, cleans or turns into a number on its way is fine. A value written into the
  text of an SQL query, and raw HTML that nobody cleaned, are told wherever they come from.
- **Web security**: what one line can show: `v-html` and `{@html}`, `eval`, a signing secret in
  the code, a login token accepted without a signature or kept in `localStorage`, passwords
  hashed with a fast function or written to the log, tokens made with `Math.random`, a login
  cookie that scripts can read, CORS `*` with credentials, a whole project folder served as
  files, content policies and TLS checks turned off, objects merged key by key (`__proto__`),
  `postMessage` to any site, a service key behind a public prefix, open Firebase rules.
- **Data**: a Prisma, Drizzle or TypeORM schema change without its migration, a migration
  that drops data, a changed key in `localStorage`.
- **Endpoints**: `userId` taken from the request and compared with nothing, a whole body that is
  saved (`data: req.body`), a webhook without a signature check, `err` or its stack in the
  answer, a login without a rate limit (a hint).
- **Removed protection**: a check of the user, of the input or of a signature, a rate limit, or a
  `try` that is gone while its code is still there. A check that moved, in any file, is fine.
- **Still used**: a deleted file or export that something imports, a script or an environment
  variable that the documents or the CI still name.
- **Hidden failures**: a request whose `catch` gives back `[]`, `{}` or `null`. A default for
  `JSON.parse` or `res.json()` is fine.
- **Async**: a check that is async and that nobody waits for (`if (isAdmin(user))`, which is
  always true), `forEach(async ...)`, `filter(async ...)`, `new Promise(async ...)`, and a
  listener, `setInterval` or `WebSocket` in a component that nothing stops.
- **Generated files**: an edit in a file whose first lines say that a program writes it.
- **Unfinished work**: a comment where the rest of the code was, `debugger`, "not implemented",
  made-up data "for now", filler text and placeholder pictures.
- **Unknown packages**: an import that is not in `package.json`. It is critical when the lock
  file does not know it either: the name may be invented.
- **Repeated code**: a new block of ten or more lines that another file already has.
- **Release**: new packages, a script that runs by itself while packages install
  (`postinstall`, `prepare`...), dependencies changed without the lock file, a new environment
  variable your servers do not have yet, middleware, redirects, service workers, supported
  browsers and Node versions.
- **Accessibility**: a clickable `<div>`, an image without `alt`, a button or a field with
  no name.
- **Stack lock**: a second library for a job the project already does with another one.

## Doctor

`web-harness doctor` checks that Node.js is there and is the version the project asks for
(`.nvmrc`, `.node-version`, `engines`), that the packages are installed, that every tool the
project set up is in `node_modules`, and that the production build can be checked.

## Limits

- Yarn Plug'n'Play has no `node_modules`, so the checks need `nodeLinker: node-modules`.
- Which files a change reaches is read from imports with their paths and aliases. A module
  loaded by a computed name is not followed.
- Cypress reports only how many tests failed, so a failed Cypress run shows its last lines.
