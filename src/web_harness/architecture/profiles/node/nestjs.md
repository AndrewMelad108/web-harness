+++
id = "nestjs"
platform = "node"
name = "NestJS modules"
summary = "One module per feature, controllers that only handle HTTP, and providers for the rest."
fits = "NestJS servers."
recommended = false
order = 2
sources = [
  "https://docs.nestjs.com/modules",
  "https://docs.nestjs.com/providers",
]
checked = "2026-12-24"
+++

## Folders

```text
src/
  <feature>/
    <feature>.module.ts
    <feature>.controller.ts
    <feature>.service.ts
    dto/, entities/
  common/        guards, pipes, interceptors, filters
```

## Rules for agents

- Each feature is a module. Another module uses it only through what it exports.
- Controllers handle HTTP and call a provider. The rules live in providers.
- Every input has a DTO that a validation pipe checks. Responses never expose an entity's private fields.
- Access rules are guards, on the controller or the route.
- Inject dependencies through the constructor. Do not create services with `new`.
- Throw Nest's HTTP exceptions, and leave formatting to the exception filter.
- Unit test providers with `Test.createTestingModule`, and routes with supertest.

## How the scan recognizes it

- `@Module` and `@Controller` classes.
