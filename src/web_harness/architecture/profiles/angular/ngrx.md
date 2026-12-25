+++
id = "ngrx"
platform = "angular"
name = "NgRx store"
summary = "Shared state in an NgRx store or signal store, with side effects outside components."
fits = "Large apps that already use NgRx."
recommended = false
order = 2
sources = [
  "https://ngrx.io/guide/signals/signal-store",
  "https://angular.dev/style-guide",
]
checked = "2026-12-24"
+++

## Folders

```text
src/app/<feature>/
  state/        the store, actions, reducers, effects, selectors
  data/         the service that calls the API
  *.ts          components: they read state and send events
```

## Rules for agents

- Shared state changes only through the store. Components dispatch actions or call store methods.
- Reducers are pure. HTTP calls live in effects (or the signal store's methods), through a service.
- Read state with selectors or store signals, never by reaching into its shape.
- Name actions after what happened (`[Cart] Item Added`), not after what should change.
- State that one component uses stays in that component as a signal.
- Follow the form the project uses: classic store or signal store. Do not mix a second one in.
- Use real buttons, links, labels and headings. Every control has a name, and everything works with the keyboard.
- User-facing text goes through the project's i18n with every language, when it has one. Use logical CSS (start and end), never left and right, in a project with a right-to-left language.

## How the scan recognizes it

- `createReducer`, `createEffect` or `signalStore` calls.
