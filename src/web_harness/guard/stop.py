"""A last look when Claude Code says it is done, for the work that is no task: the diff
detectors read the changes, and a critical finding goes back to the agent, once.

Off by default (`checks.on_stop`). A task has its own checks, so nothing runs during one."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from .. import jsonfile
from ..paths import ProjectPaths

SHOWN = 8
TOLD_FILE = "stop-check.json"
MOST_TOLD = 500  # findings to remember


def _digest(finding: Any) -> str:
    return hashlib.sha256(f"{finding.file}\0{finding.message}".encode()).hexdigest()[:16]


def _critical(root: Path, cfg: dict[str, Any]) -> list[Any]:
    from ..core import flow, snapshot
    from ..detectors.base import Severity, build_context

    base = snapshot.tree_of(root, snapshot.head(root))
    tree = snapshot.write_tree(root)
    if base == tree:
        return []
    findings = flow.all_findings(build_context(root, base, tree), cfg)
    return [f for f in findings if f.severity == Severity.CRITICAL]


def answer(event: dict[str, Any], root: Path, paths: ProjectPaths, cfg: dict[str, Any]) -> str:
    """What Claude Code reads on stdout: "" lets it stop."""
    if cfg.get("checks", {}).get("on_stop") is not True or event.get("stop_hook_active"):
        return ""
    from ..core.tasks import TaskStore

    if TaskStore(paths).active() is not None:
        return ""
    found = _critical(root, cfg)
    file = paths.dir / TOLD_FILE
    told = [d for d in jsonfile.read_object(file).get("told", []) if isinstance(d, str)]
    new = [f for f in found if _digest(f) not in told]
    if not new:
        return ""  # each finding is told once: the user may have accepted it
    jsonfile.write(file, {"told": (told + [_digest(f) for f in new])[-MOST_TOLD:]})
    lines = [f"- {f.where()}: {f.message}" + (f" {f.hint}" if f.hint else "") for f in new[:SHOWN]]
    if len(new) > SHOWN:
        lines.append(f"- and {len(new) - SHOWN} more: web-harness check --detectors-only")
    reason = (
        "web-harness read the changes that are not committed and found this:\n"
        + "\n".join(lines)
        + "\nFix what you changed. If something is meant to be so, or is not yours, tell the "
        "user and stop."
    )
    return json.dumps({"decision": "block", "reason": reason})
