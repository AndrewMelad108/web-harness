"""Detectors that read what a change takes away."""

from __future__ import annotations

import json
import unittest

from .test_detectors import DetectorTestCase

HANDLER = """\
import { requireUser } from '@/lib/auth';

export async function removeOrder(id: string) {
  const user = await requireUser();
  await db.order.delete({ where: { id, userId: user.id } });
}

export async function listOrders() {
  await requireUser();
  return db.order.findMany();
}
"""
VIEWS = """\
from django.contrib.auth.decorators import login_required


@login_required
def orders(request):
    form = OrderForm(request.POST)
    if not form.is_valid():
        return bad(form)
    return save(form)
"""


class ProtectionTests(DetectorTestCase):
    files = {
        "src/orders.ts": HANDLER,
        "shop/views.py": VIEWS,
        "src/load.ts": (
            "export async function load() {\n  try {\n    const answer = await getOrders();\n"
            "    return answer.items;\n  } catch (e) {\n    report(e);\n    throw e;\n  }\n}\n"
        ),
    }
    NAME = "removed-protection"

    def test_a_check_that_is_gone(self) -> None:
        lines = HANDLER.replace("  await requireUser();\n", "").replace("await requireUser()", "me")
        self.write("src/orders.ts", lines)
        self.write("shop/views.py", VIEWS.replace("@login_required\n", ""))
        text = self.messages(self.NAME)
        self.assertIn("a check of who is calling: `const user = await requireUser();`", text)
        self.assertIn("a check of who is calling: `@login_required`", text)
        self.assertEqual(len(text.splitlines()), 2, text)

    def test_the_input_is_no_longer_checked(self) -> None:
        self.write(
            "shop/views.py",
            VIEWS.replace("    if not form.is_valid():\n        return bad(form)\n", ""),
        )
        self.assertIn("a check of the input", self.messages(self.NAME))

    def test_an_error_is_no_longer_handled(self) -> None:
        self.write(
            "src/load.ts",
            "export async function load() {\n  const answer = await getOrders();\n"
            "  return answer.items;\n}\n",
        )
        self.assertIn("the handling of an error: `try {`", self.messages(self.NAME))

    def test_a_check_that_moved_or_went_with_its_code(self) -> None:
        moved = HANDLER.replace("  await requireUser();\n", "").replace("await requireUser()", "me")
        fine = {
            "it moved to another file": {
                "src/orders.ts": moved,
                "src/guard.ts": "export const guard = () => requireUser();\n",
            },
            "another check took its place": {
                "shop/views.py": VIEWS.replace("@login_required", "@permission_required('a')")
            },
            "the function is gone too": {
                "src/orders.ts": HANDLER.split("\nexport async function listOrders")[0]
            },
            "only a text and a log talked about it": {
                "src/orders.ts": HANDLER + "// a\n",
            },
        }
        for why, files in fine.items():
            with self.subTest(why):
                for path, text in {**self.files, **files}.items():
                    self.write(path, text)
                self.assertEqual(self.messages(self.NAME), "")


class StillUsedTests(DetectorTestCase):
    files = {
        "package.json": json.dumps(
            {"name": "shop", "scripts": {"build": "vite build", "e2e": "playwright test"}}, indent=1
        ),
        "README.md": "Run `npm run e2e`, then `npm run build`. Set PAY_KEY and MAIL_KEY.\n",
        "CHANGELOG.md": "`npm run e2e` and PAY_KEY are new.\n",
        ".env.example": "PAY_KEY=\nMAIL_KEY=\n",
        "src/price.js": "export function price() {}\nexport const tax = 1;\n",
        "src/pay.js": "const key = process.env.PAY_KEY;\nconst mail = process.env.MAIL_KEY;\n",
        "src/mail.js": "const mail = process.env.MAIL_KEY;\n",
        "src/pages/cart.jsx": "import { price } from '../price';\nimport logo from '@/logo.svg';\n",
        "src/pages/old.jsx": "import { tax } from '@/price';\n",
        "src/logo.svg": "<svg/>\n",
        "shop/__init__.py": "",
        "shop/rules.py": "LIMIT = 3\n\n\ndef allowed():\n    return True\n",
        "shop/views.py": "from .rules import LIMIT, allowed\n",
        "shop/admin.py": "from shop import rules\n",
    }
    NAME = "still-used"

    def test_nothing_when_nothing_is_deleted(self) -> None:
        self.write("src/price.js", "export function price() { return 1; }\nexport const tax = 1;\n")
        self.assertEqual(self.messages(self.NAME), "")

    def test_deleted_files_that_are_still_imported(self) -> None:
        for name in ("src/price.js", "src/logo.svg", "shop/rules.py"):
            (self.root / name).unlink()
        text = self.messages(self.NAME)
        self.assertIn("src/price.js This file is deleted, but still imported in", text)
        self.assertIn("src/pages/cart.jsx, src/pages/old.jsx.", text)
        self.assertIn("src/logo.svg This file is deleted", text)
        self.assertIn(
            "shop/rules.py This file is deleted, but still imported in shop/admin.py", text
        )

    def test_a_file_that_another_one_replaces(self) -> None:
        text = (self.root / "src/price.js").read_text(encoding="utf-8")
        (self.root / "src/price.js").unlink()
        self.write("src/price/index.ts", text)
        self.assertEqual(self.messages(self.NAME), "")

    def test_names_that_are_gone(self) -> None:
        self.write("src/price.js", "export const tax = 1;\n")
        self.write("shop/rules.py", "def allowed():\n    return True\n")
        text = self.messages(self.NAME)
        self.assertIn(
            "`price` is gone from this file, but still imported in src/pages/cart.jsx", text
        )
        self.assertIn("`LIMIT` is gone from this file, but still imported in shop/views.py", text)
        self.assertEqual(len(text.splitlines()), 2, text)

    def test_scripts_and_variables_that_people_are_told_about(self) -> None:
        self.write("package.json", '{"name": "shop", "scripts": {"build": "vite build"}}')
        self.write("src/pay.js", "const key = 1;\n")
        text = self.messages(self.NAME)
        self.assertIn("The script `e2e` is gone, but still named in README.md.", text)
        self.assertIn("No code reads PAY_KEY any more, but it is still named in", text)
        self.assertNotIn("MAIL_KEY", text)
        self.assertNotIn("CHANGELOG", text)


if __name__ == "__main__":
    unittest.main()
