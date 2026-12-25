+++
id = "runes-load"
platform = "svelte"
name = "Runes with load functions"
summary = "Svelte 5 runes for state in components, SvelteKit load functions and form actions for data."
fits = "New SvelteKit apps."
recommended = true
order = 1
sources = [
  "https://svelte.dev/docs/svelte/what-are-runes",
  "https://svelte.dev/docs/kit/load",
  "https://svelte.dev/docs/kit/state-management",
]
checked = "2026-12-24"
+++

## Folders

```text
src/
  routes/              +page.svelte, +page.server.ts (load, actions), +layout, +server.ts
  lib/                 shared code ($lib)
  lib/components/      components
  lib/server/          server-only code: database, secrets
```

## Rules for agents

- New components use runes: `$state`, `$derived`, `$props`, and `onclick` attributes. No `export let` or `$:` in new code.
- Use `$derived` for computed values. `$effect` is only for side effects outside Svelte, never to set state.
- Page data comes from `load`. Code with secrets or a database goes in `+page.server.ts` or `$lib/server`.
- Change data with form actions and `use:enhance`, so forms also work without JavaScript.
- Never keep a user's data in a module-level variable on the server: every request shares it. Use `locals` or context.
- Keep filters, sorting and pages in the URL.
- Every action and `+server.ts` handler checks the user and validates its input.
- Never put user content in `{@html}`.
- Use real buttons, links, labels and headings. Every control has a name, and everything works with the keyboard.
- User-facing text goes through the project's i18n with every language, when it has one. Use logical CSS (start and end), never left and right, in a project with a right-to-left language.

## How the scan recognizes it

- Components with runes (`$state`, `$props`, `$derived`).
