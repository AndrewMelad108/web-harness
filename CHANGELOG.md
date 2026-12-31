# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- What a visitor sends is followed to the place where it does harm, in Python, JavaScript and
  TypeScript: through variables, templates, helpers and functions in other files of the project,
  to a query, a shell, `eval`, `pickle`, a template, a file, an address that the server opens, a
  redirect, the page's HTML, a MongoDB operator or a regular expression. A value that the code
  checks, cleans, passes through a schema or turns into a number on its way is left alone, and an
  old hole is not told again. A value written into the text of an SQL query, and raw HTML that
  nobody cleaned, are told wherever they come from. The new check is called `untrusted-input`.
- Web security also finds: a signing secret in the code or as a default, a password that is hashed
  with a fast function, compared as text or logged, a login cookie that scripts can read, CORS that
  lets any site act as the visitor, a project folder that is served whole, Firebase rules that are
  open to everybody, an archive unpacked without a filter, XML that can read files, `chmod 777`,
  `hostname: '**'` for pictures, `dangerouslyAllowBrowser`, a service key behind a public prefix,
  JSON in a `<script>` that is not escaped, `assert user.is_staff`, `CERT_NONE`, and
  `@login_required` above `@app.route`, where it protects nothing.
- A check that is async and that nobody waits for: `if (isAdmin(user))` is always true when
  `isAdmin` gives back a promise. In Python the same with a coroutine.
- `web-harness eval history` runs the checks on the last commits of your own project, each as a
  change of its own, and says how often each check speaks up and how long it takes. No tokens. See
  [Evals](docs/evals.md#your-own-project-web-harness-eval-history).
- Setup asks first how you want to work: the guard and the checks only (the default on a new
  computer), or the whole team. Without the team it asks fewer questions, adds nothing to
  `AGENTS.md` or `CLAUDE.md`, and no later command brings the Lead's instructions back. Setting:
  `team.enabled`; computers and projects that are already set up keep the team. See
  [Start in five minutes](docs/five-minutes.md).
- The guard reads what a command starts: shell scripts, makefile recipes, package.json scripts and
  the commands inside Python, Node, Perl, Ruby or PHP code. `git push --force` is refused there
  too. See [Safety](docs/safety.md#scripts-count-as-the-commands-in-them).
  When a command fills a script from another file and then runs it, the guard asks.
- The guard refuses a search, a copy or an archive of a whole folder when a secret file is in it
  (`grep -r KEY .`, `find . -exec cat`, `tar czf a.tgz .`), and says how to leave the file out.
  An option may be cut short (`grep --recurs`), and `zip -x` counts only when it really leaves
  the file out in every folder.
  Printing a secret variable (`echo $API_KEY`) is refused too.
- Git hooks (Husky, Lefthook, pre-commit, lint-staged) are protected files: an edit asks you. A
  hook that loses a check, or no longer stops when one fails, fails the checks.
- Bug fixes: the new and changed tests also run on the code from before the fix, in a copy. A
  test that passes there too does not show the bug, so it goes back to the Implementer once.
  Setting: `checks.proof`. See [Test strength](docs/test-strength.md#does-the-test-show-the-bug).
- Removed protection: a login or permission check, input validation, a rate limit, CSRF
  protection, a signature check, a transaction or the handling of an error that a change only
  takes away is shown.
- Things still used: a deleted file or export that is still imported, and a package.json script
  or an environment variable that the README, the CI or `.env.example` still names.
- Failures that look like an empty answer: a request whose error becomes `[]`, `{}` or `null`.
- Async mistakes: `forEach(async ...)`, an async test in `filter` or `some`, `new Promise(async
  ...)`, and a listener, timer or socket that outlives its component.
- Endpoints: the owner of a record taken from the request, a whole request body that is saved, a
  webhook that does not check its sender, an internal error sent to the visitor, and a login
  without a rate limit (a hint).
- Files that say in their first lines that a program writes them: an edit asks you, and a change
  to one is shown.
- The review pack and QA name the files that changed without being in the plan, and the planned
  ones that did not change. Risky files come first, in the pack and in what QA reads.
- `web-harness check --base origin/main` reads everything since the branch left main, and
  `--format github` writes the findings on the lines of a pull request. See
  [Checks outside a task](docs/ci.md).
- `checks.on_stop` (off by default): when Claude Code says it is done and no task is open, the
  detectors read the change, and a critical finding goes back to it once. Install the guard
  again to get the hook: `web-harness rules sync --hooks`.
- Agent permissions: a change that lets agents do more without asking is flagged, in the settings
  of Claude Code, Codex, Gemini, Cursor and VS Code. Running anything without asking, and
  removing a `deny` rule, fail the checks.
- CI security: a workflow where a stranger's pull request or text can run commands with your
  secrets fails the checks. `write-all` and actions from `@main` are warnings.
- Repeated code: a new block that another file already has is a warning, with the place of the
  first one.
- Install scripts (`postinstall`, `prepare`...) that a change adds to package.json are shown.
- Web security also finds `cors()` without a list, a file path or an address taken from the
  request, objects merged key by key, tokens made with `Math.random` or `random`, and login
  tokens accepted without a signature. Emptying an element (`innerHTML = ""`) is no longer
  flagged.
- The smoke launch notes a page that jumps while it loads (CLS above 0.25).
- Unfinished work is found: a comment where the rest of the code was (`// ... existing code ...`)
  and a breakpoint fail the checks. "Not implemented", "in a real app this would...", made-up data
  "for now", filler text and placeholder pictures are shown to QA and to you.
- Unknown packages: an import that neither package.json nor the lock file knows fails the checks,
  because agents invent package names and people publish harmful packages under them. A package
  that is only there for another one, and a Python import that no requirements file explains, are
  warnings. Nothing is looked up on the internet.
- Hidden text: characters that a person does not see, in code or in the files that agents follow
  (`AGENTS.md`, `CLAUDE.md`, Cursor rules...), and lines there that tell agents to keep something
  from you. `web-harness doctor` reads the files that are already in the project.
- Task board, from mobile-harness: every project has Backlog, To do, In progress and Done in the
  virtual office. Add and drag cards, ask the Lead to add or move them, and give a card to the
  team with Start: it follows the task to Done. **Import tasks** has the Lead bring your tickets
  from Zoho Sprints, Linear, Jira or another tracker; importing again updates the same cards and
  never changes the tracker. Delete several cards at once, clear a column, and undo a delete.
  `web-harness board` does the same in the terminal, and `web-harness task new --card B3` links
  a task to its card. See [Task board](docs/board.md).
- A web address that is checked by a part of its text (`url.startswith("https://zoom.us")`,
  `host.endswith("zoom.us")`, `"zoom.us" in url`) is flagged, in Python and JavaScript: another
  site can pass.
- Three harder golden tasks on a new fixture, `fastapi-lessons`, where a rule must hold in more
  than one place.
- Access check for FastAPI, with SQLAlchemy sync or async: the other user takes the place of
  what `get_current_user` returns, and the database is put back after each try. A login that a
  change only deletes is found too.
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
- The checks were measured on 48 large open source projects (119,000 files and their last commits),
  on 27 apps with holes made on purpose and on 1,073 published security fixes, and corrected after
  what they said there. A critical finding now stops 5.1% of the real commits, not 9.8%, and 42% of
  the fixes are noticed when they are taken away again, not 14%. The numbers and their limits are in
  [Evals](docs/evals.md#the-checks-on-real-projects).
- Removed protection knows the checks that a project wrote itself, by the words in their names
  (`checkAnyPermission`, `is_safe_url`, `sanitizeSvg`), and also sees a refusal (401, 403), a
  protective header or cookie setting, and the owner in a query
  (`where: { id, userId }` to `where: { id }`) that go away while their code stays.
- Code that only moved, to another file or with another indent, is not reported as new.
- Files that nobody writes by hand are not read: bundles, minified files, and libraries that
  somebody copied into the project.
- The same finding in many places is one line in the report, with the first five places.
- A `raise NotImplementedError` is unfinished work only when it is all that a function does, or says
  "not implemented yet". One in a base class, or for a value that is not supported, is not.
- A webhook without a check of its sender is told only where events arrive, and not in the page
  where a user keeps the own webhooks. `@prisma/client` in a client component is told only for
  `PrismaClient`: in a browser the rest is harmless.
- A web security warning is left out on a line where a linter's rule about the same is switched off
  (`# noqa: S301`, `# nosec`). Switching a rule off is told by itself.
- Languages that miss the same new texts are one finding. In a project where a service fills them
  in later (Crowdin, Lokalise, Transifex, Weblate...), there is none.
- A test that is deleted together with the code it checks, or that is left out on some computers
  only (`skipIf`), is a warning, and one that moved to another file is nothing. A new snapshot next
  to the old ones is nothing either.
- The guard lets an agent delete what a build left behind (`rm -rf dist`, when git ignores it), and
  asks you before `cp .env.example .env` when there is no `.env` yet. It used to refuse both.
- The guard asks before `playwright test --headed`, `--ui` and `--debug`: they open a window.
- The checks are quicker on large projects: `data-migration`, `repeated-code` and `unknown-package`
  take less than a third of the time they took, on the same commits.
- The guard answers about 20 ms sooner on each tool call (about 90 ms in place of 110 on a laptop):
  it loads less, and compiles only the path patterns that can match.
- The documentation is easier to enter: a short README, an [index](docs/README.md) by what you
  want to do, [Start in five minutes](docs/five-minutes.md) for the guard and the checks without
  the team, and [Features](docs/features.md) with everything the README listed before. New page
  for the `profiles`, `providers`, `claude`, `codex` and `agy` commands:
  [Claude, Codex and Antigravity accounts](docs/cli-accounts.md).
- The guard also asks before `rsync --delete`, `tar --remove-files`, `rclone`, `gsutil`,
  `rails db:...`, `pkill`, `killall`, `systemctl stop`, `crontab`, `nc` and sending mail, and
  refuses `mkfs.ext4`, `parted`, `wipefs` and other disk tools.
- The guard treats the project's ticket server, and any server named after a tracker, like your
  own connections: every tool that does more than read asks you first.
- In the office, a Claude Code Lead can read tickets from the project's tracker servers.
- The guard acts only in projects you set up, and for the agents web-harness starts. It used
  to act in every session on the computer, and left a `.web-harness` folder behind.
- `web-harness` options must be written in full: `--comm` is no longer read as `--commit`.
- The guard answers without loading the rest of the command line, so each tool call waits
  less for it.

### Fixed
- The guard judges a program behind `yarn run`, `pnpm run` or `bun run` like the program itself.
  `yarn run vercel deploy --prod` and `bun run prisma migrate deploy` were allowed without asking.
- More false alarms, found on 1,832 real commits:
  - a password in a test, a fixture or a guide, the version in a lock file, `postgres:postgres@`,
    `<password>` and the name of a value are not secrets; a real key in a test still is
  - a `package.json` in a template, or one with its own lock file, is not blamed on the lock file of
    the workspace, and a package that another part of the project has already is not new
  - packages in `pyproject.toml` are read as TOML, so a keyword is not a package, and one that moved
    from one requirements file to another is not new
  - an environment variable that only a script for the CI or a tool's settings read is not one that
    your servers need
  - only a file with a number, a date or a hash in its name, or plain SQL, is a migration: not the
    runner or the index next to them. An index on a table that the same migration makes blocks
    nobody
  - a pydantic `BaseModel` in `models.py` is not a Django table
  - a new CI step with `continue-on-error` does not make an old one weaker
- Line numbers are right in files with a form feed or another rare sign that Python takes for the
  end of a line.
- An old escape such as `"\d"` in a project's Python file no longer prints Python's own warning in
  your terminal.
- `web-harness zoho <name>` also moves the project's tickets to that server, as it does for Linear
  and Jira.
- Web security and new environment variables are read in `.mts` and `.cts` files too, and the
  variables also in `.cjs`.
- QA no longer reads the diff of `npm-shrinkwrap.json`, `bun.lockb`, `pdm.lock` and `Pipfile.lock`,
  as with the other lock files.
- A changed service behind a router runs the tests of the API. In a FastAPI project with a
  service, a router, `main.py` and a `conftest.py`, the tests were one step too far, so none ran
  and the test strength said that no test reaches the file.
- Flake8 problems in a folder that the project excludes, such as `*/migrations/`, no longer
  count.
- Django models that had no migration before the change are noted, not blamed on the change.
- False alarms that ten large open source projects showed, all of them critical:
  - a password still to fill in (`postgres:[YOUR-PASSWORD]@localhost`) and `token-123` are not
    secrets
  - a hook in `app/**/page.tsx` is fine where pages are not server components, as in React Router
  - the `eval` of another object, such as Redis's `client.eval(script)`, does not run text as code
  - a list of the migrations (`ORDER`, `max_migration.txt`, `atlas.sum`) is not a migration
  - a deleted helper in a test folder is a warning, not a deleted test, and an empty
    `__init__.py` is nothing
- A guide in Markdown that names `@ts-ignore` or `catch {}` is no longer reported as code.
- A browser storage key that only moved, to a constant or to a shared file, is no longer
  reported as removed, and one that is gone is reported once, not in every file.
- The names of storage keys (`ACCESS_TOKEN: "auth.AccessToken"`) and examples such as
  `user:pass@localhost` are no longer taken for secrets.
- A project that does not depend on TypeScript, such as an Astro site, is no longer stopped by
  a deprecated option in its `tsconfig.json`; its code is checked instead.
- A production build of a Next.js app with a route like `/theme.js` no longer stops the task:
  Next.js names a folder after it, and the bundle size was read from it as a file.
- The production build of a Next.js app that commits `next-env.d.ts` no longer stops the task:
  Next.js writes that file again, and it looked like an edit from outside the team.
- Tests that reach the app only through a fixture in `conftest.py`, like a FastAPI `client`, run
  when the app changes. No import led to them, so no test ran.
- Two tests of the model lists no longer fail on a computer that has the Antigravity CLI.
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
