+++
id = "app-router"
platform = "next"
name = "App Router with a data access layer"
summary = "Server components by default, small client components at the leaves, and one server-only layer that reads data and checks who may see it."
fits = "New Next.js apps, and apps already on the App Router."
recommended = true
order = 1
sources = [
  "https://nextjs.org/docs/app/getting-started/project-structure",
  "https://nextjs.org/docs/app/getting-started/server-and-client-components",
  "https://nextjs.org/docs/app/guides/data-security",
]
checked = "2026-12-24"
+++

## Folders

```text
app/                   routes: page, layout, loading, error, route handlers
  (group)/             route groups: organize without changing the URL
  orders/_components/  code used only by this route (a private folder)
features/<feature>/    components, actions.ts, schema.ts shared by several routes
components/ui/         design system pieces
data/ (or lib/dal/)    the data access layer: server-only, checks access, returns plain objects
lib/                   small helpers with no framework in them
```

## Rules for agents

- Components are server components. Add `'use client'` only to the smallest piece that needs state, effects or browser APIs, never to a page or layout.
- Data is read on the server, in the data access layer. Those files start with `import 'server-only'`, check that the user may see the data, and return only the fields the page needs.
- A Server Action or route handler is a public endpoint: it checks the user and validates its input every time, even when the page already did.
- Never pass a whole database record to a client component. Pass plain, minimal props.
- After a change to data, revalidate what shows it (`revalidatePath`, `revalidateTag` or the API the project uses). Do not reload the page.
- Give a route its `loading` and `error` files when it waits for data. Fetch independent data in parallel.
- Only variables with the `NEXT_PUBLIC_` prefix reach the browser. Never give a secret that prefix.
- Use `next/image`, `next/link` and `next/font` as the project does. New pages set their metadata.
- Use real buttons, links, labels and headings. Every control has a name, and everything works with the keyboard.
- User-facing text goes through the project's i18n with every language, when it has one. Use logical CSS (start and end), never left and right, in a project with a right-to-left language.
- Follow the Next.js version in package.json: caching and request APIs changed between major versions.

## How the scan recognizes it

- `page` files under `app/`.
