"""What the access probes of every framework share: where a view is written, which words
mark a login, and no network. `access.py` copies this file next to the probe, into the
temporary copy of the project. It is never imported here."""

import contextlib
import inspect
import json
import os
import random
import re
import socket
import uuid

HERE = os.path.dirname(os.path.realpath(__file__))
OUT = os.environ["WH_ACCESS_OUT"]
# {file: the lines the change added, or null for a new file}, and the added lines of routes.
ADDED = json.loads(os.environ["WH_ACCESS_ADDED"])
# {file: the line before each place where lines were only taken out}
REMOVED = json.loads(os.environ.get("WH_ACCESS_REMOVED") or "{}")
ROUTED = os.environ.get("WH_ACCESS_ROUTED", "")
SAFE = ("GET", "HEAD", "OPTIONS")
SECRET = re.compile(r"AUTH|COOKIE|TOKEN|KEY|USER|SESSION|SECRET")
EXPECTED = re.compile(  # a whole word of the address
    r"(?:^|[/_-])(?:log-?in|log-?out|sign-?(?:in|up)|register|password|health\w*|ping|webhooks?|"
    r"callback|schema|swagger|redoc|robots|sitemap|manifest)(?:[/_.-]|$)|/token(?:/|$)",
    re.I,
)
CONTACT = re.compile(r"phone|mobile|email", re.I)  # some projects know a person by these


def say(**what):
    with open(OUT, "a", encoding="utf-8") as file:
        file.write(json.dumps(what) + "\n")


def source(thing):
    """(file from the project, first line, last line), or None for a library's code."""
    try:
        lines, start = inspect.getsourcelines(thing)
        path = os.path.abspath(inspect.getsourcefile(thing))
    except (OSError, TypeError):
        return None
    if "site-packages" in path or "dist-packages" in path:
        return None
    path = os.path.realpath(path)
    if not path.startswith(HERE + os.sep):
        return None
    return path[len(HERE) + 1 :].replace(os.sep, "/"), start, start + len(lines) - 1


def touched(place, others=()):
    if place is None or place[0] not in ADDED:
        return False
    lines = ADDED[place[0]]
    if lines is None:
        return True
    return any(
        place[1] <= line <= place[2] and not any(o[1] <= line <= o[2] for o in others)
        for line in lines
    )


@contextlib.contextmanager
def offline(local=False):
    """The wrong person may reach code that the test did not mock, so no real service is
    called. `local` lets through what runs on this computer, like the tests' own database."""
    real = socket.socket.connect, socket.socket.connect_ex

    def refuse(self, where):
        host = str(where[0]) if isinstance(where, tuple) else "localhost"
        if local and (host in ("localhost", "::1") or host.startswith("127.")):
            return real[0](self, where)
        raise OSError("web-harness: no network while it tries an address")

    socket.socket.connect = socket.socket.connect_ex = refuse
    try:
        yield
    finally:
        socket.socket.connect, socket.socket.connect_ex = real


def new_value(value, max_length=None):
    """Another value of the same kind, for a column that must be unique."""
    if isinstance(value, uuid.UUID):
        return uuid.uuid4()
    if isinstance(value, str) and re.fullmatch(r"[+\d][\d -]{6,}", value):  # a phone number
        return re.sub(r"\d", lambda _: random.choice("0123456789"), value)
    if isinstance(value, str):
        return f"wh{uuid.uuid4().hex[:8]}{value}"[: max_length or None]
    if isinstance(value, int) and not isinstance(value, bool):
        return value + 1000003
    return None
