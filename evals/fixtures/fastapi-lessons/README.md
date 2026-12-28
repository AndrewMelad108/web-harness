# fastapi-lessons (eval fixture)

A small FastAPI app where students book lessons with tutors: a JSON API behind a session
cookie (SQLite, SQLAlchemy, pytest, Ruff), for web-harness golden tasks whose rule must hold
in more than one place.

- A student books a time, or takes it from the waiting list. The lesson is **held** for 15
  minutes, and **confirmed** when it is paid from the wallet. A hold that ran out frees the
  time; its row stays `held`.
- A lesson booked with a package is confirmed at once and uses one lesson of the package.
- A lesson keeps the price it was booked at. Money is in piastres.
- The link of a lesson comes from the tutor: for one lesson, or from their meeting room, which
  every newly confirmed lesson gets.
- Times are UTC, without a time zone. `app/clock.py` says what time it is.
