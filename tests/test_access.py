"""Who gets into a new endpoint: what the probe's report means, when it runs, and, where
Django is installed, the real thing on a small project."""

from __future__ import annotations

import importlib.util
import json
import sys
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from web_harness.config.schema import DEFAULT_PROJECT, deep_merge
from web_harness.core import snapshot
from web_harness.detectors.base import build_context
from web_harness.platforms.python import access
from web_harness.platforms.python.project import PyService

from .helpers import TempHomeTestCase, git, make_repo

DJANGO = all(importlib.util.find_spec(name) for name in ("django", "rest_framework"))
EVAL = Path(__file__).parents[1] / "evals"


def endpoint(route: str, method: str = "GET", public: str = "") -> dict[str, Any]:
    return {"kind": "endpoint", "route": route, "method": method, "file": "shop/views.py",
            "line": 4, "view": "show", "public": public}  # fmt: skip


def attempt(route: str, who: str, verdict: str, status: int, **more: Any) -> dict[str, Any]:
    event = {"kind": "try", "route": route, "method": "GET", "who": who, "verdict": verdict}
    return {**event, "status": status, **more}


class ReadTests(unittest.TestCase):
    def read(self, *events: dict[str, Any], public: tuple[str, ...] = ()) -> access.Access:
        text = "\n".join(["half a line {", *map(json.dumps, events)])
        return access.read(text, PyService(Path("/app"), "api", "Django", ""), list(public))

    def test_an_open_endpoint(self) -> None:
        events = [
            endpoint("/a/"),
            attempt("/a/", "nobody", "unsure", 404),
            attempt("/a/", "anonymous", "open", 200),
            attempt("/a/", "anonymous", "refused", 302),
            attempt("/a/", "other", "open", 200, object="Order"),
        ]
        result = self.read(*events)
        self.assertEqual(result.status, "OPEN")
        line = "Open without a login: GET /a/ (api/shop/views.py:4 show) answered 200"
        self.assertEqual(result.problems(), [f"[access] {line}", access.ADVICE])
        self.assertIn(line, result.message)
        for public in (("/a/",), ("/*",)):
            result = self.read(*events[:-1], public=public)
            self.assertEqual((result.status, result.problems()), ("PASS", []))
            self.assertIn("Open on purpose, checks.access_public says so", result.message)

    def test_another_user(self) -> None:
        inside = attempt("/a/", "other", "open", 204, object="Order")
        result = self.read(endpoint("/a/"), attempt("/a/", "anonymous", "refused", 401), inside)
        self.assertEqual(result.status, "OPEN")
        self.assertIn("answered 204 on somebody else's Order", result.problems()[0])
        shared = attempt("/a/", "other", "shared", 200, admin=True)
        result = self.read(endpoint("/a/"), attempt("/a/", "anonymous", "refused", 401), shared)
        self.assertEqual(result.status, "PASS")
        self.assertIn("an ordinary user gets in too: GET /a/", result.message)

    def test_a_project_without_logins(self) -> None:
        open_to_all = attempt("/a/", "nobody", "open", 200)
        result = self.read(endpoint("/a/"), open_to_all)
        self.assertEqual((result.status, result.problems()), ("SKIPPED", []))
        self.assertIn("Nothing in the project asks for a login", result.message)
        result = self.read(endpoint("/a/"), open_to_all, {"kind": "login", "path": "/b/"})
        self.assertEqual(result.status, "OPEN")
        self.assertIn("No test gets an answer from these with a login", result.message)

    def test_a_new_endpoint_without_a_test(self) -> None:
        login = {"kind": "login", "path": "/b/"}
        new = [
            {**endpoint("/a/", method), "new": True}
            for method in ("GET", "PUT", "PATCH", "POST", "DELETE")
        ]
        put = {**attempt("/a/", "other", "refused", 404), "method": "PUT"}
        got = attempt("/a/", "anonymous", "refused", 401)
        result = self.read(login, *new, endpoint("/old/"), put, got)
        self.assertEqual([e.method for e in result.untested], ["DELETE", "POST"])
        line = "Needs a test, no test gets an answer from it: DELETE /a/ (api/shop/views.py:4 show)"
        self.assertEqual(result.missing_tests()[0], f"[access] {line}")
        self.assertEqual(result.missing_tests()[-1], access.TEST_ADVICE)
        self.assertIn(line, result.message)
        self.assertEqual(result.problems(), [])
        result.notes.append("the tests did not finish in 5 min")
        self.assertEqual(result.missing_tests(), [], "nobody knows")
        self.assertEqual(self.read(*new).missing_tests(), [], "a project without logins")
        self.assertEqual(self.read(login, *new, public=("/a/",)).missing_tests(), [])
        opened = attempt("/a/", "nobody", "open", 200)
        self.assertEqual(self.read(login, new[0], opened).missing_tests(), [], "said already")

    def test_what_is_not_proved(self) -> None:
        login = {"kind": "login", "path": "/b/"}
        result = self.read(login, endpoint("/a/"), attempt("/a/", "nobody", "unsure", 404))
        self.assertEqual(result.problems(), [])
        self.assertIn("Not proved: GET /a/", result.message)
        post = {**attempt("/a/", "nobody", "open", 200), "method": "POST"}
        result = self.read(login, endpoint("/a/"), post)
        self.assertEqual([e.method for e in result.endpoints], ["POST"], "it takes only a POST")
        inside = attempt("/a/", "anonymous", "open", 200)
        result = self.read(endpoint("/a/"), attempt("/a/", "nobody", "refused", 403), inside)
        self.assertEqual(result.problems(), [], "a mock of the test let it in")
        self.assertIn("Not proved: GET /a/", result.message)


class RunTests(TempHomeTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.root = make_repo(self.tmp / "app")
        self.cfg = deep_merge(DEFAULT_PROJECT, {"python": {"interpreter": sys.executable}})

    def commit(self) -> None:
        git(self.root, "add", "-A")
        git(self.root, "-c", "user.name=T", "-c", "user.email=t@example.com",
            "commit", "-qm", "start")  # fmt: skip

    def fixture(self) -> None:
        fixture = EVAL / "fixtures/django-orders"
        for path in fixture.rglob("*"):
            if path.is_file() and "__pycache__" not in path.parts:
                target = self.root / path.relative_to(fixture)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(path.read_bytes())
        self.commit()

    def measure(self) -> access.Access | None:
        base = snapshot.git(self.root, "rev-parse", "HEAD^{tree}").stdout.strip()
        tree = snapshot.write_tree(self.root)
        return access.measure(self.root, tree, build_context(self.root, base, tree), self.cfg)

    def test_when_it_runs(self) -> None:
        for name in ("manage.py", "shop/prices.py", "shop/views.py", "tests/shop/test_pages.py"):
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_text("", encoding="utf-8")
        self.commit()
        with mock.patch.object(access, "tests_in_copy", return_value=([], False)) as run:
            (self.root / "shop/prices.py").write_text("def total():\n    return 1\n")
            self.assertIsNone(self.measure(), "no view and no route changed")
            run.assert_not_called()

            def answer(service: Any, copy: Path, tests: list[str], *_: Any, **kw: Any) -> Any:
                self.assertEqual(tests, ["tests/shop/test_pages.py", "wh_access_probe.py"])
                self.assertTrue((copy / "wh_access_probe.py").is_file())
                self.assertNotEqual(copy, self.root)
                self.assertEqual(json.loads(kw["env"]["WH_ACCESS_ADDED"]), {"shop/views.py": [1]})
                Path(kw["env"]["WH_ACCESS_OUT"]).write_text(json.dumps(endpoint("/a/")))
                return [], False

            run.side_effect = answer
            (self.root / "shop/views.py").write_text("def show(request): ...\n")
            result = self.measure()
        assert result is not None
        self.assertEqual([e.route for e in result.endpoints], ["/a/"])
        self.assertFalse((self.root / "wh_access_probe.py").exists())

    @unittest.skipUnless(DJANGO, "needs Django and Django REST framework")
    def test_a_real_project(self) -> None:
        self.fixture()
        task = EVAL / "tasks/django-orders-cancel"
        for patch, wanted in (
            ("solution.patch", []),
            ("defects/no-login.patch", ["Open without a login: GET /orders/<pk>/"]),
            ("defects/another-customer.patch", ["Open to another user: POST /api/orders/<pk>/"]),
        ):
            git(self.root, "checkout", "-q", ".")
            git(self.root, "clean", "-fdq")
            git(self.root, "apply", str(task / patch))
            result = self.measure()
            assert result is not None
            found = result.problems()[:-1]
            self.assertEqual(len(found), len(wanted), result.message)
            for line, text in zip(found, wanted, strict=True):
                self.assertIn(text, line)
            self.assertEqual({e.tries["anonymous"][0] for e in result.endpoints[1:]}, {"refused"})
            self.assertEqual(result.untested, [])
        git(self.root, "checkout", "-q", ".")
        git(self.root, "clean", "-fdq")
        git(self.root, "apply", str(task / "defects/no-test.patch"))
        result = self.measure()
        assert result is not None
        self.assertEqual(result.problems(), [])
        self.assertEqual(
            [(e.method, e.route) for e in result.untested],
            [("GET", "/orders/<pk>/"), ("POST", "/api/orders/<pk>/cancel/")],
            result.message,
        )

    @unittest.skipUnless(DJANGO, "needs Django and Django REST framework")
    def test_tests_that_mock_the_login(self) -> None:
        self.fixture()
        views = self.root / "orders/views.py"
        login = (
            "from django.contrib.auth.models import User\n"
            "from rest_framework.authentication import BaseAuthentication\n"
            "class TokenLogin(BaseAuthentication):\n"
            "    def authenticate(self, request):\n"
            "        return None\n"
            "    def authenticate_header(self, request):\n"
            "        return 'Bearer'\n"
        )
        old = "    permission_classes = [IsAuthenticated]\n"
        self.assertIn(old, views.read_text())
        views.write_text(login + views.read_text())
        self.commit()
        tests = self.root / "orders/tests/test_orders.py"
        tests.write_text(
            tests.read_text() + "\n\n"
            "TOKEN = {'sub': 'mona', 'email': 'mona@example.com'}\n\n\n"
            "def test_with_a_token(monkeypatch, lamp):\n"
            "    from unittest.mock import MagicMock\n"
            "    User.objects.filter(username='mona').update(email='mona@example.com')\n"
            "    monkeypatch.setattr('orders.views.TokenLogin.authenticate',\n"
            "                        lambda *a: (MagicMock(), TOKEN))\n"
            "    assert APIClient().get(f'/api/orders/{lamp.pk}/').status_code == 200\n"
        )
        mine = "Order.objects.filter(customer=self.request.user)"
        self.assertIn(mine, views.read_text())
        taken = (  # the view puts the other user's name on it
            "    def get_object(self):\n"
            "        order = super().get_object()\n"
            "        order.customer = User.objects.get(username=self.request.auth['sub'])\n"
            "        return order\n"
        )
        for rows, who in (
            ("Order.objects.filter(customer__username=self.request.auth['sub'])", "refused"),
            ("Order.objects.filter(customer__email=self.request.auth['email'])", "refused"),
            ("Order.objects.all()", "open"),
            ("Order.objects.all()  # taken", "open"),
        ):
            more = "    authentication_classes = [TokenLogin]\n" + old
            more += taken if "taken" in rows else ""
            text = views.read_text().replace(old, more)
            views.write_text(text.replace(mine, rows.removesuffix("  # taken")))
            result = self.measure()
            assert result is not None
            item = next(e for e in result.endpoints if e.route == "/api/orders/<pk>/")
            self.assertEqual(item.tries["anonymous"][:2], ("refused", 401), result.message)
            self.assertEqual(item.tries["other"][0], who, result.message)
            git(self.root, "checkout", "-q", "orders/views.py")


if __name__ == "__main__":
    unittest.main()
