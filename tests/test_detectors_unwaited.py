"""A check that is async, and that nobody waits for."""

from __future__ import annotations

import unittest

from web_harness.detectors import unwaited
from web_harness.detectors.base import FileChange, Finding
from web_harness.detectors.follow import Project

FILES = {
    "src/lib/auth.ts": (
        "export async function isAdmin(id: string) { return check(id) }\n"
        "export const canEdit = async (user) => true;\n"
        "export function hasRole(user: User): Promise<boolean> { return ask(user) }\n"
        "export function isOpen(user) { return true }\n"
        "export async function requireAdmin() {}\n"
        "export async function getUser() {}\n"
        "export function waitingPage(): Promise<Page> | undefined { return pages.get(1) }\n"
    ),
    "app/auth.py": (
        "async def is_admin(user):\n    return True\n\n\n"
        "async def require_admin(user):\n    pass\n\n\n"
        "def is_open(user):\n    return True\n"
    ),
}
IMPORTS = (
    "import bcrypt from 'bcryptjs';\nimport { verify } from 'argon2';\n"
    "import { isAdmin, canEdit, hasRole, isOpen, requireAdmin, getUser } from './lib/auth';\n"
    "import { getServerSession } from 'next-auth';\n"
    "import { waitingPage } from './lib/auth';\n"
)


def findings(path: str, text: str) -> list[Finding]:
    change = FileChange("A", path, added=list(enumerate(text.split("\n"), 1)), new_text=text)
    return unwaited.found(change, Project(FILES, FILES.get), "async")


class UnwaitedTests(unittest.TestCase):
    def marked(self, path: str, text: str) -> None:
        """Exactly the lines that end with `!` are told."""
        lines = text.split("\n")
        wanted = [line.strip() for line in lines if line.endswith(("// !", "# !"))]
        self.assertEqual(wanted, [lines[(f.line or 1) - 1].strip() for f in findings(path, text)])

    def script(self, body: str) -> None:
        self.marked("src/page.ts", f"{IMPORTS}export async function run(user) {{\n{body}\n}}\n")

    def test_a_promise_where_a_yes_or_a_no_is_asked_for(self) -> None:
        self.script(
            """
            if (isAdmin(user.id)) open(); // !
            if (!isAdmin(user.id)) return; // !
            if (user && !canEdit(user)) return; // !
            if (hasRole(user)) open(); // !
            const shown = user || !isAdmin(user.id) ? 1 : 2; // !
            if (await isAdmin(user.id)) open();
            if (!(await isAdmin(user.id))) return;
            if (isOpen(user)) open();
            if (isAdmin(user.id).then(open)) return;
            if (unknown(user)) open();
            const access = known || canEdit(user);
            if (ready) go(known && canEdit(user));
            return isAdmin(user.id);
            """
        )

    def test_the_password_check_of_a_package(self) -> None:
        self.script(
            """
            if (bcrypt.compare(password, user.hash)) return login(user); // !
            const same = verify(user.hash, password); // !
            if (!same) return null;
            if (await bcrypt.compare(password, user.hash)) return login(user);
            if (bcrypt.compareSync(password, user.hash)) return login(user);
            if (this.collator.compare(a, b)) return a;
            """
        )

    def test_a_check_alone_on_its_line(self) -> None:
        self.script(
            """
            requireAdmin(); // !
            await requireAdmin();
            void requireAdmin();
            getUser();
            await Promise.all([
              requireAdmin(),
            ]);
            requireAdmin()
              .then(open);
            """
        )

    def test_a_promise_that_is_asked_later(self) -> None:
        self.script(
            """
            const me = getUser(); // !
            if (!me) return;
            const session = getServerSession(options); // !
            if (!session || !session.user) return;
            const you = getUser();
            const [one] = await Promise.all([you]);
            if (!you) return;
            const page = waitingPage();
            if (page) return page;
            """
        )

    def test_a_method_of_the_class(self) -> None:
        self.marked(
            "src/guard.ts",
            "class Guard {\n  async allows(user) { return true }\n  open(user) { return true }\n"
            "  async run(user) {\n    if (this.allows(user)) go(); // !\n"
            "    if (this.open(user)) go();\n    if (await this.allows(user)) go();\n  }\n}\n",
        )

    def test_python(self) -> None:
        self.marked(
            "app/views.py",
            "import asyncio\n\nfrom .auth import is_admin, is_open, require_admin\n\n\n"
            "async def show(user):\n"
            "    if is_admin(user):  # !\n        open()\n"
            "    if is_open(user) and not is_admin(user):  # !\n        return None\n"
            "    require_admin(user)  # !\n"
            "    assert is_admin(user)  # !\n"
            "    if await is_admin(user):\n        open()\n"
            "    await require_admin(user)\n"
            "    asyncio.create_task(require_admin(user))\n"
            "    if is_open(user):\n        open()\n"
            "    return is_admin(user)\n",
        )

    def test_how_bad_it_is(self) -> None:
        cases = {
            "if (isAdmin(user.id)) open();": (
                "critical",
                "`isAdmin` is async, and without `await`",
            ),
            "const me = getUser();\nif (!me) return;": ("critical", "`me` is a promise"),
            "requireAdmin();": ("critical", "Nobody waits for `requireAdmin`"),
        }
        for line, (severity, says) in cases.items():
            (found,) = findings("src/page.ts", IMPORTS + line)
            self.assertEqual(severity, str(found.severity))
            self.assertIn(says, found.message)
        text = "async def save_all():\n    pass\n\n\nasync def run():\n    save_all()\n"
        (found,) = findings("app/run.py", text)
        self.assertEqual("warning", str(found.severity))
        self.assertIn(
            "`save_all` is async and nobody waits for it, so it never runs", found.message
        )

    def test_an_old_line_is_not_told(self) -> None:
        text = f"{IMPORTS}if (isAdmin(user.id)) open();\n"
        change = FileChange("M", "src/page.ts", added=[(1, "import a from 'a';")], new_text=text)
        self.assertEqual([], unwaited.found(change, Project(FILES, FILES.get), "async"))


if __name__ == "__main__":
    unittest.main()
