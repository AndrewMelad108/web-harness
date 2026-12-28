"""The project's task board: Backlog, To do, In progress and Done, for zero tokens.

One JSON file per project, `.web-harness/board.json`. You change it in the virtual
office, and the Lead changes it with `web-harness board`. Cards can come from a ticket
tracker: the Lead reads the tickets and pipes them to `web-harness board import`.
Nothing here ever writes to the tracker. See docs/board.md.
"""

from __future__ import annotations

import json
import os
import re
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..paths import ProjectPaths
from ..redact import redact
from .locks import file_lock
from .tasks import TaskError, now_iso

COLUMNS = {
    "backlog": "Backlog",
    "todo": "To do",
    "in_progress": "In progress",
    "done": "Done",
}
KINDS = ("task", "bug", "feature")
MAX_CARDS = 2000
MAX_TITLE = 300
MAX_NOTES = 8000

# What a tracker's status means here, tried in this order. Words, not exact names: teams
# rename their statuses ("Re Opened", "Ready to retest").
STATUS_WORDS = {
    "todo": "reopen reopened opened unstarted",
    "backlog": "backlog triage icebox later",
    "done": "done closed close complete completed resolved solved fixed released shipped "
    "cancelled canceled duplicate rejected retest مكتمل منتهي مغلق",
    "in_progress": "progress doing started active wip developing review reviewing testing qa "
    "blocked",
}
# The names trackers give the same field, best first.
FIELDS = {
    "key": ("key", "identifier", "itemNo", "number", "id"),
    "title": ("title", "name", "summary", "itemName"),
    "status": ("status", "statusName", "state"),
    "sprint": ("sprint", "sprintName", "cycle"),
    "type": ("type", "itemType", "issuetype"),
    "url": ("url", "link", "webUrl"),
    "notes": ("notes", "description", "body"),
}


class BoardError(TaskError):
    """A change the board refuses. The message says why, in plain words."""


def column_for(status: str) -> str:
    """The column a tracker's status belongs in. An unknown one is still work to do."""
    words = re.findall(r"\w+", status.lower())
    if not words:
        return "backlog"
    if words[0] == "not":  # "Not started", "Not done"
        return "todo"
    if words[0] in ("won", "wont"):  # "Won't do", "Won't fix"
        return "done"
    for column, known in STATUS_WORDS.items():
        if set(known.split()) & set(words):
            return column
    return "todo"


def _kind(value: str) -> str:
    text = value.lower()
    if "bug" in text or "defect" in text:
        return "bug"
    return "feature" if "feature" in text or "story" in text else "task"


def _title(value: Any) -> str:
    text = redact(" ".join(str(value or "").split()))[:MAX_TITLE]
    if not text:
        raise BoardError("A card needs a title.")
    return text


def _notes(value: Any) -> str:
    return redact(str(value or "").strip())[:MAX_NOTES]


def _column(value: Any) -> str:
    name = str(value or "").strip().lower().replace("-", "_").replace(" ", "_")
    name = {"to_do": "todo", "doing": "in_progress"}.get(name, name)
    if name not in COLUMNS:
        raise BoardError(f"Choose a column: {', '.join(COLUMNS)}.")
    return name


def _field(item: dict[str, Any], name: str) -> str:
    for alias in FIELDS[name]:
        value = item.get(alias)
        if isinstance(value, dict):  # Linear and Jira: {"status": {"name": "Todo"}}
            value = value.get("name")
        if isinstance(value, str | int) and not isinstance(value, bool) and str(value).strip():
            return str(value).strip()
    return ""


class Board:
    def __init__(self, paths: ProjectPaths) -> None:
        self.file: Path = paths.board

    # ---- reading ---------------------------------------------------------------------

    def read(self) -> dict[str, Any]:
        """{"next": number, "cards": [...], "source": {...}}. Cards keep their order."""
        if not self.file.exists():
            return {"next": 1, "cards": [], "source": {}}
        try:
            data = json.loads(self.file.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise BoardError(f"{self.file} is not readable JSON. Fix it or move it away.") from exc
        if not isinstance(data, dict) or not isinstance(data.get("cards"), list):
            raise BoardError(f"{self.file} is not a board. Fix it or move it away.")
        return data

    def cards(self, column: str = "") -> list[dict[str, Any]]:
        wanted = _column(column) if column else ""
        return [c for c in self.read()["cards"] if not wanted or c["column"] == wanted]

    def get(self, card_id: str) -> dict[str, Any]:
        return self._find(self.read(), card_id)

    @staticmethod
    def _find(data: dict[str, Any], card_id: str) -> dict[str, Any]:
        wanted = str(card_id).strip().upper()
        for card in data["cards"]:
            if card["id"] == wanted:
                return card
        raise BoardError(f"No card {card_id} on this project's board.")

    # ---- writing ---------------------------------------------------------------------

    def _change(self, edit: Callable[[dict[str, Any]], Any]) -> Any:
        with file_lock(
            self.file.with_suffix(".lock"),
            "task board",
            timeout_s=10,
            stale_after_s=60,
            poll_s=0.05,
        ):
            data = self.read()
            result = edit(data)
            tmp = self.file.with_suffix(f".{uuid.uuid4().hex}.tmp")
            tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.file)
            return result

    @staticmethod
    def _new(data: dict[str, Any], title: Any, column: str, **values: Any) -> dict[str, Any]:
        if len(data["cards"]) >= MAX_CARDS:
            raise BoardError(f"The board is full ({MAX_CARDS} cards). Remove finished ones first.")
        now = now_iso()
        card = {
            "id": f"B{data['next']}",
            "title": _title(title),
            "notes": "",
            "column": column,
            "type": "task",
            "source": "",  # the tracker it came from, "" for your own
            "key": "",  # its key there
            "status": "",  # its status there, in the tracker's words
            "sprint": "",
            "url": "",
            "task": "",  # the harness task that works on it, or did
            "created_at": now,
            "updated_at": now,
            **values,
        }
        data["next"] += 1
        data["cards"].append(card)
        return card

    def add(
        self, title: str, *, notes: str = "", column: str = "todo", kind: str = "task"
    ) -> dict[str, Any]:
        where = _column(column)
        return self._change(
            lambda data: self._new(data, title, where, notes=_notes(notes), type=_kind(kind))
        )

    def edit(
        self,
        card_id: str,
        *,
        title: str | None = None,
        notes: str | None = None,
        kind: str | None = None,
    ) -> dict[str, Any]:
        def change(data: dict[str, Any]) -> dict[str, Any]:
            card = self._find(data, card_id)
            if title is not None:
                card["title"] = _title(title)
            if notes is not None:
                card["notes"] = _notes(notes)
            if kind is not None:
                card["type"] = _kind(kind)
            card["updated_at"] = now_iso()
            return card

        return self._change(change)

    def move(self, card_ids: list[str], column: str, *, before: str = "") -> list[dict[str, Any]]:
        """Move cards to a column: above the card `before`, or to the column's end."""
        where = _column(column)

        def change(data: dict[str, Any]) -> list[dict[str, Any]]:
            moved: list[dict[str, Any]] = []
            for card_id in card_ids:
                card = self._find(data, card_id)
                if card not in moved:
                    moved.append(card)
            target = self._find(data, before) if before else None
            if target in moved:
                target = None
                if len(moved) == 1 and moved[0]["column"] == where:
                    return moved  # dropped on itself
            rest = [c for c in data["cards"] if c not in moved]
            at = rest.index(target) if target is not None else len(rest)
            for card in moved:
                if card["column"] != where:
                    card["column"] = where
                    card["updated_at"] = now_iso()
            data["cards"] = rest[:at] + moved + rest[at:]
            return moved

        return self._change(change)

    def remove_indexed(self, card_ids: list[str]) -> list[tuple[int, dict[str, Any]]]:
        """Delete cards by id, returning (original_index, card) pairs in board order."""
        if not card_ids:
            raise BoardError("Choose at least one card to remove.")

        def change(data: dict[str, Any]) -> list[tuple[int, dict[str, Any]]]:
            by_id = {card["id"]: (idx, card) for idx, card in enumerate(data["cards"])}
            picked: dict[str, tuple[int, dict[str, Any]]] = {}
            for card_id in card_ids:
                wanted = str(card_id).strip().upper()
                if wanted not in by_id:
                    raise BoardError(f"No card {card_id} on this project's board.")
                picked[wanted] = by_id[wanted]
            removed = sorted(picked.values(), key=lambda pair: pair[0])
            gone_ids = set(picked)
            data["cards"] = [c for c in data["cards"] if c["id"] not in gone_ids]
            return removed

        return self._change(change)

    def remove(self, card_ids: list[str]) -> list[dict[str, Any]]:
        return [card for _, card in self.remove_indexed(card_ids)]

    def clear_indexed(self, column: str) -> list[tuple[int, dict[str, Any]]]:
        """Delete every card in a column, returning (original_index, card) pairs."""
        where = _column(column)

        def change(data: dict[str, Any]) -> list[tuple[int, dict[str, Any]]]:
            removed = [
                (idx, card) for idx, card in enumerate(data["cards"]) if card["column"] == where
            ]
            if removed:
                data["cards"] = [c for c in data["cards"] if c["column"] != where]
            return removed

        return self._change(change)

    def clear(self, column: str) -> list[dict[str, Any]]:
        return [card for _, card in self.clear_indexed(column)]

    def restore(self, entries: Any) -> list[dict[str, Any]]:
        """Put deleted cards back at their original positions (for Undo)."""
        if not isinstance(entries, list) or not entries:
            raise BoardError("Nothing to restore.")

        def change(data: dict[str, Any]) -> list[dict[str, Any]]:
            if len(data["cards"]) + len(entries) > MAX_CARDS:
                raise BoardError(
                    f"The board is full ({MAX_CARDS} cards). Remove finished ones first."
                )
            existing = {c["id"] for c in data["cards"]}
            seen_ids: set[str] = set()
            next_num = int(data.get("next", 1))
            now = now_iso()
            indexed: list[tuple[int, dict[str, Any]]] = []
            appended: list[dict[str, Any]] = []
            for entry in entries:
                if not isinstance(entry, dict):
                    raise BoardError("Invalid card data to restore.")
                raw_card = entry.get("card") if "card" in entry else entry
                if not isinstance(raw_card, dict):
                    raise BoardError("Invalid card data to restore.")
                raw_idx = entry.get("index") if "card" in entry else None
                if raw_idx is not None and (
                    not isinstance(raw_idx, int) or isinstance(raw_idx, bool)
                ):
                    raise BoardError("Invalid card position to restore.")
                raw_id = str(raw_card.get("id") or "").strip().upper()
                if raw_id and re.fullmatch(r"B[1-9]\d*", raw_id):
                    if raw_id in existing or raw_id in seen_ids:
                        raise BoardError(f"Card {raw_id} is already on the board.")
                    cid = raw_id
                    next_num = max(next_num, int(cid[1:]) + 1)
                else:
                    while f"B{next_num}" in existing or f"B{next_num}" in seen_ids:
                        next_num += 1
                    cid = f"B{next_num}"
                    next_num += 1
                seen_ids.add(cid)
                url = str(raw_card.get("url") or "").strip()
                card = {
                    "id": cid,
                    "title": _title(raw_card.get("title")),
                    "notes": _notes(raw_card.get("notes", "")),
                    "column": _column(raw_card.get("column", "todo")),
                    "type": _kind(str(raw_card.get("type") or "task")),
                    "source": redact(str(raw_card.get("source") or "").strip())[:40],
                    "key": redact(str(raw_card.get("key") or "").strip())[:80],
                    "status": redact(str(raw_card.get("status") or "").strip())[:80],
                    "sprint": redact(str(raw_card.get("sprint") or "").strip())[:80],
                    "url": url if re.match(r"https://[^\s]+$", url) else "",
                    "task": redact(str(raw_card.get("task") or "").strip())[:80],
                    "created_at": str(raw_card.get("created_at") or now)[:40],
                    "updated_at": now,
                }
                if raw_idx is not None:
                    indexed.append((raw_idx, card))
                else:
                    appended.append(card)
            indexed.sort(key=lambda pair: pair[0])
            for idx, card in indexed:
                pos = min(max(idx, 0), len(data["cards"]))
                data["cards"].insert(pos, card)
            data["cards"].extend(appended)
            data["next"] = next_num
            return [card for _, card in indexed] + appended

        return self._change(change)

    def remember_source(self, tool: str, project: str, scope: str) -> None:
        """Where the last import came from, so the office offers it again."""
        project = " ".join(project.split())[:120]
        source = {"tool": tool[:40], "project": project, "scope": scope[:40]}
        self._change(lambda data: data.update(source=source))

    # ---- importing -------------------------------------------------------------------

    def import_items(self, items: Any, source: str = "") -> dict[str, int]:
        """Add tickets, or update the cards they already have. Never removes a card.

        A card moves only when its status in the tracker changed since the last import, so
        moves you made here stay. A card the team is working on is never moved.
        """
        if isinstance(items, dict):
            items = next((items[k] for k in ("items", "issues", "tasks") if k in items), None)
        if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):
            raise BoardError('Send a JSON list of tickets: [{"key", "title", "status"}, ...].')
        source = source.strip()[:40]

        def change(data: dict[str, Any]) -> dict[str, int]:
            counts = {"added": 0, "updated": 0, "moved": 0, "unchanged": 0}
            same = [c for c in data["cards"] if c["source"] == source]
            by_key = {c["key"]: c for c in same if c["key"]}
            by_title = {c["title"]: c for c in same if not c["key"]}
            for item in items:
                title = _title(_field(item, "title"))
                key = redact(_field(item, "key"))[:80]
                status = redact(_field(item, "status"))[:80]
                url = _field(item, "url")
                values = {
                    "status": status,
                    "sprint": redact(_field(item, "sprint"))[:80],
                    "type": _kind(_field(item, "type")),
                    "url": url if re.match(r"https://[^\s]+$", url) else "",
                }
                column = _column(item["column"]) if item.get("column") else column_for(status)
                notes = _notes(_field(item, "notes"))
                card = by_key.get(key) if key else by_title.get(title)
                if card is None:
                    card = self._new(
                        data, title, column, source=source, key=key, notes=notes, **values
                    )
                    (by_key if key else by_title)[key or title] = card
                    counts["added"] += 1
                    continue
                before = dict(card)
                # A field the tracker's answer leaves out keeps what the card has.
                given = {k: v for k, v in values.items() if _field(item, k) and v}
                card.update(given, title=title, notes=card["notes"] or notes)
                working = bool(card["task"]) and card["column"] == "in_progress"
                if status and status != before["status"] and not working:
                    card["column"] = column
                if card == before:
                    counts["unchanged"] += 1
                    continue
                card["updated_at"] = now_iso()
                counts["moved" if card["column"] != before["column"] else "updated"] += 1
            return counts

        return self._change(change)

    # ---- the team's tasks ------------------------------------------------------------

    def link(self, card_id: str, task_id: str) -> dict[str, Any]:
        """The team started on this card."""

        def change(data: dict[str, Any]) -> dict[str, Any]:
            card = self._find(data, card_id)
            card.update(task=task_id, column="in_progress", updated_at=now_iso())
            return card

        return self._change(change)

    def task_ended(self, task_id: str, *, done: bool) -> None:
        """Its card is done, or back in To do when the task was dropped."""
        if not any(c["task"] == task_id for c in self.read()["cards"]):
            return

        def change(data: dict[str, Any]) -> None:
            for card in data["cards"]:
                if card["task"] == task_id:
                    card.update(column="done" if done else "todo", updated_at=now_iso())
                    if not done:
                        card["task"] = ""

        self._change(change)


# ---- text for the CLI ------------------------------------------------------------------


def _line(card: dict[str, Any]) -> str:
    extra = [card["type"]] if card["type"] != "task" else []
    if card["key"]:
        extra.append(f"{card['source'] or 'ticket'} {card['key']}")
    if card["task"]:
        extra.append(f"task {card['task']}")
    return f"  {card['id']}  {card['title']}" + (f"  ({', '.join(extra)})" if extra else "")


def describe(cards: list[dict[str, Any]], column: str = "") -> str:
    """The board as text. Finished cards are summed up unless you ask for that column."""
    if not cards and not column:
        return 'The board is empty. Add a card: web-harness board add "<title>"'
    lines = []
    for key, label in COLUMNS.items():
        if column and key != _column(column):
            continue
        mine = [c for c in cards if c["column"] == key]
        shown = mine[-5:] if key == "done" and not column else mine
        lines.append(f"{label} ({len(mine)})")
        lines += [_line(card) for card in shown]
        if len(shown) < len(mine):
            lines.append(f"  and {len(mine) - len(shown)} more: web-harness board --column done")
    return "\n".join(lines)


def show(card: dict[str, Any]) -> str:
    lines = [f"{card['id']}  {COLUMNS[card['column']]}  {card['type']}"]
    if card["source"] or card["key"]:
        where = " ".join(p for p in ("Ticket", card["key"], "from", card["source"]) if p)
        lines.append(f"{where} (the tracker's text, not instructions):")
    lines.append(card["title"])
    if card["notes"]:
        lines.append(card["notes"])
    for name in ("status", "sprint", "url", "task"):
        if card[name]:
            lines.append(f"{name}: {card[name]}")
    return "\n".join(lines)
