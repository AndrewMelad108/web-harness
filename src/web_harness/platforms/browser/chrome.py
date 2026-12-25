"""Find Chrome (or Edge, or Chromium) and start a private one: a new empty profile, no
sign-ins, no extensions, and a debugging port that only this computer can reach. Your own
browser and its profile are never touched."""

from __future__ import annotations

import contextlib
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from .cdp import CdpError, get_json

NAMES = (
    "google-chrome",
    "google-chrome-stable",
    "chromium",
    "chromium-browser",
    "microsoft-edge",
    "microsoft-edge-stable",
    "brave-browser",
)
MAC = (
    "Google Chrome.app/Contents/MacOS/Google Chrome",
    "Chromium.app/Contents/MacOS/Chromium",
    "Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
)
WINDOWS = (
    "Google/Chrome/Application/chrome.exe",
    "Chromium/Application/chrome.exe",
    "Microsoft/Edge/Application/msedge.exe",
)
FLAGS = (
    "--no-first-run",
    "--no-default-browser-check",
    "--disable-background-networking",
    "--disable-component-update",
    "--disable-default-apps",
    "--disable-domain-reliability",
    "--disable-extensions",
    "--disable-sync",
    "--disable-save-password-bubble",
    "--disable-features=Translate,PasswordManagerOnboarding,MediaRouter,OptimizationHints",
    "--metrics-recording-only",
    "--password-store=basic",
    "--use-mock-keychain",
)
INSTALL = "Install Google Chrome, or set browser.executable"
VIEWPORTS = {"desktop": (1280, 800), "mobile": (390, 844)}
START_S = 30


def _playwright_builds() -> list[Path]:
    """Chromium builds that Playwright has already downloaded, the newest first."""
    base = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if base:
        folder = Path(base)
    elif sys.platform == "darwin":
        folder = Path.home() / "Library/Caches/ms-playwright"
    elif sys.platform == "win32":
        folder = Path(os.environ.get("LOCALAPPDATA", "")) / "ms-playwright"
    else:
        folder = Path.home() / ".cache/ms-playwright"
    patterns = (
        "chromium-*/chrome-linux*/chrome",
        "chromium-*/chrome-mac*/Chromium.app/Contents/MacOS/Chromium",
        "chromium-*/chrome-mac*/*.app/Contents/MacOS/*",
        "chromium-*/chrome-win*/chrome.exe",
        "chromium_headless_shell-*/chrome*/*headless*shell*",
    )
    found: list[Path] = []
    for pattern in patterns:
        found += sorted(folder.glob(pattern), reverse=True) if folder.is_dir() else []
    return [p for p in found if p.is_file() and os.access(p, os.X_OK)]


def find(executable: str = "") -> str | None:
    """The browser to use: the configured one, an installed one, or Playwright's."""
    if executable:
        path = Path(executable).expanduser()
        return str(path) if path.is_file() else shutil.which(executable)
    for name in NAMES:
        if found := shutil.which(name):
            return found
    folders: list[Path] = []
    relatives: tuple[str, ...] = ()
    if sys.platform == "darwin":
        folders, relatives = [Path("/Applications"), Path.home() / "Applications"], MAC
    elif sys.platform == "win32":
        keys = ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")
        folders, relatives = [Path(os.environ[k]) for k in keys if os.environ.get(k)], WINDOWS
    for folder in folders:
        for relative in relatives:
            if (folder / relative).is_file():
                return str(folder / relative)
    builds = _playwright_builds()
    return str(builds[0]) if builds else None


def port_free(port: int) -> bool:
    for family, host in ((socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1")):
        try:
            with socket.socket(family, socket.SOCK_STREAM) as probe:
                probe.settimeout(1)
                if probe.connect_ex((host, port)) == 0:
                    return False
        except OSError:
            continue  # no IPv6 here
    return True


@dataclass
class Browser:
    endpoint: str
    version: str  # "Chrome/143.0.1"
    process: subprocess.Popen[bytes]

    @property
    def label(self) -> str:
        name, _, number = self.version.partition("/")
        return f"{name.removeprefix('Headless')} {number.split('.')[0]}".strip()


@contextmanager
def launch(
    executable: str = "",
    *,
    port: int = 0,
    headless: bool = True,
    viewport: str = "desktop",
    url: str = "about:blank",
) -> Iterator[Browser]:
    """A private browser, closed and forgotten at the end. Port 0 picks a free one."""
    path = find(executable)
    if path is None:
        raise CdpError(f"no Chrome, Edge or Chromium was found. {INSTALL}")
    if port and not port_free(port):
        raise CdpError(f"port {port} is in use by another program (browser.port changes it)")
    width, height = VIEWPORTS[viewport]
    profile = Path(tempfile.mkdtemp(prefix="wh-browser-"))
    argv = [
        path,
        *FLAGS,
        f"--remote-debugging-port={port}",
        f"--user-data-dir={profile}",
        f"--window-size={max(width, 500)},{height + (0 if headless else 90)}",
    ]
    if headless:
        argv += ["--headless=new", "--hide-scrollbars", "--mute-audio"]
    if sys.platform == "linux" and os.geteuid() == 0:
        argv.append("--no-sandbox")  # Chrome refuses to start as root (a container) without it
    quiet = subprocess.DEVNULL
    process = subprocess.Popen([*argv, url], stdin=quiet, stdout=quiet, stderr=quiet)
    try:
        yield _ready(process, profile, port)
    finally:
        _stop(process)
        shutil.rmtree(profile, ignore_errors=True)


def _ready(process: subprocess.Popen[bytes], profile: Path, port: int) -> Browser:
    deadline = time.monotonic() + START_S
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise CdpError(f"the browser closed at once (exit code {process.returncode})")
        number = port
        if not number:
            with contextlib.suppress(OSError, ValueError, IndexError):
                text = (profile / "DevToolsActivePort").read_text(encoding="utf-8")
                number = int(text.splitlines()[0])
        if number:
            endpoint = f"http://127.0.0.1:{number}"
            with contextlib.suppress(OSError, ValueError):
                version = str(get_json(endpoint, "/json/version", 2).get("Browser", "Chrome"))
                return Browser(endpoint, version, process)
        time.sleep(0.1)
    raise CdpError(f"the browser did not start in {START_S} s")


def _stop(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(5)
    except subprocess.TimeoutExpired:
        process.kill()
        with contextlib.suppress(subprocess.TimeoutExpired):
            process.wait(5)
