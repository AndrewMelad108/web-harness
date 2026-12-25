# Agent skills

Agent skills are folders of instructions (a `SKILL.md` and its references) that teach a
coding agent one job, such as writing fast React components or pages that work with a
screen reader. Claude Code, Codex and Antigravity all read them, and load a skill only when a
task needs it.

A skill runs with the agent's full permissions, so web-harness treats skills as
untrusted code. It installs only skills from a short catalog: official or well-known
sources, each pinned to a commit the maintainers read, and to the hash of its files.

## What fits your project

`web-harness setup project` lists the skills that fit, and installs them when you say
yes. `web-harness skills` shows them at any time:

```text
Installed:
  ✓ caveman: the reviewed version (Julius Brussee)
Recommended for this project, not installed:
  - accessibility (Addy Osmani, MIT): pages that work with a keyboard and a screen reader (WCAG 2.2)
Optional (install by name when you need one):
  - core-web-vitals (Addy Osmani, MIT): why a page loads, reacts or shifts badly (LCP, INP, CLS), and the fix
```

A skill is recommended when it is a core skill of one of your platforms, or when the
project uses what it is about (Pinia, Vitest, shadcn/ui). Optional skills are for one kind
of task; install them by name when you need them.

## The catalog

| Skill | Source | When it is recommended |
|---|---|---|
| `caveman` | [JuliusBrussee/caveman](https://github.com/JuliusBrussee/caveman) (Julius Brussee, Apache-2.0) | every project (the Lead's voice, see below) |
| `accessibility` | [addyosmani/web-quality-skills](https://github.com/addyosmani/web-quality-skills) (Addy Osmani, MIT) | every project with pages |
| `core-web-vitals`, `seo` | addyosmani/web-quality-skills | optional |
| `vercel-react-best-practices` | [vercel-labs/agent-skills](https://github.com/vercel-labs/agent-skills) (Vercel, MIT) | Next.js and React |
| `vercel-composition-patterns`, `web-design-guidelines` | vercel-labs/agent-skills | optional |
| `vue-best-practices` | [vuejs-ai/skills](https://github.com/vuejs-ai/skills) (the Vue AI community, MIT) | Vue |
| `vue-pinia-best-practices` | vuejs-ai/skills | the app uses Pinia |
| `vue-testing-best-practices` | vuejs-ai/skills | the app uses Vue and Vitest |
| `vue-router-best-practices` | vuejs-ai/skills | optional |
| `svelte-core-bestpractices` | [sveltejs/ai-tools](https://github.com/sveltejs/ai-tools) (the Svelte team, MIT) | Svelte |
| `angular-developer` | [angular/skills](https://github.com/angular/skills) (the Angular team, MIT) | Angular |
| `shadcn` | [shadcn-ui/ui](https://github.com/shadcn-ui/ui) (shadcn, MIT) | the app has shadcn/ui's `components.json` |
| `frontend-design` | [anthropics/skills](https://github.com/anthropics/skills) (Anthropic, Apache-2.0) | optional: a new page that should not look like a template |

There is no reviewed skill for Django, FastAPI or Flask yet; those projects get the
[architecture profiles](architecture-profiles.md) and your project rules.

`web-harness skills` notes what to know about a skill before you add it, for example
"adding a component downloads code, so the guard asks first".

## Commands

```bash
web-harness skills                       # what is installed, recommended and optional
web-harness skills add --recommended     # the skills that fit this project
web-harness skills add core-web-vitals   # one skill by name
web-harness skills update                # move to a newer reviewed version
web-harness skills remove core-web-vitals
web-harness skills check                 # are the installed files still the reviewed ones?
```

`add`, `update` and `remove` show what will change and ask first (`--yes` skips the
question). They wait until no task is open, so a task's changes stay apart. When the
Lead runs them for you, the guard asks for your approval first.

## How a skill is installed and checked

1. web-harness runs the open skills installer, pinned to one version:
   `npx -y skills@1.10.1 add <repo>@<reviewed commit> --skill <name> -a claude-code -a codex -a antigravity-cli -y --no-gitignore`,
   only for the CLIs the project allows. Its telemetry is off (`DISABLE_TELEMETRY=1`,
   `DO_NOT_TRACK=1`), which also turns off its online audit; the steps below stand in for it.
2. The files written must hash to the value the maintainers reviewed (the same
   `computedHash` the installer keeps in `skills-lock.json`). Anything else is removed
   again, and you are told why.
3. A local review reads every file. Hidden characters (zero-width spaces, direction
   overrides, Unicode tags) and instructions to deceive you block the skill. Scripts, and
   steps the team rules do not allow (commits, `curl | sh`, installs), are listed for you.

`web-harness skills check` and `web-harness doctor` repeat the hash check offline,
without Node: a skill whose files changed after it was installed is reported.

## Where the files go

- `.agents/skills/<name>/`: the skill, read by Codex and Antigravity.
- `.claude/skills/<name>`: a link to it, read by Claude Code.
- `skills-lock.json`: what was installed, from which commit, with its hash.

They stay on your computer: web-harness hides them from git in `.git/info/exclude`.
If your team already tracks `skills-lock.json` in git, installs change it like any other
file, and you decide whether to commit it.

Agents cannot install, change or remove skills: the guard blocks edits to these files,
and asks you before `npx skills`, or any change to a CLI's plugins or
MCP servers.

## What each role is told

The Planner, the Implementer and QA each get a short list of the installed skills that
help their work, for example QA gets `web-design-guidelines`. Every role, and the Lead in
AGENTS.md, is told that skills give know-how, not permission: when a skill says to
commit, push, install software, run its scripts or delete files, the team rules and the
guard win.

## The Lead's voice (caveman)

With `caveman` installed, the Lead's instructions in AGENTS.md tell it to talk to you in
the caveman voice: the answer first, short sentences, and every fact, number, path and
command kept, in the reply language you chose. Files, commits, pull requests and tickets
stay in full sentences, and so does the team's work: the Planner, the Implementer and QA
are not told to use it.

- Only the skill is installed: one `SKILL.md` and a README, plain text, no scripts.
  Caveman's own installer also adds a proxy, usage statistics and cloud routing;
  web-harness installs none of them.
- Say "normal mode" to the Lead to turn it off for a chat, or `web-harness skills
  remove caveman` to turn it off for the project.
- Expect a small saving. In the author's tests the voice wrote 3% fewer output tokens than
  a plain "Answer concisely." (JetBrains measured 8.5% fewer on 86 coding tasks, with no
  measurable loss in quality), and its rules cost about 1,160 tokens of input when they are
  loaded. The main gain is replies that are faster to read.

## Requirements and limits

- Installing needs Node.js 22.20 or newer and access to GitHub. Checking needs neither.
- Only catalog skills are installed by web-harness. Skills you add yourself (with
  `npx skills`) are listed as yours and checked for hidden text, but not
  against a review.
- A new reviewed version comes with a new web-harness release; `skills update` shows a
  link to the changes and asks before installing it.
