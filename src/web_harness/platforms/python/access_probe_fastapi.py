"""Who gets into the FastAPI endpoints a change touched? Like `access_probe.py`, but FastAPI
has no user, no login and no database of its own, so this one looks at what the project uses:

- The user is what a dependency returns that reads the caller's cookie, header or token:
  `get_current_user(request) -> User`. Another user is a copy of that row, put in its place
  the way `app.dependency_overrides` does. Role checks that build on it run for real.
- With SQLAlchemy, every session of a try works on one connection that never commits, so the
  database is as it was afterwards. Without it, a try that changes data comes after the test's
  own request, and is not undone.

`access.py` copies this file into a temporary copy of the project and gives it to pytest. It is
never imported here.
"""

import ast
import asyncio
import contextlib
import contextvars
import functools
import gc
import inspect
import os
import re
from types import SimpleNamespace

import anyio
from fastapi import FastAPI, routing
from fastapi.dependencies.utils import get_dependant, get_typed_signature
from fastapi.security.base import SecurityBase
from starlette.concurrency import run_in_threadpool
from starlette.routing import Mount
from wh_access_common import (
    ADDED,
    CONTACT,
    EXPECTED,
    HERE,
    REMOVED,
    ROUTED,
    SAFE,
    SECRET,
    new_value,
    offline,
    say,
    source,
    touched,
)

try:
    import sqlalchemy as sa
    from sqlalchemy import event
    from sqlalchemy.orm import Mapper, object_session, selectinload
    from sqlalchemy.orm.attributes import set_committed_value
    from sqlalchemy.orm.session import SessionTransaction, _sessions

    if int(sa.__version__.split(".")[0]) < 2:
        sa = None
except ImportError:
    sa = None
try:
    import greenlet  # noqa: F401  # SQLAlchemy needs it for an async driver only
    from sqlalchemy.util.concurrency import greenlet_spawn
except ImportError:
    greenlet_spawn = None

METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")
PERSON = re.compile(
    r"user|account|member|customer|client|person|people|student|teacher|patient|doctor|driver|"
    r"merchant|seller|vendor|employee|staff|admin|owner|principal|profile",
    re.I,
)
NOT_PERSON = re.compile(r"session|token|key|log|setting", re.I)
ADMIN = re.compile(r"admin|staff|super|root", re.I)
PLAIN = re.compile(r"user|customer|member|client|student|viewer|basic|guest", re.I)
ROLES = re.compile(r"role|group|permission|scope", re.I)
NAMES = ("id", "user_id", "sub", "uid", "email", "username")  # who a token is about
POINTS = re.compile(r"_id$|^(?:owner|user|author|created_by|username|email)$", re.I)
TRY_S = 20
MAX_OTHERS = 40
MAX_OBJECTS = 200
NOW = contextvars.ContextVar("wh_access_call", default=None)  # the request we are watching
ACTIVE = [0]  # the requests of the tests that are not answered yet
TRYING = [False]
BINDS = []  # the databases that the tests used
LOGIN_SEEN = [False]
REAL = FastAPI.__call__


class Call:
    def __init__(self, who, undo=None):
        self.who = who
        self.undo = undo
        self.people = []  # (the dependency, what it returned, what we keep of it)
        self.other = None  # for who == "other": (the dependency, how to get the other user)
        self.loaded = []
        self.sessions = []  # the sessions that the app itself worked with


# ---- which endpoints did the change touch? -----------------------------------------------


def _wired():
    """From the changed files: files whose router itself changed, and the names in changed
    `include_router(...)` and `add_api_route(...)` calls."""
    wide, names = set(), set()
    for file, lines in ADDED.items():
        try:
            with open(os.path.join(HERE, file), encoding="utf-8") as text:
                tree = ast.parse(text.read())
        except (OSError, SyntaxError, ValueError):
            continue
        aliases = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                for alias in node.names:
                    aliases[alias.asname or alias.name] = {alias.name, node.module.split(".")[-1]}
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            changed = _changed(file, lines, node.lineno, node.end_lineno)
            name = getattr(node.func, "attr", getattr(node.func, "id", ""))
            if changed and name == "APIRouter":
                wide.add(file)
            if changed and name in ("include_router", "add_api_route"):
                for part in ast.walk(node):
                    if isinstance(part, ast.Name) and part.id != "app":
                        names |= {part.id} | aliases.get(part.id, set())
    return wide, names - {"router", "Depends", "api", "app"}


def _changed(file, lines, first, last):
    if lines is None or any(first <= line <= last for line in lines):
        return True
    return any(first <= cut and cut + 1 <= last for cut in REMOVED.get(file, ()))


WIDE, WIRED = _wired()


def _flat(dependant):
    yield dependant
    for one in dependant.dependencies:
        yield from _flat(one)


def _reads_caller(dependant):
    """Does it look at a cookie, a header, a token or the whole request?"""
    return any(
        one.request_param_name
        or getattr(one, "http_connection_param_name", None)
        or one.cookie_params
        or one.header_params
        or isinstance(one.call, SecurityBase)
        or getattr(one, "security_requirements", None)
        for one in _flat(dependant)
    )


@functools.cache
def _signs_in(dependency):
    """A dependency that says who is calling: it reads the caller, and nothing else of the
    request, so it is not one that loads an order by its id."""
    try:
        found = get_dependant(path="/", call=dependency)
    except Exception:
        return False
    if any(one.path_params or one.body_params for one in _flat(found)):
        return False
    return _reads_caller(found)


def _routes(owner, prefix=""):
    listed = getattr(routing, "iter_route_contexts", None)  # FastAPI keeps routers nested now
    for route in list(listed(owner.routes) if listed else owner.routes):
        plain = getattr(route, "original_route", route)
        if isinstance(plain, Mount):
            inner = getattr(plain, "app", None)
            if isinstance(inner, FastAPI):
                yield from _routes(inner, prefix + (getattr(route, "path", "") or ""))
        elif isinstance(plain, routing.APIRoute):
            yield prefix, route


@functools.cache
def spots(app):
    """Every endpoint of the app, in the order FastAPI looks for them."""
    found = []
    for prefix, route in _routes(app):
        function = inspect.unwrap(route.endpoint)
        function = getattr(function, "func", function)  # functools.partial
        place = source(function)
        name = getattr(function, "__name__", type(function).__name__)
        file, first, last = place or ("", 0, 0)
        module = str(getattr(function, "__module__", "")).split(".")[-1]
        routed = name in WIRED or re.search(rf"\b{re.escape(name)}\b", ROUTED) is not None
        cut = any(first <= n and n + 1 <= last for n in REMOVED.get(file, ()))
        lines = ADDED.get(file, ())
        found.append(
            SimpleNamespace(
                route=prefix + route.path_format,
                prefix=prefix,
                regex=route.path_regex,
                methods=[m for m in METHODS if m in route.methods],
                dependant=route.dependant,
                name=name,
                file=file,
                line=first,
                touched=bool(place)
                and (routed or cut or file in WIDE or module in WIRED or touched(place)),
                new=bool(place) and (routed or lines is None or first in lines),
            )
        )
    return found


def spot_of(app, scope):
    path = scope.get("path", "")
    root = scope.get("root_path", "")
    path = path[len(root) :] if root and path.startswith(root + "/") else path
    for one in spots(app):
        inner = path[len(one.prefix) :] if path.startswith(one.prefix) else None
        if inner is not None and scope["method"] in one.methods and one.regex.match(inner):
            return one
    return None


# ---- the user ----------------------------------------------------------------------------


def _facts(value):
    """What we keep of a user: a row's columns, or what a token says."""
    if sa is not None:
        with contextlib.suppress(Exception):
            state = sa.inspect(value)
            mapper = state.mapper
            session = object_session(value)
            for name in list(state.expired_attributes)[:1]:
                getattr(value, name)  # after a commit: loads them all
            row = _row(mapper, state)
            key = [row.get(c.name) for c in mapper.local_table.primary_key]
            bind = session.get_bind(mapper=mapper) if session is not None else None
            loaded = [r.key for r in mapper.relationships if r.key in state.dict]
            return SimpleNamespace(mapper=mapper, row=row, key=key, bind=bind, loaded=loaded)
    said = value if isinstance(value, dict) else getattr(value, "__dict__", None)
    if isinstance(said, dict):
        ids = {k: said[k] for k in NAMES if said.get(k) and not isinstance(said[k], bool)}
        if ids:
            return SimpleNamespace(mapper=None, row=ids)
    return None


def _row(mapper, state):
    return {
        prop.columns[0].name: state.dict[prop.key]
        for prop in mapper.column_attrs
        if prop.key in state.dict and hasattr(prop.columns[0], "name")
    }


def _owner(people):
    """Of what the dependencies returned, the one that is a person."""

    def is_person(item):
        name = item[2].mapper.class_.__name__ if item[2].mapper is not None else ""
        return bool(PERSON.search(name)) and not NOT_PERSON.search(name)

    rows = [p for p in people if p[2].mapper is not None]
    said = [p for p in people if p[2].mapper is None]
    return next((p for p in rows if is_person(p)), None) or next(iter([*said, *rows]), None)


def _is_async(call):
    return inspect.iscoroutinefunction(call) or inspect.iscoroutinefunction(
        getattr(call, "__call__", None)  # noqa: B004
    )


def _is_generator(call):
    inner = getattr(call, "__call__", None)  # noqa: B004
    return any(
        inspect.isgeneratorfunction(c) or inspect.isasyncgenfunction(c) for c in (call, inner)
    )


def _then(call, change):
    """The dependency `call`, with `change` applied to what it returns."""

    async def stand_in(*args, **kwargs):
        if _is_async(call):
            value = await call(*args, **kwargs)
        else:
            value = await run_in_threadpool(call, *args, **kwargs)
        return await change(value)

    stand_in.__signature__ = get_typed_signature(call)
    return stand_in


def _stand_in(now, key, call, overridden):
    """What FastAPI calls for the dependency `key` in the request `now`."""
    if not _signs_in(key):
        return call
    if now.who in ("anonymous", "nobody"):
        return key if overridden else call  # without the login that a test pretends
    if _is_generator(call):
        return call
    if now.who == "own":

        async def note(value):
            facts = await in_db(_facts, value)
            if facts is not None:
                now.people.append((key, value, facts))
            return value

        return _then(call, note)
    if now.who == "other" and now.other[0] is key:

        async def replace(value):
            value = await now.other[1](value)
            now.loaded.clear()  # to find the first user is not to look at what they have
            return value

        return _then(call, replace)
    return call


class Overrides(dict):
    """`app.dependency_overrides` that also answers for the request we are watching."""

    def __bool__(self):
        return NOW.get() is not None or len(self) > 0

    def get(self, key, default=None):
        call = super().get(key, default)
        now = NOW.get()
        if now is None or call is None:
            return call
        try:
            return _stand_in(now, key, call, key in self)
        except Exception:
            return call


def _watch(app):
    if not isinstance(app.dependency_overrides, Overrides):
        app.dependency_overrides = Overrides(app.dependency_overrides)


# ---- the database, put back after each try -----------------------------------------------


async def in_db(function, *args):
    """Run database work the way SQLAlchemy does for this driver."""
    if greenlet_spawn is None:
        return function(*args)
    return await greenlet_spawn(function, *args)


class Undo:
    """One connection per database for everything that happens in a try. It never commits."""

    def __init__(self):
        self.conns = {}  # what a session asked for -> the connection it got
        self.nested = []  # (a savepoint in a connection that a test opened itself)
        self.used = []
        self.held = []

    def open(self):
        """A test may share its own session with the app: work in a savepoint of it."""
        for session in list(_sessions.values()):
            with contextlib.suppress(Exception):
                point = session.begin_nested() if session.in_transaction() else None
                self.held.append((session, point, session.identity_map))
                # Its objects stay as they are: a try loads its own.
                session.identity_map = type(session.identity_map)()
                if point is not None:
                    session.commit = session.flush
                    session.rollback = session.close = lambda: None

    def connect(self, bind):
        if bind in self.conns.values():
            return bind
        if bind not in self.conns:
            if isinstance(bind, sa.engine.Connection):
                self.nested.append(bind.begin_nested())
                self.conns[bind] = bind
            else:
                self.conns[bind] = bind.connect()
        conn = self.conns[bind]
        if not conn.in_transaction():  # the first time, or after the view rolled back
            conn.begin()
            if conn.dialect.name == "sqlite":  # its driver begins too late for a savepoint
                with contextlib.suppress(Exception):
                    conn.exec_driver_sql("BEGIN")
        return conn

    def shared(self, sessions):
        """The session of a test that the app works with too, when it is in use."""
        return next((s for s, point, _ in self.held if point and s in sessions), None)

    def main(self, facts, sessions):
        """The connection that the app's own work goes through."""
        session = self.shared(sessions)
        if session is not None:
            return session.connection()
        bind = facts.bind or BINDS[0]
        return self.connect(bind.engine if bind.engine in BINDS else bind)

    def close(self):
        for session in self.used:
            with contextlib.suppress(Exception):
                if session.in_transaction() and session not in [h[0] for h in self.held if h[1]]:
                    session.rollback()
        for session, point, objects in self.held:
            for name in ("commit", "rollback", "close"):
                session.__dict__.pop(name, None)
            with contextlib.suppress(Exception):
                if point is not None:
                    point.rollback()
            session.identity_map = objects
        for point in self.nested:
            with contextlib.suppress(Exception):
                point.rollback()
        for bind, conn in self.conns.items():
            if bind is conn:
                continue
            try:
                conn.rollback()
                conn.close()
            except Exception:
                with contextlib.suppress(Exception):
                    conn.invalidate()
                    conn.close()


@contextlib.contextmanager
def trying():
    """While we try, the other requests of a test wait: they would work on the same rows, and
    each side could wait for a lock of the other for ever."""
    if ACTIVE[0] > 1:
        raise RuntimeError("web-harness: another request is on its way")
    TRYING[0] = True
    try:
        yield
    finally:
        TRYING[0] = False


@contextlib.asynccontextmanager
async def undone():
    if sa is None:
        yield None
        return
    undo = Undo()
    try:
        with anyio.fail_after(TRY_S):
            await in_db(undo.open)
        yield undo
    finally:
        with anyio.move_on_after(TRY_S, shield=True):
            await in_db(undo.close)


if sa is not None:
    REAL_BIND = SessionTransaction._connection_for_bind

    def _connection_for_bind(self, bind, *args, **kwargs):
        now = NOW.get()
        engine = bind.engine
        if now is not None and self.session not in now.sessions:
            now.sessions.append(self.session)
        if now is None or now.undo is None:
            if engine not in BINDS:
                BINDS.append(engine)
            return REAL_BIND(self, bind, *args, **kwargs)
        if engine not in BINDS and now.who == "nobody":
            raise RuntimeError("web-harness: the tests did not use this database")
        session = self.session
        if any(session is held and point for held, point, _ in now.undo.held):
            return REAL_BIND(self, bind, *args, **kwargs)
        if session not in now.undo.used:
            now.undo.used.append(session)
        session.join_transaction_mode = "rollback_only"
        return REAL_BIND(self, now.undo.connect(bind), *args, **kwargs)

    SessionTransaction._connection_for_bind = _connection_for_bind

    @event.listens_for(Mapper, "load")
    def _note(target, context):
        now = NOW.get()
        if now is not None and now.who == "other" and len(now.loaded) < MAX_OBJECTS:
            with contextlib.suppress(Exception):
                state = sa.inspect(target)
                now.loaded.append((type(target).__name__, state.mapper, _row(state.mapper, state)))


def _alone(column):
    """Is this column unique by itself?"""
    if column.unique:
        return True
    table = column.table
    groups = [c.columns for c in table.constraints if isinstance(c, sa.UniqueConstraint)]
    groups += [i.columns for i in table.indexes if i.unique]
    return any(len(g) == 1 and column.name in [c.name for c in g] for g in groups)


def _insert_copy(conn, table, row, changed):
    """A copy of a row, with new values where they must be unique. Returns its key."""
    values = {}
    for column in table.c:
        value = row.get(column.name)
        if column.name in changed:
            values[column.name] = changed[column.name]
        elif column.computed is not None or column.identity is not None:
            continue
        elif column.primary_key:
            if isinstance(value, int):
                continue  # the database counts
            values[column.name] = value if column.foreign_keys else new_value(value)
        elif value is None:
            values[column.name] = None
        elif _alone(column) or (isinstance(value, str) and CONTACT.search(column.name)):
            values[column.name] = new_value(value, getattr(column.type, "length", None))
        else:
            values[column.name] = value
    with conn.begin_nested():
        done = conn.execute(sa.insert(table).values(values))
    return dict(zip([c.name for c in table.primary_key], done.inserted_primary_key, strict=True))


def _demoted(table, row):
    """The changes that make an admin's row an ordinary user's; {} for an ordinary user."""
    changed = {}
    for column in table.c:
        value = row.get(column.name)
        text = str(getattr(value, "value", value))
        if value is True and ADMIN.search(column.name):
            changed[column.name] = False
        elif re.search(r"role|type|kind", column.name, re.I) and ADMIN.search(text):
            kind = getattr(column.type, "enum_class", None)
            options = list(kind) if kind else list(getattr(column.type, "enums", None) or ["user"])
            plain = [o for o in options if not ADMIN.search(str(getattr(o, "value", o)))]
            best = [o for o in plain if PLAIN.search(str(getattr(o, "value", o)))]
            if plain:
                changed[column.name] = (best or plain)[0]
    return changed


def _another(conn, facts):
    """Another user like this one in the database: (its key, was the first one an admin)."""
    tables = list(facts.mapper.tables)
    root, key, admin = tables[0], None, False
    old = facts.key[0]
    for table in tables:
        mark = next(iter(table.primary_key))
        row = conn.execute(sa.select(table).where(mark == old)).mappings().first()
        if row is None:
            return None, False
        changed = _demoted(table, row)
        admin = admin or bool(changed)
        if key is not None:
            changed[mark.name] = key
        key = _insert_copy(conn, table, dict(row), changed)[mark.name]
    for table in root.metadata.tables.values():
        links = [c for c in table.c if any(f.column.table in tables for f in c.foreign_keys)]
        for link in links:
            single = [c.name for c in table.primary_key] == [link.name]
            with contextlib.suppress(Exception):
                if table in tables:
                    continue
                if _alone(link) or single:  # its profile
                    row = conn.execute(sa.select(table).where(link == old)).mappings().first()
                    if row is not None:
                        _insert_copy(conn, table, dict(row), {link.name: key})
                elif ROLES.search(table.name) and all(c.foreign_keys for c in table.primary_key):
                    rows = conn.execute(sa.select(table).where(link == old)).mappings().all()
                    for row in rows if not admin else ():
                        values = {**row, link.name: key}
                        with conn.begin_nested():
                            conn.execute(sa.insert(table).values(values))
    return key, admin


def _contacts(row):
    return {v for n, v in row.items() if v and isinstance(v, str) and CONTACT.search(n)}


def _belongs(conn, table, row, owner, depth=3):
    """Is this row the owner's: does it, or a row it belongs to, point at them?"""
    if owner.mapper is None:
        said = {str(v) for v in owner.row.values()}
        return any(v is not None and POINTS.search(n) and str(v) in said for n, v in row.items())
    if table in owner.mapper.tables:
        return row.get(next(iter(table.primary_key)).name) == owner.key[0]
    if _contacts(row) & _contacts(owner.row):
        return True
    for column in table.c if depth else ():
        value = row.get(column.name)
        for link in column.foreign_keys if value is not None else ():
            parent = link.column.table
            if parent in owner.mapper.tables:
                if value == owner.row.get(link.column.name):
                    return True
                continue
            up = conn.execute(sa.select(parent).where(link.column == value)).mappings().first()
            if up is not None and _belongs(conn, parent, dict(up), owner, depth - 1):
                return True
    return False


def _theirs(conn, owner, loaded):
    """The first thing in `loaded` that belongs to the owner."""
    for name, mapper, row in loaded:
        with contextlib.suppress(Exception):
            if _belongs(conn, mapper.local_table, row, owner):
                return name
    return ""


def _swap(value, facts):
    """What a token says, about somebody else."""
    new = {k: new_value(v) for k, v in facts.row.items()}
    if isinstance(value, dict):
        return {**value, **new}
    if hasattr(value, "model_copy"):
        return value.model_copy(update=new)
    copy = object.__new__(type(value))
    copy.__dict__.update({**value.__dict__, **new})
    return copy


async def _somebody_else(undo, facts, sessions):
    """(a function that gives the other user in place of the first, was that one an admin)."""
    if facts.mapper is None:

        async def said(value):
            return _swap(value, facts)

        return said, False
    key, admin = None, False
    if undo is not None and (facts.bind is not None or BINDS):

        def add():
            return _another(undo.main(facts, sessions), facts)

        key, admin = await in_db(add)

    def load(value):
        session = object_session(value)
        apart = [s for s, point, _ in undo.held if point] if undo is not None else []
        sees = session is not None and (session not in apart or session is undo.shared(sessions))
        if sees and key is not None:
            cls = facts.mapper.class_
            options = [selectinload(getattr(cls, name)) for name in facts.loaded]
            return session.get(cls, key, options=options, populate_existing=True)
        copy = facts.mapper.class_manager.new_instance()  # a user from the test's own session
        for prop in facts.mapper.column_attrs:
            column = prop.columns[0]
            old = getattr(value, prop.key, None)
            if column.primary_key:
                old = key or new_value(old)
            elif old and CONTACT.search(prop.key):
                old = new_value(old)
            set_committed_value(copy, prop.key, old)
        return copy

    async def loaded(value):
        return await in_db(load, value)

    return loaded, admin


# ---- trying ------------------------------------------------------------------------------


def is_login(status, headers):
    """A refusal: 401, 403, or a redirect to the login page."""
    where = headers.get(b"location", b"").decode("latin-1").lower() if 300 <= status < 400 else ""
    return status in (401, 403) or bool(re.search(r"login|sign-?in|next=", where))


async def _send(app, scope, body, call):
    """One request of ours. Returns (the status, its headers)."""
    got = {}
    parts = [{"type": "http.request", "body": body, "more_body": False}]

    async def receive():
        if parts:
            return parts.pop()
        await anyio.sleep_forever()

    async def send(message):
        if message["type"] == "http.response.start":
            got["status"] = message["status"]
            got["headers"] = {k.lower(): v for k, v in message.get("headers", [])}

    mark = NOW.set(call)
    try:
        with anyio.move_on_after(TRY_S):
            await REAL(app, scope, receive, send)
    except Exception:
        got.setdefault("status", 500)
    finally:
        NOW.reset(mark)
    return got.get("status", 500), got.get("headers", {})


def _copy_scope(scope, headers=None):
    state = {"state": dict(scope["state"])} if "state" in scope else {}
    return {**scope, "headers": list(scope["headers"] if headers is None else headers), **state}


def _stranger(headers):
    """The headers without anything that says who is calling."""
    return [
        (name, value)
        for name, value in headers
        if not SECRET.search(name.decode("latin-1").upper())
        or name.lower() == b"idempotency-key"
        or b"csrf" in name.lower()
    ]


async def _attempts(app, scope, body, own):
    """{who: (status, headers, what of the owner's it touched, was the owner an admin)}"""
    tries = {}
    owner = _owner(own.people)
    with contextlib.suppress(Exception):
        async with undone() as undo:
            plain = _copy_scope(scope, _stranger(scope["headers"]))
            answer = await _send(app, plain, body, Call("anonymous", undo))
            tries["anonymous"] = (*answer, "", False)
    if owner is None:
        return tries
    with contextlib.suppress(Exception):
        async with undone() as undo:
            call = Call("other", undo)
            change, admin = await _somebody_else(undo, owner[2], own.sessions)
            call.other = owner[0], change
            status, headers = await _send(app, _copy_scope(scope), body, call)
            theirs = ""
            if undo is not None and status < 400:

                def look():
                    return _theirs(undo.main(owner[2], own.sessions), owner[2], call.loaded)

                theirs = await in_db(look)
            if status != 401:  # a token about nobody proves nothing
                tries["other"] = status, headers, theirs, admin
    return tries


def _tried(who, first, status, headers, theirs, admin):
    """What an answer means, next to the one the test got."""
    same_place = headers.get(b"location") == first[1].get(b"location")
    inside = status < 300 or (status < 400 and same_place)
    refused = is_login(status, headers)
    if refused or not inside:
        verdict = "refused" if refused or status in (404, 405) or status < 400 else "unsure"
    elif who == "other" and not theirs:
        verdict = "shared"  # it answers, with nothing that belongs to the first user
    else:
        verdict = "open"
    return {"who": who, "verdict": verdict, "status": status, "object": theirs, "admin": admin}


async def _read(receive):
    """The whole body, or None when the caller is gone."""
    body = b""
    while True:
        message = await receive()
        if message["type"] != "http.request":
            return None
        body += message.get("body", b"")
        if not message.get("more_body"):
            return body


async def _learn(app, spot, scope, receive, send):
    """Answer a test's request, and try it again as somebody else."""
    body = await _read(receive)
    parts = [{"type": "http.request", "body": body or b"", "more_body": False}]

    async def replay():
        return parts.pop() if parts else await receive()

    if body is None:
        return await REAL(app, scope, replay, send)
    before = _copy_scope(scope)
    call = Call("own")
    first = None
    tries = {}
    ours = scope["method"] not in SAFE and sa is not None
    if ours:  # before the test's own request changes the data
        with contextlib.suppress(Exception), trying():
            async with undone() as undo:
                call.undo = undo
                first = await _send(app, _copy_scope(before), body, call)
            if first[0] < 400 and not is_login(*first):
                tries = await _attempts(app, before, body, call)
    got = {}

    async def watched(message):
        if message["type"] == "http.response.start":
            headers = {k.lower(): v for k, v in message.get("headers", [])}
            got["first"] = message["status"], headers
        await send(message)

    mark = NOW.set(None if ours else call)
    try:
        await REAL(app, scope, replay, watched)
    finally:
        NOW.reset(mark)
    if not ours:
        first = got.get("first")
        if first and first[0] < 400 and not is_login(*first):
            with contextlib.suppress(Exception), trying():
                tries = await _attempts(app, before, body, call)
    if first and is_login(*first):
        _login(scope["path"])
    for who, answer in tries.items():
        about = {"route": spot.route, "method": scope["method"]}
        say(kind="try", **about, **_tried(who, first, *answer))


def _login(path):
    if not LOGIN_SEEN[0]:
        LOGIN_SEEN[0] = True
        say(kind="login", path=path)


async def answer(self, scope, receive, send):
    if scope["type"] != "http" or NOW.get() is not None:
        return await REAL(self, scope, receive, send)
    _watch(self)
    while TRYING[0]:  # not an event: another thread may run another loop
        await anyio.sleep(0.01)
    alone = not ACTIVE[0]
    ACTIVE[0] += 1
    try:
        spot = None
        with contextlib.suppress(Exception):
            spot = spot_of(self, scope)
        if alone and spot is not None and spot.touched:
            return await _learn(self, spot, scope, receive, send)

        async def watched(message):
            if message.get("status") in (401, 403):
                _login(scope["path"])
            await send(message)

        return await REAL(self, scope, receive, watched)
    finally:
        ACTIVE[0] -= 1


APPS = [thing for thing in gc.get_objects() if isinstance(thing, FastAPI)]
for _app in APPS:
    _watch(_app)
FastAPI.__call__ = answer


# ---- the endpoints that no test calls ----------------------------------------------------


def _address(spot):
    """A real address for a route, with made-up values in it."""
    path = spot.route
    for one in _flat(spot.dependant):
        for param in one.path_params:
            kind = getattr(param.field_info, "annotation", None)
            text = str(getattr(kind, "__name__", kind)).lower()
            value = "1"
            if isinstance(kind, type) and hasattr(kind, "__members__"):
                value = str(next(iter(kind)).value)
            elif "uuid" in text:
                value = "00000000-0000-0000-0000-000000000001"
            elif "date" in text:
                value = "2026-01-01"
            path = path.replace("{" + param.alias + "}", value)
    return re.sub(r"\{[^}]+\}", "1", path)


async def _knock(app, spot, method):
    """Call an address without a login, with nothing in the request."""
    path = _address(spot)
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "https",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": [(b"host", b"testserver"), (b"content-type", b"application/json")],
        "client": ("127.0.0.1", 50000),
        "server": ("testserver", 443),
        "state": {},
    }
    async with undone() as undo:
        return await _send(app, scope, b"{}", Call("nobody", undo))


async def _knock_all():
    others = []
    with offline(local=bool(BINDS)):
        for app in APPS:
            for spot in spots(app):
                if not spot.touched:
                    others += [(app, spot)] if "GET" in spot.methods else []
                    continue
                for method in spot.methods:
                    with contextlib.suppress(Exception):
                        status, headers = await _knock(app, spot, method)
                        # Nothing in it looks at who is calling, so it did not refuse us.
                        past = status in (400, 404, 409, 415, 422)
                        past = past and not _reads_caller(spot.dependant)
                        verdict = "refused" if is_login(status, headers) else "unsure"
                        verdict = "open" if status < 300 else "past" if past else verdict
                        about = {"route": spot.route, "method": method}
                        say(kind="try", who="nobody", verdict=verdict, status=status, **about)
        for app, spot in others[:MAX_OTHERS]:
            if LOGIN_SEEN[0]:
                break
            with contextlib.suppress(Exception):
                if is_login(*await _knock(app, spot, "GET")):
                    _login(spot.route)


def test_access():
    for app in APPS:
        for spot in spots(app):
            for method in spot.methods if spot.touched else ():
                say(
                    kind="endpoint",
                    route=spot.route,
                    method=method,
                    file=spot.file,
                    line=spot.line,
                    view=spot.name,
                    public="its address says so" if EXPECTED.search(spot.route) else "",
                    new=spot.new,
                )
    for engine in BINDS:  # its open connections belong to the tests' event loop
        if getattr(engine.dialect, "is_async", False) and engine.dialect.name != "sqlite":
            engine.dispose(close=False)
    asyncio.run(_knock_all())
