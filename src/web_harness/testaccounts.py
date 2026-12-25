"""Test accounts: logins on a test server that the browser tester may use.

A test account has a name ("qa"), a user name, a password, and a note on what it is for
("a premium user on staging"). The password is kept in your system's credential store
(the macOS keychain, the Secret Service, or the Windows Credential Manager); the name,
the user name and the note in `.web-harness/test-accounts.json`.

No agent sees a password. In a browser test, the tester names the account, and the harness
fills the app's login form and sends it itself, in the test's own browser (the
`login_test_account` tool of the harness's own MCP server, see mcp/server.py and
platforms/browser/login.py). See docs/browser-testing.md.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import secrets
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import credstore
from .core import browser_session
from .paths import PROJECT_DIRNAME

FILE = "test-accounts.json"
NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
SERVER = "web-harness"  # the MCP server whose tool logs in
TOOL = "login_test_account"
MIN_SCRUB = 4  # shorter passwords are not searched for in the tester's answer
HIDDEN = "[REDACTED]"


@dataclass(frozen=True)
class TestAccount:
    __test__ = False  # not a test case, for test runners that collect by name

    name: str
    username: str
    note: str = ""


class AccountError(ValueError):
    """A test account cannot be saved as given; the message says why."""


def path(root: Path) -> Path:
    return root / PROJECT_DIRNAME / FILE


def _data(root: Path) -> dict[str, Any]:
    try:
        data = json.loads(path(root).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write(root: Path, data: dict[str, Any]) -> None:
    target = path(root)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(temporary, target)


def _accounts(data: dict[str, Any]) -> dict[str, Any]:
    accounts = data.get("accounts")
    return accounts if isinstance(accounts, dict) else {}


def _project_id(data: dict[str, Any]) -> str:
    """The key of this project's passwords in the credential store (made once)."""
    found = str(data.get("id", ""))
    return found if re.fullmatch(r"[0-9a-f]{12}", found) else ""


def secret_name(project_id: str, name: str) -> str:
    return f"test-account/{project_id}/{name}"


def load(root: Path) -> list[TestAccount]:
    accounts = []
    for name, entry in sorted(_accounts(_data(root)).items()):
        if NAME.match(str(name)) and isinstance(entry, dict):
            accounts.append(
                TestAccount(str(name), str(entry.get("username", "")), str(entry.get("note", "")))
            )
    return accounts


def find(root: Path, name: str) -> TestAccount | None:
    return next((a for a in load(root) if a.name == name), None)


def password(root: Path, name: str) -> str | None:
    """The saved password, for the harness only: it is never printed or given to an agent."""
    project_id = _project_id(_data(root))
    if not project_id or find(root, name) is None:
        return None
    try:
        return credstore.get(secret_name(project_id, name))
    except credstore.StoreError:
        return None


def has_password(root: Path, name: str) -> bool:
    return bool(password(root, name))


def check(name: str, username: str, note: str) -> None:
    if not NAME.match(name):
        raise AccountError(
            "A test account's name is 1 to 32 lowercase letters, digits or dashes, like qa."
        )
    if not username.strip() or len(username) > 200 or "\n" in username:
        raise AccountError("Give the user name the app asks for (one line).")
    if len(note) > 300 or "\n" in note:
        raise AccountError("Keep the note to one line.")


def save(root: Path, account: TestAccount, new_password: str | None) -> None:
    """Add or change a test account. `new_password` None keeps the saved one."""
    check(account.name, account.username, account.note)
    data = _data(root)
    project_id = _project_id(data) or secrets.token_hex(6)
    if new_password is not None:
        if not new_password:
            raise AccountError("The password is empty.")
        credstore.put(secret_name(project_id, account.name), new_password)
    accounts = _accounts(data)
    accounts[account.name] = {"username": account.username.strip(), "note": account.note.strip()}
    _write(root, {"id": project_id, "accounts": accounts})


def remove(root: Path, name: str) -> bool:
    data = _data(root)
    accounts = _accounts(data)
    if name not in accounts:
        return False
    project_id = _project_id(data)
    if project_id:
        with contextlib.suppress(credstore.StoreError):
            credstore.delete(secret_name(project_id, name))
    del accounts[name]
    _write(root, {**data, "accounts": accounts})
    return True


def remove_all(root: Path) -> int:
    """Delete every test account of the project, passwords included (uninstall)."""
    names = [a.name for a in load(root)]
    for name in names:
        remove(root, name)
    path(root).unlink(missing_ok=True)
    return len(names)


# ---- keeping passwords out of what the harness saves -----------------------------------------


def scrub_text(text: str, hidden: list[str]) -> str:
    for value in sorted({v for v in hidden if len(v) >= MIN_SCRUB}, key=len, reverse=True):
        text = text.replace(value, HIDDEN)
    return text


def scrub(root: Path, data: Any, hidden: list[str] | None = None) -> Any:
    """`data` with every saved password replaced by [REDACTED], in every string."""
    values = (
        hidden if hidden is not None else [p for a in load(root) if (p := password(root, a.name))]
    )
    if not values:
        return data
    if isinstance(data, str):
        return scrub_text(data, values)
    if isinstance(data, list):
        return [scrub(root, item, values) for item in data]
    if isinstance(data, dict):
        return {key: scrub(root, value, values) for key, value in data.items()}
    return data


# ---- logging in with one ----------------------------------------------------------------------


def login(root: Path, account: str) -> tuple[bool, str]:
    """Log in to the app with a test account, in the browser test that runs now. The answer
    never holds the password."""
    from .platforms.browser import login as login_form

    session = browser_session.current(root)
    if session is None:
        return False, "No browser test is running. Test accounts are used only during one."
    found = find(root, account)
    if found is None:
        names = ", ".join(a.name for a in load(root)) or "none"
        return False, f"No test account named {account!r}. Test accounts: {names}."
    secret = password(root, account)
    if not secret:
        return False, (
            f"The password of {account} is not saved on this computer. The user saves it in "
            f"their terminal: web-harness test-accounts add {account}"
        )
    with browser_session.login_running(root):
        ok, text = login_form.log_in(root, session, found.username, secret)
    return ok, scrub_text(text, [secret])


# ---- what people and agents are told -----------------------------------------------------------


def describe(root: Path) -> list[str]:
    accounts = load(root)
    if not accounts:
        return [
            "No test accounts. When the app needs a login to try a change, add one (on a test "
            "server, never a real account): web-harness test-accounts add qa"
        ]
    lines = [f"Test accounts (passwords in {credstore.describe()}):"]
    for account in accounts:
        saved = "password saved" if has_password(root, account.name) else "no password saved"
        note = f". {account.note}" if account.note else ""
        lines.append(f"  {account.name}: {account.username} ({saved}){note}")
    return lines


def status(root: Path) -> list[tuple[bool | None, str, str]]:
    """Doctor lines: (ok, detail, fix). None for ok means a warning."""
    from . import mcp

    accounts = load(root)
    if not accounts:
        return []
    lines: list[tuple[bool | None, str, str]] = []
    ready = [a.name for a in accounts if has_password(root, a.name)]
    for account in accounts:
        if account.name not in ready:
            lines.append(
                (
                    False,
                    f"{account.name}: no password saved in {credstore.describe()}",
                    f"web-harness test-accounts add {account.name}",
                )
            )
    if ready:
        lines.append((True, f"{', '.join(ready)} (passwords in {credstore.describe()})", ""))
        clis = mcp.browser_test_clis(root)
        missing = [c for c in clis if not mcp.has_server(root, c, mcp.HARNESS_SERVER)]
        if not clis:
            lines.append(
                (
                    None,
                    "only agent browser tests use them, and Playwright is not set up",
                    "web-harness mcp add playwright",
                )
            )
        elif missing:
            lines.append(
                (
                    None,
                    f"the tester cannot log in with {', '.join(missing)}: web-harness's own "
                    "MCP server is not there",
                    "web-harness mcp add web-harness",
                )
            )
    return lines


def tester_note(root: Path, *, can_type: bool) -> str:
    """The test accounts part of the tester's instructions ("" without accounts)."""
    accounts = [a for a in load(root) if has_password(root, a.name)]
    if not accounts:
        return ""
    if not can_type:
        return (
            "\n## Test accounts\n\n"
            "The user saved test accounts, but the tool that logs in is not set up for "
            "you. If the app needs a login, stop there: those checks are could_not_check, and "
            "say in could_not that the web-harness MCP server is missing.\n"
        )
    listed = "\n".join(
        f"- {a.name}: user name {a.username}" + (f". {a.note}" if a.note else "") for a in accounts
    )
    return (
        "\n## Test accounts\n\n"
        "Log in with one of these when the app asks. They are accounts on a test server.\n"
        f"{listed}\n\n"
        f"To log in, open the app's login page and use the `{TOOL}` tool (server {SERVER}) "
        "with the account's name. The harness fills the form and sends it; you never see the "
        "password. Never type a password yourself, never guess one, and never write one in "
        "your answer. Take a new snapshot after it.\n"
    )
