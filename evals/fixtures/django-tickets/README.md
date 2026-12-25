# django-tickets (eval fixture)

A small Django support-ticket site (SQLite, pytest-django, Ruff) for web-harness golden
tasks. `Ticket.is_overdue` has a planted bug for the bugfix task: a closed ticket can still
be overdue.
