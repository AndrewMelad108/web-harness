"""Smoke launch: after the checks, start the app, open its pages in a private browser and
look for what is plainly broken: an error page, a blank page, an uncaught error, a
hydration mismatch. Wide content on a phone, a page that jumps while it loads and
accessibility problems are only noted."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from ..js import project as js_project
from ..results import Crash, SmokeResult
from . import app as app_module
from . import chrome
from .cdp import CdpError, Client, Page
from .watch import Watch, watch

MAX_PATHS = 8
BLANK = """(() => {
  const body = document.body; if (!body) return true;
  const seen = [...body.querySelectorAll('img,svg,canvas,video,input,button,iframe')]
    .some(e => { const r = e.getBoundingClientRect(); return r.width > 1 && r.height > 1; });
  return !seen && !body.innerText.trim();
})()"""
WIDE = "document.documentElement.scrollWidth - document.documentElement.clientWidth"
# How far the page jumps while it loads (CLS): the worst burst of shifts, as web.dev counts
# it, and the element that moved the most.
SHIFT = """new Promise(done => {
  let worst = 0, sum = 0, first = 0, last = 0, most = 0, what = '';
  const read = list => { for (const e of list.getEntries()) {
    if (e.hadRecentInput) continue;
    if (!sum || e.startTime - last > 1000 || e.startTime - first > 5000) {
      sum = 0; first = e.startTime; }
    sum += e.value; last = e.startTime; worst = Math.max(worst, sum);
    const node = e.sources?.[0]?.node;
    if (e.value > most && node) { most = e.value;
      const el = node.nodeType === 1 ? node : node.parentElement;
      what = el ? el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') : ''; }
  } };
  try { new PerformanceObserver(read).observe({type: 'layout-shift', buffered: true}); }
  catch { done([0, '']); }
  setTimeout(() => done([worst, what]), 200);
})"""
BIG_SHIFT = 0.25  # web.dev calls more than this poor
AXE = """axe.run(document, {resultTypes: ['violations']}).then(r => r.violations
  .filter(v => ['serious', 'critical'].includes(v.impact))
  .map(v => [v.id, v.help, v.nodes.length]))"""


def _open(page: Page, seen: Watch, url: str) -> int:
    answer = page.call("Page.navigate", {"url": url}, 120)
    if error := answer.get("errorText"):
        raise CdpError(f"{url}: {error}")
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if page.evaluate("document.readyState") == "complete":
            break
        time.sleep(0.1)
    seen.settle(page.session)
    return seen.statuses.get(url, 200)


def _axe(page: Page, root: Path) -> list[str]:
    folder = js_project.node_modules(root)
    source = folder / "axe-core" / "axe.min.js" if folder else None
    if source is None or not source.is_file():
        return ["Accessibility was not checked: axe-core is not in the project's node_modules."]
    page.evaluate(source.read_text(encoding="utf-8") + ";true")
    found = page.evaluate(AXE, 60, wait=True) or []
    return [f"Accessibility: {text} ({rule}, {count} place(s))" for rule, text, count in found]


def look(
    root: Path, client: Client, seen: Watch, url: str, paths: list[str], *, accessibility: bool
) -> tuple[list[Crash], list[str], bytes]:
    """Open each path. Returns the problems, the notes and a picture of the last page."""
    crashes: list[Crash] = []
    notes: list[str] = []
    picture = b""
    target = client.call("Target.createTarget", {"url": "about:blank"})["targetId"]
    page = client.attach(target)
    seen._setup(page.session, "page")
    for path in paths[:MAX_PATHS]:
        shown = "/" + path.lstrip("/")
        status = _open(page, seen, url + shown)
        if status >= 400:
            crashes.append(Crash(f"the page answered {status}", "", shown))
            continue
        if page.evaluate(BLANK):
            time.sleep(2)  # a slow first render is not a blank page
            if page.evaluate(BLANK):
                crashes.append(Crash("blank page", "nothing is on the page", shown))
        shift, moved = page.evaluate(SHIFT, 10, wait=True) or (0, "")
        if shift > BIG_SHIFT:
            where = f", mostly <{moved}>" if moved else ""
            notes.append(f"{shown}: the page jumps while it loads (CLS {shift:.2f}{where}).")
        picture = page.screenshot()
        if accessibility:
            notes += [f"{shown}: {line}" for line in _axe(page, root)]
        width, height = chrome.VIEWPORTS["mobile"]
        page.call(
            "Emulation.setDeviceMetricsOverride",
            {"width": width, "height": height, "deviceScaleFactor": 1, "mobile": True},
        )
        time.sleep(0.3)
        wide = int(page.evaluate(WIDE) or 0)
        page.call("Emulation.clearDeviceMetricsOverride")
        if wide > 1:
            notes.append(f"{shown}: {wide} px wider than a phone's screen ({width} px).")
    return [*crashes, *seen.since()], notes, picture


def smoke_launch(root: Path, cfg: dict[str, Any], picture: Path | None = None) -> SmokeResult:
    settings = cfg.get("browser", {})
    paths = [str(p) for p in settings.get("smoke_paths") or ["/"]]
    executable = str(settings.get("executable") or "")
    if chrome.find(executable) is None:
        return SmokeResult(
            "SKIPPED", f"Smoke launch skipped: no browser was found. {chrome.INSTALL}."
        )
    try:
        app_module.plan(root, cfg)
    except app_module.AppError as exc:
        return SmokeResult("SKIPPED", f"Smoke launch skipped: {exc}.")
    try:
        with app_module.running(root, cfg) as app, chrome.launch(executable) as browser:
            client = Client(browser.endpoint)
            seen = watch(client, app.url, version=browser.version)
            crashes, notes, image = look(
                root, client, seen, app.url, paths,
                accessibility=bool(settings.get("accessibility")),
            )  # fmt: skip
            notes += [f"In the console: {c.short()}" for c in seen.noted()[:3]]
            notes = [*app.notes, *notes]
            client.close()
            server = app.tail(25)
    except app_module.AppError as exc:
        lines = str(exc).splitlines()
        return SmokeResult(
            "FAIL", f"Smoke launch: {lines[0]}", Crash("the app did not start", "", "", lines[1:])
        )
    except CdpError as exc:
        return SmokeResult("SKIPPED", f"Smoke launch skipped: {exc}.")
    if image and picture is not None:
        picture.parent.mkdir(parents=True, exist_ok=True)
        picture.write_bytes(image)
        notes.append(f"Picture: {picture.relative_to(root).as_posix()}")
    extra = "".join(f"\n- {note}" for note in notes[:12])
    opened = ", ".join("/" + p.lstrip("/") for p in paths[:MAX_PATHS])
    if crashes:
        first = crashes[0]
        if any(c.kind.startswith(("server error", "the page answered")) for c in crashes):
            first.lines = [*first.lines, "The server said:", *server.splitlines()]
        rest = f" (and {len(crashes) - 1} more)" if len(crashes) > 1 else ""
        message = f"Smoke launch: {first.short()}{rest}, opening {opened}.{extra}"
        return SmokeResult("FAIL", message, first)
    return SmokeResult("PASS", f"Smoke launch: {opened} opened without errors.{extra}")


__all__ = ["look", "smoke_launch"]
