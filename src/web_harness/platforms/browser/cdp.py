"""A small client for the Chrome DevTools Protocol, with the standard library only.

One WebSocket to the browser on this computer, JSON messages, and one reader thread that
hands answers to the caller and events to whoever listens. Each page is a session of the
same connection (`Target.attachToTarget` with flatten)."""

from __future__ import annotations

import base64
import contextlib
import json
import os
import socket
import struct
import threading
import urllib.request
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

Listener = Callable[[str, dict[str, Any], str], None]  # (method, params, session id)
MAX_MESSAGE = 64 * 1024 * 1024


class CdpError(RuntimeError):
    """The browser did not answer, or refused the command."""


def get_json(endpoint: str, path: str, timeout: float = 5) -> Any:
    """One of the browser's /json addresses, never through a proxy."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(f"{endpoint}{path}", timeout=timeout) as answer:
        return json.loads(answer.read(4 * 1024 * 1024))


class WebSocket:
    """The client half of RFC 6455, as far as the browser needs it."""

    def __init__(self, url: str, timeout: float = 10) -> None:
        parts = urlsplit(url)
        host, port = parts.hostname or "127.0.0.1", parts.port or 80
        if host not in ("127.0.0.1", "localhost", "::1"):
            raise CdpError("the harness only drives a browser on this computer")
        self.sock = socket.create_connection((host, port), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall(
            (
                f"GET {parts.path} HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\n"
                f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
                "Sec-WebSocket-Version: 13\r\n\r\n"
            ).encode()
        )
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = self.sock.recv(4096)
            if not chunk or len(head) > 65536:
                raise CdpError("the browser refused the connection")
            head += chunk
        head, self._buffer = head.split(b"\r\n\r\n", 1)
        if b" 101 " not in head.split(b"\r\n", 1)[0]:
            raise CdpError("the browser refused the connection")
        self.sock.settimeout(None)
        self._sending = threading.Lock()

    def _read(self, size: int) -> bytes:
        while len(self._buffer) < size:
            chunk = self.sock.recv(max(65536, size - len(self._buffer)))
            if not chunk:
                raise CdpError("the browser closed the connection")
            self._buffer += chunk
        data, self._buffer = self._buffer[:size], self._buffer[size:]
        return data

    def _frame(self, opcode: int, payload: bytes) -> None:
        mask = os.urandom(4)
        size = len(payload)
        head = bytes([0x80 | opcode])
        if size < 126:
            head += bytes([0x80 | size])
        elif size < 65536:
            head += bytes([0x80 | 126]) + struct.pack(">H", size)
        else:
            head += bytes([0x80 | 127]) + struct.pack(">Q", size)
        repeated = (mask * (size // 4 + 1))[:size]
        masked = (int.from_bytes(payload, "big") ^ int.from_bytes(repeated, "big")).to_bytes(
            size, "big"
        )
        with self._sending:
            self.sock.sendall(head + mask + masked)

    def send(self, text: str) -> None:
        self._frame(0x1, text.encode())

    def receive(self) -> str:
        """The next whole text message."""
        parts: list[bytes] = []
        total = 0
        while True:
            first, second = self._read(2)
            size = second & 0x7F
            if size == 126:
                size = struct.unpack(">H", self._read(2))[0]
            elif size == 127:
                size = struct.unpack(">Q", self._read(8))[0]
            total += size
            if total > MAX_MESSAGE:
                raise CdpError("the browser sent too much")
            payload = self._read(size)
            opcode = first & 0x0F
            if opcode == 0x8:
                raise CdpError("the browser closed the connection")
            if opcode == 0x9:
                self._frame(0xA, payload)
                continue
            if opcode == 0xA:
                continue
            parts.append(payload)
            if first & 0x80:
                return b"".join(parts).decode("utf-8", "replace")

    def close(self) -> None:
        with contextlib.suppress(OSError):
            self.sock.shutdown(socket.SHUT_RDWR)
        with contextlib.suppress(OSError):
            self.sock.close()


class Client:
    """Commands and events of one browser."""

    def __init__(self, endpoint: str) -> None:
        self.endpoint = endpoint
        try:
            url = str(get_json(endpoint, "/json/version")["webSocketDebuggerUrl"])
            self.socket = WebSocket(url)
        except (OSError, ValueError, KeyError) as exc:
            raise CdpError(f"no browser answers at {endpoint}") from exc
        self._ids = 0
        self._lock = threading.Lock()
        self._waiting: dict[int, tuple[threading.Event, dict[str, Any]]] = {}
        self._listeners: list[Listener] = []
        self.closed = threading.Event()
        threading.Thread(target=self._listen, name="cdp", daemon=True).start()

    def on(self, listener: Listener) -> None:
        self._listeners.append(listener)

    def _listen(self) -> None:
        try:
            while True:
                message = json.loads(self.socket.receive())
                if "id" in message:
                    waiting = self._waiting.pop(message["id"], None)
                    if waiting:
                        waiting[1].update(message)
                        waiting[0].set()
                    continue
                for listener in list(self._listeners):
                    with contextlib.suppress(Exception):  # one bad event must not end the watch
                        listener(
                            str(message.get("method", "")),
                            message.get("params") or {},
                            str(message.get("sessionId", "")),
                        )
        except (CdpError, OSError, ValueError):
            pass
        finally:
            self.closed.set()
            for event, _ in list(self._waiting.values()):
                event.set()

    def send(self, method: str, params: dict[str, Any] | None = None, session: str = "") -> int:
        """Send a command without waiting: the only safe way from inside a listener."""
        with self._lock:
            self._ids += 1
            number = self._ids
        message: dict[str, Any] = {"id": number, "method": method, "params": params or {}}
        if session:
            message["sessionId"] = session
        self.socket.send(json.dumps(message))
        return number

    def call(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        session: str = "",
        timeout: float = 30,
    ) -> dict[str, Any]:
        event, answer = threading.Event(), {}
        with self._lock:
            self._ids += 1
            number = self._ids
            self._waiting[number] = (event, answer)
        message: dict[str, Any] = {"id": number, "method": method, "params": params or {}}
        if session:
            message["sessionId"] = session
        try:
            self.socket.send(json.dumps(message))
        except OSError as exc:
            raise CdpError("the browser is gone") from exc
        if not event.wait(timeout):
            self._waiting.pop(number, None)
            raise CdpError(f"{method} did not finish in {timeout:.0f} s")
        if "error" in answer:
            raise CdpError(f"{method}: {answer['error'].get('message', 'failed')}")
        if "result" not in answer:
            raise CdpError("the browser closed")
        return answer["result"]

    def pages(self) -> list[dict[str, Any]]:
        targets = self.call("Target.getTargets")["targetInfos"]
        return [t for t in targets if t["type"] == "page" and not t["url"].startswith("devtools:")]

    def attach(self, target: str) -> Page:
        answer = self.call("Target.attachToTarget", {"targetId": target, "flatten": True})
        return Page(self, answer["sessionId"], target)

    def close(self) -> None:
        self.socket.close()


class Page:
    """One tab."""

    def __init__(self, client: Client, session: str, target: str) -> None:
        self.client, self.session, self.target = client, session, target

    def call(
        self, method: str, params: dict[str, Any] | None = None, timeout: float = 30
    ) -> dict[str, Any]:
        return self.client.call(method, params, self.session, timeout)

    def evaluate(self, expression: str, timeout: float = 30, *, wait: bool = False) -> Any:
        """The value of a JavaScript expression in the page."""
        answer = self.call(
            "Runtime.evaluate",
            {"expression": expression, "returnByValue": True, "awaitPromise": wait},
            timeout,
        )
        if "exceptionDetails" in answer:
            raise CdpError("the page refused the script")
        return answer["result"].get("value")

    def screenshot(self) -> bytes:
        answer = self.call("Page.captureScreenshot", {"format": "png"}, 60)
        return base64.b64decode(answer["data"])

    def detach(self) -> None:
        with contextlib.suppress(CdpError):
            self.client.call("Target.detachFromTarget", {"sessionId": self.session}, timeout=5)
