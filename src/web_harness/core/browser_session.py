"""A browser test's permission: the tester agent's clicks do not ask one by one.

You approve a browser test once: you asked for it, or setup turned agent testing on. For
that test, and only for its tester agent, the guard lets the browser tools through until
the test ends or its time runs out. The browser may open only the app itself (and the
login sites in web.login_origins), and files must go to the test's evidence folder.
Running scripts in the page and reading request bodies still ask, which a tester agent
cannot do, so they are refused. See docs/browser-testing.md.
"""

from __future__ import annotations

import json
import math
import os
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import urlsplit

from ..paths import PROJECT_DIRNAME

FILE = "browser-session.json"
LOGIN = "browser-login.json"  # while it is fresh, the harness is typing a password
LOGIN_S = 60
ROLE = "tester"  # the only role a browser session can ever cover


@dataclass(frozen=True)
class BrowserSession:
    task: str
    until: float  # seconds since the epoch
    browser: str  # as the user knows it, e.g. "Chrome 143, desktop 1280x800"
    viewport: str  # desktop or mobile
    why: str  # "asked" (the user asked for it) or "setting" (browser.tester = agent)
    evidence: str  # the folder its screenshots go to (absolute)
    role: str = ROLE
    endpoint: str = ""  # the browser's debugging address, on this computer
    url: str = ""  # the app's address
    origins: tuple[str, ...] = ()  # the only sites the tester may open

    def minutes_left(self, now: float | None = None) -> int:
        """Whole minutes, rounded up: a 5-minute session shows 5 when it starts."""
        return max(0, math.ceil((self.until - (now or time.time())) / 60))


def path(root: Path) -> Path:
    return root / PROJECT_DIRNAME / FILE


def origin(url: str) -> str:
    """`https://host:port` of an address, or "" when it is not a web address."""
    parts = urlsplit(url.strip())
    if parts.scheme not in ("http", "https") or not parts.netloc or "@" in parts.netloc:
        return ""
    return f"{parts.scheme}://{parts.netloc.lower()}"


def app_origins(url: str, extra: list[str]) -> tuple[str, ...]:
    """The app's own address (localhost and 127.0.0.1 are the same), and the login sites."""
    own = origin(url)
    found = [own]
    for one, other in (("localhost", "127.0.0.1"), ("127.0.0.1", "localhost")):
        if urlsplit(own).hostname == one:
            found.append(own.replace(one, other))
    return tuple(dict.fromkeys(o for o in [*found, *map(origin, extra)] if o))


def start(
    root: Path,
    task: str,
    *,
    minutes: float,
    browser: str,
    viewport: str,
    why: str,
    evidence: Path,
    endpoint: str,
    url: str,
    origins: tuple[str, ...],
) -> BrowserSession:
    session = BrowserSession(
        task,
        time.time() + minutes * 60,
        browser,
        viewport,
        why,
        str(evidence.resolve()),
        endpoint=endpoint,
        url=url,
        origins=origins,
    )
    target = path(root)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps(asdict(session)), encoding="utf-8")
    os.replace(temporary, target)
    return session


def current(root: Path, now: float | None = None) -> BrowserSession | None:
    """The session in force, or None: none started, ended, expired or unreadable."""
    try:
        data = json.loads(path(root).read_text(encoding="utf-8"))
        session = BrowserSession(
            task=str(data["task"]),
            until=float(data["until"]),
            browser=str(data.get("browser", "")),
            viewport=str(data.get("viewport", "")),
            why=str(data.get("why", "")),
            evidence=str(data["evidence"]),
            role=str(data.get("role", "")),
            endpoint=str(data.get("endpoint", "")),
            url=str(data.get("url", "")),
            origins=tuple(str(o) for o in data.get("origins", [])),
        )
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    if session.role != ROLE or session.until <= (now or time.time()):
        return None
    if not session.evidence or not Path(session.evidence).is_absolute():
        return None
    return session


def end(root: Path) -> None:
    path(root).unlink(missing_ok=True)


@contextmanager
def login_running(root: Path) -> Iterator[None]:
    """While the harness types a password, the tester's tools wait: a page snapshot shows
    what is in every field, a password too."""
    marker = root / PROJECT_DIRNAME / LOGIN
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(json.dumps({"until": time.time() + LOGIN_S}), encoding="utf-8")
    try:
        yield
    finally:
        marker.unlink(missing_ok=True)


def login_is_running(root: Path) -> bool:
    try:
        data = json.loads((root / PROJECT_DIRNAME / LOGIN).read_text(encoding="utf-8"))
        return float(data["until"]) > time.time()
    except (OSError, ValueError, KeyError, TypeError):
        return False


def for_agent(root: Path, role: str, task: str | None) -> BrowserSession | None:
    """The session that covers this agent, or None: browser tools ask as usual."""
    if role != ROLE or not task:
        return None
    session = current(root)
    return session if session is not None and session.task == task else None


def inside(value: str, folder: str) -> bool:
    """Whether a file path an agent gave is inside `folder` (relative paths never are:
    the tool may resolve them from anywhere)."""
    try:
        given = Path(os.path.expanduser(value))
        if not given.is_absolute():
            return False
        real = Path(os.path.realpath(given))
        base = Path(os.path.realpath(folder))
    except (OSError, ValueError):
        return False
    return real != base and base in real.parents
