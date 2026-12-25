# Working next to other agent setups

Many projects already have some AI setup: rules for Cursor or Copilot, Claude Code hooks, or a
whole agent harness. `web-harness setup project` looks for them, tells you what it
found, and changes none of it. Run
`web-harness coexist` at any time to see the list again.

## What is detected

| Found | What it means for the team |
|---|---|
| Rules from another harness in AGENTS.md, CLAUDE.md or GEMINI.md | They stay. The Lead's block says to follow the web-harness flow for tasks |
| Rules for Cursor, Copilot, Windsurf, Cline, Roo Code, Junie, Continue, Amazon Q, Kilo Code, Goose | Listed only: they do not reach Claude Code, Codex or Antigravity |
| `.claude/settings.json` hooks, `.mcp.json`, `.codex/config.toml`, `.gemini/settings.json`, `.agents/hooks.json` | Listed: they apply to the team's agents in this project too |

## Next to another agent harness

- **Its hooks and the web-harness guard both run.** If one of them refuses an action, the
  action does not happen. A harness that lets agents edit only inside its own tasks also
  refuses the web-harness team's edits: turn its hooks off yourself for that CLI, or leave
  the CLI out of this project with `privacy.allowed_providers`.
- **Its updates can remove our block** when they rewrite the whole AGENTS.md or GEMINI.md.
  Run `web-harness rules sync` after each update of it.
- **mobile-harness in the same repository** (a mobile app next to a website): each keeps its
  own folder and its own guard. Use one Lead session for each, so that a task belongs to
  one harness only.

## Antigravity's terms

Antigravity's terms (section 6) allow calling the unmodified agy CLI headless, or as a
tool or subagent from another harness. They forbid using agy's credentials outside its
own runtime, using it as a raw model proxy, and sharing one subscription between people.
web-harness only starts the official `agy` program, with your own sign-in, on your
own machine.
