+++
id = "standalone-signals"
platform = "angular"
name = "Standalone components with signals"
summary = "Standalone components, state in signals and services, and code grouped by feature."
fits = "New Angular apps on a current version."
recommended = true
order = 1
sources = [
  "https://angular.dev/style-guide",
  "https://angular.dev/guide/signals",
]
checked = "2026-12-24"
+++

## Folders

```text
src/app/
  <feature>/        components, services, routes and tests of one feature together
  shared/ui/        shared components
  app.routes.ts     lazy routes
```

## Rules for agents

- New components are standalone and small. No new NgModules, unless the project is built on them.
- State is in signals: `signal`, `computed`, `input()`, `output()`. Use `effect` only for side effects.
- Use `inject()` instead of constructor parameters, `readonly` for what Angular sets, and `protected` for members only the template uses.
- HTTP calls live in services. Components never use `HttpClient` directly.
- Templates use `@if`, `@for` with `track`, and `@switch`. Keep logic out of templates.
- Close RxJS subscriptions: `takeUntilDestroyed`, the `async` pipe or `toSignal`.
- Feature routes load lazily with `loadComponent` or `loadChildren`.
- Name files after what is in them. No `helpers.ts`, `utils.ts` or `common.ts`.
- Never use `bypassSecurityTrust…` with user content.
- Use real buttons, links, labels and headings. Every control has a name, and everything works with the keyboard.
- User-facing text goes through the project's i18n with every language, when it has one. Use logical CSS (start and end), never left and right, in a project with a right-to-left language.

## How the scan recognizes it

- Components that use `signal`, `computed`, `input()` or `inject()`.
