# Security Policy

web-harness runs AI coding agents on your machine, inside your web projects.
Security is a core feature, not an afterthought. This page explains what we protect,
how, and how to report a problem.

## Reporting a vulnerability

Please **do not open a public issue** for security problems.
Use GitHub's private reporting instead:
**Security → Report a vulnerability** on this repository.

We aim to acknowledge reports within 3 working days and to ship a fix or a
mitigation for confirmed high-severity issues within 14 days.

## Supported versions

| Version | Supported |
|---|---|
| latest `0.x` release | ✅ |
| older `0.x` releases | ❌ (please upgrade) |

## Security model (summary)

| Risk | What web-harness does |
|---|---|
| Agents reading secrets (`.env`, `.npmrc`, private keys, service account files) | Deny-read rules in every agent's guard hook; secret masking in any diff sent to a model |
| Destructive or external actions (deploys, package publishing, production databases, `git push`) | Always blocked until **you** approve that exact command once |
| Agents grading their own work | Reviewer must come from a different vendor; checks are run by the harness, not by the agent |
| Agents gaming tests (editing tests, skipping, re-recording snapshots) | Test-tampering detector on every diff; snapshot updates need your approval |
| Malicious skills or MCP servers | Only reviewed, pinned skills and servers from a short catalog, each skill checked against its hash. MCP tools that send, publish, delete or push ask you first |
| Prompt injection from tickets, logs, comments or web pages | Treated as data, never as instructions; no command is executed from them |
| Untrusted code (someone else's pull request) | Reviewed from the diff only; nothing is checked out or run without your approval |
| Telemetry | web-harness sends **nothing**. Third-party tools are installed with their telemetry turned off where they allow it |

Hooks are guardrails, not a sandbox. web-harness combines them with each CLI's own
sandbox and permission modes, so a single bypass does not open everything.

The full model, with the known gaps of each release, is in [docs/safety.md](docs/safety.md).
