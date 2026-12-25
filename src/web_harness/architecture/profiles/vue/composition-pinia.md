+++
id = "composition-pinia"
platform = "vue"
name = "Composition API with Pinia"
summary = "Single-file components with `<script setup>`, logic in composables, and shared state in Pinia stores. Nuxt projects load page data with its own composables."
fits = "New Vue 3 and Nuxt apps."
recommended = true
order = 1
sources = [
  "https://vuejs.org/style-guide/",
  "https://vuejs.org/guide/reusability/composables.html",
  "https://pinia.vuejs.org/core-concepts/",
]
checked = "2026-12-24"
+++

## Folders

```text
src/ (Nuxt: app/)
  pages/ or views/       routes
  components/            shared components, multi-word names
  features/<feature>/    components, composables and API calls of one feature
  composables/           useSomething.ts
  stores/                Pinia stores
server/api/              Nuxt: server routes
```

## Rules for agents

- New components use `<script setup lang="ts">` with typed `defineProps` and `defineEmits`. Do not mix in the Options API.
- Component names have more than one word. `v-for` always has a stable `:key`, and never shares an element with `v-if`.
- Reusable stateful logic goes in a composable named `useSomething`. It cleans up its listeners and timers.
- Shared state goes in a Pinia store. Take state out of a store with `storeToRefs`, or it stops being reactive.
- Props are read-only: emit an event or use `defineModel` to change a parent's value.
- Use `computed` for derived values, and `watch` only for side effects.
- In Nuxt, page data loads with `useFetch` or `useAsyncData`, and secrets stay in private runtime config.
- Never put user content in `v-html`.
- Use real buttons, links, labels and headings. Every control has a name, and everything works with the keyboard.
- User-facing text goes through the project's i18n with every language, when it has one. Use logical CSS (start and end), never left and right, in a project with a right-to-left language.

## How the scan recognizes it

- `<script setup>` components, `defineStore` calls.
