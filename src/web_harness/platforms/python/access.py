"""Who gets in? Every Django or FastAPI endpoint that the change added or touched is called
without a login, and as another user: the two mistakes that a passing test never shows, because
a test logs in as the right person.

Zero tokens. `access_probe.py` (Django) and `access_probe_fastapi.py` do the calling, inside the
project's own test runner and in a temporary copy of the project (see `strength.copy_of`).
Requests come from the project's tests, so they carry real data; an endpoint that no test calls
is only tried without a login.

Some endpoints are open or shared on purpose, and only a person knows. So a result is never
a verdict: the Implementer is asked once, then QA and the report show what is left.
"""

from __future__ import annotations

import difflib
import json
import re
import time
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any

from ...core import snapshot
from ...core.locks import LockBusy, file_lock
from ...detectors.base import DiffContext, FileChange
from ...paths import global_state_dir
from ..strength import copy_of
from .checks import MAX_TEST_FILES, tests_in_copy
from .graph import PyGraph, is_test
from .project import PyService, load, service_for

PROBE = "wh_access_probe"
COMMON = "wh_access_common"
PROBES = {"Django": "access_probe.py", "FastAPI": "access_probe_fastapi.py"}
VIEWS = re.compile(
    r"\bdef \w+\((?:self, *)?request\b|\bclass \w+\([^)]*View|@action|@api_view|"
    r"\burlpatterns\b|\.register\(|\bpath\("
)
FASTAPI = re.compile(
    r"@\w+\.(?:get|post|put|patch|delete|api_route)\(|\bAPIRouter\(|\.include_router\(|"
    r"\.add_api_route\("
)
ROUTES = re.compile(r"\b(?:re_)?path\(|\burl\(|\.register\(|\.as_view\(|\bviews?\.")
ADVICE = (
    "[access] For each of these: if the request or the plan does not say that it is meant to be "
    "public or shared, refuse it on the server and add a test that shows the refusal. If it is "
    "meant to be, leave it and say so in the summary."
)
TEST_ADVICE = (
    "[access] For each of these: add a test that calls it with the test client, logged in as "
    "the right person, and gets its normal answer. The check repeats that request as another "
    "user, so without the test nobody knows if somebody else gets in."
)
MAX_ASKED = 10
LOCKED = (("refused", 401), ("refused", 403))
WORST = ("open", "past", "refused", "shared", "unsure")


@dataclass
class Endpoint:
    route: str
    method: str
    file: str
    line: int
    view: str
    public: str = ""  # why it may be open on purpose
    # who tried -> (what happened, the answer's status, what of the first user's it touched)
    tries: dict[str, tuple[str, int, str]] = field(default_factory=dict)
    new: bool = False  # the change wrote it, or gave it its address
    admin_only: bool = False  # the tests call it as an admin, and an ordinary user got in too

    @property
    def stranger(self) -> tuple[str, int, str] | None:
        """Without a login: a test's own request says more than an empty one."""
        first, empty = self.tries.get("anonymous"), self.tries.get("nobody")
        if first and empty and first[0] == "open" and empty[:2] in LOCKED:
            return "unsure", *first[1:]  # it does ask for a login: a mock of the test let us in
        return first or empty

    @property
    def known(self) -> bool:
        """A test got an answer from it, and its login held without one: somebody was in."""
        return self.tries.get("anonymous", ("",))[0] == "refused"

    @property
    def key(self) -> tuple[str, str]:
        """One test is enough for PUT and PATCH: Django REST answers them with the same code."""
        return self.route, "PATCH" if self.method == "PUT" else self.method

    def short(self) -> str:
        return f"{self.method} {self.route} ({self.file}:{self.line} {self.view})"


@dataclass
class Access:
    endpoints: list[Endpoint] = field(default_factory=list)
    has_logins: bool = False  # something in the project asks for a login
    notes: list[str] = field(default_factory=list)
    duration_s: float = 0.0

    @property
    def open(self) -> list[Endpoint]:
        """Anybody gets in, and nothing says that this is meant."""
        return [
            e
            for e in self.endpoints
            if self.has_logins and not e.public and e.stranger and e.stranger[0] in ("open", "past")
        ]

    @property
    def crossed(self) -> list[Endpoint]:
        """Another user got at something that belongs to the first one."""
        wide = self.open
        return [
            e for e in self.endpoints if e not in wide and e.tries.get("other", ("",))[0] == "open"
        ]

    @property
    def untested(self) -> list[Endpoint]:
        """New, and no test gets an answer from it. Not known when the tests did not finish."""
        if not self.has_logins or self.notes:
            return []
        answered = {e.key for e in self.endpoints if {"anonymous", "other"} & set(e.tries)}
        missing = {
            e.key: e
            for e in self.endpoints
            if e.new and not e.public and e not in self.open and e.key not in answered
        }
        return list(missing.values())

    @property
    def status(self) -> str:
        if self.open or self.crossed:
            return "OPEN"
        return "PASS" if any(e.tries for e in self.endpoints) and self.has_logins else "SKIPPED"

    def _found(self) -> list[str]:
        lines = []
        for item in self.open:
            verdict, code, _ = item.stranger or ("", 0, "")
            how = "answered" if verdict == "open" else "let the request in and answered"
            lines.append(f"Open without a login: {item.short()} {how} {code}")
        for item in self.crossed:
            _, code, what = item.tries["other"]
            lines.append(
                f"Open to another user: {item.short()} answered {code} on somebody else's {what}"
            )
        return lines

    def _missing(self) -> list[str]:
        found = self.untested
        lines = [f"Needs a test, no test gets an answer from it: {e.short()}" for e in found]
        more = len(lines) - MAX_ASKED
        return [*lines[:MAX_ASKED], *([f"Needs a test: {more} more"] if more > 0 else [])]

    @property
    def message(self) -> str:
        tried = [e for e in self.endpoints if e.stranger]
        others = [e for e in self.endpoints if "other" in e.tries]
        lines = []
        if self.endpoints:
            lines.append(
                f"Access: tried {len(tried)} of {len(self.endpoints)} new or changed endpoints "
                f"without a login, and {len(others)} as another user ({self.duration_s:.0f} s)."
            )
        else:
            lines.append("Access: not tried.")
        lines += [f"  {line}" for line in self._found()]
        if tried and not self.has_logins:
            lines.append("  Nothing in the project asks for a login, so neither do these.")
        for item in tried if self.has_logins else []:
            verdict, code, _ = item.stranger or ("", 0, "")
            if item.public and verdict in ("open", "past"):
                lines.append(f"  Open on purpose, {item.public}: {item.short()}")
            elif verdict == "unsure":
                lines.append(f"  Not proved: {item.short()} answered {code} without a login")
        lines += [
            f"  The tests call it as an admin, but an ordinary user gets in too: {e.short()}"
            for e in self.endpoints
            if e.admin_only and e not in self.open and e not in self.crossed
        ]
        lines += [f"  {line}" for line in self._missing()]
        asked = {e.key for e in self.untested}
        alone = [
            e
            for e in self.endpoints
            if "other" not in e.tries and not e.public and e.key not in asked
        ]
        for why, found in (
            ("No test gets an answer from these with a login", [e for e in alone if not e.known]),
            (
                "The tests log in to these as nobody who is in the database",
                [e for e in alone if e.known],
            ),
        ):
            if found and self.has_logins:
                names = ", ".join(f"{e.method} {e.route}" for e in found[:8])
                more = f" and {len(found) - 8} more" if len(found) > 8 else ""
                lines.append(f"  {why}, so no other user: {names}{more}")
        return "\n".join([*lines, *(f"  Note: {note}" for note in self.notes)])

    def problems(self) -> list[str]:
        """For the Implementer, when somebody got in."""
        found = [f"[access] {line}" for line in self._found()]
        return [*found, ADVICE] if found else []

    def missing_tests(self) -> list[str]:
        """For the Implementer, when a new endpoint has no test to learn from."""
        found = [f"[access] {line}" for line in self._missing()]
        return [*found, TEST_ADVICE] if found else []


def _kind(service: PyService) -> str:
    """Which probe fits the service: Django, FastAPI, or "" for neither."""
    if service.manage:
        return "Django"
    return "FastAPI" if service.framework == "FastAPI" and service.pytest else ""


def _cuts(change: FileChange) -> list[int]:
    """Where lines were only taken out: the number of the line before each place. A login
    that somebody removed leaves no added line."""
    old, new = (change.old_text or "").splitlines(), (change.new_text or "").splitlines()
    if not change.removed or not old:
        return []
    steps = difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes()
    return [
        at
        for tag, first, last, at, _ in steps
        if tag == "delete" and "".join(old[first:last]).strip()
    ]


def _views(services: list[PyService], ctx: DiffContext) -> dict[str, list[FileChange]]:
    """The changed files of each Django or FastAPI service that may hold a view or a route."""
    found: dict[str, list[FileChange]] = {}
    for change in ctx.changes:
        path = change.path
        if change.status == "D" or not path.endswith(".py") or is_test(path):
            continue
        service = service_for(services, path)
        if service is None or "/migrations/" in f"/{path}":
            continue
        kind = _kind(service)
        views = {"Django": VIEWS, "FastAPI": FASTAPI}.get(kind)
        if views and views.search(change.new_text or change.added_text()):
            found.setdefault(service.rel, []).append(change)
    return found


def read(text: str, service: PyService, public: list[str]) -> Access:
    """What the probe wrote: one JSON per line, from every worker of the test run."""
    result = Access()
    found: dict[tuple[str, str], Endpoint] = {}
    events = []
    for line in text.splitlines():
        try:
            events.append(json.loads(line))
        except ValueError:
            continue  # two workers wrote at once
    for event in events:
        if event.get("kind") == "endpoint":
            key = event["route"], event["method"]
            meant = event["public"] or (
                "checks.access_public says so"
                if any(fnmatchcase(event["route"], pattern) for pattern in public)
                else ""
            )
            file = service.path(event["file"])
            found[key] = Endpoint(*key, file, event["line"], event["view"], meant)
            found[key].new = bool(event.get("new"))
    for event in events:
        if event.get("kind") == "login":
            result.has_logins = True
        if event.get("kind") != "try":
            continue
        item = found.get((event["route"], event["method"]))
        if item is None and event["method"] == "POST":  # a function that only takes a POST
            item = found.pop((event["route"], "GET"), None)
            if item is not None:
                item.method = "POST"
                found[item.route, "POST"] = item
        if item is None:
            continue
        new = event["verdict"], int(event["status"]), str(event.get("object") or "")
        old = item.tries.get(event["who"])
        if old is None or WORST.index(new[0]) < WORST.index(old[0]):
            item.tries[event["who"]] = new
        if new[0] == "refused" and new[1] in (301, 302, 303, 307, 401, 403):
            result.has_logins = True
        if event["who"] == "other":  # a test logs in to call it
            result.has_logins = True
            item.admin_only = bool(event.get("admin")) and new[0] in ("open", "shared")
    result.endpoints = sorted(found.values(), key=lambda e: (e.file, e.line, e.route, e.method))
    return result


def _try(
    service: PyService,
    copy: Path,
    changes: list[FileChange],
    ctx: DiffContext,
    cfg: dict[str, Any],
    timeout_s: float,
) -> Access:
    folder = copy / service.rel if service.rel else copy
    cut = len(service.rel) + 1 if service.rel else 0
    mine = {
        c.path[cut:]: None if c.status == "A" else [n for n, text in c.added if text.strip()]
        for c in changes
    }
    routed = [text for c in changes for _, text in c.added if ROUTES.search(text)]
    here = Path(__file__).parent
    for name, source in ((PROBE, PROBES[_kind(service)]), (COMMON, "access_common.py")):
        text = (here / source).read_text(encoding="utf-8")
        (folder / f"{name}.py").write_text(text, encoding="utf-8")
    out = folder / f"{PROBE}.out"
    env = {
        "WH_ACCESS_OUT": str(out),
        "WH_ACCESS_ADDED": json.dumps(mine),
        "WH_ACCESS_REMOVED": json.dumps({c.path[cut:]: _cuts(c) for c in changes}),
        "WH_ACCESS_ROUTED": "\n".join(routed),
    }
    # The change's own tests first: they know the new endpoints best.
    written = [c.path[cut:] for c in ctx.changes if c.status != "D" and is_test(c.path)]
    written = [path for path in written if (folder / path).is_file()]
    graph = PyGraph(service.dir)
    tests = graph.tests_for([*written, *mine])
    # A test calls a view by its address and does not import it: tests/shop/ for shop/api.py.
    apps = {Path(path).parent.name.lower() for path in mine if not path.endswith("urls.py")}
    tests += [
        path
        for path in sorted(graph.files)
        if is_test(path)
        and path not in tests
        and apps & {part.lower() for part in Path(path).parent.parts}
    ]
    tests = tests[:MAX_TEST_FILES]
    problems, timed_out = tests_in_copy(
        service, copy, [*tests, f"{PROBE}.py"], cfg, timeout_s, stop=False, env=env
    )
    text = out.read_text(encoding="utf-8", errors="replace") if out.is_file() else ""
    result = read(text, service, [str(p) for p in cfg["checks"].get("access_public") or []])
    if timed_out:
        result.notes.append(f"the tests did not finish in {timeout_s / 60:.0f} min")
    elif problems and not text:
        result.notes.append(f"the tests could not run: {problems[0].short()[:300]}")
    return result


def measure(
    root: Path, tree: str, ctx: DiffContext, cfg: dict[str, Any], *, minutes: float = 5
) -> Access | None:
    """None when the change touches no Django or FastAPI endpoint."""
    services = load(root, cfg)
    changed = _views(services, ctx)
    ready = [s for s in services if s.rel in changed and s.python is not None]
    if not ready:
        return None
    total = Access()
    start = time.monotonic()
    lock = global_state_dir() / "locks" / "build.lock"
    try:
        with (
            copy_of(root, tree) as copy,
            file_lock(lock, f"access check in {root.name}", timeout_s=30 * 60, poll_s=2),
        ):
            start = time.monotonic()
            for service in ready:
                found = _try(service, copy, changed[service.rel], ctx, cfg, minutes * 60)
                total.endpoints += found.endpoints
                total.notes += found.notes
                total.has_logins = total.has_logins or found.has_logins
    except (OSError, LockBusy, snapshot.GitError) as exc:
        total.notes.append(f"it could not run: {exc}")
    total.duration_s = time.monotonic() - start
    return total if total.endpoints or total.notes else None


__all__ = ["Access", "Endpoint", "measure", "read"]
