+++
id = "pages-router"
platform = "next"
name = "Pages Router"
summary = "Pages with getServerSideProps, getStaticProps and API routes. New code stays in the same style until the team decides to move."
fits = "Apps that already run on the Pages Router."
recommended = false
order = 2
sources = [
  "https://nextjs.org/docs/pages",
]
checked = "2026-12-24"
+++

## Folders

```text
pages/            routes, _app, _document
pages/api/        API routes
components/       shared components
features/<name>/  a feature's components, hooks and API calls
lib/              server and shared helpers
```

## Rules for agents

- New pages go in `pages/` and load data with `getServerSideProps` or `getStaticProps`. Do not start an `app/` folder as part of a task.
- Page files stay thin: they load data and render a component from the feature.
- Everything returned as props is visible to the user. Return only the fields the page needs.
- API routes check the method, the user and the input before they do anything.
- Client data follows the library the project uses (SWR, TanStack Query). No fetching in `useEffect` when there is one.
- Do not use App Router APIs (`next/navigation`, server actions, `'use client'`) in pages.
- Use real buttons, links, labels and headings. Every control has a name, and everything works with the keyboard.
- User-facing text goes through the project's i18n with every language, when it has one. Use logical CSS (start and end), never left and right, in a project with a right-to-left language.

## How the scan recognizes it

- Page files under `pages/` and no `app/` pages.
