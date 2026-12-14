## HINT - HIV Indicators Tool
[![Front end](https://github.com/hivtools/hint/actions/workflows/test-front-end.yml/badge.svg)](https://github.com/hivtools/hint/actions/workflows/test-front-end.yml)
[![Back end](https://github.com/hivtools/hint/actions/workflows/backend.yml/badge.svg)](https://github.com/hivtools/hint/actions/workflows/backend.yml)
[![codecov](https://codecov.io/gh/hivtools/hint/branch/main/graph/badge.svg)](https://codecov.io/gh/hivtools/hint)

Web app for interfacing with the [Naomi model](https://github.com/mrc-ide/naomi) for joint small-area estimation of HIV
prevalence, ART coverage, and HIV incidence via the [hintr package](https://github.com/mrc-ide/hintr).

- `frontend/`: the Vue app (see [frontend/README.md](frontend/README.md))
- `backend/`: the Python (FastAPI) API, which also serves the built Vue app (see [backend/README.md](backend/README.md))
- `docker/`: the image that is deployed
- `docker-compose.yml`: the development stack
- `dev` and `scripts/dev.py`: the development commands (`./dev --help`)
- `scripts/stubs.py`: stand-ins for ADR and Freshdesk (where error reports go), for the tests in CI (`./dev up --stubs`)

### URL

[naomi.unaids.org](https://naomi.unaids.org)

### Developing

Requirements:
* Docker
* [uv](https://docs.astral.sh/uv/)
* Node and npm (the version in `frontend/.nvmrc`)

On Windows, use WSL: see [Windows](#windows) below.

1. Clone this repo
1. Run `./dev install` (`uv sync`, `npm ci` and the git hook)
1. Run `./dev up`. It starts everything in docker: [hint-db](https://github.com/hivtools/hint-db/),
   [hintr](https://github.com/hivtools/hintr) (mock model), the Python API (`backend/`) on port 8080 and the Vite dev
   server on port 5173. Open **http://localhost:5173** and log in with one of the dev user buttons (`HINT_DEV_USERS` in
   `docker-compose.yml`).

The front end and the Python API both reload themselves when you change their code: the stack mounts `frontend/` and
`backend/` in its containers. The Vite dev server sends the page of the app itself, with the code from `frontend/src`,
and sends every other request (and the login page) to the Python API.

`./dev down` stops the stack and removes its data. `./dev logs [container]` follows the logs. `./dev up` pulls the latest
images of hintr and the database each time (`--no-pull` skips that). `./dev up --help` lists its options.

`PORT_OFFSET=10000 ./dev up` starts a second, independent stack on other ports. It is an environment variable, not an
option, because every command must talk to the same stack: `export PORT_OFFSET=10000` in a terminal, and `./dev logs`,
`./dev test`, `./dev down` and the others in that terminal all use the second stack.

The commands (`./dev --help`, and `./dev <command> --help` for one):

```
./dev install                     install the dependencies on your machine, and the git hook
./dev up                          start the stack, with hot reload: http://localhost:5173
./dev up --real-model             ... with the real Naomi model in hintr instead of the mock one (a fit takes minutes)
./dev up --built                  ... with the front end as it is deployed: built, and served by the API on :8080
./dev down                        stop the stack and delete its data
./dev logs [container]            follow the logs: backend, frontend, hintr, db, ...
./dev test [name] [args]          the unit tests of both, or other tests by name (see Testing below)
./dev lint [frontend|backend]     lint, format and type check, fixing what can be fixed (--check: report only, as CI)
```

Less often:

```
./dev deps                        only postgres, redis and hintr
./dev backend [--otel]            the Python API on your machine instead of in docker, on :8000 (with ./dev deps)
./dev frontend                    the Vite dev server on your machine instead of in docker
./dev build                       build the front end into frontend/dist, which the API serves on :8080
./dev image                       build the docker image that is deployed
```

For tab completion of the commands, options, test names and containers, run `./dev --install-completion` once (bash or
zsh), and open a new terminal.

`./dev` runs `uv run scripts/dev.py`; on Windows' cmd or PowerShell, `dev` runs `dev.cmd`, which does the same.

#### Adding a dependency

Add it with the usual tool, and commit the lock file with it:

- backend: `uv add <package>` (or `uv add --dev <package>`) in `backend/`
- front end: `npm install <package>` (or `npm install -D <package>`) in `frontend/`

Then run `./dev up` again: it installs the new dependencies in the containers. After pulling someone else's change to
`backend/uv.lock` or `frontend/package-lock.json`, run `./dev install` for your own copies (for your editor and the
tests), and `./dev up`.

#### Windows

Develop inside [WSL 2](https://learn.microsoft.com/windows/wsl/install), with the code in WSL's own file system.
Docker Desktop cannot tell the containers when a file on `C:` changes, and reads it slowly, so with the code on `C:` the
reloading is slow (`./dev` then makes the containers look for changes every half second).

1. Install WSL 2 with Ubuntu, and Docker Desktop. In Docker Desktop's settings, turn on Resources > WSL integration for
   Ubuntu.
1. In Ubuntu: install uv and Node (e.g. with [nvm](https://github.com/nvm-sh/nvm)), and clone this repo into your home
   folder (e.g. `~/hint`, not `/mnt/c/...`).
1. Install VS Code on Windows, with the
   [WSL extension](https://marketplace.visualstudio.com/items?itemName=ms-vscode-remote.remote-wsl). Open the repo with
   `code .` from Ubuntu (or with "Connect to WSL" in VS Code). VS Code runs its terminal, its extensions, the tests and
   the debugger in Ubuntu, so everything (`./dev up`, the tests, git) happens in that window.
1. Use your Windows browser: http://localhost:5173 reaches the stack in WSL.

#### Run up app with Auth0 authentication

By default, the dev stack logs users in with a button for each dev user, without a password. Deployed, users log in
with Auth0 (single sign-on), and ADR is called as them. To run the stack with Auth0:

```sh
export AVENIR_ACCESS_TOKEN=<your token for the Avenir auth server>
./dev up --auth0
```

It uses the staging app's Auth0 application, with the dev ADR: `./dev` reads its id and secret from the Avenir auth
server (as hint-deploy-azure does), and passes them to the API. Nothing is written to a file except a key that
encrypts the tokens in the database (`.dev/session-encryption-key`, deleted by `./dev down`). The Auth0 application must
allow http://localhost:8080/callback/oauth2Client as a callback URL and http://localhost:8080/login as a logout URL.
After the login, Auth0 sends you back to :8080; the login works on :5173 too. With `PORT_OFFSET` the port is different,
so the Auth0 application would need that one too. `./dev up` without `--auth0` goes back to the dev login. See
"Login and sessions" in [backend/README.md](backend/README.md).

### Testing

`./dev test` runs the unit tests of the backend and the front end. `./dev test <name>` runs one set:

- `backend`, `frontend`: the unit tests
- `integration`: the front end against the API of the stack (`./dev up`)
- `e2e`: the browser tests (Playwright), against the built front end (`./dev up --built`)
- `adr`, `adr-integration`, `github`: against the real dev ADR or GitHub (they need `ADR_TEST_KEY` or
  `HINT_GITHUB_TEST_TOKEN`, see [backend/README.md](backend/README.md))

Anything after the name goes to the test runner: `./dev test backend -k login`, `./dev test e2e smoke.spec.ts`. CI
starts the stack for the integration and browser tests with stand-ins for ADR and the error-report flow:
`./dev up --built --stubs` (see [frontend/README.md](frontend/README.md)).

`./dev lint` lints, formats and type checks both, fixing what it can (`--check` only reports, as CI does).

### Versioning
HINT Versions are recorded [here](NEWS.md). The latest version should match the value of currentHintVersion in
`frontend/src/app/hintVersion.ts` and the version in `backend/pyproject.toml`. A push to main makes a GitHub release
for the newest version in NEWS.md, if it has none yet.

If you make any change to the application which affects its functionality (i.e. anything other than a refactor, or
documentation or CI change, you should update the version by adding an entry to NEWS.md and setting currentHintVersion).

Versions should follow the [semantic versioning](https://semver.org/) format, so you should update the:
- MAJOR version when you make incompatible changes (e.g. a change to serialised version state format),
- MINOR version when you add functionality in a backwards compatible manner, and
- PATCH version when you make backwards compatible bug fixes.

This may cause relatively frequently conflicts since more than one person is likely to be working on a new version at a
time. In this case, you should give your branch its own new version number, rather than rolling your changes into the same
version number as changes from another branch.

### Distribution
A docker image containing the app (the Python API and the built front end, [docker/Dockerfile](docker/Dockerfile)) is
built and pushed by the GitHub actions build, as `ghcr.io/hivtools/hint:<short commit sha>` and
`ghcr.io/hivtools/hint:<branch>`.

The image listens on port 8080. It is configured with `HINT_*` environment variables (see
`backend/app/core/config.py` and [backend/README.md](backend/README.md)). It expects the uploads folder at `/uploads` and
hintr's results at `/results`, shared with hintr at the same paths. The deployment is in
[hint-deploy-azure](https://github.com/hivtools/hint-deploy-azure).

The image runs in production unless `HINT_ENVIRONMENT=development`, and in production it does not start unless every
variable below is set and not empty (the other defaults are for development). The Kotlin app read the same settings from
the variables in the second column:

| Variable                       | The Kotlin app's variable                           |
|--------------------------------|-----------------------------------------------------|
| `HINT_DB_HOST`, `HINT_DB_NAME` | `DB_URL` (`jdbc:postgresql://<host>/<name>`)        |
| `HINT_DB_PASSWORD`             | `AVENIR_NM_DB_PASSWORD`                             |
| `HINT_HINTR_URL`               | `HINTR_URL`                                         |
| `HINT_APPLICATION_URL`         | `APPLICATION_URL`                                   |
| `HINT_ADR_URL`                 | `ADR_URL` and `OAUTH2_CLIENT_ADR_SERVER_URL` (one address: they are the same in every deployment) |
| `HINT_AUTH0_DOMAIN`            | `OAUTH2_CLIENT_URL`                                 |
| `HINT_AUTH0_CLIENT_ID`         | `AVENIR_NM_OAUTH2_CLIENT_ID`                        |
| `HINT_AUTH0_CLIENT_SECRET`     | `AVENIR_NM_OAUTH2_CLIENT_SECRET`                    |
| `HINT_AUTH0_AUDIENCE`          | `OAUTH2_CLIENT_AUDIENCE`                            |
| `HINT_ISSUE_REPORT_URL`        | `AVENIR_NM_ISSUE_REPORT_URL`                        |
| `HINT_FRESHDESK_API_KEY`       | (none)                                              |

With Auth0, `HINT_SESSION_ENCRYPTION_KEYS` must be set too (see "Login and sessions" in
[backend/README.md](backend/README.md)).

To try a built image with the dev stack's dependencies (`./dev deps`). `./dev image` builds one locally, as `hint`:

```
docker run --rm -p 8080:8080 --network hint_default -v "$PWD/.dev/uploads:/uploads" -v "$PWD/.dev/results:/results" \
  -e HINT_DB_HOST=db -e HINT_HINTR_URL=http://hintr:8888 -e HINT_ENVIRONMENT=development \
  -e HINT_DEV_USERS=test.user@example.com ghcr.io/hivtools/hint:main
```
