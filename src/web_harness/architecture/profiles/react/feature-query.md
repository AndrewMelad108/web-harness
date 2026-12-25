+++
id = "feature-query"
platform = "react"
name = "Feature folders with a query library"
summary = "Feature folders, server data through a query library (TanStack Query, SWR or the router's loaders), and local state kept close to where it is used."
fits = "New React apps, and most apps with a REST or GraphQL backend."
recommended = true
order = 1
sources = [
  "https://github.com/alan2207/bulletproof-react/blob/master/docs/project-structure.md",
  "https://react.dev/learn/thinking-in-react",
  "https://react.dev/learn/you-might-not-need-an-effect",
  "https://tanstack.com/query/latest/docs/framework/react/guides/query-options",
]
checked = "2026-12-24"
+++

## Folders

```text
src/
  app/                  the router, providers, the app shell
  features/<feature>/   api/ (queries and mutations), components/, hooks/, types
  components/ui/        design system pieces
  lib/                  the API client, auth, i18n
  hooks/, utils/        small shared helpers
```

## Rules for agents

- Code flows one way: shared parts, then features, then the app. A feature does not import another feature's internals.
- Server data goes through the project's query library or route loaders, in the feature's `api` files. No fetching in `useEffect`.
- Do not copy server data into a store or `useState`. Derive values while rendering instead of syncing them with an effect.
- Keep state in the component that uses it, lift it only when two need it, and put filters, tabs and pages in the URL.
- Components call the API client through hooks or loaders, never `fetch` or `axios` directly.
- TypeScript is strict: no `any`, and data from outside is validated where it enters if the project has a schema library.
- Import files directly; do not add barrel `index.ts` files that re-export a whole feature.
- Load heavy routes and libraries on demand (`lazy` or the router's own splitting).
- Use real buttons, links, labels and headings. Every control has a name, and everything works with the keyboard.
- User-facing text goes through the project's i18n with every language, when it has one. Use logical CSS (start and end), never left and right, in a project with a right-to-left language.
- Test what the user sees with Testing Library: roles and text, not class names or internals.

## How the scan recognizes it

- Files that use TanStack Query, SWR or route loaders for data.
