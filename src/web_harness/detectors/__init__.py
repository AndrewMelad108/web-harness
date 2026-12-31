"""Detectors read the diff between two snapshots and report risks, for zero tokens."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ..architecture.profiles import chosen
from . import (
    a11y,
    boundaries,
    by_hand,
    ci,
    code,
    endpoints,
    failures,
    hidden,
    layers,
    migrations,
    packages,
    permissions,
    protection,
    release,
    repeated,
    stack,
    still_used,
    tampering,
    unfinished,
    untrusted,
    waiting,
    websec,
)
from .base import DiffContext, Finding, Severity, build_context

DETECTORS: dict[str, Callable[[DiffContext], list[Finding]]] = {
    "test-tampering": tampering.detect,
    unfinished.NAME: unfinished.detect,
    packages.NAME: packages.detect,
    hidden.NAME: hidden.detect,
    permissions.NAME: permissions.detect,
    ci.NAME: ci.detect,
    "web-security": websec.detect,
    untrusted.NAME: untrusted.detect,
    endpoints.NAME: endpoints.detect,
    "server-client": boundaries.detect,
    protection.NAME: protection.detect,
    still_used.NAME: still_used.detect,
    failures.NAME: failures.detect,
    waiting.NAME: waiting.detect,
    by_hand.NAME: by_hand.detect,
    "release-impact": release.detect,
    "data-migration": migrations.detect,
    "stack-lock": stack.detect,
    "accessibility": a11y.detect,
    repeated.NAME: repeated.detect,
    "code": code.detect,
}

__all__ = ["DETECTORS", "DiffContext", "Finding", "Severity", "build_context", "run_all"]

_ORDER = {Severity.CRITICAL: 0, Severity.WARNING: 1, Severity.INFO: 2}


def run_all(
    ctx: DiffContext,
    *,
    disabled: tuple[str, ...] = (),
    cfg: dict[str, Any] | None = None,
) -> list[Finding]:
    """Every detector on the diff. `cfg` makes the architecture gate strict for the
    platforms where the user picked a profile."""
    findings: list[Finding] = []
    for name, detector in DETECTORS.items():
        if name not in disabled:
            findings.extend(detector(ctx))
    if layers.NAME not in disabled:
        findings.extend(layers.detect(ctx, chosen(cfg or {})))
    followed = {(f.file, f.line) for f in findings if f.detector == untrusted.NAME}
    findings = [
        f
        for f in findings
        if f.detector == untrusted.NAME
        or not _only_moved(ctx, f)
        and not (f.detector == websec.NAME and (f.file, f.line) in followed)
    ]
    return sorted(findings, key=lambda f: (_ORDER[f.severity], f.file, f.line or 0))


def _only_moved(ctx: DiffContext, finding: Finding) -> bool:
    """Whether the line of a finding was in the project before, in another place. The detector
    `untrusted-input` looks at more than the line, and compares by itself."""
    return finding.line is not None and (finding.file, finding.line) in ctx.moved
