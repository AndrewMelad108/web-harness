"""A small, predictable wrapper around subprocess."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Result:
    args: list[str]
    returncode: int
    stdout: str
    stderr: str
    duration_s: float
    timed_out: bool = False

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.timed_out

    def reason(self, lines: int) -> str:
        """The last lines it printed, which say why it failed."""
        said = (self.stderr or self.stdout).strip().splitlines()[-lines:]
        return " ".join(said) or "no output"


def run(
    args: list[str],
    cwd: Path | str | None = None,
    env: dict[str, str] | None = None,
    timeout: float | None = None,
    input_text: str | None = None,
    tree: bool = False,
) -> Result:
    """Run a command without a shell. Never raises for a non-zero exit code.

    `tree` is for commands that start workers of their own, like test runners: a timeout
    stops them too. Otherwise a test in an endless loop would keep running, and hold the
    output open, after its runner was stopped.
    """
    start = time.monotonic()
    merged_env = {**os.environ, **env} if env else None
    if tree:
        return _run_tree(args, cwd, merged_env, timeout, start)
    # Never inherit stdin: some CLIs wait for piped input when stdin is not a terminal.
    stdin_args: dict[str, object] = (
        {"input": input_text} if input_text is not None else {"stdin": subprocess.DEVNULL}
    )
    try:
        proc = subprocess.run(
            args,
            cwd=str(cwd) if cwd else None,
            env=merged_env,
            **stdin_args,  # type: ignore[arg-type]
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        return Result(args, proc.returncode, proc.stdout, proc.stderr, time.monotonic() - start)
    except subprocess.TimeoutExpired as exc:
        out, err = _text(exc.stdout), _text(exc.stderr)
        return Result(args, -1, out, err, time.monotonic() - start, timed_out=True)
    except FileNotFoundError as exc:
        return Result(args, 127, "", str(exc), time.monotonic() - start)


def _text(value: bytes | str | None) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return value or ""


def _run_tree(
    args: list[str],
    cwd: Path | str | None,
    env: dict[str, str] | None,
    timeout: float | None,
    start: float,
) -> Result:
    try:
        child = subprocess.Popen(
            args, cwd=str(cwd) if cwd else None, env=env, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
            errors="replace", start_new_session=sys.platform != "win32",
        )  # fmt: skip
    except FileNotFoundError as exc:
        return Result(args, 127, "", str(exc), time.monotonic() - start)
    try:
        out, err = child.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_tree(child)
        out, err = child.communicate()
        return Result(args, -1, out, err, time.monotonic() - start, timed_out=True)
    except BaseException:  # Ctrl-C reaches only us: the child has its own group
        _kill_tree(child)
        child.wait()
        raise
    return Result(args, child.returncode, out, err, time.monotonic() - start)


def _kill_tree(child: subprocess.Popen[str]) -> None:
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(child.pid)], capture_output=True, check=False
        )
        return
    try:
        os.killpg(child.pid, signal.SIGKILL)  # the group that _run_tree made
    except (ProcessLookupError, PermissionError):
        child.kill()
