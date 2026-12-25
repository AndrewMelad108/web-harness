+++
id = "html-first"
platform = "web"
name = "HTML first, small scripts"
summary = "Pages that work as HTML, styles in CSS, and JavaScript only where the page is interactive."
fits = "Astro sites, landing pages, and projects with no large framework."
recommended = true
order = 1
sources = [
  "https://docs.astro.build/en/concepts/islands/",
  "https://developer.mozilla.org/en-US/docs/Glossary/Progressive_Enhancement",
]
checked = "2026-12-24"
+++

## Folders

```text
src/pages/        one file per page
src/layouts/      the shared page shell
src/components/   pieces of pages
src/scripts/      small modules, one job each
src/styles/       tokens and shared styles
public/           files served as they are
```

## Rules for agents

- Write semantic HTML first, then CSS, then the least JavaScript that does the job.
- In Astro, a component ships no JavaScript unless it needs to. Add the lightest `client:` directive that works.
- Scripts are ES modules with no globals. Find elements by `data-` attributes, and check that they exist.
- Put text into the page with `textContent`. Never build HTML from user content.
- Colors, spacing and fonts come from the project's CSS variables or tokens.
- Every page has a title, a description, a language and one `h1`.
- Images have `alt`, `width` and `height`. Load the ones below the fold lazily.
- Use real buttons, links, labels and headings. Every control has a name, and everything works with the keyboard.
- User-facing text goes through the project's i18n with every language, when it has one. Use logical CSS (start and end), never left and right, in a project with a right-to-left language.

## How the scan recognizes it

- Astro components, or HTML pages with small scripts.
