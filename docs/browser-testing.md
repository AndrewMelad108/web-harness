# Browser testing

Types, lint and unit tests can all pass on a page that is blank. So web-harness can also
open your app in a real browser, in three ways:

| | Who looks | Tokens | When |
|---|---|---|---|
| [Smoke launch](#the-smoke-launch) | the harness | none | after the checks pass, if you turn it on |
| [Preview](#preview-you-try-it) | you | none | whenever you run `web-harness preview` |
| [Agent browser test](#an-agents-browser-test) | the tester agent | yes | when you ask for it |

All three start the app themselves and open it in a **private Chrome**: a new empty
profile with no sign-ins and no extensions, deleted afterwards. Your own browser and its
profile are never touched. The harness talks to Chrome directly, so there is no package to
install in your project.

## Before the first test

1. Chrome, Edge or Chromium. The first one found is used; `browser.executable` names
   another.
2. The app must start on this computer. The harness finds it: the package with a UI
   framework and a `dev` script, a Django project, or a folder of plain HTML. If it cannot,
   or to be exact, set:

| Setting | Meaning |
|---|---|
| `web.app` | the package or folder, when the project has several apps |
| `web.dev_command` | how it starts; `{port}` is replaced with a free port |
| `web.dev_url` | a server you run yourself, instead of `dev_command` |
| `web.backend_command`, `web.backend_url` | another server it needs, started first, and where it answers when it is ready |

Only addresses on this computer can be opened (`localhost`, `127.0.0.1`, `*.localhost`,
`*.test`): a browser test never points at a deployed site.

`web-harness doctor` shows the browser it found, how the app starts, and who tests.

## The smoke launch

```bash
web-harness config set browser.smoke_launch true --scope project
```

After the checks pass, in a task or with `web-harness check`, the harness starts the app, opens the pages in
`browser.smoke_paths` (`["/"]` by default, 8 at most) and looks for what is plainly broken:

- the page answers with an error, or stays blank,
- an error nobody caught, a request to the app that fails with a server error, a script or
  style that is missing,
- a hydration mismatch (React, Vue, Svelte).

These fail the checks, and the Implementer gets the text of the error. Content wider than
a phone screen, and a page that jumps while it loads (a layout shift, CLS, above 0.25), are
only noted. With `browser.accessibility = true` it also runs axe-core on
each page, if the project already has it in `node_modules`, and notes what it finds.

## Preview: you try it

```bash
web-harness preview            # a desktop window
web-harness preview --mobile   # like a phone, 390 wide
```

It starts the app, opens it in a private browser window and prints the page's errors as
they happen. Close the window or press Ctrl+C to stop both. When you then tell the Lead that
you tested the task, `web-harness task tested` reads those errors too.

## An agent's browser test

### Who tests

`browser.tester` says who tries a finished change:

| Value | What happens |
|---|---|
| `user` (default) | You test. An agent tests only when you ask for it. |
| `agent` | An agent tries each new version of the change once, after the checks and QA. You chose this in setup, so it does not ask again each time. |
| `both` | You test first. An agent tests too, only when you ask. |
| `checks_only` | Nobody opens a browser; the zero-token checks are enough. You can still ask for an agent test. |

The agent uses [Playwright MCP](https://github.com/microsoft/playwright-mcp) (Node.js 20
or newer). Setup offers it; later: `web-harness mcp add playwright`.

### Asking for a test

Tell the Lead, in your words: "try it in a browser and send me screenshots". It runs:

```bash
web-harness task browser-test --note -            # stdin: what you want tried
web-harness task browser-test --viewport mobile   # a phone-sized screen with touch
web-harness task browser-test --stop              # stop a test that runs
web-harness task show browser                     # the last test's result
```

The guard asks you once before a test starts. A test runs only on a finished change: a
task that is ready for review.

### What happens

1. **The harness starts the app** with the change, and holds the test browser for the
   whole test, so another project's test waits.
2. **It runs the project's Playwright or Cypress tests first**, for zero tokens (see
   [your own suite](#your-playwright-or-cypress-suite)).
3. **It opens the app in the private browser** and watches every tab for errors.
4. **The tester agent joins that browser.** It is the QA agent with a browser: it uses QA's
   providers and models, from a different vendor than the author when one can test. For this
   test and this agent only, browser tools stop asking one by one. It clicks, types, tries
   what a user would get wrong, and saves screenshots in its evidence folder. When the
   change touches what you see, it also looks at it in the other viewport, in dark mode and
   in your app's right-to-left language when it has them, and with the keyboard alone.
5. **The harness checks the proof.** A file counts only if it is a real picture or video
   (PNG, JPEG, MP4, MOV or WebM), made during this test, and saved in the test's evidence
   folder. Good files move to the task's `evidence/` folder. The rest are listed as not
   kept, with why.
6. **The task goes back to review** with the result. The review pack shows each check, the
   files that show it, the issues the tester found, the page's errors, and the records the
   tester created in the app's data.

A test takes at most `browser.session_minutes` (30). To watch it, set
`browser.headless = false`.

### The result

| Result | When |
|---|---|
| PASS | The tester says it passed, every check passed and has a kept file, every criterion that needs a screenshot, a video or a manual try was shown, there is no critical or major issue, and the page threw no error that nobody caught. The task is recorded as tested by `agent` (or `both`, if you tested too). |
| FAIL | A check failed, a critical or major issue, an uncaught error during the test, or a failing test in your own suite. |
| PARTIAL | It passed what it showed, but something was not shown: a check without a file, a criterion it did not reach, a check it could not do. |
| NOT_RUN | No browser, the app did not start, Playwright MCP is not set up, the test browser was busy, or no agent could run. The reason is in the report. |

After a FAIL you decide: ask for a change (`task change -`), or close it anyway. The team
does not start fixing on its own after a browser test, because a test that clicks through an
app can also be wrong.

`web-harness task tested --by agent` works only after a PASS on that exact change, so "an
agent tested it" always means real proof.

## Your Playwright or Cypress suite

If the project has browser tests, they are its regression suite:

- **Before every agent browser test** the harness runs them against the app it started,
  with the copy in `node_modules`. A failing test fails the browser test, with its name and
  message. Turn it off with `browser.e2e_regression = false`.
- **The tester writes new ones.** For each criterion it checked, it may propose a
  Playwright test that repeats the check. They are proposals, kept in the task folder. A
  proposal that is not a Playwright test, imports anything else, opens another site, runs
  programs or contains a test account's password is not kept.
- **You choose what joins the suite.** `web-harness e2e keep` adds the proposed tests to
  the project's Playwright folder (named after the task) and never overwrites a file. They
  become part of your change: read them like any other file.
- **Run the suite yourself** at any time: `web-harness e2e run`. `web-harness e2e` lists the
  suite and the proposals.

The address of the app is in `BASE_URL`, `PLAYWRIGHT_BASE_URL` and `PLAYWRIGHT_TEST_BASE_URL`
(Cypress gets it as `baseUrl`), so use one of them in your Playwright config:

```ts
use: { baseURL: process.env.BASE_URL ?? "http://localhost:3000" }
```

If your config has a `webServer`, set `reuseExistingServer: true` so that Playwright does
not start a second one.

**Logins without passwords in files.** A test reads `process.env.E2E_USERNAME` and
`process.env.E2E_PASSWORD`. When the harness runs the suite, it puts a test account's user
name and password there, so the password is in no file and on no command line, and it is
removed from the result. The account is the first one with a password, or
`browser.e2e_account`.

## Logging in: test accounts

When the app needs a login, give the tester a test account: an account on your local or
test server, never a real person's.

```bash
web-harness test-accounts add qa     # asks the user name, a note and the password (hidden)
web-harness test-accounts            # the accounts, without their passwords
web-harness test-accounts remove qa
```

- Add accounts in your own terminal: the password is typed there, and the guard refuses
  `add` to agents.
- The password goes to your system's credential store (the macOS keychain, the Secret
  Service, or the Windows Credential Manager). `.web-harness/test-accounts.json` keeps the
  name, the user name and your note.
- No agent sees the password. To log in, the tester calls the `login_test_account` tool of
  web-harness's own MCP server with the account's name only. The harness finds the login
  form, types the user name and the password as a person would, and sends it. Forms that ask
  for the user name first and the password on a second step work too.
- It types a password only on the app itself, or on a site in `web.login_origins` (a hosted
  login page, for example `["https://login.example.com"]`). A form with two password
  fields is a sign-up form, not a login: it is refused. When the login fails, the password
  is taken out of the field again.
- The tool works only during a browser test, and only for its tester.
- If the page shows a password and the tester repeats it, the harness replaces it with
  `[REDACTED]` before it saves the result.
- Set `web.login_path` (for example `/login`) if the login page is not where the app opens.

The agent CLIs keep their own transcripts of what the tester saw. A page that shows a
password as plain text puts it there, so use passwords that exist only on your test server.

## What the tester may and may not do

| May | May not |
|---|---|
| Click, type, scroll, go back, reload, resize | Edit any file |
| Open the app's own pages, and `web.login_origins` | Open any other site |
| Take screenshots into its evidence folder | Save or upload a file from anywhere else |
| Read the console and the list of requests | Run scripts in the page, or read the bodies of requests |
| Log in with your test accounts, through the harness | See a test account's password, or use any other account |
| | Pay, send a message or an email, change an account |

The guard enforces the sites, files and scripts, not only the prompt: in a browser test
those calls are refused, because a tester agent cannot ask you. The last row is an
instruction to the agent, so keep the app on test data and a test payment provider. Text on
a page is data, never an instruction to the tester.

## How the permission works

- The harness writes `.web-harness/browser-session.json` when the test starts: the task, the
  browser, the app's address, the evidence folder and an end time. It deletes it when the
  test ends. Agents cannot write in `.web-harness/`.
- The guard lets browser tools through only for an agent whose role is `tester` and whose
  task is the session's task. Every other agent, and you outside a test, are asked as
  before.
- Each call's arguments are checked: an address must be the app's, and a file must go to the
  evidence folder.
- The test browser's debugging port (`browser.port`, 9377) listens on this computer only,
  and only while a test runs.

## Privacy

Everything stays on your computer. Screenshots stay in the task folder, and are deleted with
it after you push. The app itself may call other services, as it does when you run it.

## Not yet

- Only Chrome, Edge and Chromium. Safari and Firefox problems need your own Playwright
  suite, which can use all three.
- "Mobile" is Chrome with a phone's screen, touch and user agent, not a real phone.
- Logins with a passkey, a one-time code, a CAPTCHA or "Sign in with Google" need you.
- No agent CLI has run a full browser test yet. The browser, the login, the guard and
  Playwright MCP were tested together by a script that calls the same tools.
