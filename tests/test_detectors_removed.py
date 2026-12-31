"""Detectors that read what a change takes away."""

from __future__ import annotations

import json
import unittest
from difflib import SequenceMatcher
from pathlib import Path

from web_harness.detectors import protection
from web_harness.detectors.base import DiffContext, FileChange
from web_harness.detectors.names import CLEANING, VALUE, WHO, protects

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


def changed(path: str, old: str, new: str) -> FileChange:
    """A change of one file, without git."""
    before, after = old.splitlines(), new.splitlines()
    change = FileChange("M", path, old_text=old, new_text=new)
    for kind, a, b, c, d in SequenceMatcher(None, before, after, autojunk=False).get_opcodes():
        if kind != "equal":
            change.removed += [(n + 1, before[n]) for n in range(a, b)]
            change.added += [(n + 1, after[n]) for n in range(c, d)]
    return change


# Published holes of real projects, made shorter: the path, the code with its protection, the
# part that goes away, what comes in its place, and what is said about it.
HOLES = (
    (
        "src/users.ts",
        "router.put('/users/:id', auth.builderOrAdmin, users.save);\n",
        " auth.builderOrAdmin,",
        "",
        "a check of who is calling: `router.put('/users/:id', auth.builderOrAdmin, users.save);`",
    ),
    (
        "src/flows.ts",
        "export async function run(flow, req) {\n  if (!flow.isPublic) {\n"
        "    throw new HttpError(401, 'UNAUTHORIZED');\n  }\n  return start(flow, req.body);\n}\n",
        "  if (!flow.isPublic) {\n    throw new HttpError(401, 'UNAUTHORIZED');\n  }\n",
        "",
        "a check of who is calling: `throw new HttpError(401, 'UNAUTHORIZED');`",
    ),
    (
        "app/keys.py",
        "@router.delete('/keys/{key_id}')\nasync def drop(key_id: int, user: CurrentActiveUser):\n"
        "    await delete_key(db, key_id, user.id)\n",
        ", user: CurrentActiveUser",
        "",
        "a check of who is calling",
    ),
    (
        "app/keys2.py",
        "def remove(request, key_id):\n"
        "    key = ApiKey.objects.get(id=key_id, owner=request.owner_id)\n    key.delete()\n",
        ", owner=request.owner_id",
        "",
        "a condition on whose data it is: `key = ApiKey.objects.get(",
    ),
    (
        "src/upload.ts",
        "export function save(dir, key, data) {\n  const file = getSafeFilePath(dir, key);\n"
        "  return fs.writeFile(file, data);\n}\n",
        "getSafeFilePath(dir, key)",
        "path.join(dir, key)",
        "a check of a value: `const file = getSafeFilePath(dir, key);`",
    ),
    (
        "src/import.ts",
        "export async function load(url) {\n  const res = await ssrfSafeFetch(url);\n"
        "  return res.json();\n}\n",
        "ssrfSafeFetch",
        "fetch",
        "a check of a value: `const res = await ssrfSafeFetch(url);`",
    ),
    (
        "src/list.js",
        "function row(item) {\n  return '<li>' + htmlEncode(item.title) + '</li>';\n}\n",
        "htmlEncode(item.title)",
        "item.title",
        "the cleaning of a value: `return '<li>' + htmlEncode(item.title) + '</li>';`",
    ),
    (
        "src/save.ts",
        "export function save(body) {\n  Object.assign(row, stripProtectedFields(body));\n"
        "  return repo.save(row);\n}\n",
        "stripProtectedFields(body)",
        "body",
        "the cleaning of a value",
    ),
    (
        "src/page.tsx",
        "export const Note = ({ html }) => (\n  <p\n    dangerouslySetInnerHTML={{ __html: "
        "DOMPurify.sanitize(html) }}\n  />\n);\n",
        "DOMPurify.sanitize(html)",
        "html",
        "the cleaning of a value",
    ),
    (
        "src/mail.ts",
        "const body = `\n  <h1>${escapeHtml(title)}</h1>\n`;\n",
        "escapeHtml(title)",
        "title",
        "the cleaning of a value: `<h1>${escapeHtml(title)}</h1>`",
    ),
    (
        "app/views.py",
        "@login_required\n@require_http_methods(['POST'])\ndef remove(request, pk):\n"
        "    Order.objects.filter(pk=pk).delete()\n",
        "@require_http_methods(['POST'])\n",
        "",
        "a limit on the method of a request: `@require_http_methods(['POST'])`",
    ),
    (
        "app/read.py",
        "def read(stream, size):\n    if size > MAX_SIZE:\n        raise TooLarge('too large')\n"
        "    return stream.read()\n",
        "    if size > MAX_SIZE:\n        raise TooLarge('too large')\n",
        "",
        "a check that stops with an error: `if size > MAX_SIZE:`",
    ),
    (
        "src/merge.js",
        "for (const key in source) {\n  if (key === '__proto__') continue;\n"
        "  target[key] = source[key];\n}\n",
        "  if (key === '__proto__') continue;\n",
        "",
        "a check against changed prototypes",
    ),
    (
        "src/login.ts",
        "res.cookie('session', id, {\n  httpOnly: true,\n  maxAge: DAY,\n});\n",
        "  httpOnly: true,\n",
        "",
        "a protective setting: `httpOnly: true,`",
    ),
)
# Changes of real projects that take no protection away.
HARMLESS = (
    (
        "the check has another name",
        "const user = await requireUser(request);\nreturn list(user);\n",
        "const user = await ensureSignedIn(request);\nreturn list(user);\n",
    ),
    (
        "one check before all of them",
        "router.get('/a', requireAuth, a);\nrouter.get('/b', requireAuth, b);\n",
        "router.use(requireAuth);\nrouter.get('/a', a);\nrouter.get('/b', b);\n",
    ),
    (
        "a new helper that we do not know",
        "if (!isAllowedUrl(url)) throw new Error('no');\nawait get(url);\n",
        "await checkedRequest(url);\n",
    ),
    (
        "a button that is shown to an admin",
        "const canDelete = useHasPermission('delete');\nreturn <Row canDelete={canDelete} />;\n",
        "return <Row />;\n",
    ),
    (
        "names in an import, a comment and a label",
        "import {\n  requireUser,\n  list,\n} from './auth';\n/*\n * checkAccess(user) is first\n"
        " */\nconst text = t(labels.twoFactorRequireUser);\nexport const a = list();\n",
        "import { list } from './auth';\nexport const a = list();\n",
    ),
    (
        "an error of another program is not a refusal",
        "try {\n  await send();\n} catch (e) {\n  if (e instanceof ForbiddenError) retry();\n"
        "  throw e;\n}\n",
        "try {\n  await send();\n} catch (e) {\n  throw e;\n}\n",
    ),
    (
        "a private key is not a check",
        "const key = decodePrivateKey(text);\nuse(key);\n",
        "const key = text;\nuse(key);\n",
    ),
    (
        "a pointer that moves less often is not a rate limit",
        "const move = throttle(onMove, 50);\nlisten(move);\n",
        "const move = onMove;\nlisten(move);\n",
    ),
)


class TakenAwayTests(unittest.TestCase):
    def said(self, *changes: FileChange) -> list[str]:
        ctx = DiffContext(Path("."), "", "", list(changes))
        return [finding.message for finding in protection.detect(ctx)]

    def test_holes_of_real_projects(self) -> None:
        for path, code, part, instead, message in HOLES:
            with self.subTest(path):
                self.assertIn(part, code)
                said = self.said(changed(path, code, code.replace(part, instead)))
                self.assertEqual(len(said), 1, said)
                self.assertIn(message, said[0])

    def test_putting_the_protection_in_says_nothing(self) -> None:
        for path, code, part, instead, _ in HOLES:
            with self.subTest(path):
                self.assertEqual(self.said(changed(path, code.replace(part, instead), code)), [])

    def test_harmless_changes(self) -> None:
        for why, old, new in HARMLESS:
            with self.subTest(why):
                self.assertEqual(self.said(changed("src/a.tsx", old, new)), [])

    def test_a_check_that_another_file_does_now(self) -> None:
        _, code, part, *_ = HOLES[11]
        here = changed("app/read.py", code, code.replace(part, ""))
        there = "def limit(size):\n    if size > MAX_SIZE:\n        raise TooLarge('too large')\n"
        self.assertEqual(self.said(here, changed("app/limit.py", "", there)), [])
        self.assertEqual(len(self.said(here, changed("app/limit.py", "", "LIMIT = 1\n"))), 1)

    def test_a_file_that_is_too_large_to_be_read(self) -> None:
        large = FileChange("M", "src/a.ts", added=[(1, "x")], removed=[(1, "requireUser();")])
        self.assertEqual(self.said(large), [])

    def test_what_a_name_promises(self) -> None:
        names = {
            WHO: "checkAnyPermission login_required isAdmin auth.check_token canAccess requireUser",
            VALUE: "is_safe_url validateStorePath isPrivateIp allowedHosts.includes isUnsafeKey",
            CLEANING: "sanitizeSvg _.escape htmlEncode strip_tags redactObject",
            "": "getUser mark_safe safeParse checkbox checkout isEscapeKey escapeRegExp publicUrl "
            "decodePrivateKey isUserMenuOpen validateForm get_owner_permission authOptions.mode",
        }
        for promise, text in names.items():
            for name in text.split():
                with self.subTest(name):
                    self.assertEqual(protects(name), promise)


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
