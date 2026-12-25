+++
id = "options-api"
platform = "vue"
name = "Options API"
summary = "Components written with data, methods and computed. New code follows the same style until the team decides to move."
fits = "Apps that are mostly Options API today."
recommended = false
order = 2
sources = [
  "https://vuejs.org/style-guide/",
]
checked = "2026-12-24"
+++

## Folders

```text
src/
  views/        routes
  components/   shared components, multi-word names
  store/        Vuex or Pinia, as the project has it
```

## Rules for agents

- New components follow the Options API and the order of options that the project uses.
- Do not rewrite a component to the Composition API unless the task asks for it.
- New shared logic goes in a composable if the project is on Vue 3, not in a new mixin.
- `data` is a function, props have types, and `v-for` has a stable `:key`.
- Never put user content in `v-html`.
- Use real buttons, links, labels and headings. Every control has a name, and everything works with the keyboard.
- User-facing text goes through the project's i18n with every language, when it has one. Use logical CSS (start and end), never left and right, in a project with a right-to-left language.

## How the scan recognizes it

- Components with `export default { data() … }` and no `<script setup>`.
