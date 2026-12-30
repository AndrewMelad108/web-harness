"""Which project a tool call belongs to, and whether the guard has a say in it.

The hook is installed once for the whole computer, so it runs in every session. It
speaks up only in projects you set up with web-harness, and for the agents web-harness
starts itself. Anywhere else it answers nothing and writes nothing.

This runs before every tool call, so it imports only what Python loads quickly; the rest
of the guard is loaded when the project is a set-up one.
"""

from __future__ import annotations

import json
import os
import sys
from collections import namedtuple
from collections.abc import Mapping

CLIS = ("claude", "codex", "agy")
# Set by web-harness for the agents it starts: the guard always covers those.
OWN_AGENTS = ("WEB_HARNESS_ROLE", "WEB_HARNESS_TASK", "WEB_HARNESS_UI_LEAD")
CONFIG = os.path.join(".web-harness", "project.toml")


# root: the work tree whose files the rules are about. home: the project that holds
# .web-harness; differs only in a linked worktree. (typing.NamedTuple loads slowly.)
Scope = namedtuple("Scope", ("root", "home"))


def _main_worktree(folder: str) -> str | None:
    """The main work tree of a linked one (`git worktree add`), whose .git is a file."""
    try:
        with open(os.path.join(folder, ".git"), encoding="utf-8") as file:
            text = file.read(4096).strip()
    except (OSError, UnicodeDecodeError):
        return None
    git_dir, found, _ = (
        text.removeprefix("gitdir:").strip().replace("\\", "/").rpartition("/.git/worktrees/")
    )
    return os.path.join(folder, git_dir) if found else None


def set_up(start: str) -> Scope | None:
    """The nearest set-up project from `start` upwards."""
    folder = os.path.realpath(start)
    while True:
        if os.path.isfile(os.path.join(folder, CONFIG)):
            return Scope(folder, folder)
        main = _main_worktree(folder)
        if main is not None and os.path.isfile(os.path.join(main, CONFIG)):
            return Scope(folder, os.path.realpath(main))
        parent = os.path.dirname(folder)
        if parent == folder:
            return None
        folder = parent


def find(event: object, env: Mapping[str, str]) -> Scope | None:
    """The set-up project of this call, or None. The session's own project counts too:
    an agent does not leave the guard behind with `cd`."""
    cwd = event.get("cwd") if isinstance(event, dict) else None
    for start in (cwd, env.get("CLAUDE_PROJECT_DIR"), os.getcwd()):
        if isinstance(start, str) and start and (scope := set_up(start)):
            return scope
    return None


def covers(event: object, env: Mapping[str, str]) -> bool:
    return any(env.get(name) for name in OWN_AGENTS) or find(event, env) is not None


def main(cli: str) -> int:
    """`web-harness guard <cli>`: answer the tool call on stdin."""
    text = sys.stdin.read()
    try:
        event = json.loads(text)
    except ValueError:
        event = None  # in a set-up project the hook blocks what it cannot read
    if not covers(event, os.environ):
        return 0
    from .hook import run_hook

    code, out, err = run_hook(cli, text)
    if out:
        sys.stdout.write(out)
    if err:
        sys.stderr.write(err)
    return code
