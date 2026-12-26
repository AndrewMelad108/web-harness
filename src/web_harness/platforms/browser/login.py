"""Log in to the app with a test account, in the browser test's own browser.

The harness finds the login form, types the user name and the password as a person would,
and sends it. It types a password only into a password field of the app itself or of a
site in web.login_origins, and takes it out again when the login did not work."""

from __future__ import annotations

import contextlib
import json
import time
from pathlib import Path
from typing import Any

from ... import config
from ...core.browser_session import BrowserSession, origin
from .cdp import CdpError, Client, Page

WAIT_S = 15
# Finds the fields of a login form, in shadow roots too. Marks them, so later scripts work
# on the same ones, and says where they are.
FIND = """(() => {
  const all = (root, out = []) => {
    for (const e of root.querySelectorAll('*')) {
      out.push(e); if (e.shadowRoot) all(e.shadowRoot, out); }
    return out;
  };
  const shown = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return r.width > 1 && r.height > 1 && s.visibility !== 'hidden' && !e.disabled; };
  const items = all(document).filter(shown);
  const inputs = items.filter(e => e.tagName === 'INPUT' && !e.readOnly);
  const passwords = inputs.filter(e => e.type === 'password');
  const password = passwords[0];
  const words = e => [e.name, e.id, e.autocomplete, e.placeholder, e.getAttribute('aria-label')]
    .join(' ').toLowerCase();
  const texts = inputs.filter(e => ['text', 'email', 'tel', ''].includes(e.type));
  const named = texts.filter(e => e.type === 'email'
    || /user|email|e-mail|login|phone|mobile|identifier|account/.test(words(e)));
  const before = password ? texts.filter(e =>
    e.compareDocumentPosition(password) & Node.DOCUMENT_POSITION_FOLLOWING) : [];
  const user = (password && before.filter(e => named.includes(e)).pop()) || before.pop()
    || named[0];
  const field = password || user;
  const form = field && field.form;
  const buttons = items.filter(e => (e.tagName === 'BUTTON' || (e.tagName === 'INPUT'
    && e.type === 'submit')) && (form ? e.form === form : true));
  const submit = buttons.find(e => form && e.type === 'submit') || buttons.find(e =>
    /log ?in|sign ?in|continue|next|submit|دخول|متابعة|التالي/i.test(e.innerText || e.value || ''));
  // Every password field seen: a "show password" button makes it a text field.
  const typed = new Set([...((window.__wh || {}).typed || []), ...passwords]);
  window.__wh = {user, password, submit, typed};
  return {user: !!user, password: !!password, many: passwords.length, submit: !!submit};
})()"""
READY = """(() => { const e = window.__wh.%s; e.focus(); e.select();
  return document.activeElement === e || !!e.getRootNode().host; })()"""
VALUE = "window.__wh.%s.value.length"
CLEAR = """(() => {
  const typed = new Set((window.__wh || {}).typed || []);
  const walk = root => { for (const e of root.querySelectorAll('*')) {
    if (e.tagName === 'INPUT' && e.type === 'password') typed.add(e);
    if (e.shadowRoot) walk(e.shadowRoot); } };
  walk(document);
  for (const e of typed) {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(e, '');
    e.dispatchEvent(new Event('input', {bubbles: true})); }
  return true; })()"""
SUBMIT_AT = """(() => { const e = window.__wh.submit; if (!e) return null;
  e.scrollIntoView({block: 'center'}); const r = e.getBoundingClientRect();
  return [r.x + r.width / 2, r.y + r.height / 2]; })()"""
ERRORS = """[...document.querySelectorAll('[role=alert],[aria-live=assertive],.error,.errorlist')]
  .map(e => e.innerText.trim()).filter(Boolean).join(' ').slice(0, 300)"""


class LoginError(RuntimeError):
    """Why the login did not work, in words the tester can pass on."""


def _look(page: Page) -> dict[str, Any]:
    try:
        return page.evaluate(FIND) or {}
    except CdpError:  # the page is changing
        return {}


def _type(page: Page, field: str, text: str) -> None:
    if not page.evaluate(READY % field):
        raise LoginError(f"the {field} field does not accept typing")
    page.call("Input.insertText", {"text": text})
    if page.evaluate(VALUE % field) != len(text):
        raise LoginError(f"the {field} field did not take the text")


def _submit(page: Page) -> None:
    where = page.evaluate(SUBMIT_AT)
    if where:
        for kind in ("mousePressed", "mouseReleased"):
            page.call(
                "Input.dispatchMouseEvent",
                {"type": kind, "x": where[0], "y": where[1], "button": "left", "clickCount": 1},
            )
        return
    for kind in ("keyDown", "keyUp"):
        page.call(
            "Input.dispatchKeyEvent",
            {"type": kind, "key": "Enter", "code": "Enter", "text": "\r",
             "windowsVirtualKeyCode": 13},
        )  # fmt: skip


def _url(page: Page) -> str:
    return str(page.evaluate("location.href"))


def _allowed(page: Page, session: BrowserSession) -> None:
    here = origin(_url(page))
    if here not in session.origins:
        raise LoginError(
            f"the login form is on {here or 'another page'}, which is not the app. The user can "
            "allow it in web.login_origins"
        )


def _wait(page: Page, done: Any, seconds: float = WAIT_S) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            if done():
                return True
        except CdpError:
            pass  # between two pages
        time.sleep(0.25)
    return False


def _find_page(client: Client, session: BrowserSession) -> tuple[Page, dict[str, Any]]:
    """The tab with a login form."""
    first: Page | None = None
    for target in client.pages():
        if origin(target["url"]) not in session.origins:
            continue
        page = client.attach(target["targetId"])
        found = _look(page)
        if found.get("password"):
            return page, found
        first = first or page
    if first is None:
        raise LoginError("the app is not open in the browser. Open its login page first")
    return first, _look(first)


def _steps(
    page: Page, session: BrowserSession, found: dict[str, Any], user: str, secret: str
) -> str:
    if found.get("many", 0) > 1:
        raise LoginError("this form has two password fields: it is not a login form")
    if not found.get("password"):  # the user name first, the password on the next step
        _allowed(page, session)
        _type(page, "user", user)
        _submit(page)
        if not _wait(page, lambda: _look(page).get("password")):
            raise LoginError(f"no password field came after the user name. {_errors(page)}")
    elif found.get("user"):
        _allowed(page, session)
        _type(page, "user", user)
    _allowed(page, session)  # again: the second step can be on another site
    before = _url(page)
    try:
        _type(page, "password", secret)
        _submit(page)
        gone = _wait(page, lambda: not _look(page).get("password"))
    finally:
        with contextlib.suppress(CdpError):
            page.evaluate(CLEAR)  # a snapshot of the page would show it
    if not gone:
        raise LoginError(f"the login form is still there. {_errors(page)}")
    after = _url(page)
    if after.startswith("chrome-error:"):
        raise LoginError("the page after the login could not be loaded")
    return f"The page is now {after.split('?')[0]}." if after != before else ""


def _errors(page: Page) -> str:
    try:
        text = str(page.evaluate(ERRORS) or "")
    except CdpError:
        return ""
    return f"The page says: {json.dumps(text, ensure_ascii=False)}" if text else ""


def log_in(root: Path, session: BrowserSession, user: str, secret: str) -> tuple[bool, str]:
    """Fill and send the login form. Returns whether it worked, and what happened."""
    try:
        client = Client(session.endpoint)
    except CdpError as exc:
        return False, f"The test's browser cannot be reached: {exc}."
    page: Page | None = None
    try:
        page, found = _find_page(client, session)
        path = str(config.load(root).get("web", {}).get("login_path") or "")
        if path and not found.get("password") and not found.get("user"):
            page.call("Page.navigate", {"url": session.url + "/" + path.lstrip("/")})
            _wait(page, lambda: _look(page).get("password") or _look(page).get("user"))
            found = _look(page)
        if not found.get("password") and not found.get("user"):
            raise LoginError("no login form is on this page. Open the app's login page first")
        what = _steps(page, session, found, user, secret)
        return True, f"Logged in: the login form is gone. {what} Take a new snapshot.".replace(
            "  ", " "
        )
    except LoginError as exc:
        return False, f"Not logged in: {exc}".rstrip(". ") + "."
    except CdpError as exc:
        return False, f"Not logged in: {exc}."
    finally:
        if page is not None:
            page.detach()
        client.close()
