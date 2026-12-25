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

## Tools that web-harness can install for you

web-harness does not bundle these tools. With your consent, it installs them from
their official sources, pinned to exact versions, under their own licenses. See
`src/web_harness/skills/catalog.py` (agent skills) and `src/web_harness/mcp/catalog.py`
(MCP servers) for the full lists, sources, pinned versions and licenses.
