+++
id = "django-apps"
platform = "python"
name = "Django: rules in models and querysets"
summary = "Django apps with the logic close to the data: models, managers and querysets. Views and serializers stay thin."
fits = "Django projects of small and medium size, and most existing ones."
recommended = true
order = 1
sources = [
  "https://docs.djangoproject.com/en/stable/misc/design-philosophies/",
]
checked = "2026-12-24"
+++

## Folders

```text
<app>/
  models.py, managers.py   data, its rules and its queries
  views.py or api/         HTTP in and out
  serializers.py, forms.py validation
  tasks.py                 background jobs
  migrations/              one per model change
  tests/
```

## Rules for agents

- Follow the app's own layout: logic goes where the nearest similar logic is.
- Views stay thin. Rules go in models, managers or querysets, and validation in serializers or forms.
- A model change comes with its migration in the same change. Never edit a migration that is already merged.
- Avoid a query per row: use `select_related` and `prefetch_related`, and add the index a new filter needs.
- Writes that belong together use `transaction.atomic()`. Start tasks and calls to other services with `transaction.on_commit`.
- Use the ORM or parameters. Never format values into `raw()` or `execute()`.
- Every view sets who may use it, and filters the queryset to what that user may see.
- Background tasks take ids, not objects, and are safe to run twice.
- Text for users goes through `gettext` when the project is translated.

## How the scan recognizes it

- A Django project with no `services.py` or `selectors.py`.
