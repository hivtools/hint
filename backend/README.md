# hint backend

Python (FastAPI) backend for hint. It logs users in (Auth0, or the dev login in development) and keeps their sessions
in Postgres: see `docs/login-and-sessions.md` and `app/services/web_sessions_service.py`.

### Prerequisites

* [uv](https://docs.astral.sh/uv/) for installing Python, package management
* (Optionally) [make](https://www.gnu.org/software/make/). Should be installed by default, except on windows, where it is easiest to install it via [Chocolatey](https://chocolatey.org/install) `choco install make`

## Layout

```
app/main.py          creates the FastAPI app and includes the routers
app/core/            what the whole app shares: settings from HINT_* environment variables (config.py), FastAPI
                     dependencies such as who is making the request and the project or version it may use
                     (dependencies.py), the user and the proof that a project or version is theirs (ownership.py),
                     request and response models
                     (schemas.py), the envelope of every answer (responses.py), errors in the format the Vue app
                     expects (errors.py), their translations
                     (messages.py, from the gettext .po files in locale/, read with Babel), where the logs go
                     (logging_setup.py, see Logging below) and the spans of outgoing calls (telemetry.py)
app/db/              engine and session (database.py), SQLAlchemy tables (models.py), and the queries, one repository per
                     group of tables. A repository method that reads or changes a user's project or version takes an
                     `OwnedProject` or `OwnedVersion` (app/core/ownership.py), not an id. The schema is owned by the
                     hint-db migrations (hivtools/hint-db)
app/utils/           small helpers: the clock (in one place so the tests can move it), the encryption of the Auth0
                     access tokens, new ids, zip reading, byte limits, HTTP streams
app/clients/         the HTTP services this API calls: hintr, ADR, GitHub and Auth0
app/storage/         the files on the share: the uploads this API writes, and the results hintr writes
app/services/        the rules that combine repositories, storage and clients (e.g. taking in an input file; every step
                     on projects and versions is in project_service.py, and whether a project or version is the
                     user's in ownership_service.py)
app/routers/         one module per group of endpoints
tests/api/           endpoint tests, through the whole app on an in memory test database
tests/db/            repository and session tests
tests/storage/       tests of the files on the share
tests/               everything else (config, errors, messages, dependencies), shared fixtures in conftest.py
```

## Logging

Log with [structlog](https://www.structlog.org): a short message that does not change, and the details as keyword
arguments (they are fields: searchable in JSON and in OpenTelemetry, not part of the message).

```python
import structlog

log = structlog.get_logger()

log.info("Cloning project", project=project_id, users=emails)
log.error("Unexpected error", code=code, status=500, exc_info=exc)  # an exception that was caught earlier
log.exception("No response from hintr", method=method, path=path)  # inside `except`: adds the traceback
```

Field values should be text, numbers, booleans or lists of those (OpenTelemetry drops other types: use `str(path)`).
A field called `name`, `message`, `args` or another name that Python's `logging` keeps for itself gets an `_` at the
end (`name_`). Tracebacks never show the values of variables, as they could be what users sent.

`app/core/logging_setup.py` (called when the app starts, in the lifespan of `app/main.py`) sends everything in one format: what this API logs, and
what the libraries it uses log (uvicorn, httpx, SQLAlchemy...). structlog gives its messages to Python's `logging`, so
there is one path for all of them, and OpenTelemetry's handler (if it is on) gets each message once. Every level goes
to stdout. Azure App Service labels every stdout line "Informational", so query the `level` of the JSON there
(`parse_json(ResultDescription).level` in `AppServiceConsoleLogs`).

| Setting           | Values                                             | Default | What it does                              |
|-------------------|----------------------------------------------------|---------|-------------------------------------------|
| `HINT_LOG_LEVEL`  | `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL`    | `INFO`  | The lowest level that is logged           |
| `HINT_LOG_FORMAT` | `console`, `json`, `auto`                          | `auto`  | What the logs look like (see below)       |

- `console`: one line for each message, in colour if stdout is a terminal. For reading while you work.
- `json`: one JSON object for each message. For machines (log collectors, `jq`).
- `auto`: `console` in a terminal, `json` when stdout is not one (in a container, a pipe or a file).

```
./dev backend                                  # in a terminal: coloured lines
HINT_LOG_FORMAT=json ./dev backend             # JSON, one object for each message
HINT_LOG_FORMAT=json ./dev backend 2>&1 | jq -R 'fromjson? // .'    # JSON, read with jq (the banner that `fastapi dev` prints is left as it is)
HINT_LOG_LEVEL=debug ./dev backend
```

In the development stack (`./dev up`) the Python API logs in the `console` format, as `docker compose logs`
is not a terminal. `HINT_LOG_FORMAT=json ./dev up` changes that.

In tests, `caplog` sees the messages, and the fields are attributes of the records: `record.getMessage()` is the message
and `record.project` is the field `project`.

### Personal data

A user is an email address, and the logs leave the container (OpenTelemetry sends them to Azure). So do not log an email
or what a user typed (project names, notes, uploaded data). Log ids (project, version, task) and counts instead.

What protects this:

- **The tests.** Every test fails if a message, a field, a traceback or a library's message has the email of a test
  user (`no_personal_data_in_logs` in `tests/conftest.py`). It checks all the requests that the tests make.
- **Database errors** do not have the values of the statement (`hide_parameters` in `app/db/database.py`).
- **The access log** of uvicorn has no query string (`_drop_query_string` in `app/core/logging_setup.py`).
- **The calls that the API makes** are logged by httpx with their address. The value of each secret in its query (the
  token of ADR's storage, `jwt`) is replaced by `REDACTED` (`_redact_outgoing_url` in `app/core/logging_setup.py`), as it is
  in their spans (`app/core/telemetry.py`).
- **No request headers or bodies** are logged, and OpenTelemetry does not collect them unless it is told to.
- **No SQL** is logged.

One thing is logged on purpose: the GitHub login (a public user name) of a developer who asks for a debug zip, so that
there is a record of who downloaded a user's files. GitHub tokens are never logged (the same test checks this).

What does not: a test only catches what the tests do, and the text of an email is easy to miss in free text, so
redacting by pattern would not be a guarantee. Two known gaps: OpenTelemetry's trace of a request has its URL with the
query string (`http.url`; in the spans of the calls that the API makes, secrets are redacted, see `app/core/telemetry.py`), and the messages that hintr gives are logged as they are (`hintr failed`).

### OpenTelemetry, on your machine

OpenTelemetry sends the logs of the API (with their fields as attributes) and a trace of each request to a collector.
Each call that the API makes to hintr, ADR or GitHub is a span in the trace of its request, with its status and time,
so the code does not time or log the calls itself. The value of a secret query parameter in the address of that span is
replaced by `REDACTED`: ADR's storage gets a token in `jwt` (see `app/core/telemetry.py`).
To see them locally there is a dashboard (the [.NET Aspire dashboard](https://learn.microsoft.com/dotnet/aspire/fundamentals/dashboard/standalone), which runs in
Docker, keeps what it gets in memory, has no login and only listens on this machine):

```
./dev backend --otel   # start the dashboard (http://localhost:18888), and run the API as `./dev backend` does, sending to it
                   # Look at "Structured logs" and "Traces". `./dev down` stops the dashboard.
```

In the development stack (`./dev up`) this is on already, and `up` prints the address of the dashboard.
`./dev up --no-otel` starts the stack without it.

To see what would be sent without a dashboard, print it instead:
`OTEL_LOGS_EXPORTER=console OTEL_PYTHON_LOGGING_AUTO_INSTRUMENTATION_ENABLED=true uv run opentelemetry-instrument fastapi dev app/main.py`.

What `./dev backend --otel` does is to start the API with `opentelemetry-instrument` and these settings:

| Variable                                           | Value                     | Why                                        |
|----------------------------------------------------|---------------------------|--------------------------------------------|
| `OTEL_PYTHON_LOGGING_AUTO_INSTRUMENTATION_ENABLED` | `true`                    | Without it the logs are not sent           |
| `OTEL_EXPORTER_OTLP_ENDPOINT`                      | `http://localhost:4317`   | Where to send (gRPC)                       |
| `OTEL_SERVICE_NAME`                                | `hint`                    | The name that the dashboard shows          |

The code needs nothing for this: OpenTelemetry's handler is on the root logger of `logging`, and all logs pass there.

### OpenTelemetry, in production

The code does not change (apart from the one choice in point 3). The image has the OpenTelemetry packages already. What
to do is in the deployment, which is not in this repository ([hint-deploy-azure](https://github.com/hivtools/hint-deploy-azure)):

1. **Start the API with the launcher.** The image's entrypoint (`docker/entrypoint.sh`) does this when
   `OTEL_EXPORTER_OTLP_ENDPOINT` is set: it puts `opentelemetry-instrument` in front of `uvicorn`, and defaults
   `OTEL_PYTHON_LOGGING_AUTO_INSTRUMENTATION_ENABLED` to `true` and `OTEL_SERVICE_NAME` to `hint`. Without the
   endpoint OpenTelemetry stays off: without a collector it logs errors, as it tries to send to `localhost:4317`.
2. **Set the variables**: `OTEL_RESOURCE_ATTRIBUTES=deployment.environment=production`, and
   `OTEL_EXPORTER_OTLP_ENDPOINT` (point 3).
   Keep `HINT_LOG_FORMAT` at `auto` (JSON in a container) so that the container logs are structured as well.
3. **Give it somewhere to send to.** The architecture notes say the monitoring is Log Analytics and Application
   Insights. If the API runs in an Azure Container App, turn on the environment's
   [managed OpenTelemetry agent](https://learn.microsoft.com/azure/container-apps/opentelemetry-agents) with
   Application Insights as the destination (it needs the connection string). The platform then gives the app the
   endpoint (`OTEL_EXPORTER_OTLP_ENDPOINT`, gRPC only). Any other OTLP collector works the same way: set the endpoint.
   If the API runs in App Service, which has no such agent, either run a collector next to it, or use Microsoft's
   [`azure-monitor-opentelemetry`](https://learn.microsoft.com/python/api/overview/azure/monitor-opentelemetry-readme)
   package, which sends straight to Application Insights with `APPLICATIONINSIGHTS_CONNECTION_STRING` (that one is a
   few lines of code in `app/main.py`, and is used instead of `opentelemetry-instrument`).

The fields of each log message arrive as custom properties. For example, an error that a user reports with the code
`u1a2b3c4d` is found by searching for the field `code`, as it is in the log as `code=u1a2b3c4d`.

Log fields can hold personal data (`Cloning project` has the emails of the users). Telemetry leaves the container, so
check a new field before you log it.

## First time setup

```
./dev install          # from the root of the repository
```

This creates the virtual environment (and installs the front end's packages) and installs the git hooks:

- **on commit**: ruff (lint and format), ty (type check) and some file hygiene checks
- **on push**: pytest

## Day to day

The commands are in `./dev` at the root of the repository (see the [main README](../README.md)).

| Command                   | When to run it                                                                        |
|---------------------------|---------------------------------------------------------------------------------------|
| `./dev up`                | The whole stack, with the API in docker, reloading itself when the code changes.      |
| `./dev backend`               | The API on your machine with auto reload, on :8000, against `./dev deps`. Interactive API docs are at `/docs`. |
| `./dev test backend`      | While developing. Runs pytest with coverage (`coverage.xml` is what CI uploads). Extra arguments go to pytest. |
| `./dev lint backend`      | Before pushing. Runs every commit hook over all files, plus a check that `uv.lock` is up to date. |
| `./dev --help`            | List the available commands.                                                          |

Add a dependency with `uv add <package>` (or `uv add --dev <package>` for dev tools) and commit the changed
`pyproject.toml` and `uv.lock`.

### ADR

The endpoints `/adr/datasets`, `/adr/orgs` and others call ADR, the UNAIDS data repository. `POST /adr/pjnz`,
`/adr/shape`, `/adr/population`, `/adr/survey`, `/adr/programme` and `/adr/anc` import a file from ADR into the user's
version, as an upload of that file would (see `app/services/adr_imports.py`).

**Tests.** `./dev test backend` uses a fake ADR (`tests/adr.py`). It is fast, it works without a network, and it can make ADR fail
in ways that the real ADR rarely does. A few more tests call the real dev ADR (`tests/api/test_adr_live.py`). They show
that the real ADR still answers in the way that the fake ADR does. Run them with:

```
export ADR_TEST_KEY=...       # the API key of a test user on the dev ADR (the front end ADR tests use the same variable)
./dev test adr
```

They are skipped if `ADR_TEST_KEY` is not set. The dev ADR only accepts some IP addresses (its Front Door blocks bots), so
these tests fail on CI for now. They only read from ADR. They use the dataset `antarctica-country-estimates-2027` in the
organisation `naomi-development-team`, which needs a release called `Version 1.0`, an output zip, and a PJNZ, a shape and
a population file (the import tests download these three).
The tests of rehydrate (`POST /rehydrate/adr`) use another dataset, `malawi-naomi-data-2020-1`, which is public. The output
zips of the other datasets are restricted to the organisation of their country. Its zip was not made by the web app, so
these tests cannot show a project that is loaded, only that a real zip is downloaded and read and refused.

**Settings.** How the API calls ADR for a user:

| Setting                                                   | Default                           | What it is                                                                         |
|-----------------------------------------------------------|-----------------------------------|------------------------------------------------------------------------------------|
| `HINT_ADR_URL`                                            | `https://dev.adr.fjelltopp.org/`  | The address of ADR. The API calls ADR here, and the browser gets it (`/adr/schemas`). |
| `HINT_ENVIRONMENT`                                        | `production`                      | `development` or `production`. `HINT_ADR_API_KEY` needs `development`.             |
| `HINT_ADR_API_KEY`                                        | (none)                            | Development only. The API key of one user on ADR. It is used for users with no token. |
| `HINT_ADR_SCHEMA_THIS_YEAR`, `HINT_ADR_SCHEMA_LAST_YEAR` | `country-estimates-27`, `-26`     | The type of the datasets of this year and of last year                             |

In a real deployment, every user logs in with single sign-on. Their session keeps their Auth0 access token (encrypted),
and the API calls ADR as that user. When Auth0's token expires, a call to ADR answers 401 and the Vue app sends the user to
the login page. In development, users log in with the dev login and have no token. Set `HINT_ADR_API_KEY` (or
`ADR_TEST_KEY`, which the ADR tests use) in your shell before `./dev up`, and every user calls ADR as the user of
that key. (`./dev up` uses the real dev ADR, unless `--stubs`.) The API does not start with `HINT_ADR_API_KEY` in production, because every user would
then be the same user on ADR.

**Imports.** The browser sends the link of the file, which ADR gave it. The API sends the user's credential only to
`HINT_ADR_URL`, so:

- The host in the link is not used. The file is downloaded from `HINT_ADR_URL`, with the path and the query of the link.
  The browser sends the link, so it could lead to any site. A list of the hosts of ADR is not kept either: the links of
  the dev ADR start with `https://dev-adr.unaids.org/`, not with its address, and a list would need to be kept up to
  date. A link is refused (400) if it is not an http or https address, or if its path is not under the path of
  `HINT_ADR_URL` (which can have a path).
- ADR answers with a redirect to its storage, which is on another address. The API follows it, and does not send the
  credential there. The storage does not need it: the redirect has a short-lived token for the file in its query.
- The extension is checked before the download, and the size limit of the type of file (`INPUT_FILE_TYPES` in
  `app/services/file_types.py`) applies to the download: it stops as soon as it passes the limit, with the same
  413 as an upload.
- The HTTP client of ADR, which every user's calls share, keeps no cookies. A cookie that ADR set for one user would
  otherwise go with the calls of the others.

**Pushing to ADR.** `POST /adr/datasets/{id}/releases` makes a release, and
`POST /adr/datasets/{id}/resource/{resourceType}/{downloadId}` puts a file on ADR as a resource of the dataset
(`app/services/adr_release_service.py` and `app/services/adr_resource_service.py`). The parameters can be in the query or
in a form body: the Vue app sends a form.

- **A release with the name of an old one replaces it, and the old release is deleted first. This cannot be undone.** If
  the new release then fails, the dataset has lost the old one. The user is told that it failed. See D19 in
  [docs/porting-checklist.md](../docs/porting-checklist.md).
- **The file is read from the shared folders and is not copied.** An output is the file of the finished download, found
  in the results folder as the download endpoint finds it. An input file is the version's file in the uploads folder. It
  is read in pieces as it is sent, so a large file is not in memory, and nothing is written, so there is no temporary
  file to clean up. The upload waits up to 220 seconds for ADR's answer (the other calls wait 120), because Azure cancels
  the browser's request after 240 seconds (`UPLOAD_TIMEOUT` in `app/clients/adr_client.py`).
- **A resource that ADR has already, with the same file, is not sent again.** The hash (MD5, in upper case) that ADR has
  is compared with the hash of the file.

**Tests that write to ADR.** `tests/api/test_adr_live_write.py` makes a release and some resources on the real dev ADR.
It is skipped unless both `ADR_TEST_KEY` and `HINT_ADR_TEST_WRITE_DATASET` (the name of a scratch dataset that nobody
else uses) are set, and nothing sets them for `./dev test backend`, `./dev test adr` or CI. Run it by hand, and only on a dataset
that you can spoil: what the tests make stays on the dataset.

### Rehydrate (loading a project from an output zip)

`POST /rehydrate/zip` (an upload) and `POST /rehydrate/adr` (a zip on ADR, which is downloaded as the user, as an import is)
give the Vue app the state and the notes of a project from an output zip, so that it can set the project up
(`app/services/rehydrate_service.py`). A guest may upload a zip. A zip on ADR needs a login.

- Only `info/project_state.json` and `notes.txt` are read. Nothing is extracted and nothing is stored, and the version
  gets no files from it (the Vue app sets them next, with `POST /session/files`).
- A zip is read from a temporary file, in pieces (`app/utils/zip_files.py`), and each entry has a limit
  (`MAX_STATE_BYTES`, `MAX_NOTES_BYTES`), so a zip bomb does not fill the memory. So does the list of the entries
  (`MAX_DIRECTORY_BYTES`). A zip that cannot be read
  has the same answer as a zip with no state: 400 `failedZipRehydrate`.
- The input files that the state names must be in the uploads folder (matched by the name, the last part of the path), and
  hintr must know the model fit and the calibration (`GET /task/{id}/exists`).
- The zip itself has a size limit of 500 MB (`OUTPUT_ZIP` in `app/services/file_types.py`): the upload is stopped at it, with the same 413
  `FILE_TOO_LARGE` as an input file, and so is the download from ADR. The reasons for the number are in D18 of
  [docs/porting-checklist.md](../docs/porting-checklist.md).

### Debug zips (GitHub)

`GET /model/debug/{id}` sends the debug zip of a model run: hintr makes it from the run's input files and options, so
that a developer can run the model again on their own machine. The R function `hintr::download_debug` calls it. It does
not use the hint login. The caller sends a GitHub token (`Authorization: Bearer <token>`), and the API asks GitHub who
the token's user is and whether that user is an active member of one GitHub team (`github_team_member` in
`app/core/dependencies.py`). A classic token needs the `read:org` scope to show the team. The endpoint reads only the token,
never the hint session, so a hint session cannot take the place of the token.

| Setting                      | Default                  | What it is                                                         |
|------------------------------|--------------------------|--------------------------------------------------------------------|
| `HINT_GITHUB_AUTH_ORG`       | (none)                   | The GitHub organisation of the team, for example `hivtools`        |
| `HINT_GITHUB_AUTH_TEAM_SLUG` | (none)                   | The team, as in its URL (`github.com/orgs/<org>/teams/<slug>`), for example `naomi-debug` |
| `HINT_GITHUB_API_URL`        | `https://api.github.com` | The address of the GitHub API. Only tests change it.               |

If the organisation or the team is not set, nobody gets in (403), and GitHub is not called. A real deployment must set
both, normally to `hivtools` and `naomi-debug`.

| The caller sends                                | The answer                    |
|-------------------------------------------------|-------------------------------|
| no `Bearer` token                               | 401 `githubTokenRequired`     |
| a token that GitHub does not accept             | 401 `githubTokenInvalid`      |
| a token of a user who is not an active member   | 403 `notInGitHubTeam`         |
| a token, but GitHub fails or does not answer    | 502 `githubFailed`            |
| a token of a member                             | the zip, or hintr's failure (for example 400 `INVALID_TASK` for a task that hintr does not know) |

Each request calls GitHub twice. Nothing is kept between requests: debug zips are rare, and a token that is revoked
stops working at once.

**Tests.** `./dev test backend` uses a fake GitHub (`tests/github.py`). `./dev test github` calls the real GitHub API with the
token in `HINT_GITHUB_TEST_TOKEN` (`tests/api/test_github_live.py`, skipped without it). It only reads.

### Error reports

`POST /error-report` sends what the user fills in on the "Report an error" form to the support team, and if it names a
project, gives the support user (`HINT_SUPPORT_EMAIL`) a copy of it. Where the report goes is behind `IssueReporter` in
`app/clients/issue_reporter.py`. Today it is a Freshdesk ticket. To send reports somewhere else, add a class
with a `send` method there and return it from `get_issue_reporter`. See D20 in `docs/porting-checklist.md`.

| Setting                  | Default                         | What it is                                                                 |
|--------------------------|---------------------------------|----------------------------------------------------------------------------|
| `HINT_FRESHDESK_URL`     | (none)                          | The address of the Freshdesk helpdesk. Without it, a report is an unexpected error (500). |
| `HINT_FRESHDESK_API_KEY` | (none)                          | The API key of the Freshdesk agent. A secret. Without it, a report is an unexpected error (500). |
| `HINT_SUPPORT_EMAIL`     | `naomi-support@imperial.ac.uk`  | The user that gets a copy of the project. Also shown in the message for unexpected errors. |

The dev stack passes `HINT_FRESHDESK_URL` and `HINT_FRESHDESK_API_KEY` from your shell. Without them, a report is a 500 there.

### Login and sessions

The API logs users in (`app/routers/login.py`) and keeps the sessions in Postgres (`app/services/web_sessions_service.py`, the
tables `web_session` and `web_session_guest_version` from hint-db). The browser has a `hint_session` cookie with a random
id (`app/core/session_cookie.py`), and the table only its SHA-256. Every endpoint gets the user from `Depends(current_user)` (`app/core/dependencies.py`).
A visitor with no session is the guest user. A login lasts 7 days after its last use (30 days at most), a guest's
session 24 hours. The Auth0 access token is encrypted in the table. `docs/login-and-sessions.md` has diagrams of the
flows, the cookies and the timeouts; D22 in `docs/porting-checklist.md` records how they differ from the old app.

Deployed, users log in with Auth0. In development there is no Auth0: the login page has a button for each user in
`HINT_DEV_USERS` (`POST /dev-login`), and the dev stack sets two. `./dev up --auth0` runs the dev stack with Auth0
instead (see the main README).

| Setting                     | Default                           | What it is                                                     |
|-----------------------------|-----------------------------------|----------------------------------------------------------------|
| `HINT_APPLICATION_URL`      | `http://localhost:8080`           | The app as the browser sees it. Auth0 sends the browser back to `<this>/callback/oauth2Client`, and to `<this>/login` after a logout. The cookie is `Secure` if it is https. |
| `HINT_AUTH0_DOMAIN`         | (none)                            | The Auth0 domain, without `https://`. Without it there is no Auth0 button. |
| `HINT_AUTH0_CLIENT_ID`      | (none)                            | The id of the Auth0 application.                               |
| `HINT_AUTH0_CLIENT_SECRET`  | (none)                            | A secret: the secret of the Auth0 application.                 |
| `HINT_AUTH0_AUDIENCE`       | `naomi`                           | The API the access token is for.                               |
| `HINT_AUTH0_SCOPE`          | `openid profile email access:adr` | `access:adr` gives a token that ADR accepts, to call ADR as the user. |
| `HINT_SESSION_ENCRYPTION_KEYS` | (none)                          | A secret, needed with Auth0: the Fernet keys that encrypt the access tokens in `web_session`, comma separated, the one that encrypts first. To change the key, put the new one first and remove the old one 30 days later. Make one with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`. |
| `HINT_DEV_USERS`            | (none)                            | Development only, comma separated. Refused with Auth0, with an https address, or without `HINT_ENVIRONMENT=development`. |

### The page of the app

The Vue app is built in `frontend/` (`./dev build`) to `frontend/dist`. This API serves
that folder: `index.html` for each page of the app (`/`, `/projects`, `/accessibility`, `/privacy`, see
`app/routers/front_end.py`), and the files at `/public/`. The page is the same for everybody. The app asks `GET /me` (the
user, and `HINT_APPLICATION_TITLE`) before it starts.

| Path               | Cache-Control                         | Why                                                                  |
|--------------------|---------------------------------------|----------------------------------------------------------------------|
| The pages          | `no-cache` (with an ETag, so a 304)   | A deploy changes the page: it names the new files.                   |
| `/public/assets/`  | `public, max-age=31536000, immutable` | The names have a hash of the contents, so a new build has new names. |
| Other `/public/`   | (none)                                | Fixed names (images, the favicon, the CSS of the login page).        |
| `/me`              | `no-store`                            | It is different for each cookie.                                     |

The answers of 1 KB or more are gzipped if the browser accepts it (the JSON too), but not
the downloads (`application/octet-stream`) and not files that are compressed already (zip, images).

| Setting                  | Default                     | What it is                                                         |
|--------------------------|-----------------------------|--------------------------------------------------------------------|
| `HINT_STATIC_DIR`        | `../frontend/dist`          | The built front end. The default is right for `./dev backend`.         |
| `HINT_APPLICATION_TITLE` | `Naomi`                     | The title of the app, from `GET /me`.                              |

The dev stack mounts the build output in the container, so a new build is served at once. For hot reload, use the
Vite dev server that `./dev up` starts (http://localhost:5173), which sends everything but the front-end code to this
API.

### Tests on Postgres

By default the tests use an in memory SQLite database, so they need nothing installed. The same tests can run on a real
Postgres, which checks what SQLite cannot (the real schema, the trigger that sets `updated`, foreign keys):

```
docker compose up -d --wait db db-migrate db-users      # from the repository root
HINT_TEST_DB_URL=postgresql+asyncpg://hintuser:changeme@localhost:5432/hint uv run pytest
```

The database is emptied before every test. The tests refuse to run if it has projects in it, unless
`HINT_TEST_DB_RESET=1` is set.

## CI

`.github/workflows/backend.yml` runs on changes under `backend/`:

- `./dev lint backend` on Ubuntu
- the tests on Ubuntu, macOS and Windows, with coverage uploaded to Codecov from Ubuntu
