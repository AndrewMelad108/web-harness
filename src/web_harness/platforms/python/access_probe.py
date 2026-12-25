"""Who gets into the endpoints a change touched? `access.py` copies this file into a
temporary copy of a Django project and gives it to the project's own test runner, so it runs
with the project's Python and settings, on its test database. It is never imported here.

It learns from the tests. When one calls a touched endpoint and gets an answer, the same
request is sent again without a login, and as another user of the same kind. The database is
put back after each try. A last test then calls every touched endpoint without a login, for
the ones that no test calls. What happened is written to WH_ACCESS_OUT, one JSON per line.
"""

import contextlib
import inspect
import json
import os
import random
import re
import socket
import uuid
from types import SimpleNamespace

from django.apps import apps
from django.conf import settings
from django.db import connections, models, transaction
from django.db.models.signals import post_init
from django.shortcuts import resolve_url
from django.test import Client, TestCase
from django.test.client import FakePayload
from django.urls import get_resolver, resolve

HERE = os.path.dirname(os.path.realpath(__file__))
OUT = os.environ["WH_ACCESS_OUT"]
# {file: the lines the change added, or null for a new file}, and the added lines of routes.
ADDED = json.loads(os.environ["WH_ACCESS_ADDED"])
ROUTED = os.environ.get("WH_ACCESS_ROUTED", "")
SAFE = ("GET", "HEAD", "OPTIONS")
METHODS = ("get", "post", "put", "patch", "delete")
SECRET = re.compile(r"AUTH|COOKIE|TOKEN|KEY|USER|SESSION|SECRET")
EXPECTED = re.compile(  # a whole word of the address
    r"(?:^|[/_-])(?:log-?in|log-?out|sign-?(?:in|up)|register|password|health\w*|ping|webhooks?|"
    r"callback|schema|swagger|redoc|robots|sitemap|manifest)(?:[/_.-]|$)|/token(?:/|$)",
    re.I,
)
CONTACT = re.compile(r"phone|mobile|email", re.I)  # some projects know a person by these
MAX_OTHERS = 40
MAX_OBJECTS = 200
SEEN = {}  # callback -> what the change did to it
BUSY = [False]
REAL = Client.request


def say(**what):
    with open(OUT, "a", encoding="utf-8") as file:
        file.write(json.dumps(what) + "\n")


# ---- which endpoints did the change touch? -----------------------------------------------


def _source(thing):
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


def _view_class(callback):
    return getattr(callback, "cls", None) or getattr(callback, "view_class", None)


def _function(callback):
    """The function somebody wrote, under decorators and Django REST's @api_view."""
    cls = _view_class(callback)
    for name in METHODS if cls is not None else ():
        for cell in getattr(getattr(cls, name, None), "__closure__", None) or ():
            if inspect.isfunction(cell.cell_contents):
                return inspect.unwrap(cell.cell_contents)
    return inspect.unwrap(callback)


def _touched(place, others=()):
    if place is None or place[0] not in ADDED:
        return False
    lines = ADDED[place[0]]
    if lines is None:
        return True
    return any(
        place[1] <= line <= place[2] and not any(o[1] <= line <= o[2] for o in others)
        for line in lines
    )


def spot(callback):
    """What we know of a view: its name and place, and if the change touched it."""
    if callback in SEEN:
        return SEEN[callback]
    cls = _view_class(callback)
    place = _source(cls) if cls is not None else None
    others = []
    if place is None:
        thing = _function(callback)
        place, name = _source(thing), getattr(thing, "__name__", "view")
    else:
        name = cls.__name__
        mine = set((getattr(callback, "actions", None) or {}).values())
        if mine:  # the other actions of this ViewSet have their own address
            found = [m for n, m in vars(cls).items() if n not in mine and _is_action(n, m)]
            others = [p for p in map(_source, found) if p]
    result = None
    if place is not None:
        routed = re.search(rf"\b{re.escape(name)}\b", ROUTED) is not None
        result = SimpleNamespace(
            name=name,
            file=place[0],
            line=place[1],
            rest=hasattr(cls, "permission_classes"),
            routed=routed,
            touched=routed or _touched(place, others),
        )
    SEEN[callback] = result
    return result


def _where(callback, method, known):
    """The name and the line of what answers this method: one action of a ViewSet."""
    action = (getattr(callback, "actions", None) or {}).get(method)
    if action is None:
        return known.name, known.line
    place = _source(getattr(_view_class(callback), action))
    return f"{known.name}.{action}", place[1] if place and place[0] == known.file else known.line


def _is_new(callback, method, known):
    """Did the change write what answers this method, or give it this address?"""
    lines = ADDED.get(known.file, ())
    if known.routed or lines is None:
        return True
    cls = _view_class(callback)
    name = (getattr(callback, "actions", None) or {}).get(method, method)
    places = [(known.file, known.line), _source(getattr(cls, name, None))]
    return any(p and p[0] == known.file and p[1] in lines for p in places)


def _is_action(name, member):
    usual = ("list", "create", "retrieve", "update", "partial_update", "destroy")
    return callable(member) and (name in usual or hasattr(member, "mapping"))


def purpose(route, callback):
    """Why an endpoint may be open on purpose, or ""."""
    cls = _view_class(callback)
    given = getattr(callback, "initkwargs", None) or {}
    declared = "permission_classes" in given or any(
        "permission_classes" in vars(c) and not c.__module__.startswith("rest_framework.")
        for c in getattr(cls, "__mro__", ())
    )
    classes = given.get("permission_classes", getattr(cls, "permission_classes", None))
    if declared and classes and all(getattr(c, "__name__", "") == "AllowAny" for c in classes):
        return "its code says AllowAny"
    # Django REST marks all its views like this: its permission classes decide.
    if not hasattr(cls, "permission_classes") and not getattr(callback, "login_required", True):
        return "its code says that no login is required"
    if EXPECTED.search(route):
        return "its address says so"
    return ""


# ---- addresses ---------------------------------------------------------------------------


def _part(pattern):
    """`orders/<int:pk>/`, or the same from a regular expression."""
    route = getattr(pattern, "_route", None)
    if route is not None:
        return re.sub(r"<(?:[^:>]+:)?([^>]+)>", r"<\1>", str(route))
    text = getattr(pattern, "_regex", None)
    if text is None:
        return str(pattern)  # a language prefix
    text, out, i = str(text), "", 0
    while i < len(text):
        if text[i] == "(":
            depth, end = 0, i
            while end < len(text):
                depth += {"(": 1, ")": -1}.get(text[end], 0) if text[end - 1] != "\\" else 0
                end += 1
                if depth == 0:
                    break
            group = text[i:end]
            named = re.match(r"\(\?P<(\w+)>", group)
            out += f"<{named.group(1)}>" if named else ("" if group[1:3] == "?:" else "<arg>")
            i = end
        else:
            out += text[i]
            i += 1
    out = re.sub(r"\\[AZzbB]|[\^$?*+]", "", out)
    return out.replace("\\", "")


def routes(resolver=None, prefix="/"):
    for pattern in (resolver or get_resolver()).url_patterns:
        here = prefix + _part(pattern.pattern)
        if hasattr(pattern, "url_patterns"):
            yield from routes(pattern, here)
        elif "<format>" not in here:
            yield here, pattern.callback


def address(route, callback):
    """A real address for a route, with made-up values in it."""
    for value in ("1", "x", str(uuid.UUID(int=1)), "2026-01-01"):
        path = re.sub(r"<\w+>", value, route)
        with contextlib.suppress(Exception):
            if resolve(path).func is callback:
                return path
    return None


def route_of(callback, kwargs):
    for route, other in routes():
        if other is callback and set(re.findall(r"<(\w+)>", route)) == set(kwargs):
            return route
    return None


# ---- a login that a test only pretends ---------------------------------------------------


def _guards():
    """What asks for a login in Django REST, as it is before a test replaces a part of it."""
    with contextlib.suppress(Exception):
        list(routes())  # loads the views, and with them the project's own classes
        from rest_framework.authentication import BaseAuthentication
        from rest_framework.permissions import BasePermission

        found = [BaseAuthentication, BasePermission]
        for cls in found:  # it grows as we go
            found += [c for c in type.__subclasses__(cls) if c not in found]
        return {cls: dict(vars(cls)) for cls in found}
    return {}


GUARDS = _guards()


def _replaced():
    """[(class, name)] of what the running test replaced."""
    return [
        (cls, name)
        for cls, before in GUARDS.items()
        for name in {*before, *vars(cls)}
        if not name.startswith("__") and vars(cls).get(name) is not before.get(name)
    ]


@contextlib.contextmanager
def real_guards():
    """Without the test's mocks of the login: with them, everybody is logged in."""
    mocks = [(cls, name, vars(cls).get(name)) for cls, name in _replaced()]

    def put(cls, name, value):
        if value is None:
            delattr(cls, name)
        else:
            setattr(cls, name, value)

    for cls, name, _ in mocks:
        put(cls, name, GUARDS[cls].get(name))
    try:
        yield
    finally:
        for cls, name, mocked in mocks:
            put(cls, name, mocked)


# ---- trying ------------------------------------------------------------------------------


@contextlib.contextmanager
def undone():
    """Put the database back afterwards, also when the view broke the transaction."""
    names = [n for n in connections if connections[n].in_atomic_block] or ["default"]
    with contextlib.ExitStack() as stack:
        for name in names:
            stack.enter_context(transaction.atomic(using=name))
        try:
            yield
        finally:
            for name in names:
                transaction.set_rollback(True, using=name)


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


def is_login(response):
    """A refusal: 401, 403, or a redirect to the login page."""
    if response.status_code in (401, 403):
        return True
    where = response.headers.get("Location", "") if 300 <= response.status_code < 400 else ""
    login = "/login"
    with contextlib.suppress(Exception):
        login = resolve_url(settings.LOGIN_URL)
    return bool(where) and (login in where or "next=" in where or "login" in where.lower())


def _new(field, value):
    if isinstance(value, uuid.UUID):
        return uuid.uuid4()
    if isinstance(value, str) and re.fullmatch(r"[+\d][\d -]{6,}", value):  # a phone number
        return re.sub(r"\d", lambda _: random.choice("0123456789"), value)
    if isinstance(value, str):
        return f"wh{uuid.uuid4().hex[:8]}{value}"[: field.max_length or None]
    if isinstance(value, int) and not isinstance(value, bool):
        return value + 1000003
    return None


def _copy(thing, **changed):
    values = {}
    for field in thing._meta.concrete_fields:
        if field.primary_key:
            continue
        value = getattr(thing, field.attname)
        contact = isinstance(value, str) and CONTACT.search(field.name)
        values[field.attname] = _new(field, value) if value and (field.unique or contact) else value
    values.update(changed)
    copy = type(thing)(**values)
    copy.save()
    return copy


def is_admin(user):
    return bool(getattr(user, "is_superuser", False) or getattr(user, "is_staff", False))


def another(owner):
    """Another user like this one: same fields, groups and kind of profile. For an admin, a
    plain user: that is who must not get in."""
    owner = apps.get_model(owner._meta.label)._default_manager.get(pk=owner.pk)
    admin = is_admin(owner)
    flags = {n: False for n in ("is_superuser", "is_staff") if admin and hasattr(owner, n)}
    copy = _copy(owner, **flags)
    if not admin:
        for field in owner._meta.many_to_many:
            with contextlib.suppress(Exception), transaction.atomic():
                getattr(copy, field.name).set(getattr(owner, field.name).all())
    for relation in owner._meta.related_objects:  # its merchant, its profile
        if relation.one_to_one and not relation.parent_link:
            with contextlib.suppress(Exception), transaction.atomic():
                profile = getattr(owner, relation.get_accessor_name())
                _copy(profile, **{relation.field.attname: copy.pk})
    return type(copy)._default_manager.get(pk=copy.pk)


def _contacts(thing):
    found = ((f.name, getattr(thing, f.attname, None)) for f in thing._meta.concrete_fields)
    return {str(v) for name, v in found if v and isinstance(v, str) and CONTACT.search(name)}


def _names(thing, owner):
    """Does a column of this row, as it is now, point at the owner?"""
    return any(
        field.is_relation
        and isinstance(owner, field.related_model)
        and vars(thing).get(field.attname) == owner.pk
        for field in thing._meta.concrete_fields
    )


def _belongs(thing, owner, depth=3):
    if isinstance(owner, type(thing)) and thing.pk == owner.pk:
        return True
    if _contacts(thing) & _contacts(owner):
        return True
    if depth == 0:
        return False
    for field in thing._meta.concrete_fields:
        if not field.is_relation or getattr(thing, field.attname, None) is None:
            continue
        if isinstance(owner, field.related_model):
            if getattr(thing, field.attname) == owner.pk:
                return True
            continue
        with contextlib.suppress(Exception), transaction.atomic():
            if _belongs(getattr(thing, field.name), owner, depth - 1):
                return True
    return False


def _login(user, token):
    try:
        from rest_framework.test import APIClient
    except Exception:
        client = Client()
        client.force_login(user)
        return client
    client = APIClient()
    with contextlib.suppress(Exception), transaction.atomic():
        client.force_login(user)
    client.force_authenticate(user, token)
    return client


def _named(token):
    """The row that a token is about, for a project that keeps no user in its requests."""
    name = token.get("sub") if isinstance(token, dict) else None
    if not name or not isinstance(name, str):
        return None
    rows = []
    for model in apps.get_models():
        for field in model._meta.concrete_fields:
            if field.unique and isinstance(field, (models.CharField, models.TextField)):
                with contextlib.suppress(Exception), transaction.atomic():
                    rows += model._default_manager.filter(**{field.name: name})[:1]
    return max(rows, key=lambda row: len(type(row).__mro__), default=None)


def _identity(client, response=None):
    """(the user a test's client is logged in as, its token); (None, None) for nobody."""
    user = getattr(client.handler, "_force_user", None)
    token = getattr(client.handler, "_force_token", None)
    if response is not None:
        request = getattr(response, "renderer_context", None) or {}
        token = token or getattr(request.get("request"), "auth", None)
        user = user or getattr(getattr(response, "wsgi_request", None), "user", None)
    elif user is None and client.cookies.get(settings.SESSION_COOKIE_NAME):
        with contextlib.suppress(Exception):
            from django.contrib.auth import get_user

            user = get_user(SimpleNamespace(session=client.session))
    if user is None or not getattr(user, "is_authenticated", False):
        return None, None
    user = getattr(user, "_wrapped", user)
    if not isinstance(user, models.Model):
        user = _named(token)
    return (user, token) if isinstance(user, models.Model) and user.pk else (None, None)


def _token_of(token, owner, other):
    """A token often names its user: name the other one."""
    if not isinstance(token, dict):
        return token
    fields = owner._meta.concrete_fields
    names = [f.attname for f in fields if f.unique or CONTACT.search(f.name)]
    swap = {str(getattr(owner, n)): getattr(other, n) for n in names if getattr(owner, n)}
    return {k: swap.get(str(v), v) if isinstance(v, (str, int)) else v for k, v in token.items()}


def _again(client, env, body, owner=None, token=None):
    """The same request once more. Without `owner`: with no login at all. With it: as another
    user; also returns what of the owner's the view loaded."""
    BUSY[0] = True
    loaded = []

    def note(sender, instance, **kwargs):
        if len(loaded) < MAX_OBJECTS and "session" not in sender.__name__.lower():
            # The view may put another name on it later: look at once, too.
            loaded.append((instance, owner is not None and _names(instance, owner)))

    try:
        # Another user has the same role, so only a try without a login needs the real guards.
        guards = real_guards() if owner is None else contextlib.nullcontext()
        with undone(), offline(local=True), guards:
            fresh = Client()
            if owner is not None:
                other = another(owner)
                fresh = _login(other, _token_of(token, owner, other))
            fresh.raise_request_exception = False
            kept = {k: v for k, v in client.defaults.items() if not SECRET.search(k)}
            kept.update({k: v for k, v in env.items() if not SECRET.search(k)})
            kept["wsgi.input"] = FakePayload(body)
            post_init.connect(note, weak=False)
            try:
                response = fresh.request(**kept)
            finally:
                post_init.disconnect(note)
            theirs = ""
            if owner is not None:
                own = [(t, was) for t, was in loaded if not t._state.adding]  # a deleted: no pk
                theirs = next((type(t).__name__ for t, was in own if was or _belongs(t, owner)), "")
            return response, theirs, is_admin(owner)
    finally:
        BUSY[0] = False


def _tried(who, response, first, theirs, admin):
    """What an answer means, next to the one the test got."""
    code = response.status_code
    same_place = response.headers.get("Location") == first.headers.get("Location")
    inside = code < 300 or (code < 400 and same_place)
    if is_login(response) or not inside:
        verdict = "refused" if is_login(response) or code in (404, 405) or code < 400 else "unsure"
    elif who == "other" and not theirs:
        verdict = "shared"  # it answers, with nothing that belongs to the first user
    else:
        verdict = "open"
    return {"who": who, "verdict": verdict, "status": code, "object": theirs, "admin": admin}


def _learn(client, env):
    """Send a test's request, and try it again as somebody else."""
    match = resolve(env.get("PATH_INFO", "/"))
    known = spot(match.func)
    if known is None or not known.touched:
        return REAL(client, **env)
    method = env.get("REQUEST_METHOD", "GET")
    stream = env.get("wsgi.input")
    body = stream.read() if stream is not None else b""

    def fresh():
        return dict(env, **{"wsgi.input": FakePayload(body)})

    tries = []

    def attempt(first=None):
        found = {}
        with contextlib.suppress(Exception):
            found["anonymous"] = _again(client, env, body)
        owner, token = _identity(client, first)
        hidden = _replaced() or any("AUTH" in k for k in {**client.defaults, **env})
        if owner is None and first is None and hidden:
            with contextlib.suppress(Exception), undone():  # a header or a mock says who it is
                owner, token = _identity(client, REAL(client, **fresh()))
        if owner is not None:
            with contextlib.suppress(Exception):
                found["other"] = _again(client, env, body, owner, token)
        return found

    if method not in SAFE:  # before the test's own request changes the data
        tries = attempt()
    response = REAL(client, **fresh())
    if response.status_code < 400 and not is_login(response):
        if method in SAFE:
            tries = attempt(response)
        route = route_of(match.func, match.kwargs)
        if route:
            for who, (answer, *found) in tries.items():
                say(kind="try", route=route, method=method, **_tried(who, answer, response, *found))
    return response


def request(self, **env):
    if BUSY[0]:
        return REAL(self, **env)
    try:
        resolve(env.get("PATH_INFO", "/"))
    except Exception:
        return REAL(self, **env)
    return _learn(self, env)


Client.request = request


def _methods(callback):
    actions = getattr(callback, "actions", None)
    if actions:
        return [m for m in METHODS if m in actions]
    cls = _view_class(callback)
    return [m for m in METHODS if hasattr(cls, m)] if cls is not None else ["get"]


def _knock(path, method):
    """Call an address without a login, with nothing in the request."""
    BUSY[0] = True
    try:
        with undone(), offline():
            client = Client()
            client.raise_request_exception = False
            return client.generic(method.upper(), path, "{}", "application/json", secure=True)
    finally:
        BUSY[0] = False


class WebHarnessAccessProbe(TestCase):
    databases = "__all__"

    def test_access(self):
        others = []
        for route, callback in list(routes()):
            known = spot(callback)
            if known is None:
                continue
            path = address(route, callback)
            if not known.touched:
                others.append(path)
                continue
            methods = _methods(callback)
            for method in methods:
                about = {"route": route, "method": method.upper()}
                view, line = _where(callback, method, known)
                say(
                    kind="endpoint",
                    file=known.file,
                    line=line,
                    view=view,
                    public=purpose(route, callback),
                    new=_is_new(callback, method, known),
                    **about,
                )
                if path is None:
                    continue
                with contextlib.suppress(Exception):
                    answer = _knock(path, method)
                    code = answer.status_code
                    if code == 405 and methods == ["get"]:
                        method = "post"
                        answer = _knock(path, method)
                        code = answer.status_code
                        about["method"] = "POST"
                    past = known.rest and code in (400, 404, 409, 415, 422)
                    verdict = "refused" if is_login(answer) else "unsure"
                    verdict = "open" if code < 300 else "past" if past else verdict
                    say(kind="try", who="nobody", verdict=verdict, status=code, **about)
        for path in [p for p in others if p][:MAX_OTHERS]:
            with contextlib.suppress(Exception):
                if is_login(_knock(path, "get")):
                    say(kind="login", path=path)
                    break
