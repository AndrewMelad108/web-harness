"""Watch every tab of the harness's browser for what a person would call broken: an error
nobody caught, a server error, a file that is missing, a hydration mismatch. With
`mobile`, every tab also behaves like a phone."""

from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from ...redact import redact
from ..results import Crash
from .cdp import CdpError, Client
from .chrome import VIEWPORTS

MOBILE_AGENT = (
    "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/{major}.0.0.0 Mobile Safari/537.36"
)
HYDRATION = re.compile(r"hydrat(?:ion|ing)[^\n]*(?:fail|mismatch|didn't match|did not match|error)|"
                       r"did not match\. Server", re.I)  # fmt: skip
IGNORED_PATHS = re.compile(r"/favicon\.|/apple-touch-icon|\.map$|/\.well-known/|\.hot-update\.")
NOISE = re.compile(r"ResizeObserver loop|Script error\.?$|chrome-extension://")
MAX_EVENTS = 60


@dataclass
class Seen:
    when: float  # seconds since the epoch
    crash: Crash


@dataclass
class Watch:
    """Errors since the watch started. `problems` are real; `warnings` are only shown."""

    client: Client
    origins: set[str]  # the app's own addresses
    mobile: bool = False
    problems: list[Seen] = field(default_factory=list)
    warnings: list[Seen] = field(default_factory=list)
    statuses: dict[str, int] = field(default_factory=dict)  # page address -> its HTTP status
    busy: dict[str, set[str]] = field(default_factory=dict)  # session -> requests in flight
    _pages: dict[str, str] = field(default_factory=dict)  # session -> address
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def start(self) -> Watch:
        self.client.on(self._event)
        self.client.call(
            "Target.setAutoAttach",
            {"autoAttach": True, "waitForDebuggerOnStart": True, "flatten": True},
        )
        for page in self.client.pages():  # the tabs that were open before
            if page["url"] and not page.get("attached"):
                self.client.call(
                    "Target.attachToTarget", {"targetId": page["targetId"], "flatten": True}
                )
        return self

    def _setup(self, session: str, kind: str) -> None:
        send = self.client.send
        if kind in ("page", "iframe"):
            for domain in ("Page", "Network", "Runtime", "Log"):
                send(f"{domain}.enable", {}, session)
        if kind == "page" and self.mobile:
            width, height = VIEWPORTS["mobile"]
            send(
                "Emulation.setDeviceMetricsOverride",
                {"width": width, "height": height, "deviceScaleFactor": 2, "mobile": True},
                session,
            )
            send("Emulation.setTouchEmulationEnabled", {"enabled": True}, session)
            agent = MOBILE_AGENT.format(major=self._major())
            send(
                "Emulation.setUserAgentOverride",
                {"userAgent": agent, "platform": "Android"},
                session,
            )
        send("Runtime.runIfWaitingForDebugger", {}, session)

    def _major(self) -> str:
        return getattr(self, "major", "143")

    def _add(self, crash: Crash, *, real: bool) -> None:
        crash.message = redact(crash.message.strip())[:400]
        with self._lock:
            into = self.problems if real else self.warnings
            if len(into) < MAX_EVENTS and not any(s.crash.short() == crash.short() for s in into):
                into.append(Seen(time.time(), crash))

    def _own(self, url: str) -> bool:
        parts = urlsplit(url)
        return f"{parts.scheme}://{parts.netloc}" in self.origins

    def _event(self, method: str, params: dict[str, Any], session: str) -> None:
        if method == "Target.attachedToTarget":
            info = params["targetInfo"]
            self._pages[params["sessionId"]] = info.get("url", "")
            self._setup(params["sessionId"], info.get("type", ""))
        elif method == "Page.frameNavigated" and not params["frame"].get("parentId"):
            self._pages[session] = params["frame"].get("url", "")
        elif method == "Runtime.exceptionThrown":
            self._exception(params["exceptionDetails"], session)
        elif method == "Runtime.consoleAPICalled" and params.get("type") == "error":
            text = " ".join(
                str(a.get("value", a.get("description", ""))) for a in params.get("args", [])
            )
            if text.strip() and not NOISE.search(text):
                bad = bool(HYDRATION.search(text))
                kind = "hydration mismatch" if bad else "console error"
                self._add(Crash(kind, text.splitlines()[0], self._where(session)), real=bad)
        elif method == "Network.requestWillBeSent":
            if params.get("type") not in ("EventSource", "WebSocket"):
                self.busy.setdefault(session, set()).add(params["requestId"])
        elif method in ("Network.loadingFinished", "Network.loadingFailed"):
            self.busy.get(session, set()).discard(params["requestId"])
        elif method == "Network.responseReceived":
            self._response(params, session)

    def _where(self, session: str) -> str:
        parts = urlsplit(self._pages.get(session, ""))
        return parts.path or ""

    def _exception(self, details: dict[str, Any], session: str) -> None:
        error = details.get("exception") or {}
        text = str(error.get("description") or error.get("value") or details.get("text") or "error")
        if NOISE.search(text.splitlines()[0]):
            return
        kind = "hydration mismatch" if HYDRATION.search(text) else "uncaught error"
        lines = [line.strip() for line in text.splitlines()]
        self._add(Crash(kind, lines[0], self._where(session), lines[:20]), real=True)

    def _response(self, params: dict[str, Any], session: str) -> None:
        answer = params["response"]
        url, status, kind = str(answer["url"]), int(answer["status"]), params.get("type")
        if kind == "Document":
            self.statuses[url.split("#")[0]] = status
        if not self._own(url) or IGNORED_PATHS.search(urlsplit(url).path):
            return
        path = urlsplit(url).path
        if status >= 500:
            crash = Crash(f"server error {status}", path, self._where(session))
            self._add(crash, real=True)
        elif status == 404 and kind in ("Script", "Stylesheet"):
            self._add(Crash("missing file", path, self._where(session)), real=True)
        elif status == 404 and kind in ("Image", "Font"):
            self._add(Crash("missing file", path, self._where(session)), real=False)

    def since(self, when: float = 0) -> list[Crash]:
        with self._lock:
            return [s.crash for s in self.problems if s.when >= when]

    def noted(self) -> list[Crash]:
        with self._lock:
            return [s.crash for s in self.warnings]

    def settle(self, session: str, quiet_s: float = 0.6, timeout_s: float = 15) -> None:
        """Wait until the page has had no request in flight for a moment."""
        deadline, calm = time.monotonic() + timeout_s, None
        while time.monotonic() < deadline:
            if self.busy.get(session):
                calm = None
            elif calm is None:
                calm = time.monotonic()
            elif time.monotonic() - calm >= quiet_s:
                return
            time.sleep(0.05)


def watch(client: Client, url: str, *, mobile: bool = False, version: str = "") -> Watch:
    parts = urlsplit(url)
    origins = {f"{parts.scheme}://{parts.netloc}"}
    if parts.hostname in ("localhost", "127.0.0.1"):
        origins |= {f"{parts.scheme}://{h}:{parts.port}" for h in ("localhost", "127.0.0.1")}
    found = Watch(client, origins, mobile)
    match = re.search(r"/(\d+)", version)
    found.__dict__["major"] = match.group(1) if match else "143"
    return found.start()


__all__ = ["CdpError", "Watch", "watch"]
