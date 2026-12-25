"""Telemetry opt-outs for the web tools that the harness and its agents run.

Every agent run and every check gets these variables, so a tool never reports usage
from this machine. Each one is documented by its tool (see docs/safety.md).
"""

from __future__ import annotations

ENV: dict[str, str] = {
    "NEXT_TELEMETRY_DISABLED": "1",
    "NUXT_TELEMETRY_DISABLED": "1",
    "ASTRO_TELEMETRY_DISABLED": "1",
    "GATSBY_TELEMETRY_DISABLED": "1",
    "STORYBOOK_DISABLE_TELEMETRY": "1",
    "TURBO_TELEMETRY_DISABLED": "1",
    "NG_CLI_ANALYTICS": "false",
    "WRANGLER_SEND_METRICS": "false",
    "CHECKPOINT_DISABLE": "1",  # Prisma
    "YARN_ENABLE_TELEMETRY": "0",
    "CHROME_DEVTOOLS_MCP_NO_USAGE_STATISTICS": "1",
    "DO_NOT_TRACK": "1",  # the shared opt-out that many smaller tools read
}
