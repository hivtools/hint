# HINT front end

A Vue 3 app with Vuex, built with [Vite](https://vite.dev). The source and the tests are in `./src`.
The build writes to `./dist`. The Python API (`backend/`) sends `./dist/index.html` for the pages of the app, and
serves the folder at `/public/`. The images and the favicon are in `./public` (Vite's public folder): the build copies
them to `./dist` as they are.

## Editor

[VS Code](https://code.visualstudio.com/) with the [Vue - Official](https://marketplace.visualstudio.com/items?itemName=Vue.volar)
extension (it was called Volar), or IntelliJ. The repository has IntelliJ style files: <kbd>ctrl + alt + l</kbd> (Linux)
formats a file to the lint rules. `.editorconfig` gives the basic style (for example, indent with 4 spaces) to the
editors that read it.

## Commands

The commands are in `./dev` at the root of the repository (see the [main README](../README.md)). They call the npm
scripts of `package.json`, which you can also run here.

## Install

Use the Node version in `.nvmrc`. `./dev install` runs `npm ci` here (and installs the backend).

## Dev server with hot reload

`./dev up` starts the Vite dev server in docker (the `frontend` container), with the rest of the dev stack. Open
http://localhost:5173, not port 8080. The dev server sends the page of the app itself (`./index.html`, with the code
from `./src`). It answers everything under `/public/` itself: the code, the images and the favicon from `./public`,
and the CSS of the login page. It sends all other requests to the dev stack's Python API, with your
cookies: the API, `GET /me`, and the login page. `./dev logs frontend` shows its output.

The container has its own packages (a docker volume over `./node_modules`), because npm installs some programs
(Rolldown, Lightning CSS) only for the OS it runs on. It runs `npm ci` itself when `package-lock.json` has changed. Your
own `./node_modules` is for your editor, the lint and the tests.

To run the dev server on your machine instead, use `./dev frontend` (or `npm run dev` here). It finds the API at
http://localhost:8080: set `HINT_BACKEND_URL` for another address, e.g. `HINT_BACKEND_URL=http://localhost:18080`.

The dev server also adds the [Vue DevTools](https://devtools.vuejs.org/) to the page. Press <kbd>alt + shift + d</kbd>
to open them. The production build does not include them.

## Production build

```sh
./dev build         # type check and build into ./dist (at the same time)
npm run build-only  # build only
npm run type-check  # type check only (`./dev lint frontend` runs this too)
```

To see the production build in a browser, run `./dev build` with the dev stack running, and open
http://localhost:8080. The Python API serves the new build at once. `./dev up --built` builds it when it is out of
date and does not start the dev server.

The build writes:

- `./dist/assets/`: the JavaScript and CSS files. Each name contains a hash of the content, so a browser never uses an
  old file after a deploy. The `.map` files are the source maps.
- `./dist/index.html`: the page of the app, with the `<script>` and `<link>` tags for the current build. It has
  nothing in it for one user: the app asks `GET /me` who the user is before it starts (`src/app/me.ts`).
- `./dist/login.html` and `./dist/404.html`: the login page and the page for an address that does not exist, from
  `./login.html` and `./404.html`. They link `src/scss/pages.scss`, the app's styles in a CSS file of their own (see the comment in it).
- `./dist/favicon.ico` and `./dist/images/`: copies of `./public`.

The type check is `vue-tsc --build`. It checks the projects in `tsconfig.json`, as in a new
[create-vue](https://github.com/vuejs/create-vue) app:

| Config | Files |
| --- | --- |
| `tsconfig.app.json` | the app (`src/app`) |
| `tsconfig.vitest.json` | the unit and integration tests (`src/tests`) |
| `tsconfig.node.json` | the config files for Vite, Vitest, ESLint and Playwright |
| `src/tests/e2e/tsconfig.json` | the Playwright tests |

The type check also checks the `<template>` blocks of the components. It does not check the `.d.ts` files of the
packages (`skipLibCheck`).

## Tests

| What | Command | Files | Config |
| --- | --- | --- | --- |
| Unit tests ([Vitest](https://vitest.dev/)) | `./dev test frontend` | `src/tests/**/*.test.ts` | `vitest.config.ts`, project `unit` |
| Integration tests | `./dev test integration` | `src/tests/**/*.itest.ts` | `vitest.config.ts`, project `integration` |
| ADR integration tests | `./dev test adr-integration` | `adr-dataset.itest.ts` | `vitest.config.ts`, project `adr-integration` |
| Browser tests ([Playwright](https://playwright.dev)) | `./dev test e2e` | `src/tests/e2e/*.spec.ts` | `playwright.config.ts` |

Anything after the name goes to the test runner, e.g. `./dev test frontend --coverage` (as CI runs them).

- `./dev test frontend` runs the unit tests one time. `npm run test:unit` here watches the files and runs the tests
  again when you change a file.
- The integration tests need the dev stack (`./dev up`). `./dev test` finds it on the ports of `PORT_OFFSET`; set
  `HINT_APP_URL` to use another address. CI starts it with stand-ins for ADR and the error-report flow
  (`./dev up --built --stubs`), and the error-report test needs them. They log in with the dev login.
- The ADR integration tests call the real dev ADR through the dev stack, so start it with `ADR_TEST_KEY` set (and
  `ADR_WAF_BYPASS_SECRET` on a machine whose IP address the dev ADR does not accept), without `--stubs`. Some of them
  need a key with rights in the `naomi-development-team` organisation.
- The browser tests need the dev stack with the built front end on port 8080: `./dev up --built` (set `baseURL` to use
  another address). The first time, install the browsers with `npx playwright install`.
- Some useful Playwright options: `./dev test e2e smoke.spec.ts` runs one file, and `--debug` opens the inspector.

## Lint

```sh
./dev lint frontend          # fixes what ESLint can fix, lists the other errors, and checks the types
./dev lint frontend --check  # only lists the errors, as CI does
```

CI runs `--check` and fails if there are lint or type errors. The config is `eslint.config.ts`. We use the basic ESLint, TypeScript and Vue
recommendations. ESLint checks the app, the tests and the config files. As in create-vue, the unit and integration tests
also get the recommended rules of [`@vitest/eslint-plugin`](https://github.com/vitest-dev/eslint-plugin-vitest), and the
Playwright tests get the recommended rules of
[`eslint-plugin-playwright`](https://github.com/mskelton/eslint-plugin-playwright).

Our custom rules:

- You can import `rawDeepClone` only in Vuex actions and mutations (and in the tests), because Vue does not track its
  reads, so a `computed` or `watch` that uses it does not update.
- `vitest/expect-expect` (a test must call `expect`) also accepts our helper functions whose names start with
  `expect`, `assert`, `check` or `test`, for example `expectTranslated`.
- A component emits events with camelCase names (`emit("setValue")`), as the Vue docs do
  (`vue/custom-event-name-casing`). A parent template still listens with kebab-case (`@set-value`).

ESLint checks the indentation: 4 spaces. In a `.vue` file the content of `<template>` is indented by one level and the
content of `<script>` is not, as in the Vue docs (`vue/html-indent` with `baseIndent: 1` and `vue/script-indent` with
`baseIndent: 0`, and `@stylistic/indent` for the other files). The IntelliJ style files use the same indentation.
`./dev lint frontend` corrects it.

## Types from hintr

`src/app/generated.d.ts` is made from the [hintr API schema](https://github.com/hivtools/hintr/tree/main/inst/schema).
To make it again, run this from this folder:

```sh
./scripts/generate-types.sh <HINTR_BRANCH>
```

## Supported browsers

The `browserslist` field in `package.json` gives the browsers that we support. The build uses this list to select the
JavaScript and CSS syntax. It does not add polyfills. To see the browsers in the list, run `npx browserslist`.
