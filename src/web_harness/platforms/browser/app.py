"""Start the project's app for a browser test or a smoke launch, and stop it after.

The app is the package with a UI framework and a `dev` script, a Django project, or a
folder of plain HTML; `web.app`, `web.dev_command`, `web.dev_url` and
`web.backend_command` say otherwise. It gets the port it is used to when that one is free
(logins and CORS lists often name it), else another free one."""

from __future__ import annotations

import contextlib
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ...config.schema import is_local
from ...redact import redact
from ..common import plain
from ..detect import UI_PLATFORMS, source_files
from ..js import project as js_project
from ..python import project as python_project
from ..quiet import ENV
from .chrome import port_free

START_S = 120
PORTS = {
    "Next.js": 3000,
    "Nuxt": 3000,
    "React Router": 5173,
    "Remix": 5173,
    "SvelteKit": 5173,
    "Astro": 4321,
    "Angular": 4200,
    "Gatsby": 8000,
}
PORT_OPTION = re.compile(r"(?:-p|--port)[ =](\d{2,5})\b|\bPORT=(\d{2,5})\b")
LOCAL_URL = re.compile(r"https?://(?:localhost|127\.0\.0\.1|\[::1\])(?::\d+)?")
ALREADY = re.compile(
    r"another (?:instance of )?.*\bdev\b.*(?:running|server)|already running", re.I
)


class AppError(RuntimeError):
    """The app cannot be started; the message says why, in plain words."""


@dataclass
class AppPlan:
    label: str  # "apps/web (Next.js)"
    cwd: Path
    argv: list[str] = field(default_factory=list)  # {port} is replaced; empty: a server you run
    port: int = 0  # the port it is used to
    url: str = ""  # a server you run yourself
    package: str = ""  # the package's folder, for the project's browser tests


@dataclass
class RunningApp:
    url: str
    label: str
    log: Path | None = None
    notes: list[str] = field(default_factory=list)

    def tail(self, lines: int = 20) -> str:
        if self.log is None:
            return ""
        text = plain(self.log.read_text(encoding="utf-8", errors="replace"))
        return redact("\n".join(text.strip().splitlines()[-lines:]))


def _split(command: str) -> list[str]:
    try:
        return shlex.split(command)
    except ValueError as exc:
        raise AppError(f"the command cannot be read ({exc}): {command}") from exc


def _dev_script(package: js_project.JsPackage) -> str:
    return next((name for name in ("dev", "start", "serve") if package.scripts.get(name)), "")


def candidates(root: Path) -> list[js_project.JsPackage]:
    """The packages with an app to open."""
    project = js_project.load(root)
    if project is None:
        return []
    found = []
    for package in project.packages:
        label, platform = package.framework
        served = platform in UI_PLATFORMS or (not platform and "vite" in package.deps)
        if served and _dev_script(package):
            found.append(package)
    return found


def plan(root: Path, cfg: dict[str, Any]) -> AppPlan:
    """What to start. Raises AppError with what to set when it cannot tell."""
    web = cfg.get("web", {})
    wanted = str(web.get("app") or "").strip("/")
    if url := str(web.get("dev_url") or ""):
        if not is_local(url):
            raise AppError("web.dev_url must be on this computer (localhost)")
        return AppPlan(f"the server you run at {url}", root, url=url.rstrip("/"), package=wanted)
    apps = candidates(root)
    if wanted:
        apps = [p for p in apps if wanted in (p.rel, p.name)] or apps[:0]
    if command := str(web.get("dev_command") or ""):
        cwd = apps[0].dir if len(apps) == 1 and wanted else root
        rel = apps[0].rel if len(apps) == 1 else wanted
        return AppPlan(f"`{command}`", cwd, _split(command), _own_port(command, 3000), package=rel)
    if len(apps) > 1:
        names = ", ".join(p.rel or p.name for p in apps)
        raise AppError(f"this workspace has {len(apps)} apps ({names}). Set web.app to one of them")
    if apps:
        return _js_plan(root, apps[0])
    if wanted:
        raise AppError(f"web.app is {wanted}, and no package there has an app and a dev script")
    for service in python_project.load(root, cfg):
        if service.manage is not None:
            python = service.python
            if python is None:
                raise AppError("the Django project has no virtual environment (python.interpreter)")
            argv = [str(python), "manage.py", "runserver", "--noreload", "127.0.0.1:{port}"]
            return AppPlan(f"{service.rel or 'Django'} (Django)", service.dir, argv, 8000)
        if service.framework:
            raise AppError(
                f"a {service.framework} server starts in its own way. Set web.dev_command, for "
                "example: .venv/bin/python -m uvicorn app.main:app --port {port}"
            )
    pages = [p for p in source_files(root, (".html",)) if p.name == "index.html"]
    if pages:
        folder = min((p.parent for p in pages), key=lambda p: len(p.parts))
        argv = [sys.executable, "-m", "http.server", "{port}", "--bind", "127.0.0.1"]
        return AppPlan("plain HTML", folder, argv, 8080)
    raise AppError("no app to open was found. Set web.dev_command")


def _own_port(text: str, usual: int) -> int:
    match = PORT_OPTION.search(text)
    return int(next(g for g in match.groups() if g)) if match else usual


def _js_plan(root: Path, package: js_project.JsPackage) -> AppPlan:
    project = js_project.load(root)
    manager = project.manager if project else "npm"
    name = _dev_script(package)
    script = package.scripts[name]
    label = package.framework[0] or "Vite"
    option = ["--port", "{port}"]
    if "react-scripts" in script or "webpack" in script and "--port" not in script:
        option = []  # Create React App reads PORT
    dashes = ["--"] if manager == "npm" and option else []
    argv = [manager, "run", name, *dashes, *option]
    shown = f"{package.rel} ({label})" if package.rel else label
    return AppPlan(
        shown, package.dir, argv, _own_port(script, PORTS.get(label, 5173)), package=package.rel
    )


def free_port(preferred: int) -> int:
    if preferred and port_free(preferred):
        return preferred
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def answers(url: str, timeout: float = 5) -> int:
    """The HTTP status of a page (redirects not followed), or 0 when nothing answers."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    try:
        with opener.open(url, timeout=timeout) as answer:
            return int(answer.status)
    except urllib.error.HTTPError as exc:
        return int(exc.code)
    except (OSError, ValueError):
        return 0


@contextmanager
def _server(argv: list[str], cwd: Path, port: int, log: Path) -> Iterator[subprocess.Popen[bytes]]:
    """A server in its own process group, so its children stop with it."""
    program = shutil.which(argv[0], path=os.environ.get("PATH")) or (
        str(cwd / argv[0]) if (cwd / argv[0]).is_file() else None
    )
    if program is None:
        raise AppError(f"{argv[0]} was not found")
    env = {**os.environ, **ENV, "BROWSER": "none", "FORCE_COLOR": "0", "PORT": str(port)}
    env.pop("CI", None)
    extra: dict[str, Any] = {"start_new_session": True}
    if sys.platform == "win32":
        extra = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}  # type: ignore[attr-defined]
    with log.open("wb") as output:
        process = subprocess.Popen(
            [program, *argv[1:]], cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=output,
            stderr=subprocess.STDOUT, **extra,
        )  # fmt: skip
    try:
        yield process
    finally:
        _stop(process)


def _stop(process: subprocess.Popen[bytes]) -> None:
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True, check=False
        )
        return
    for sign in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(process.pid, sign)  # the group we made: the server and its children
        except (ProcessLookupError, PermissionError):
            break
        with contextlib.suppress(subprocess.TimeoutExpired):
            process.wait(5)
            if not _group_alive(process.pid):
                break
    with contextlib.suppress(subprocess.TimeoutExpired):
        process.wait(5)


def _group_alive(group: int) -> bool:
    try:
        os.killpg(group, 0)
    except (ProcessLookupError, PermissionError):
        return False
    return True


def _wait(process: subprocess.Popen[bytes], url: str, app: RunningApp, timeout_s: float) -> str:
    """Wait until the server answers. Returns the address it really uses."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        # Another program can take the port just before ours: then ours fails at once.
        if process.poll() in (None, 0) and answers(url, 60):
            return url
        text = app.tail(60)
        printed = LOCAL_URL.search(text)
        if process.poll() is not None:
            if printed and ALREADY.search(text) and answers(printed.group(0)):
                app.notes.append(f"{app.label} was already running at {printed.group(0)}.")
                return printed.group(0)
            raise AppError(f"{app.label} did not start:\n{app.tail(15)}")
        if printed and printed.group(0) != url and answers(printed.group(0), 60):
            return printed.group(0)  # it chose its own port
        time.sleep(0.3)
    raise AppError(f"{app.label} did not answer in {timeout_s:.0f} s:\n{app.tail(15)}")


@contextmanager
def running(root: Path, cfg: dict[str, Any], *, start_s: float = START_S) -> Iterator[RunningApp]:
    """The app (and its backend, when one is set), running while the block runs."""
    web = cfg.get("web", {})
    chosen = plan(root, cfg)
    with (
        tempfile.TemporaryDirectory(prefix="wh-app-", ignore_cleanup_errors=True) as temp,
        contextlib.ExitStack() as stack,
    ):
        folder = Path(temp)
        if command := str(web.get("backend_command") or ""):
            _backend(root, web, command, folder / "backend.log", stack, start_s)
        if chosen.url:
            if not answers(chosen.url, 60):
                raise AppError(f"nothing answers at {chosen.url}: start your server first")
            yield RunningApp(chosen.url, chosen.label)
            return
        port = free_port(chosen.port)
        app = RunningApp(f"http://localhost:{port}", chosen.label, folder / "app.log")
        if chosen.port and port != chosen.port:
            app.notes.append(
                f"Port {chosen.port} is in use, so the app runs on {port}. A login or an API that "
                f"only knows port {chosen.port} may refuse it."
            )
        argv = [part.replace("{port}", str(port)) for part in chosen.argv]
        process = stack.enter_context(_server(argv, chosen.cwd, port, app.log or Path()))
        app.url = _wait(process, app.url, app, start_s)
        yield app


def _backend(
    root: Path,
    web: dict[str, Any],
    command: str,
    log: Path,
    stack: contextlib.ExitStack,
    start_s: float,
) -> None:
    url = str(web.get("backend_url") or "")
    if url and answers(url):
        return  # you already run it
    argv = _split(command)
    process = stack.enter_context(_server(argv, root, _own_port(f"{command} {url}", 8000), log))
    backend = RunningApp(url, "the backend", log)
    if url:
        _wait(process, url, backend, start_s)
        return
    time.sleep(3)
    if process.poll() is not None:
        raise AppError(f"the backend did not start:\n{backend.tail(15)}")
