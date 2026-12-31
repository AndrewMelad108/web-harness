# Python

Django, FastAPI and Flask services, alone or next to a frontend in the same repository.

The checks run with the project's **own** Python and its own tools, never with the ones
web-harness runs on. A tool the project has not set up does not run. Nothing is installed.

## What is detected

A service is a folder with a `pyproject.toml`, a requirements file or a `manage.py` that uses
Django, FastAPI or Flask. A repository can have several. A `requirements/` folder belongs to
the project next to it: with `requirements/base.txt` and `src/manage.py`, the service is `src`.

Its Python is `python.interpreter` if you set it, else the `.venv` or `venv` folder of the
service or of a folder above it (the one that holds the project too), else the virtual
environment that is active. Without one, the checks say so and `web-harness doctor`
shows how to fix it.

## The checks

For each service a change touches:

| Check | Tool | What counts |
|---|---|---|
| Syntax | Python itself | a changed file that does not compile |
| Lint | Ruff, else Flake8 | a problem on a line the change **added** |
| Formatting | Ruff format or Black, and isort | a new file must be formatted; an old file must stay formatted if it was. New Django migrations are left as Django wrote them |
| Types | mypy | an error on a line the change added; the others are only counted |
| Django | `manage.py check` | any error |
| Migrations | `makemigrations --check --dry-run`, when a model changed | a model change without its migration |
| Tests | pytest, else `manage.py test` | a failing test |
| [Access](../access-check.md) | new and changed Django and FastAPI endpoints, called without a login and as another user | nothing by itself: the Implementer is asked once (also for a test, when a new endpoint has none), then QA and you see it |

**Which tests run:** the test files that changed, then the ones that import a changed
module, then the ones that reach it through other modules, up to three imports away and at
most 40 files, the nearest first. When none is found, the tests in the changed file's own
folder run: Django reaches a view through its URL, not through an import. When only a requirements file or the project's settings
for its tools changed, the whole suite runs. Add arguments with `python.test_args`, for
example `["--reuse-db"]`.

The harness never runs `migrate` and never touches your development database. Tests use the
test database that your own settings create, so a database server they need must be running.
When it is not, the check is reported as an environment problem, not as a failure of the
change.

## The detectors that matter here

- **From the visitor to the harm**: a value from the request, followed through variables,
  functions and the project's own files to the place where it does harm: a query, a shell,
  `eval`, `pickle` or `yaml.load`, a template, a file, an address that the server opens, a
  redirect or the page's HTML. It knows Django, Django REST framework, FastAPI, Flask, aiohttp
  and Tornado. A value that the code checks against a list, cleans or turns into a number on its
  way is fine. A value written into the text of an SQL query, and `mark_safe` on something that
  nobody cleaned, are told wherever they come from.
- **Web security**: what one line can show: `|safe`, `csrf_exempt`, `AllowAny`,
  `fields = "__all__"`, `shell=True`, `pickle` and `yaml.load`, `verify=False`, `CERT_NONE`,
  `DEBUG = True`, a signing secret in the code, passwords hashed with a fast function or
  compared as text, an archive unpacked without a filter, XML that can read files, tokens made
  with `random`, a login token whose signature is not checked, `assert user.is_staff`, and
  `@login_required` above `@app.route`, where it protects nothing.
- **Async**: a coroutine that nobody waits for, such as `if is_admin(user):` when `is_admin` is
  async.
- **Endpoints**: `request.data["user_id"]` compared with nothing, `create(**request.data)`, a
  webhook without a signature check, a traceback in the answer.
- **Removed protection**: `@login_required`, `permission_classes`, `is_valid()`, a throttle, a
  transaction or a `try` that is gone while its code is still there.
- **Still used**: a deleted module or a name that something imports, and an environment variable
  that the documents still name.
- **Hidden failures**: a request or a query whose broad `except` gives back `[]`, `{}` or `None`.
  `except Order.DoesNotExist: return None` is fine.
- **Migrations**: a model without its migration (Django, and SQLAlchemy with Alembic), an
  edited old migration, one that drops data, a required column with no default, an index
  that blocks writes on a big table.
- **Architecture**: a service that imports the web layer, a view that runs SQL by itself.
  See [the architecture gate](../architecture-profiles.md#the-architecture-gate).
- **Unfinished work**: a comment where the rest of the code was, `breakpoint()`,
  `NotImplementedError` outside a base class, "in production you would...".
- **Unknown packages**: an import that no requirements file or `pyproject.toml` explains. It is
  a warning, because a Python package and its module can have different names.
- **Repeated code**: a new block of ten or more lines that another file already has.
- **Release**: new packages, dependencies changed without the lock file, a new environment
  variable.

## The guard

Agents may run the tests and `makemigrations`. `migrate`, `flush`, `loaddata`, `shell`,
`dbshell`, `alembic upgrade` and database clients (`psql`, `mysql`...) ask you first.

## Limits

- Celery workers, brokers and other services are not started. Tests that need them should
  mock them, as they do in CI.
- A test that finds a module by its name in a string is not linked to it.
