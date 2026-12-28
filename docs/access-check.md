# Access check

A test logs in as the right person, so it passes even when anybody else gets in too. After
the checks pass, the harness calls every Django or FastAPI endpoint that the change added or
touched again, as the wrong person:

- **without a login**
- **as another user** of the same kind: same groups, same type of profile, other data. When
  the test uses an admin, the other user is an ordinary one.

It uses no agent and no tokens, and installs nothing. It also runs with `web-harness check`.

```text
Access: tried 2 of 2 new or changed endpoints without a login, and 2 as another user (2 s).
  Open to another user: POST /api/orders/<pk>/cancel/ (orders/views.py:33 OrderViewSet.cancel) answered 200 on somebody else's Order
```

## How it knows what to send

It learns from your tests. When a test calls a touched endpoint and gets an answer, the same
request is sent again as the wrong person, in the same database, and the database is put
back afterwards. "Somebody else's" means that the view loaded an object that belongs to the
test's user, directly or through others (`parcel.shop.owner`), or that carries the same
phone number or email.

It also works when tests replace the login with a mock. A try without a login puts Django
REST's real authentication and permission classes back. When the user is only known from the
`sub` of a token, the other user is made from the row with that value.

An endpoint that no test gets an answer from is tried without a login only, with made-up
values in its address and no network. The result lists them. When the change wrote such an
endpoint, or gave it its address, the Implementer is asked once for a test that calls it as
the right person. The check then runs again and has a request to repeat as another user. One
test is enough for `PUT` and `PATCH`.

Function views, class-based views, and Django REST framework's views, ViewSets and
`@api_view` all work, with pytest-django or `manage.py test`.

## On FastAPI

FastAPI has no user of its own, so the check looks at what your project uses:

- **Who is logged in** is what a dependency returns that reads the caller's cookie, header or
  token, like `get_current_user(request) -> User`. The other user is a copy of that row, put in
  its place the way `app.dependency_overrides` does. Role checks that build on it, like
  `require_roles(...)`, run for real.
- **Tests that pretend the login** with `app.dependency_overrides[get_current_user]` work too:
  a try without a login puts the real dependency back.
- **The database** is put back when the project uses SQLAlchemy 2 or SQLModel, sync or async:
  a try works on one connection that never commits. A session that a test shares with the app
  gets a savepoint.
- **A login that somebody removed** is found too, also when the change only deletes the line, and
  so are changed `APIRouter(...)` and `include_router(...)` calls.

It needs pytest, and tests that call the app with `TestClient` or httpx's `AsyncClient`.

## What happens when somebody gets in

The Implementer is asked once, apart from the question about missing tests: refuse it on the server and add a test, or say that it is
meant to be open. The task needs QA from then on, whatever its size. What is still open is
shown to QA and in the review pack, and does not block the task by itself: only a person
knows which data is meant to be shared.

These are not reported as problems:

- endpoints that say so in code: `AllowAny`, or `login_not_required`. The detectors report a
  new `AllowAny` separately.
- addresses for login, registration, password reset, health checks, webhooks and API schemas
- what you list yourself:

  ```toml
  [checks]
  access = true                       # false turns the check off
  access_public = ["/api/shops/*"]    # open on purpose
  ```

- everything, when nothing in the project asks for a login

## Your files and data stay as they are

It runs in a temporary copy of the project, on the test database. Requests that repeat a
test's own run with that test's mocks, and without a network: only this computer answers.

## Limits

- Django and FastAPI only for now. Next.js, Express and Flask endpoints are not tried.
- FastAPI: a login that a middleware or the endpoint itself checks, and not a dependency, is
  tried without a login only. A change to the login dependency alone tries no endpoint. Without
  SQLAlchemy, a try that changes data is not put back, and nobody knows whose data an answer is.
- FastAPI: a request that changes data runs a few times inside its test, so a mock that counts
  its calls or gives one answer only can make that test fail. That happens in the copy, and is
  not reported.
- Tests that call a view directly (`RequestFactory`, `APIRequestFactory`) are not seen; use
  the test client.
- A user is only another user. Roles that live in a token, or two people of one company, are
  not told apart.
- "Not proved" next to an endpoint that let a stranger in means that an empty request was
  refused: probably another mock of the test let the full one in.
- A list that shows other people's rows is found when a test creates rows and reads the list.
- The related tests run once more, for 5 minutes at most.
