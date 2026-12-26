# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- Access check: every Django endpoint that a change adds or touches is called again without a
  login and as another user, with the requests of the project's own tests. What lets them in
  goes back to the Implementer once, then to QA and the report. A new endpoint that no test
  gets an answer from goes back for a test first. Settings: `checks.access` and
  `checks.access_public`. See [Access check](docs/access-check.md).
- Test strength: on medium and large tasks the harness makes small mistakes in the changed
  lines, in a temporary copy, and runs the tests that reach them. Mistakes that no test
  notices go back to the Implementer once, then to QA and the report. `web-harness check
  --mutation` does it on your own changes. Settings: `checks.mutation` and
  `checks.mutation_minutes`. See [Test strength](docs/test-strength.md).
- React Native and Expo apps get the type, lint, formatting and test checks. They are not
  built or opened on a phone.
- The checks say when changed code is in a language they do not cover (Go, Java, PHP...).
- A `.js` file in a project with no linter must at least parse.
- A login token saved in React Native's `AsyncStorage` is reported.

### Changed
- The guard acts only in projects you set up, and for the agents web-harness starts. It used
  to act in every session on the computer, and left a `.web-harness` folder behind.
- `web-harness` options must be written in full: `--comm` is no longer read as `--commit`.
- The guard answers without loading the rest of the command line, so each tool call waits
  less for it.

### Fixed
- The guard reads a command as the shell does, so a command inside quotes, `eval`, `timeout`,
  `if`, `find -exec`, a variable or a here document is judged like any other. It also sees
  `echo x>file`, `sed -Ei`, `cat .en*`, `$HOME`, `cd`, `gh api -XDELETE`, `git -c alias.x=...`,
  `curl --json`, `npx github:someone/prettier`, `uvx` and `python -mweb_harness`. It asks when
  it cannot tell what a command runs, and refuses when it fails itself.
- The guard follows every value a variable can have, also in loops, functions and subshells. It
  reads the command given as text to `flock -c`, `watch`, `parallel`, `script -c` and
  `xargs -I`, and counts the folder in `git -C`, `curl --output-dir` and `wget -P`. `npx`, `npm`,
  `uvx` and `uv run` ask when an option or a variable can change where a package comes from.
- `web-harness connect` keeps a secret in a service's address in the credential store. It used
  to write it to the settings file.
- After a login in a browser test, the password is also taken out of fields in shadow roots
  and of fields that a "show password" button turned into text.
- When only some packages of a project are installed, the others are still checked.
- An Angular change that breaks its own template is no longer taken for an old error.
- Stripe keys in code are found. Angular templates are type checked when only the template
  changed, and `bypassSecurityTrust…` is reported next to a `DomSanitizer` too.
- A change to a Django view alone runs the tests in its app. A view is reached through its
  URL, so no import led to them and no test ran.
- When tests run out of time, their workers are stopped too.
- Clicks and scripts in your own browser (Claude in Chrome, the desktop app's browser) ask
  first, like opening a page.
- A `requirements/` folder next to a Django project is no longer taken for a second service.
- QA and the browser tester are told what you asked for after a review, and the report lists
  it. They used to judge the new change by the first request only.
- A step no longer stops when another Claude Code session is renewing the sign-in: it tries
  again twice, then moves to the next provider. A stopped step now says why.
- The cost of a resumed Claude Code session is counted once.
- One more name in a test's import is not reported as a changed test.
- The debug log keeps token counts instead of masking them.

## [0.1.0] - 2026-12-24

First version: [mobile-harness](https://github.com/Hamoda96/mobile-harness) 1.0.0rc2, rebuilt
for web projects. The lead, the team, the task flow, the guard, the providers, accounts,
tickets, connections, the code map and the office work as they do there.

### Changed for the web
- Platforms: Next.js, React, Vue, Svelte, Angular, Node.js servers, Python servers and plain
  HTML, workspaces included, in place of the mobile ones.
- Checks: the project's own type checker, linters, formatters, tests and production build
  for JavaScript and TypeScript, and the same for Python with Django's own checks.
- The guard knows deploy tools, production databases, migrations, package publishing and
  servers that never end.
- Architecture profiles, skills, MCP servers and language servers for the web platforms.
- Agent tests run in a browser (Playwright MCP) instead of on a device, and Playwright or
  Cypress tests are the regression suite instead of Maestro flows.
- Evals on a React app and a Django app.

### Added
- A private Chrome that the harness drives by itself, with no package to install: a smoke
  launch after the checks, `web-harness preview`, and the stage of an agent's browser test.
- `login_test_account`: the harness finds the login form and signs in; no agent sees the
  password.
- Detectors for web security, the line between server and browser, accessibility and
  release impact (environment variables, redirects, service workers, search engines).
- Bundle size after a production build, with an optional budget (`web.bundle_budget_kb`).
- Your own commands in the checks (`web.extra_checks`).
