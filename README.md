## HINT - HIV Indicators Tool
[![Front end](https://github.com/hivtools/hint/actions/workflows/test-front-end.yml/badge.svg)](https://github.com/hivtools/hint/actions/workflows/test-front-end.yml)
[![Back end](https://github.com/hivtools/hint/actions/workflows/backend.yml/badge.svg)](https://github.com/hivtools/hint/actions/workflows/backend.yml)
[![codecov](https://codecov.io/gh/hivtools/hint/branch/main/graph/badge.svg)](https://codecov.io/gh/hivtools/hint)

Web app for interfacing with the [Naomi model](https://github.com/mrc-ide/naomi) for joint small-area estimation of HIV
prevalence, ART coverage, and HIV incidence via the [hintr package](https://github.com/mrc-ide/hintr).

- `frontend/`: the Vue app (see [frontend/README.md](frontend/README.md))
- `backend/`: the Python (FastAPI) API, which also serves the built Vue app (see [backend/README.md](backend/README.md))
- `docker/`: the image that is deployed
- `docker-compose.yml` and `scripts/dev.sh`: the development stack

### URL

[naomi.unaids.org](https://naomi.unaids.org)

### Developing

Requirements:
* Docker
* Node and npm (the version in `frontend/.nvmrc`)
* [uv](https://docs.astral.sh/uv/), for the backend
* coreutils or [realpath](https://github.com/harto/realpath-osx) (Mac users only)

1. Clone this repo
1. Run `npm install` from `frontend`
1. Run `./scripts/dev.sh up`. It builds the front end the first time, and starts everything in docker:
[hint-db](https://github.com/hivtools/hint-db/), [hintr](https://github.com/hivtools/hintr) (mock model) and the
Python API (`backend/`), which serves the app on port 8080. Open http://localhost:8080 and log in with one of the dev
user buttons (`HINT_DEV_USERS` in `docker-compose.yml`). `./scripts/dev.sh down` stops it. Run `./scripts/dev.sh` to
see the other commands.

After a change to the front end, run `npm run build && npm run copy` in `frontend`: the Python API serves the
new build at once. To run the front end with hot reload instead, run `npm run dev` in `frontend` and open the URL
that Vite shows (usually http://localhost:5173). The Vite dev server sends the page of the app itself, with the code
from `frontend/src`. It sends all other requests (and the login page) to the Python API. If the API is not at
http://localhost:8080, set `HINT_BACKEND_URL`. For example: `HINT_BACKEND_URL=http://localhost:18080 npm run dev`.

The Python API reloads itself when its code changes (the dev stack mounts `backend/` in its container).

#### Run up app with Auth0 authentication

By default, the dev stack logs users in with a button for each dev user, without a password. On production we are
using Auth0 to manage users and enable SSO with the ADR. To run locally with Auth0, fill in the `HINT_AUTH0_*`
settings in `docker-compose.yml` (option B there) and comment out `HINT_DEV_USERS`. See "Login and sessions" in
[backend/README.md](backend/README.md). Do not commit the secrets.

### Testing

- Backend: `make test` in `backend/` (see [backend/README.md](backend/README.md), also for the tests on Postgres and
  the tests against the real dev ADR, which need `ADR_TEST_KEY`)
- Front end: `npm run test:unit` in `frontend/`, and against the dev stack the integration tests
  (`npm run test:integration`, and `npm run test:adr-integration` for the real dev ADR) and the browser tests
  (Playwright, `npm run test:e2e`). CI starts the stack for the integration and browser tests with stand-ins for ADR and
  the error-report flow: `STUBS=1 ./scripts/dev.sh up` (see [frontend/README.md](frontend/README.md))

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
`backend/app/core/config.py` and [backend/README.md](backend/README.md)): at least the database (`HINT_DB_HOST`,
`HINT_DB_PASSWORD`, ...), `HINT_HINTR_URL`, `HINT_APPLICATION_URL`, Auth0 and the session encryption keys. It expects
the uploads folder at `/uploads` and hintr's results at `/results`, shared with hintr at the same paths. The deployment
is in [hint-deploy-azure](https://github.com/hivtools/hint-deploy-azure).

To try a built image with the dev stack's dependencies (`./scripts/dev.sh deps`):

```
docker run --rm -p 8080:8080 --network hint_default -v "$PWD/.dev/uploads:/uploads" -v "$PWD/.dev/results:/results" \
  -e HINT_DB_HOST=db -e HINT_HINTR_URL=http://hintr:8888 -e HINT_ENVIRONMENT=development \
  -e HINT_DEV_USERS=test.user@example.com ghcr.io/hivtools/hint:main
```
