"""The reading order of a change, and the change against its plan."""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from web_harness.core import flow, snapshot
from web_harness.core.change_map import against_plan, plan_note, reading_order

from .helpers import TempHomeTestCase, make_repo


def plan(*files: str) -> dict:
    return {"steps": [{"n": 1, "files": list(files)}]}


class ReadingOrderTests(unittest.TestCase):
    def test_risky_files_come_first(self) -> None:
        self.assertEqual(
            reading_order(
                ["pnpm-lock.yaml", "src/a.test.ts", "README.md", "src/b.ts", "src/a.ts",
                 "src/middleware.ts", "src/cart.ts", "tests/auth.spec.ts"],
                flagged=["src/cart.ts"],
            ),
            ["src/cart.ts", "src/middleware.ts", "src/a.ts", "src/b.ts", "README.md",
             "src/a.test.ts", "tests/auth.spec.ts", "pnpm-lock.yaml"],
        )  # fmt: skip


class PlanTests(unittest.TestCase):
    def test_what_nobody_planned(self) -> None:
        changed = ["src/a.ts", "src/b/c.ts", "src/x.ts", "src/a.test.ts", "package-lock.json",
                   "shop/migrations/0002_a.py", "locales/ar.json", "docs/a.md"]  # fmt: skip
        self.assertEqual(against_plan(plan("src/a.ts", "src/b"), changed), (["src/x.ts"], []))

    def test_how_plans_write_a_path(self) -> None:
        written = ("`src/a.ts` (new)", "./src/a.ts", "src/a.ts:12", "src/*.ts", "a.ts",
                   "src/a.ts - the theme flag")  # fmt: skip
        for text in written:
            self.assertEqual(against_plan(plan(text), ["src/a.ts"]), ([], []), text)

    def test_the_lines(self) -> None:
        many = [f"src/{n}.ts" for n in range(10, 20)]
        lines = plan_note(plan("src/a.ts"), many)
        self.assertTrue(lines[0].endswith("src/17.ts and 2 more"))
        self.assertEqual(lines[1], "In the plan, but not changed: src/a.ts")
        self.assertEqual(plan_note(None, many), [])
        self.assertEqual(plan_note(plan(), many), [])


class DiffOrderTests(TempHomeTestCase):
    def test_git_shows_the_files_in_this_order(self) -> None:
        root = make_repo(self.tmp / "app")
        order = ["src/z.ts", "app/[id]/page.tsx", "app/i/page.tsx", "a.ts"]
        for name in order:
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x\n", encoding="utf-8")
        tree = snapshot.write_tree(root)
        for text in (
            snapshot.diff_stat(root, snapshot.EMPTY_TREE, tree, order),
            snapshot.diff(root, snapshot.EMPTY_TREE, tree, order=order),
        ):
            places = [text.index(name) for name in order]
            self.assertEqual(places, sorted(places), text)

    def test_the_review_reads_no_lock_file(self) -> None:
        root = make_repo(self.tmp / "app")
        locks = ["package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml",
                 "bun.lock", "bun.lockb", "uv.lock", "poetry.lock", "pdm.lock", "Pipfile.lock",
                 "Cargo.lock", "web/pdm.lock"]  # fmt: skip
        for name in ("src/a.ts", *locks):
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x\n", encoding="utf-8")
        h = SimpleNamespace(
            root=root, cfg={}, read_text=lambda *_: "", efficiency_mode=lambda _: "balanced"
        )
        task = SimpleNamespace(base_tree=snapshot.EMPTY_TREE)
        diff = flow._diff_for_review(h, task, snapshot.write_tree(root))  # type: ignore[arg-type]
        self.assertIn("src/a.ts", diff)
        self.assertEqual([name for name in locks if name in diff], [])


if __name__ == "__main__":
    unittest.main()
