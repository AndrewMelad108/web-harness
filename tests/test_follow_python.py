"""What a visitor sends, followed through Python."""

from __future__ import annotations

from textwrap import dedent

from web_harness.detectors import follow_python

from .helpers import FollowTestCase

SOURCES = {
    "Flask": """
        @app.route("/")
        def show():
            eval(request.args["x"])  # ! code
            eval(request.args.get("x"))  # ! code
            eval(request.form["x"])  # ! code
            eval(request.values["x"])  # ! code
            eval(request.json["x"])  # ! code
            eval(request.get_json()["x"])  # ! code
            eval(request.cookies["x"])  # ! code
            eval(request.headers["x"])  # ! code
            open("up/" + request.files["x"].filename)  # ! path
        """,
    "the address of a route in Flask": """
        @app.route("/<name>/<int:number>/<path:rest>")
        def show(name, number, rest):
            eval(name)  # ! code
            eval(number)
            open("files/" + name)
            open("files/" + rest)  # ! path
        """,
    "Django": """
        def show(request):
            eval(request.GET["x"])  # ! code
            eval(request.POST.get("x", ""))  # ! code
            eval(request.body)  # ! code
            eval(request.META["HTTP_X"])  # ! code
        """,
    "a view of Django": """
        class Show(View):
            def get(self, request, *args, **kwargs):
                eval(self.request.GET["x"])  # ! code
                eval(self.kwargs["name"])  # ! code
                eval(self.kwargs["pk"])
        """,
    "a form of Django": """
        def show(request):
            form = NameForm(request.POST)
            if form.is_valid():
                eval(form.cleaned_data["x"])  # ! code
        """,
    "Django REST framework": """
        class Items(ViewSet):
            def create(self, request):
                eval(request.data["x"])  # ! code
                eval(request.query_params["x"])  # ! code
        """,
    "FastAPI": """
        @router.get("/items/{name}/{rest:path}")
        async def show(name: str, rest: str, q: str | None = None, n: int = 1, db=Depends(db)):
            eval(name)  # ! code
            eval(q)  # ! code
            eval(n)
            open("files/" + name)
            open("files/" + rest)  # ! path
        """,
    "an address for FastAPI": """
        @router.post("/preview")
        async def preview(url: str, host: str):
            async with httpx.AsyncClient() as client:
                await client.get(url)  # ! address
                requests.get(f"https://{host}/logo.png")  # ! address
        """,
    "a file for FastAPI": """
        @router.post("/")
        async def add(file: UploadFile):
            with open(f"up/{file.filename}", "wb") as out:  # ! path
                out.write(await file.read())
        """,
    "aiohttp": """
        async def show(request):
            eval(request.query["x"])  # ! code
            eval(request.match_info["x"])  # ! code
            eval((await request.json())["x"])  # ! code
        """,
    "Tornado": """
        class Show(RequestHandler):
            def get(self):
                eval(self.get_argument("x"))  # ! code
                self.redirect(self.get_query_argument("next"))  # ! redirect
        """,
    "AWS Lambda": """
        def handler(event, context):
            eval(event["queryStringParameters"]["x"])  # ! code
        """,
    "graphene": """
        class Query(ObjectType):
            def resolve_item(self, info, name, item_id):
                eval(name)  # ! code
                eval(item_id)
        """,
    "strawberry": """
        @strawberry.type
        class Query:
            @strawberry.field
            def item(self, name: str, number: int) -> str:
                eval(name)  # ! code
                eval(number)
        """,
}


class PythonTestCase(FollowTestCase):
    follow = follow_python

    def follows(self, text: str, path: str = "", files: dict[str, str] | None = None) -> None:
        super().follows(dedent(text), path, {k: dedent(v) for k, v in (files or {}).items()})

    def in_view(self, lines: str, before: str = "") -> None:
        """Follows these lines in a view where `x` and `y` come from the visitor."""
        text = (
            f"{dedent(before)}\ndef show(request):\n    x, y = request.GET['x'], request.GET['y']\n"
        )
        self.follows(text + "".join(f"    {line}\n" for line in dedent(lines).split("\n")))


class SourceTests(PythonTestCase):
    def test_every_framework(self) -> None:
        for name, text in SOURCES.items():
            with self.subTest(name):
                self.follows(text)

    def test_what_a_visitor_can_only_send_for_oneself(self) -> None:
        self.follows("""
            def show(request):
                redirect(request.META["HTTP_REFERER"])
                redirect(request.get_full_path())
                os.system("log " + request.headers["User-Agent"])  # ! shell
            """)


class HarmTests(PythonTestCase):
    def test_queries(self) -> None:
        self.in_view("""
            cursor.execute(f"SELECT * FROM users WHERE name = '{x}'")  # ! sql
            cursor.execute("SELECT * FROM users WHERE name = '%s'" % x)  # ! sql
            cursor.execute("SELECT * FROM users WHERE name = '{}'".format(x))  # ! sql
            cursor.execute("SELECT * FROM users WHERE name = '" + x + "'")  # ! sql
            cursor.execute("SELECT * FROM users WHERE name = %s", [x])
            cursor.execute("SELECT * FROM users WHERE name = :x", {"x": x})
            cursor.execute(x)  # ! sql
            User.objects.raw("SELECT * FROM users WHERE name = '%s'" % x)  # ! sql
            session.execute(text(f"SELECT * FROM users ORDER BY {x}"))  # ! sql
            User.objects.filter(name=x)
            """)

    def test_a_query_in_steps(self) -> None:
        self.in_view("""
            query = "SELECT * FROM users WHERE 1 = 1"
            if x:
                query += f" AND name = '{x}'"
            cursor.execute(query)  # ! sql
            conditions = [f"email LIKE '%{y}%'"]
            cursor.execute("SELECT * FROM users WHERE " + " AND ".join(conditions))  # ! sql
            """)

    def test_a_value_in_the_text_of_a_query(self) -> None:
        # Nobody can see from here where these come from, but a query is no place for them.
        self.follows("""
            def find(name, ids, table, limit, user: User):
                cursor.execute(f"SELECT * FROM users WHERE name = '{name}'")  # ! value
                cursor.execute("DELETE FROM users WHERE name = '%s'" % name)  # ! value
                cursor.execute("SELECT * FROM users WHERE id = {}".format(user.key))  # ! value
                cursor.execute(f"SELECT * FROM {table} WHERE name = %s LIMIT {limit}", (name,))
                marks = ",".join(["%s"] * len(ids))
                cursor.execute(f"SELECT * FROM users WHERE id IN ({marks})", ids)
                cursor.execute(f"SELECT * FROM users WHERE state = {State.OPEN}")
                cursor.execute(f"SELECT * FROM users WHERE name = {quote_literal(name)}")
                cursor.execute(f"SET search_path = {table}")
                logger.info(f"SELECT * FROM users WHERE name = '{name}'")
            """)

    def test_a_value_that_the_code_looked_at(self) -> None:
        self.follows("""
            def find(name, order: Literal["asc", "desc"], number: int):
                if not is_valid(name):
                    raise ValueError
                cursor.execute(f"SELECT * FROM users WHERE name = '{name}'")
                cursor.execute(f"SELECT * FROM users WHERE a = '{order}' AND n = {number}")
                now = self.now_sql()
                cursor.execute(f"UPDATE users SET seen = {now} WHERE a = %s", (1,))
            def other(name):
                cursor.execute(f"SELECT * FROM users WHERE name = '{name}'")  # ! value
            def more(row):
                if "://" in row["address"]:
                    return
                cursor.execute(f"SELECT * FROM users WHERE a = '{row['address']}'")
                cursor.execute(f"SELECT * FROM users WHERE a = '{row['name']}'")  # ! value
            """)

    def test_shells(self) -> None:
        self.in_view("""
            os.system("convert " + x)  # ! shell
            os.popen(f"convert {x}")  # ! shell
            subprocess.run("convert " + x, shell=True)  # ! shell
            subprocess.run(["sh", "-c", "convert " + x])  # ! shell
            subprocess.run(["convert", x])
            subprocess.run("convert " + shlex.quote(x), shell=True)
            """)

    def test_a_function_with_another_name_here(self) -> None:
        self.in_view(
            """
            system("convert " + x)  # ! shell
            run("convert " + x, shell=True)  # ! shell
            run(["convert", x])
            output("convert " + x, shell=True)  # ! shell
            sub.run("convert " + x, shell=True)  # ! shell
            loads(x)  # ! code
            pk.loads(x)  # ! code
            load(x)  # ! code
            get(x)  # ! address
            web.get(x)  # ! address
            wipe(x)  # ! path
            wipe(only_name(x))
            page(x)  # ! template
            go(x)  # ! redirect
            compile(x)  # ! pattern
            safe(x)  # ! html
            safe(html(x))
            safe(html(user.name))
            system("convert " + q(x))
            """,
            """
            from os import system
            from subprocess import run, check_output as output
            import subprocess as sub
            from pickle import loads
            import pickle as pk
            from yaml import load
            from requests import get
            import requests as web
            from shutil import rmtree as wipe
            from flask import render_template_string as page, redirect as go
            from re import compile
            from django.utils.html import escape as html
            from django.utils.safestring import mark_safe as safe
            from werkzeug.utils import secure_filename as only_name
            from shlex import quote as q
            """,
        )

    def test_code(self) -> None:
        self.in_view("""
            eval(x)  # ! code
            exec(x)  # ! code
            pickle.loads(base64.b64decode(x))  # ! code
            yaml.load(x)  # ! code
            yaml.load(x, Loader=yaml.SafeLoader)
            yaml.safe_load(x)
            json.loads(x)
            importlib.import_module(x)  # ! code
            """)

    def test_templates(self) -> None:
        self.in_view("""
            render_template_string(x)  # ! template
            render_template_string("<p>{{ x }}</p>", x=x)
            Template("Hello " + x)  # ! template
            env.from_string(x)  # ! template
            """)

    def test_files(self) -> None:
        self.in_view("""
            open("files/" + x)  # ! path
            open(os.path.join("files", x))  # ! path
            open("files/" + secure_filename(x))
            open("files/" + os.path.basename(x))
            os.remove(x)  # ! path
            shutil.rmtree(f"files/{x}")  # ! path
            Path("files", x).read_text()  # ! path
            (Path("files") / x).unlink()  # ! path
            target = Path("files") / x
            target.write_text("a")  # ! path
            send_file("files/" + x)  # ! path
            request.FILES["x"].save("files/" + x)  # ! path
            """)

    def test_addresses(self) -> None:
        self.in_view(
            """
            requests.get(x)  # ! address
            requests.get(f"https://{x}/users")  # ! address
            requests.get(f"https://api.example.com/{x}")
            requests.get("https://api.example.com", params={"x": x})
            requests.request("GET", x)  # ! address
            httpx.post(url=x)  # ! address
            urlopen(x)  # ! address
            cache.get(x)
            """,
            before="from urllib.request import urlopen",
        )

    def test_redirects(self) -> None:
        self.in_view("""
            redirect(x)  # ! redirect
            HttpResponseRedirect(x)  # ! redirect
            redirect("/users/" + x)
            redirect(f"{x}?a=1")  # ! redirect
            redirect("home", name=x)
            """)

    def test_html(self) -> None:
        self.in_view("""
            HttpResponse("<h1>" + x + "</h1>")  # ! html
            HttpResponse(x, content_type="text/plain")
            HttpResponse(escape(x))
            mark_safe(f"<b>{x}</b>")  # ! html
            """)

    def test_html_that_nobody_cleaned(self) -> None:
        # Nobody can see from here who wrote it.
        self.follows("""
            def show(user, text, attrs, number):
                mark_safe(user.bio)  # ! markup
                mark_safe(f"<b>{user.name}</b>")  # ! markup
                mark_safe("<b>%s</b>" % user.name)  # ! markup
                mark_safe("<b>{}</b>".format(user.name))  # ! markup
                mark_safe(text.replace("a", "b"))  # ! markup
                Markup(user.bio)  # ! markup
                mark_safe("<b>Hello</b>")
                mark_safe(_("<b>Hello</b>"))
                mark_safe(gettext("<b>Hello</b>") + ICONS["star"])
                mark_safe("<b>%d</b>" % number)
                mark_safe("<b>%s</b>" % escape(user.name))
                mark_safe("<b>{}</b>".format(conditional_escape(user.name)))
                mark_safe(f"<a href='{user.get_absolute_url()}'>")
                mark_safe(f"<input{flatatt(attrs)}>")
                mark_safe(text.replace("&", "&amp;").replace("<", "&lt;"))
                mark_safe("var user = %s" % json.dumps(user.data))  # ! markup
                mark_safe(render_to_string("a.html", {"user": user}))
                clean = sanitize_html(user.bio)
                mark_safe(clean)
                HttpResponse(user.bio)
            """)

    def test_the_page_of_a_route_in_flask(self) -> None:
        self.follows("""
            @app.route("/<name>")
            def show(name):
                if name == "a":
                    return "<h1>a</h1>"
                return f"<h1>{name}</h1>"  # ! html
            @router.get("/{name}")
            def item(name: str):
                return f"<h1>{name}</h1>"
            """)

    def test_operators_of_mongo(self) -> None:
        self.follows("""
            from pymongo import MongoClient
            @app.route("/")
            def show():
                users.find_one({"name": request.json["x"]})  # ! operator
                users.find_one({"name": str(request.json["x"])})
                users.find_one({"name": request.args["x"]})
            """)

    def test_patterns(self) -> None:
        self.in_view("""
            re.compile(x)  # ! pattern
            re.search(x, "a")  # ! pattern
            re.search(re.escape(x), "a")
            re.search("a", x)
            """)


class CheckedTests(PythonTestCase):
    """What the code cleans or looks at first is no hole any more."""

    def test_a_fixed_list(self) -> None:
        self.in_view("""
            if x not in ALLOWED:
                raise Http404
            eval(x)
            eval(y)  # ! code
            """)
        self.in_view("eval(x if x in ALLOWED else 'a')")
        self.in_view("eval(ALLOWED[x])")
        self.in_view("assert x in ALLOWED\neval(x)")

    def test_to_ask_whether_there_is_one_is_no_check(self) -> None:
        self.in_view("""
            if not x or len(x) > 10 or not isinstance(x, str) or x is None:
                return
            if "x" in request.GET and "x" in x:
                eval(x)  # ! code
            """)

    def test_a_text_that_must_not_be_in_it(self) -> None:
        self.in_view("if '..' in x:\n    raise Http404\nopen(x)")

    def test_a_check_with_a_name(self) -> None:
        self.in_view("if not is_allowed(x):\n    return\neval(x)")
        self.in_view("validate_name(x)\neval(x)")
        self.in_view("if os.path.exists(x):\n    open(x)  # ! path")
        self.in_view("if url_has_allowed_host_and_scheme(x, None):\n    redirect(x)")
        self.in_view("if Page.objects.filter(path=x).exists():\n    redirect(x)")

    def test_an_address_of_this_site(self) -> None:
        self.in_view("if not x.startswith('/users'):\n    return\nredirect(x)")
        self.in_view("if not x.startswith('/'):\n    return\nredirect(x)  # ! redirect")
        self.in_view("if not is_url(x):\n    return\nrequests.get(x)  # ! address")
        self.in_view("if urlparse(x).netloc != HOST:\n    return\nrequests.get(x)")

    def test_a_text_of_the_code_in_one_of_the_ways(self) -> None:
        self.in_view("""
            if x == "name":
                cursor.execute(f"SELECT * FROM users ORDER BY {x}")
            else:
                cursor.execute(f"SELECT * FROM users ORDER BY {x}")  # ! sql
            """)
        self.in_view("""
            if x != "name" and x != "id":
                return
            cursor.execute(f"SELECT * FROM users ORDER BY {x}")
            """)
        self.in_view("""
            match x:
                case "name":
                    cursor.execute(f"SELECT * FROM users ORDER BY {x}")
            """)

    def test_what_the_code_puts_in_its_place(self) -> None:
        self.in_view("""
            if not x.startswith("/users"):
                x = "/"
            redirect(x)
            y = "a"
            eval(y)
            """)

    def test_a_value_with_a_name_inside_a_condition(self) -> None:
        self.in_view("""
            if (name := request.GET.get("name")) is not None:
                eval(name)  # ! code
            while (part := request.GET.get("part")):
                eval(part)  # ! code
            if (now := cls.sql_of_now()) is not None:
                cursor.execute(f"UPDATE t SET seen = {now} WHERE id = %s", [x])
            """)

    def test_what_a_pattern_takes_away(self) -> None:
        self.in_view(
            """
            cursor.execute("SELECT * FROM t WHERE a = '%s'" % re.sub("[^a-z]", "", x))
            cursor.execute("SELECT * FROM t WHERE a = '%s'" % SIGNS.sub("", x))
            cursor.execute("SELECT * FROM t WHERE a = '%s'" % x.replace("'", "''"))
            cursor.execute("SELECT * FROM t WHERE a = '%s'" % name.replace("'", "''"))
            sql = "SELECT * FROM t WHERE a = '%s' AND b = '%s'" % (name.replace("'", "''"), b)
            cursor.execute(sql)  # ! value
            cursor.execute("SELECT * FROM t WHERE a = '%s'" % re.sub("[^a-z]", "", name))
            cursor.execute("SELECT * FROM t WHERE a = '%s'" % re.sub(" +", " ", x))  # ! sql
            cursor.execute("SELECT * FROM t WHERE a = '%s'" % name.replace(" ", ""))  # ! value
            open("files/" + x.replace("/", ""))
            open("files/" + x.replace(" ", ""))  # ! path
            mark_safe(name.replace("'", "’"))  # ! markup
            mark_safe(f"<b>{order.get_status_display()}</b>{__docs__}")
            """,
            before='SIGNS = re.compile("[^a-z]+")',
        )

    def test_a_list_that_is_filled_later(self) -> None:
        self.in_view("""
            parts, values, rows, cards = [], [], [], []
            if x:
                parts.append(f"name LIKE '%{x}%'")
            cursor.execute("SELECT * FROM t WHERE " + " AND ".join(parts))  # ! sql
            where = ["seen = 1"]
            where.append("name = %s")
            values.append(x)
            cursor.execute(f"SELECT * FROM t WHERE {' AND '.join(where)}", values)
            where.append("name = '" + name + "'")
            cursor.execute(f"SELECT * FROM t WHERE {' AND '.join(where)}")  # ! value
            for user in users:
                rows.append(f"<li>{escape(user.name)}</li>")
                cards.append(f"<li>{user.name}</li>")
            mark_safe("".join(rows))
            mark_safe("".join(cards))  # ! markup
            command = ["convert"]
            command.append(x)
            subprocess.run(command)
            os.system(" ".join(command))  # ! shell
            """)

    def test_a_text_that_is_empty_first(self) -> None:
        self.in_view("""
            page, cards = "", ""
            for user in users:
                page += f'<li id="{user.pk}">{escape(user.name)}</li>'
                cards += f"<li>{user.name}</li>"
            mark_safe(page)
            mark_safe(cards)  # ! markup
            """)

    def test_what_is_put_into_a_text(self) -> None:
        self.in_view("""
            page = PAGE.replace("{name}", x)
            HttpResponse(f"<b>{page}</b>")  # ! html
            cursor.execute("SELECT * FROM t WHERE a = '$a'".replace("$a", x))  # ! sql
            HttpResponse("<b>$a</b>".replace("$a", escape(x)))
            """)

    def test_a_number(self) -> None:
        self.in_view("""
            os.system("head -n " + str(int(x)))
            os.system("head -n %d" % x)
            os.system(f"head -n {x:d}")
            os.system(f"head -n {len(x)}")
            os.system(f"head -n {x}")  # ! shell
            """)

    def test_a_check_counts_for_every_reading(self) -> None:
        self.follows("""
            def show(request):
                if request.GET["x"] not in NAMES:
                    return
                eval(request.GET["x"])
            def other(request):
                eval(request.GET["x"])  # ! code
            """)

    def test_the_keys_of_a_dict_are_not_mixed_up(self) -> None:
        self.in_view("""
            item = {"name": x, "count": 1}
            eval(item["name"])  # ! code
            eval(item["count"])
            eval(item.get("count"))
            """)

    def test_lists(self) -> None:
        self.in_view("""
            for name in request.GET.getlist("x"):
                eval(name)  # ! code
            names = [name for name in request.GET.getlist("y") if name in NAMES]
            eval(names[0])
            """)


class FunctionTests(PythonTestCase):
    """Into the functions of the project, and back."""

    def test_of_the_same_file(self) -> None:
        self.follows("""
            def run(code):
                return eval(code)
            def twice(code):
                return code + code
            def show(request):
                run(request.GET["x"])  # ! code
                run("a")
                run(code=request.GET["x"])  # ! code
                eval(twice(request.GET["x"]))  # ! code
            """)

    def test_that_check_what_they_get(self) -> None:
        self.follows("""
            def run(code):
                if code not in NAMES:
                    raise ValueError
                return eval(code)
            def show(request):
                run(request.GET["x"])
            """)

    def test_of_a_class(self) -> None:
        self.follows("""
            class Users:
                def find(self, name):
                    return self.run(f"SELECT * FROM users WHERE name = '{name}'")  # ! value
                def run(self, text):
                    return self.db.execute(text)
            def show(request):
                Users().find(request.GET["x"])  # ! sql
                users = Users()
                users.find(request.GET["x"])  # ! sql
            """)

    def test_that_call_themselves(self) -> None:
        self.follows("""
            def run(code, n):
                return run(code, n - 1) if n else eval(code)
            def show(request):
                run(request.GET["x"], 3)  # ! code
            """)

    def test_of_another_file(self) -> None:
        self.follows(
            """
            from .services.users import UserService, find
            from app import helpers
            import app.helpers as h
            from core.tools import run_it
            def show(request):
                find(request.GET["x"])  # ! sql
                find("a")
                UserService(db).search(request.GET["x"])  # ! sql
                helpers.run(request.GET["x"])  # ! shell
                h.run("ls " + request.GET["x"])  # ! shell
                run_it(request.GET["x"])  # ! code
            """,
            "app/views.py",
            {
                "app/helpers.py": """
                import os
                def run(command):
                    return os.popen(command).read()
                """,
                "app/services/users.py": """
                def find(name):
                    query = "SELECT * FROM users WHERE name = '%s'" % name
                    return db.execute(query)
                class UserService:
                    def search(self, text):
                        return db.execute(f"SELECT * FROM users WHERE name LIKE '%{text}%'")
                """,
                "src/core/tools/__init__.py": "def run_it(code):\n    eval(code)\n",
            },
        )

    def test_code_that_can_not_be_read(self) -> None:
        for text in ("def show(:\n", "print 'a'\n", "\0", ""):
            with self.subTest(text):
                self.assertEqual(set(), follow_python.holes(text))

    def test_code_that_is_deep(self) -> None:
        # The rest of such a file is followed all the same. Python 3.11 reads no more than 3000.
        deep = "query = " + " + ".join(["'a'"] * 2000)
        self.follows(f"{deep}\ndef show(request):\n    eval(request.GET['x'])  # ! code\n")
