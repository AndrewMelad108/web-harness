"""Detectors that read how code asks, waits and answers."""

from __future__ import annotations

import unittest

from web_harness.detectors import by_hand, endpoints, failures, waiting
from web_harness.detectors.base import DiffContext, FileChange, Finding, Severity
from web_harness.generated import says_generated
from web_harness.guard.policy import Policy, Verdict

from .helpers import TempHomeTestCase, make_repo


class ChangeTestCase(TempHomeTestCase):
    detector = failures

    def found(self, path: str, text: str, **others: str) -> list[Finding]:
        """What the detector says about a file that the change adds."""
        added = list(enumerate(text.splitlines(), 1))
        changes = [FileChange("A", path, added=added, new_text=text)]
        for name, other in others.items():
            name = name.replace("__", ".")
            changes.append(FileChange("A", name, new_text=other))
        ctx = DiffContext(self.tmp, "", "", changes)
        return self.detector.detect(ctx)

    def check(self, path: str, caught: tuple[str, ...], fine: tuple[str, ...]) -> None:
        for text in caught:
            with self.subTest(text):
                self.assertEqual(len(self.found(path, text)), 1)
        for text in fine:
            with self.subTest(text):
                self.assertEqual(self.found(path, text), [])


class HiddenFailureTests(ChangeTestCase):
    def test_a_request_that_fails_as_an_empty_answer(self) -> None:
        self.check(
            "src/orders.ts",
            (
                "const a = await fetch('/api/orders').then((r) => r.json()).catch(() => []);",
                "const a = await Promise.all([\n  getCourses().catch(() => []),\n]);",
                "api.get('/orders').catch((e) => ({}));",
                "api.get('/orders')\n  .catch(() => ({ data: [], total: 0 }));",
                "try {\n  const { data } = await axios.get(url);\n  return data;\n} catch {\n"
                "  return [];\n}",
                "try {\n  return await orderService.list();\n} catch (error) {\n"
                "  console.error('no orders', error);\n  return null;\n}",
            ),
            (
                "const body = await res.json().catch(() => ({}));",
                "const x = await fetch('/api').catch((e) => { throw new ApiError(e); });",
                "try {\n  return JSON.parse(text);\n} catch {\n  return {};\n}",
                "try {\n  return new URL(text);\n} catch {\n  return null;\n}",
                "try {\n  await api.post('/orders', x);\n  return true;\n} catch (e) {\n"
                "  return false;\n}",
                "try {\n  data = await api.get('/a');\n} catch (e) {\n  setError(e);\n"
                "  return [];\n}",
            ),
        )

    def test_python(self) -> None:
        self.check(
            "shop/orders.py",
            (
                "def a():\n    try:\n        return requests.get(url).json()\n"
                "    except Exception:\n        return []\n",
                "def a():\n    try:\n        return list(Order.objects.all())\n"
                "    except Exception as e:\n        logger.error(e)\n        return None\n",
                "async def a():\n    try:\n        return await client.get(url)\n"
                "    except httpx.HTTPError:\n        return {}\n",
            ),
            (
                "def a():\n    try:\n        return Order.objects.get(pk=1)\n"
                "    except Order.DoesNotExist:\n        return None\n",
                "def a():\n    try:\n        return int(text)\n    except Exception:\n"
                "        return None\n",
                "def a():\n    try:\n        return requests.get(url)\n"
                "    except Exception as e:\n        raise OrderError from e\n",
            ),
        )

    def test_only_what_the_change_wrote(self) -> None:
        text = "try {\n  return await api.get('/a');\n} catch {\n  return [];\n}\nlet b = 1;\n"
        change = FileChange("M", "a.ts", added=[(6, "let b = 1;")], new_text=text)
        self.assertEqual(failures.detect(DiffContext(self.tmp, "", "", [change])), [])


class WaitingTests(ChangeTestCase):
    detector = waiting

    def test_callbacks_that_nobody_waits_for(self) -> None:
        self.check(
            "src/a.ts",
            (
                "list.forEach(async (x) => { await save(x); });",
                "const ok = list.filter(async (x) => await allowed(x));",
                "return new Promise<void>(async (resolve) => { resolve(); });",
            ),
            (
                "await Promise.all(list.map(async (x) => save(x)));",
                "list.forEach((x) => save(x));",
                "for (const x of list) await save(x);",
                "// list.forEach(async (x) => {})",
                "return new Promise(async (done, fail) => {\n  try {\n    done(await a());\n  } "
                "catch (e) {\n    fail(e);\n  }\n});",
            ),
        )

    def test_listeners_that_outlive_their_component(self) -> None:
        self.check(
            "src/Menu.tsx",
            (
                "useEffect(() => {\n  window.addEventListener('resize', update);\n}, []);",
                "useEffect(() => {\n  setInterval(load, 1000);\n}, []);",
                "useEffect(() => {\n  const s = new WebSocket(url);\n}, []);",
            ),
            (
                "useEffect(() => {\n  window.addEventListener('resize', update);\n"
                "  return () => window.removeEventListener('resize', update);\n}, []);",
                "useEffect(() => {\n  addEventListener('load', f, { once: true });\n}, []);",
                "const [interval, setInterval] = useState('day');\n"
                "useEffect(() => {\n  setInterval('week');\n}, []);",
                "useEffect(() => {\n  addEventListener('x', f, { signal });\n}, []);",
                "useEffect(() => {\n  image.addEventListener('load', f);\n}, []);",
                "window.addEventListener('resize', update);",
            ),
        )
        [found] = self.found("src/Menu.vue", "document.addEventListener('keydown', close);")
        self.assertIn("`keydown` listener", found.message)


class EndpointTests(ChangeTestCase):
    detector = endpoints

    def test_the_owner_and_the_whole_body(self) -> None:
        self.check(
            "src/app/api/orders/route.ts",
            (
                "const userId = req.body.userId;",
                "const { userId, total } = await req.json();",
                "const body = await request.json();\nconst { ownerId } = body;",
                "await prisma.user.update({ where: { id }, data: req.body });",
                "const body = await req.json();\nawait prisma.user.create({ data: body });",
                "await User.findByIdAndUpdate(id, { ...req.body });",
                "const u = new User(req.body);",
                "return res.status(500).json({ error: err.stack });",
                "return NextResponse.json({ error }, { status: 500 });",
                "res.status(500).send(err);",
                "try { a(); } catch (error) {\n  res.status(code).json({ error });\n}",
                "app.setErrorHandler((error, req, reply) => {\n  reply.send(error);\n});",
                "await User.create(req.body);",
                "Object.assign(user, req.body);",
                "await Order.update(id, req.body);",
            ),
            (
                "const { userId } = await req.json();\nif (userId !== session.user.id) stop();",
                "const { userId } = req.body;\nawait assertCanEdit(session, userId);",
                "const { name } = await req.json();",
                "const body = Schema.parse(await req.json());\nprisma.user.create({ data: body });",
                "await prisma.user.update({ where: { id }, data: { name: req.body.name } });",
                "return NextResponse.json({ error: 'Not found' }, { status: 404 });",
                "return NextResponse.json({ error: error.message }, { status: 400 });",
                "const { error } = limit(req);\nreturn res.status(400).json({ error });",
                "data.pagination = pagination.create(page, count, req.query);",
                "await User.create(Schema.parse(req.body));",
                "const user = await api.users.create(req, req.body);",
                "const own = createHmac('sha256', key)\n  .update(req.body)\n  .digest('hex');",
            ),
        )
        self.assertEqual(self.found("src/Form.tsx", "const { userId } = req.body;"), [])

    def test_python(self) -> None:
        self.check(
            "shop/views.py",
            (
                "user_id = request.data.get('user_id')",
                "owner = request.POST['owner']",
                "Order.objects.create(**request.data)",
                "for key, value in request.data.items():",
                "return JsonResponse({'error': traceback.format_exc()})",
            ),
            (
                "user_id = request.data.get('user_id')\nif user_id != request.user.id:\n    no()",
                "user = request.user",
                "Order.objects.create(**serializer.validated_data)",
                "logger.error(traceback.format_exc())",
            ),
        )

    def test_webhooks(self) -> None:
        handler = "export async function POST(req: Request) {\n  await save(await req.json());\n}"
        [found] = self.found("src/app/api/webhooks/stripe/route.ts", handler)
        self.assertIn("who sent it", found.message)
        checked = handler.replace(
            "await save", "stripe.webhooks.constructEvent(a, b, c);\n  await save"
        )
        self.assertEqual(self.found("src/app/api/webhooks/stripe/route.ts", checked), [])
        self.assertEqual(self.found("src/app/api/orders/route.ts", handler), [])
        page = "export default async function handler(req, res) {\n  emit(req.body);\n}"
        self.assertEqual(len(self.found("src/pages/api/webhook.ts", page)), 1)
        # Where a user keeps the own webhooks, where they are sent, and their texts.
        own = page.replace("emit(", "const session = await getSession(req);\n  emit(")
        self.assertEqual(self.found("src/pages/api/webhook.ts", own), [])
        self.assertEqual(self.found("src/pages/settings/webhooks.tsx", page), [])
        self.assertEqual(self.found("server/webhook.js", "got.post(url, { json: body });"), [])
        texts = "const webhooks = { payload: 'Payload' };\nexport default webhooks;"
        self.assertEqual(self.found("src/locales/en/webhooks.ts", texts), [])
        self.assertEqual(
            len(self.found("pay/views.py", "def stripe_webhook(request):\n    save(request.body)")),
            1,
        )

    def test_a_login_without_a_limit_is_a_hint(self) -> None:
        text = "router.post('/login', async (req, res) => {});"
        [found] = self.found("server/routes/auth.ts", text)
        self.assertEqual(found.severity, Severity.INFO)
        limited = {"package__json": '{"dependencies": {"express-rate-limit": "7"}}'}
        self.assertEqual(self.found("server/routes/auth.ts", text, **limited), [])


class GeneratedFileTests(TempHomeTestCase):
    MADE = (
        "// @generated by protoc-gen-es v1\nexport {};\n",
        "/* eslint-disable */\n/**\n * This file was automatically generated.\n */\nlet a;\n",
        "# Code generated by sqlc. DO NOT EDIT.\nimport a\n",
        "<!-- AUTO-GENERATED FILE -->\n<p>\n",
    )
    WRITTEN = (
        "# Generated by Django 5.1 on 2026-01-01\nfrom django.db import migrations\n",
        "// Builds the generated types.\nexport {};\n",
        "export const text = 'DO NOT EDIT';\n",
        "import a\n" * 5 + "# do not edit this list\n",
        "",
    )

    def test_the_first_lines_tell(self) -> None:
        for text in self.MADE:
            self.assertTrue(says_generated(text), text)
        for text in self.WRITTEN:
            self.assertFalse(says_generated(text), text)

    def test_an_edit_asks_and_is_shown(self) -> None:
        root = make_repo(self.tmp / "app")
        (root / "types.ts").write_text(self.MADE[0], encoding="utf-8")
        (root / "a.ts").write_text(self.WRITTEN[1], encoding="utf-8")
        policy = Policy(root, role="implementer")
        self.assertEqual(policy.check_edit("types.ts").verdict, Verdict.ASK)
        self.assertEqual(policy.check_edit("a.ts").verdict, Verdict.ALLOW)
        self.assertEqual(policy.check_edit("new.ts").verdict, Verdict.ALLOW)
        change = FileChange("M", "types.ts", added=[(3, "x")], old_text=self.MADE[0], new_text="")
        [found] = by_hand.detect(DiffContext(root, "", "", [change]))
        self.assertEqual(found.line, 3)


if __name__ == "__main__":
    unittest.main()
