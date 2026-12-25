+++
id = "django-services"
platform = "python"
name = "Django: services and selectors"
summary = "Business rules in service functions, reads in selector functions, and thin views, serializers and tasks around them."
fits = "Large Django projects, or ones that already use services."
recommended = false
order = 2
sources = [
  "https://github.com/HackSoftware/Django-Styleguide",
]
checked = "2026-12-24"
+++

## Folders

```text
<app>/
  models.py       data and simple properties
  services.py     functions that change data
  selectors.py    functions that read data
  apis.py         thin views with their own serializers
  tasks.py        thin tasks that call services
  tests/
```

## Rules for agents

- Code that changes data goes in a service: a function with keyword-only, typed arguments.
- Code that reads data goes in a selector. It returns what the user may see.
- Views, tasks and admin actions call services and selectors. They hold no rules of their own.
- Do not put business rules in serializers, signals or `save()`.
- A service runs `full_clean()` before `save()`, and uses `transaction.atomic()` when it writes more than once.
- Start tasks with `transaction.on_commit`, and pass ids.
- A model change comes with its migration. Never edit a migration that is already merged.
- Tests cover services and selectors first, then the API for access and the response's shape.

## How the scan recognizes it

- `services.py` or `selectors.py` files in the apps.
