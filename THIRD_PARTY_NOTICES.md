# Third-party notices

web-harness is released under the MIT License (see `LICENSE`).

## Code adapted from other projects

**mobile-harness** (<https://github.com/Hamoda96/mobile-harness>), Copyright (c) 2026
Mahmoud Hamoda, MIT License. web-harness is a web version of it. The core, the guard, the
providers, the setup, the office and desktop app, the prompts and much of the documentation
come from it; the platform checks, the detectors, the browser testing, the catalogs, the
architecture profiles and the evals were rewritten for the web.

The eval fixture apps in `evals/fixtures/` (their code, tests and translations) were written
for web-harness and are MIT like the rest.

## Ideas and prior art

These projects shaped the design of mobile-harness. No code was copied from them.

- **android-agent-harness** (MIT) by Rabee Elkholy: zero-token gates on changed code,
  impacted tests, EN/AR string parity, phone QA profiles.
- **agent-conductor** (MIT): a single lead with role-based agents and resumable state.
- **GitHub Spec Kit** (MIT): consistency checks between the request, the plan and the acceptance criteria.
- **BMAD Method**: PASS / CONCERNS / FAIL / WAIVED quality gates.
- **superpowers** (MIT): systematic, root-cause-first debugging.

Ideas that web-harness added on top. No code was copied from them either.

- **destructive_command_guard** by Jeffrey Emanuel: its list of commands that destroy work was
  tried on the guard to find what it missed.
- **aislop** (MIT): code that says it is not finished, and imports that no manifest has.
- **DiffGate** (Apache-2.0): the same checks on a pull request, code that is written again, and the
  holes that agents often add in an edit.
- **Agents Shipgate** by ThreeMoonsLab: a change to what agents may do is shown before it merges.
- **The 3 Levels of Harness Engineering**, a video by Leon van Zyl: a check when the agent says
  it is done.
- **pi-warden**: the guard reads the scripts that a command starts.
- **stop-that-shit**: failures that look like an empty answer, and changes outside the plan.
- **agentlint**: protection that a change removes.
- **OpenLore**: generated files that say so, and names that nothing defines any more.
- **Ultimate Bug Scanner** by Jeffrey Emanuel: async mistakes and listeners that nobody removes.
- **cc-sdd**: the change compared with the files of the plan.
- **everything-claude-code**: git hooks as protected files, and a test that fails before the fix.
- **vibe-shield** and **vibeguard**: the owner taken from the request, and unsigned webhooks.
- A Conf42 talk by Oleksandr Kryvchenko: the ways to read a secret that the guard is tried with.

## Tools that web-harness can install for you

web-harness does not bundle these tools. With your consent, it installs them from
their official sources, pinned to exact versions, under their own licenses. See
`src/web_harness/skills/catalog.py` (agent skills) and `src/web_harness/mcp_catalog.py`
(MCP servers) for the full lists, sources, pinned versions and licenses.
