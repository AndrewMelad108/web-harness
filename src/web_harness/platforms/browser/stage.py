"""The stage of a browser test: the app, running, open in a private browser that the
harness watches. The tester agent joins the same browser through Playwright MCP; `preview`
opens it for you."""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ...paths import PROJECT_DIRNAME, global_state_dir
from ..results import BrowserTarget, Crash
from . import app as app_module
from . import chrome
from .cdp import CdpError, Client
from .watch import Watch, watch

PREVIEW = "preview.json"


@dataclass
class Stage:
    target: BrowserTarget
    url: str
    endpoint: str
    seen: Watch
    notes: list[str]


def choose(cfg: dict[str, Any], viewport: str) -> tuple[BrowserTarget | None, str]:
    """The browser window for a test, or why there is none. Nothing starts."""
    settings = cfg.get("browser", {})
    path = chrome.find(str(settings.get("executable") or ""))
    if path is None:
        return None, f"no Chrome, Edge or Chromium was found. {chrome.INSTALL}"
    width, height = chrome.VIEWPORTS[viewport]
    port = int(settings.get("port") or 9377)
    lock = global_state_dir() / "locks" / f"browser-{port}.lock"
    ident = f"{width}x{height}"
    return BrowserTarget(viewport, ident, f"{_name(path)}, {viewport} {ident}", lock), ""


def _name(path: str) -> str:
    lowered = path.lower()
    for word, name in (("edge", "Edge"), ("brave", "Brave"), ("chromium", "Chromium")):
        if word in lowered:
            return name
    return "Chrome"


@contextmanager
def open_app(
    app: app_module.RunningApp,
    cfg: dict[str, Any],
    target: BrowserTarget,
    *,
    headless: bool | None = None,
    port: int | None = None,
) -> Iterator[Stage]:
    """The running app in a private, watched browser."""
    settings = cfg.get("browser", {})
    with chrome.launch(
        str(settings.get("executable") or ""),
        port=int(settings.get("port") or 9377) if port is None else port,
        headless=bool(settings.get("headless", True)) if headless is None else headless,
        viewport=target.platform,
    ) as browser:
        client = Client(browser.endpoint)
        try:
            seen = watch(
                client, app.url, mobile=target.platform == "mobile", version=browser.version
            )
            pages = client.pages()
            if not pages:
                raise CdpError("the browser opened no window")
            page = client.attach(pages[0]["targetId"])
            page.call("Page.navigate", {"url": app.url}, 120)
            seen.settle(page.session)
            page.detach()
            target.label = f"{browser.label}, {target.platform} {target.ident}"
            yield Stage(target, app.url, browser.endpoint, seen, list(app.notes))
        finally:
            client.close()


# ---- preview: you try the change yourself -----------------------------------------------------


def preview(root: Path, cfg: dict[str, Any], viewport: str, say: Any) -> int:
    """Start the app, open it in a window you can use, and note its errors until you close
    the window. `web-harness task tested` reads them."""
    target, why = choose(cfg, viewport)
    if target is None:
        say(f"The preview did not open: {why}.")
        return 1
    path = root / PROJECT_DIRNAME / PREVIEW
    path.parent.mkdir(parents=True, exist_ok=True)
    started = time.time()
    shown = 0

    def save(seen: Watch) -> None:
        errors = [{"when": s.when, **vars(s.crash)} for s in list(seen.problems)]
        data = {"started": started, "until": time.time(), "errors": errors}
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        temporary.replace(path)

    try:
        with (
            app_module.running(root, cfg) as app,
            open_app(app, cfg, target, headless=False, port=0) as stage,
        ):
            say(f"{app.label} is open at {app.url} ({stage.target.label}).")
            for note in stage.notes:
                say(note)
            say("Try the change. Errors are noted here; close the window when you are done.")
            while not stage.seen.client.closed.is_set() and stage.seen.client.pages():
                save(stage.seen)
                problems = stage.seen.since()
                for crash in problems[shown:]:
                    say(f"  ✗ {crash.short()}")
                shown = len(problems)
                time.sleep(1)
            save(stage.seen)
    except KeyboardInterrupt:
        pass
    except CdpError as exc:
        if not path.exists() or shown == 0 and "browser" not in str(exc):
            say(f"The preview stopped: {exc}.")
            return 1
    except app_module.AppError as exc:
        say(f"The preview did not open: {exc}")
        return 1
    say("No errors were seen." if not shown else f"{shown} error(s) were seen.")
    return 0


def preview_errors(root: Path, since: float) -> list[Crash] | None:
    """Errors in your preview since `since`; None when no preview ran since then."""
    try:
        data = json.loads((root / PROJECT_DIRNAME / PREVIEW).read_text(encoding="utf-8"))
        if float(data["until"]) < since:
            return None
        return [
            Crash(str(e["kind"]), str(e["message"]), str(e["at"]), [str(x) for x in e["lines"]])
            for e in data["errors"]
            if float(e["when"]) >= since
        ]
    except (OSError, ValueError, KeyError, TypeError):
        return None
