+++
id = "redux-toolkit"
platform = "react"
name = "Redux Toolkit and RTK Query"
summary = "A central Redux store built from Redux Toolkit slices, with RTK Query for server data."
fits = "Big teams, or apps that already run on Redux."
recommended = false
order = 2
sources = [
  "https://redux.js.org/style-guide/",
]
checked = "2026-12-24"
+++

## Folders

```text
src/
  app/store.ts, app/hooks.ts   configureStore and the typed hooks
  features/<feature>/          <feature>Slice.ts, selectors, components
  services/api.ts              RTK Query createApi and its endpoints
```

## Rules for agents

- State changes go through `createSlice` reducers. No hand-written action types or switch reducers in new code.
- Server data uses RTK Query endpoints, unless the project does it another way.
- Use the typed hooks (`useAppSelector`, `useAppDispatch`), never plain `useSelector` in new code.
- Derived data uses memoized selectors. Components select the smallest state they need.
- Keep values that cannot be serialized out of the store, and form state in the form.
- Side effects live in RTK Query, thunks or listener middleware, never in reducers.
- One slice per feature. Slices do not import each other's internals.
- Use real buttons, links, labels and headings. Every control has a name, and everything works with the keyboard.
- User-facing text goes through the project's i18n with every language, when it has one. Use logical CSS (start and end), never left and right, in a project with a right-to-left language.
- Test reducers and selectors as plain functions, and components with Testing Library.

## How the scan recognizes it

- `createSlice` or `createApi` calls.
