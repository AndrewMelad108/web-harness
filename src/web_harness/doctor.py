"""`web-harness doctor`: is everything wired, installed and safe?"""

from __future__ import annotations

import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from . import (
    accounts,
    architecture,
    codemap,
    coexist,
    config,
    lsp,
    mcp,
    skills,
    testaccounts,
    tickets,
)
from .core import snapshot
from .detectors import hidden
from .guard import seen as guard_seen
from .paths import ProjectPaths, find_project_root
from .platforms.browser import app as browser_app
from .platforms.browser import chrome, e2e
from .platforms.common import Check
from .platforms.detect import detect
from .platforms.js import doctor as js_doctor
from .platforms.python import doctor as python_doctor
from .providers import REGISTRY
from .providers import profiles as provider_profiles
from .providers.agy import Bucket
from .providers.errors import LIMIT_ERRORS, ErrorKind
from .providers.fallback import Health
from .rules import generator

MARK = {True: "✓", False: "✗", None: "⚠"}


@dataclass
class Line:
    ok: bool | None
    name: str
    detail: str
    fix: str = ""

    def render(self) -> str:
        text = f"{MARK[self.ok]} {self.name}: {self.detail}"
        return text + (f"\n    fix: {self.fix}" if self.fix and self.ok is not True else "")


def _flags_ok(provider_name: str) -> tuple[bool, list[str]]:
    provider = REGISTRY[provider_name]
    missing: list[str] = []
    for sub, flags in provider.required_flags().items():
        text = provider.help_text(*sub.split()) if sub else provider.help_text()
        missing += [flag for flag in flags if not re.search(re.escape(flag) + r"\b", text)]
    return not missing, missing


def cooldown_lines(health: Health, name: str) -> list[Line]:
    """Any active cooldown for `name` (default or named profiles), labeled by its real cause."""
    lines: list[Line] = []
    prefix = f"{name}:"
    keys = [k for k in sorted(health.entries()) if k == name or k.startswith(prefix)]
    for key in keys:
        profile = key.split(":", 1)[1] if ":" in key else ""
        until = health.cooling_until(name, profile=profile)
        if until is None:
            continue
        reason = health.reason(name, profile=profile) or "error"
        detail = health.detail(name, profile=profile)
        model = health.model(name, profile=profile)
        who = f"{name} ({profile})" if profile else name
        when = f"{until.astimezone():%H:%M}"
        reset_cmd = f"web-harness providers reset {name}"
        if reason in LIMIT_ERRORS:
            lines.append(
                Line(
                    None,
                    f"{who} limit",
                    f"resting until {when} ({reason})",
                    f"If the limit already reset: {reset_cmd}",
                )
            )
        elif reason == ErrorKind.MODEL_NOT_FOUND:
            if model and detail:
                extra = f" ({model}: {detail})"
            elif detail or model:
                extra = f" ({detail or model})"
            else:
                extra = ""
            lines.append(
                Line(
                    None,
                    f"{who} model",
                    f"model not available{extra}; paused until {when}",
                    f"Check `web-harness models` or update {name}, then run: {reset_cmd}",
                )
            )
        elif reason == ErrorKind.AUTH:
            extra = f": {detail}" if detail else ""
            lines.append(
                Line(
                    None,
                    f"{who} auth",
                    f"sign-in failed{extra}; paused until {when}",
                    f"Sign in again, then run: {reset_cmd}",
                )
            )
        else:
            extra = f": {detail}" if detail else ""
            lines.append(
                Line(
                    None,
                    f"{who} status",
                    f"paused until {when} ({reason}{extra})",
                    f"Run: {reset_cmd}",
                )
            )
    return lines


# What to do when a CLI has the hook on disk but has never called it.
GUARD_UNSEEN = {
    "claude": "Open `claude` in a set-up project once; it runs the hook on its first tool call.",
    "codex": "Open `codex`, run /hooks and trust the web-harness hook. Then use Codex once "
    "in a set-up project.",
    "agy": "In a set-up project, ask agy to read .env. The guard should block it.",
}


def guard_line(name: str, hooked: bool) -> Line:
    """The guard of one CLI: missing, on disk but never run, or seen running."""
    if not hooked:
        return Line(False, f"{name} guard", "missing", "Run: web-harness rules sync --hooks")
    when = guard_seen.last(name)
    if when is None:
        return Line(
            None,
            f"{name} guard",
            f"installed, but {name} has not run it yet",
            GUARD_UNSEEN.get(name, ""),
        )
    return Line(True, f"{name} guard", f"installed; {name} last ran it {guard_seen.age(when)}")


def summary(lines: list[Line]) -> str:
    """The last line of `doctor`: problems and warnings are both counted."""
    failed = sum(1 for line in lines if line.ok is False)
    warned = sum(1 for line in lines if line.ok is None)
    if not failed and not warned:
        return "All good."
    parts = []
    if failed:
        parts.append(f"{failed} problem(s)")
    if warned:
        parts.append(f"{warned} warning(s)")
    tail = "" if failed else " Nothing is broken; each warning says how to clear it."
    return ", ".join(parts) + "." + tail


def global_checks(agy_usage: list[Bucket] | None = None) -> list[Line]:
    """`agy_usage`: the agy quota, when the caller has just asked for it."""
    lines = [Line(sys.version_info >= (3, 11), "Python", sys.version.split()[0])]
    version = snapshot.git_version()
    lines.append(
        Line(
            version >= (2, 23),
            "git",
            ".".join(map(str, version)) or "not found",
            "Install git 2.23 or newer.",
        )
    )
    cfg = config.load_global()
    lines += [Line(ok, "account", detail, fix) for ok, detail, fix in accounts.global_lines(cfg)]
    lines += connection_checks(cfg)
    allowed = cfg.get("privacy", {}).get("allowed_providers", list(REGISTRY))
    health = Health()
    for name, provider in REGISTRY.items():
        if name not in allowed:
            continue
        version_text = provider.version()
        if version_text is None:
            lines.append(
                Line(
                    None,
                    name,
                    "not installed",
                    f"Install it, or remove {name} from "
                    "your providers with `web-harness setup global`.",
                )
            )
            continue
        flags_ok, missing = _flags_ok(name)
        detail = version_text + ("" if flags_ok else f"; missing flags: {', '.join(missing)}")
        lines.append(Line(flags_ok or None, name, detail, f"Update {name} to the latest version."))
        hooked = generator.hook_installed(name)
        lines.append(guard_line(name, hooked))
        if name == "agy":
            if agy_usage is None:
                agy_usage = REGISTRY["agy"].usage()
            lines += agy_quota_lines(agy_usage)
        for ok, detail, fix in provider_profiles.global_lines(cfg, name, exe=provider.executable()):
            head, sep, rest = detail.partition(": ")
            lines.append(Line(ok, head if sep else name, rest if sep else detail, fix))
        lines += cooldown_lines(health, name)
    return lines


def connection_checks(cfg: dict) -> list[Line]:
    """Your connections: are their secrets in the store, and can the CLIs start them?"""
    from . import credstore
    from .mcp import connections

    own = connections.load(cfg)
    if not own:
        return []
    lines = []
    for conn in own.values():
        missing = connections.missing_secrets(conn)
        if missing:
            lines.append(
                Line(
                    False,
                    "connection",
                    f"{conn.name}: {', '.join(missing)} not in {credstore.describe()}",
                    f"web-harness connections secret {missing[0]}",
                )
            )
        else:
            lines.append(Line(True, "connection", f"{conn.name}: {conn.shown()}"))
    if any(c.needs_launcher for c in own.values()) and not shutil.which(connections.LAUNCHER):
        lines.append(
            Line(
                False,
                "connection",
                "the agent CLIs start your connections with `web-harness mcp run`, but "
                "`web-harness` is not on PATH",
                "Install web-harness with pipx",
            )
        )
    return lines


def agy_quota_lines(buckets: list[Bucket] | None) -> list[Line]:
    """The agy quota per model group, from `agy usage --json` (agy 1.5.22 and later)."""
    if not buckets:
        return [
            Line(
                None,
                "agy quota",
                "unknown: `agy usage` needs agy 1.5.22 or later and a Google sign-in",
                "Run: agy update",
            )
        ]
    groups: dict[str, list[str]] = {}
    empty = False
    for bucket in buckets:
        text = f"{bucket.window or 'limit'} {round(bucket.remaining * 100)}%"
        if bucket.empty:
            empty = True
            if bucket.reset_at:
                text += f" until {bucket.reset_at.astimezone():%a %H:%M}"
        groups.setdefault(bucket.group, []).append(text)
    detail = "; ".join(f"{group} {', '.join(parts)}" for group, parts in groups.items())
    return [Line(None if empty else True, "agy quota", detail + " left")]


def project_checks(start: Path | None = None) -> list[Line]:
    root = find_project_root(start)
    if root is None:
        return [Line(None, "project", "not inside a git repository")]
    paths = ProjectPaths(root)
    lines = [
        Line(paths.config.exists(), "project setup", str(root), "Run: web-harness setup project")
    ]
    exclude = snapshot.git_path(root, "info/exclude")
    excluded = exclude.exists() and "/.web-harness/" in exclude.read_text(encoding="utf-8")
    lines.append(
        Line(
            excluded,
            "harness folder hidden from git",
            ".git/info/exclude",
            "Run: web-harness rules sync",
        )
    )
    cfg = config.effective(config.load_global(), config.load_project(paths))
    team = config.team_on(cfg)
    has_block = generator.has_block(root)
    if team or has_block:
        detail = "AGENTS.md" if team else "still in AGENTS.md, but team.enabled is false"
        fix = "Run: web-harness rules sync"
        lines.append(Line(has_block == team, "Lead instructions", detail, fix))
    else:
        lines.append(Line(True, "team", "off (team.enabled): the guard and the checks only"))
    on_stop = cfg.get("checks", {}).get("on_stop") is True
    if on_stop and not generator.hook_installed("claude", event="Stop"):
        lines.append(
            Line(
                False,
                "check when Claude Code stops",
                "checks.on_stop is on, but its hook is not installed",
                "Run: web-harness rules sync --hooks",
            )
        )
    strange = hidden.review(root)
    if strange:
        shown = "; ".join(f"{where} {what}" for where, what in strange[:3])
        more = f" (and {len(strange) - 3} more)" if len(strange) > 3 else ""
        lines.append(
            Line(
                False,
                "instructions for agents",
                shown + more,
                "Read these lines: agents follow them. Remove what you did not write",
            )
        )
    detection = detect(root)
    lines.append(
        Line(
            bool(detection.platforms) or None,
            "platforms",
            ", ".join(detection.platforms) or "none detected",
        )
    )
    if detection.notes:
        lines.append(Line(None, "platforms", "; ".join(detection.notes)))
    lines += [_line(c) for c in (*js_doctor.run(root, cfg), *python_doctor.run(root, cfg))]
    problems = config.validate(cfg)
    lines.append(Line(not problems, "config", "valid" if not problems else "; ".join(problems)))
    for note in config.warnings(cfg):
        lines.append(Line(None, "config", note))
    if paths.config.exists():
        lines += architecture_checks(detection.platforms, cfg)
        platforms = skills.platform_list(cfg, root)
        lines += [
            Line(ok, "skills", detail, fix)
            for ok, detail, fix in skills.doctor_lines(root, platforms)
        ]
        providers = list(cfg.get("privacy", {}).get("allowed_providers", []))
        lines += [
            Line(ok, "mcp", detail, fix)
            for ok, detail, fix in mcp.doctor_lines(root, platforms, providers)
        ]
        lines += [
            Line(ok, "test accounts", detail, fix) for ok, detail, fix in testaccounts.status(root)
        ]
        if team:
            lines += [
                Line(ok, "code map", detail, fix) for ok, detail, fix in codemap.status(root, cfg)
            ]
        lines += [
            Line(ok, "language server", detail, fix)
            for ok, detail, fix in lsp.status(root, platforms, providers)
        ]
    lines += [
        Line(ok, "account", detail, fix) for ok, detail, fix in accounts.doctor_lines(root, cfg)
    ]
    for ok, detail, fix in provider_profiles.project_lines(cfg):
        head, sep, rest = detail.partition(": ")
        lines.append(Line(ok, head if sep else "profile", rest if sep else detail, fix))
    lines += [
        Line(ok, "tickets", detail, fix) for ok, detail, fix in tickets.doctor_lines(root, cfg)
    ]
    if team or cfg.get("browser", {}).get("smoke_launch"):
        lines += browser_test_checks(root, cfg)
    lines += coexistence_checks(root)
    return lines


def _line(check: Check) -> Line:
    return Line(check.ok, check.name, check.detail, check.fix)


def browser_test_checks(root: Path, cfg: dict) -> list[Line]:
    """Who tries a finished change in a browser, and whether it can be opened."""
    settings = cfg.get("browser", {})
    tester = settings.get("tester", "user")
    clis = mcp.browser_test_clis(root)
    lines: list[Line] = []
    if tester == "agent" and not clis:
        lines.append(
            Line(
                False,
                "browser test",
                "browser.tester is agent, but Playwright MCP is not set up",
                "web-harness mcp add playwright",
            )
        )
    elif clis:
        who = (
            "an agent, after each change"
            if tester == "agent"
            else "you; an agent only when you ask for it"
        )
        lines.append(Line(True, "browser test", f"{who} (Playwright for {', '.join(clis)})"))
    try:
        found = browser_app.plan(root, cfg)
    except browser_app.AppError as exc:
        return [*lines, Line(None, "app", str(exc).splitlines()[0], "See docs/browser-testing.md")]
    started = " ".join(found.argv) if found.argv else found.url
    lines.append(Line(True, "app", f"{found.label}: {started}"))
    path = chrome.find(str(settings.get("executable") or ""))
    if path is None:
        lines.append(Line(None, "browser", "no Chrome, Edge or Chromium found", chrome.INSTALL))
    else:
        lines.append(Line(True, "browser", path))
    tests = e2e.suite(root, str(cfg.get("web", {}).get("app") or ""))
    if tests:
        lines.append(Line(True, "browser tests", f"{len(tests)} file(s) run before an agent tests"))
    return lines


def architecture_checks(platforms: list[str], cfg: dict) -> list[Line]:
    """Whether new code has a chosen architecture on each platform."""
    picks = architecture.chosen(cfg)
    lines = []
    for platform in platforms:
        if not architecture.for_platform(platform):
            continue
        label = architecture.LABEL[platform]
        pick = picks.get(platform)
        if pick:
            profile = architecture.get(platform, pick)
            name = profile.name if profile else "the project's own pattern"
            lines.append(Line(True, f"architecture ({label})", name))
        else:
            lines.append(
                Line(
                    None,
                    f"architecture ({label})",
                    "not chosen: agents copy the nearest existing code",
                    "Run: web-harness setup project",
                )
            )
    return lines


def coexistence_checks(root: Path) -> list[Line]:
    return [
        Line(
            None,
            rules_file,
            "has rules from another agent harness",
            "Check that they do not contradict the web-harness block.",
        )
        for rules_file in coexist.detect(root).harness_words
    ]
