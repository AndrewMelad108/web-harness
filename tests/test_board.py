"""The task board: cards, imports from trackers, clear/restore, command, guard and tasks."""

from __future__ import annotations

import contextlib
import io
import json
import os
from pathlib import Path
from typing import Any
from unittest import mock

from web_harness import cli, config, tickets
from web_harness.core import flow, snapshot
from web_harness.core.board import Board, BoardError, column_for, describe, show
from web_harness.core.tasks import Size, State, TaskType
from web_harness.guard.policy import Policy, Verdict
from web_harness.paths import ProjectPaths

from .helpers import TempHomeTestCase, make_repo


class BoardCase(TempHomeTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.root = make_repo(self.tmp / "app").resolve()
        self.paths = ProjectPaths(self.root).ensure()
        config.save_project(config.load_project(self.paths), self.paths)
        snapshot.ensure_excluded(self.root)
        self.board = Board(self.paths)

    def columns(self) -> dict[str, str]:
        return {c["title"]: c["column"] for c in self.board.cards()}


class CardTests(BoardCase):
    def test_add_edit_move_and_remove(self) -> None:
        first = self.board.add("  إضافة   بحث ", notes="في الشاشة الرئيسية")
        second = self.board.add("Fix crash", column="backlog", kind="bug")
        self.assertEqual(["B1", "B2"], [first["id"], second["id"]])
        self.assertEqual("إضافة بحث", first["title"])
        self.assertEqual(("todo", "bug"), (first["column"], second["type"]))
        self.board.edit("b2", title="Fix login crash", notes="On launch")
        self.assertEqual("Fix login crash", self.board.get("B2")["title"])
        self.board.move(["B1", "B2"], "done")
        self.assertEqual({"done"}, set(self.columns().values()))
        self.board.remove(["B1"])
        self.assertEqual("B3", self.board.add("Next")["id"])  # ids are never used again

    def test_order(self) -> None:
        for title in "abc":
            self.board.add(title)
        self.board.move(["B3"], "todo", before="B1")
        self.assertEqual(["B3", "B1", "B2"], [c["id"] for c in self.board.cards()])
        self.board.move(["B3"], "todo", before="B3")
        self.assertEqual(["B3", "B1", "B2"], [c["id"] for c in self.board.cards()])

    def test_bulk_remove_clear_and_restore_undo(self) -> None:
        self.board.add("One", column="todo", notes="first note", kind="feature")
        self.board.add("Two", column="done")
        self.board.add("Three", column="todo", kind="bug")
        self.board.add("Four", column="done")

        removed = self.board.remove_indexed(["B3", "B1", "B1"])
        self.assertEqual([0, 2], [idx for idx, _ in removed])
        self.assertEqual(["B1", "B3"], [card["id"] for _, card in removed])
        self.assertEqual(["B2", "B4"], [c["id"] for c in self.board.cards()])

        # Undo restores both cards to their exact original positions and ids.
        entries = [{"index": idx, "card": card} for idx, card in removed]
        restored = self.board.restore(entries)
        self.assertEqual(["B1", "B3"], [c["id"] for c in restored])
        self.assertEqual(["B1", "B2", "B3", "B4"], [c["id"] for c in self.board.cards()])
        self.assertEqual("first note", self.board.get("B1")["notes"])
        self.assertEqual("feature", self.board.get("B1")["type"])
        self.assertEqual("B5", self.board.add("Five", column="backlog")["id"])

        # Clear column removes only that column and can also be undone cleanly.
        cleared = self.board.clear_indexed("done")
        self.assertEqual(["B2", "B4"], [card["id"] for _, card in cleared])
        self.assertEqual([], self.board.cards("done"))
        self.assertEqual([], self.board.clear("done"))
        self.assertEqual(["B1", "B3", "B5"], [c["id"] for c in self.board.cards()])

        self.board.restore([{"index": idx, "card": card} for idx, card in cleared])
        self.assertEqual(["B1", "B2", "B3", "B4", "B5"], [c["id"] for c in self.board.cards()])

        # Restoring an already-present card id refuses atomically.
        with self.assertRaises(BoardError):
            self.board.restore([{"index": 0, "card": self.board.get("B1")}])

    def test_refusals_change_nothing(self) -> None:
        self.board.add("One")
        for wrong in (
            lambda: self.board.add("   "),
            lambda: self.board.add("Two", column="later"),
            lambda: self.board.move(["B1", "B9"], "done"),
            lambda: self.board.remove([]),
            lambda: self.board.remove(["B1", "B9"]),
            lambda: self.board.clear("later"),
            lambda: self.board.restore([]),
            lambda: self.board.restore([{"card": {"id": "B9", "title": "   "}}]),
            lambda: self.board.import_items([{"title": "Ok"}, {"status": "Done"}]),
            lambda: self.board.import_items("text"),
        ):
            with self.assertRaises(BoardError):
                wrong()
        self.assertEqual({"One": "todo"}, self.columns())

    def test_a_broken_file_is_never_overwritten(self) -> None:
        self.paths.board.write_text("{broken", encoding="utf-8")
        with self.assertRaises(BoardError):
            self.board.add("One")
        self.assertEqual("{broken", self.paths.board.read_text(encoding="utf-8"))

    def test_secrets_are_not_stored(self) -> None:
        token = "ghp_" + "a" * 36
        card = self.board.add(f"Check {token}", notes=f"key={token}")
        self.assertNotIn(token, self.paths.board.read_text(encoding="utf-8"))
        self.assertIn("[REDACTED:", card["title"])


class ImportTests(BoardCase):
    def test_statuses(self) -> None:
        cases = {
            "": "backlog",
            "Backlog": "backlog",
            "To Do": "todo",
            "Not Started": "todo",
            "Not done": "todo",
            "Won't do": "done",
            "Reopened": "todo",
            "In Progress": "in_progress",
            "Code Review": "in_progress",
            "Solved": "done",
            "Ready to retest": "done",
            "مكتمل": "done",
            "Some team word": "todo",
        }
        for status, expected in cases.items():
            self.assertEqual(expected, column_for(status), status)

    def test_the_shapes_trackers_answer_with(self) -> None:
        counts = self.board.import_items(
            {
                "items": [
                    {
                        "itemNo": 41,
                        "itemName": "Search screen",
                        "statusName": "To Do",
                        "itemType": "Story",
                        "sprintName": "Sprint 4",
                        "url": "https://sprints.zoho.com/item/41",
                    },
                    {
                        "identifier": "MOB-9",
                        "title": "Crash on logout",
                        "status": {"name": "In progress"},
                        "type": "Bug",
                        "url": "javascript:alert(1)",
                    },
                ]
            },
            "zoho-sprints",
        )
        self.assertEqual({"added": 2, "updated": 0, "moved": 0, "unchanged": 0}, counts)
        first, second = self.board.cards()
        self.assertEqual(("41", "feature", "todo"), (first["key"], first["type"], first["column"]))
        self.assertEqual("https://sprints.zoho.com/item/41", first["url"])
        self.assertEqual(
            ("MOB-9", "bug", "in_progress", ""),
            (second["key"], second["type"], second["column"], second["url"]),
        )

    def test_importing_again_updates_and_keeps_your_moves(self) -> None:
        self.board.import_items([{"key": "1", "title": "Login", "status": "To do"}], "zoho")
        self.board.move(["B1"], "backlog")
        same = self.board.import_items([{"key": "1", "title": "Login", "status": "To do"}], "zoho")
        self.assertEqual(1, same["unchanged"])
        self.assertEqual("backlog", self.board.get("B1")["column"])

        moved = self.board.import_items(
            [{"key": "1", "title": "Login", "status": "Solved"}], "zoho"
        )
        self.assertEqual(1, moved["moved"])
        self.assertEqual("done", self.board.get("B1")["column"])

    def test_a_tracker_has_one_name_however_it_is_written(self) -> None:
        for source, expected in {
            "Zoho": "zoho-sprints",
            "zoho-sprints": "zoho-sprints",
            " Zoho  Sprints ": "zoho-sprints",
            "Linear": "linear",
            "Atlassian": "jira",
            "GitHub Issues": "github",
            "Our Tracker": "our-tracker",
            "": "",
        }.items():
            self.assertEqual(expected, tickets.tracker_name(source), source)

    def test_ticket_text_is_marked_as_data(self) -> None:
        self.board.import_items([{"key": "SR-4", "title": "Fix it", "status": "To do"}], "zoho")
        text = show(self.board.get("B1"))
        self.assertIn("not instructions", text)
        self.assertIn("SR-4", text)


class TaskLinkTests(BoardCase):
    def setUp(self) -> None:
        super().setUp()
        self.h = flow.Harness.open(self.root)

    def start(self, card: str) -> None:
        res = flow.start_task(self.h, "Login", "Fix login", TaskType.BUGFIX, Size.S, card=card)
        self.assertTrue(res.ok, res.message)

    def test_a_card_follows_its_task(self) -> None:
        self.board.add("Login", column="backlog")
        self.start("B1")
        self.assertEqual("in_progress", self.board.get("B1")["column"])  # the team has it
        flow.cancel(self.h)
        card = self.board.get("B1")
        self.assertEqual(("todo", ""), (card["column"], card["task"]))

        self.start("B1")
        task = self.h.store.require_active()
        task.state, task.verified_by = State.REVIEW_READY, "user"
        self.h.store.save(task)
        self.assertTrue(flow.close(self.h).ok)
        self.assertEqual("done", self.board.get("B1")["column"])
        flow.rollback(self.h)
        self.assertEqual("todo", self.board.get("B1")["column"])

    def test_a_wrong_card_starts_nothing(self) -> None:
        with self.assertRaises(BoardError):
            self.start("B7")
        self.assertIsNone(self.h.store.active())

    def test_a_card_that_cannot_be_linked_never_stops_a_task(self) -> None:
        self.board.add("Login")
        with mock.patch.object(Board, "link", side_effect=BoardError("busy")):
            self.start("B1")
        self.assertIsNotNone(self.h.store.active())
        self.assertEqual("todo", self.board.get("B1")["column"])

    def test_a_broken_board_never_stops_a_task(self) -> None:
        self.board.add("Login")
        self.start("B1")
        self.paths.board.write_text("broken", encoding="utf-8")
        self.assertTrue(flow.cancel(self.h).ok)


class CommandTests(BoardCase):
    def run_cli(self, *args: str, stdin: str = "") -> tuple[int, str]:
        out, old = io.StringIO(), os.getcwd()
        os.chdir(self.root)
        try:
            with contextlib.redirect_stdout(out), mock.patch("sys.stdin", io.StringIO(stdin)):
                code = cli.main(["board", *args])
        finally:
            os.chdir(old)
        return code, out.getvalue()

    def test_commands(self) -> None:
        self.assertIn("empty", self.run_cli()[1])
        code, text = self.run_cli("add", "بحث", "--notes", "-", "--type", "feature", stdin="تفاصيل")
        self.assertEqual((0, "Added B1 to To do: بحث\n"), (code, text))
        self.assertIn("تفاصيل", self.run_cli("show", "B1")[1])
        items: Any = [{"key": "7", "title": "Crash", "status": "In progress", "type": "Bug"}]
        code, text = self.run_cli("import", "-", "--from", "zoho-sprints", stdin=json.dumps(items))
        self.assertEqual((0, "Added 1, updated 0, moved 0, unchanged 0.\n"), (code, text))
        self.assertIn("zoho-sprints 7", self.run_cli("list")[1])
        code, text = self.run_cli("import", "--from", "Zoho", stdin=json.dumps(items))
        self.assertEqual((0, "Added 0, updated 0, moved 0, unchanged 1.\n"), (code, text))
        self.assertNotIn("Crash", self.run_cli("--column", "todo")[1])
        self.assertEqual("B2", json.loads(self.run_cli("show", "B2", "--json")[1])["id"])
        self.assertEqual(0, self.run_cli("move", "B1", "B2", "--to", "done")[0])
        self.assertEqual(0, self.run_cli("edit", "B1", "--title", "Search")[0])
        self.assertEqual(1, self.run_cli("edit", "B1")[0])
        self.assertEqual(0, self.run_cli("remove", "B1")[0])
        self.assertEqual(1, self.run_cli("show", "B1")[0])
        code, text = self.run_cli("clear", "done")
        self.assertEqual((0, "Cleared 1 card(s) from Done.\n"), (code, text))
        code, text = self.run_cli("clear", "done")
        self.assertEqual((0, "Done is already empty.\n"), (code, text))
        self.assertEqual(1, self.run_cli("import", stdin="not json")[0])

    def test_finished_cards_are_summed_up(self) -> None:
        for n in range(8):
            self.board.add(f"Card {n}", column="done")
        self.assertIn("and 3 more", describe(self.board.cards()))
        self.assertNotIn("more", describe(self.board.cards("done"), "done"))


class GuardTests(BoardCase):
    def test_the_lead_uses_the_board_and_the_team_does_not(self) -> None:
        command = "web-harness board add x --notes - <<'EOF'\nCan't find (بحث) & more\nEOF"
        self.assertEqual(Verdict.ALLOW, Policy(self.root).check_command(command).verdict)
        start = "web-harness task new 'Dark mode' --card B3 --type feature --request -"
        self.assertEqual(Verdict.ALLOW, Policy(self.root).check_command(start).verdict)
        # The value of an option is never read as the action, so the action still asks.
        push = Policy(self.root).check_command("web-harness task --card B3 push")
        self.assertEqual(Verdict.ASK, push.verdict)
        denied = Policy(self.root, {}, "implementer").check_command("web-harness board")
        self.assertEqual(Verdict.DENY, denied.verdict)
        edit = Policy(self.root).check_edit(".web-harness/board.json")
        self.assertEqual(Verdict.DENY, edit.verdict)

    def test_every_change_to_a_tracker_asks(self) -> None:
        policy = Policy(self.root, {"tickets": {"server": "my.tracker"}})
        for tool, verdict in {
            "mcp__zoho-sprints__list_my_open_items": Verdict.ALLOW,
            "mcp__zoho-sprints__get_item_details": Verdict.ALLOW,
            "mcp__zoho-sprints__update_item_status": Verdict.ASK,
            "mcp__zoho-sprints__set_owner": Verdict.ASK,
            "mcp__my_tracker__list_items": Verdict.ALLOW,
            "mcp__my_tracker__set_owner": Verdict.ASK,
        }.items():
            self.assertEqual(verdict, policy.check_mcp(tool).verdict, tool)

    def test_the_office_lead_may_read_trackers_only(self) -> None:
        home = self.tmp / "claude"
        home.mkdir()
        servers = {"zoho-sprints": {"command": "node"}, "notes": {"command": "node"}}
        (home / ".claude.json").write_text(json.dumps({"mcpServers": servers}), encoding="utf-8")
        cfg = config.effective(config.load_global(), config.load_project(self.paths))
        self.assertEqual(["mcp__zoho-sprints"], tickets.claude_tools(self.root, cfg, home))
        with mock.patch.object(Path, "home", return_value=home):
            self.assertEqual(
                [{"tool": "zoho-sprints", "server": "zoho-sprints"}],
                tickets.found(self.root, cfg),
            )
