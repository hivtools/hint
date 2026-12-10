# hint-py conventions

The Python API that replaces the Kotlin app. `README.md` has the layout, setup and commands. This file holds the
conventions the code does not show on its own.

## One job per file

Each kind of module has one job. Put new code where its job is.

- **Router** (`app/routers/`): all the HTTP. It reads the request, calls services, and turns their result into the
  response: status codes, redirects, cookies, headers. When two routes share HTTP steps, they share a private helper in
  the router module (as `_log_in_and_go_home` in `routers/login.py`).
- **Service** (`app/services/`): the rules. It takes and returns plain data and raises `HintError` subclasses for
  failures. It works without `Request`, `Response` or cookies, so its tests call it directly.
- **Repository** (`app/db/`): reads and writes rows. It compares columns with the values it is given, and the service
  decides what those values are.
- **Client** (`app/clients/`): one outside HTTP service (hintr, ADR, Auth0, GitHub), its protocol and its errors.
- **Storage** (`app/storage/`): the files on the share. `UploadStorage` is the only module that knows where a stored
  file lives.
- **Core** (`app/core/`): what everything shares: settings (`SettingsDep`), dependencies, errors, the session cookie
  (`core/session_cookie.py`).

Use these words for kinds of module: router, service, repository, client, storage, core.

## Names

- A service is `<thing>_service.py` with a `<Thing>Service` class, e.g. `web_sessions_service.py` /
  `WebSessionsService`.
- A module speaks the language of its own job. The sessions service says `session_id` and `session_max_age`, and the
  words `cookie` and `browser` belong to the HTTP code.
- One plain name for each concept, used everywhere. A session has `expires_at`: the column, the field, and what the
  query filters on. How it is moved on lives inside the one method that moves it (`extend`), and the rest of the code
  and comments just say `expires_at`.

## Depth

- A module earns its place by hiding work behind a small interface. A class whose methods each just pass a call on
  (read the clock, call another module, set a cookie) becomes plain functions, or moves into its callers.
- Each rule lives in one place. When the database must filter by a rule, store the rule's result in a column and
  compare with it (`expires_at > now`), so the rule is written once, in Python.

## Tests

- Test through the real interface: the endpoints, with the in-process fakes of hintr, ADR, Auth0, GitHub and Teams at
  the httpx transport (`tests/hintr.py`, `tests/adr.py`, ...). Services with no HTTP are also tested directly.
- Observe behaviour through real endpoints (e.g. `GET /me` for who a request is from) rather than routes that exist
  only for the tests.
- Done means `./dev lint backend` and `./dev test backend` pass.

## Comments and docs

- Plain, simple English that says why. Python comments explain the Python code on its own terms, without comparing it
  with Kotlin.
- Where Python answers differently from Kotlin, write it down as a D-entry in `docs/porting-checklist.md` ("Differences
  from Kotlin").
- When a change renames or moves something, update `README.md`, `docs/login-and-sessions.md` and the D-entries that
  name it.

## Kotlin still shares the database

The schema belongs to the Kotlin migrations (hint-db), and Kotlin still runs against the same database. Schema changes
to shared tables wait in "Deferred until Kotlin is gone" in `docs/porting-checklist.md`. Tables that only Python uses
(`web_session`, `web_session_guest_version`) can change now.

## Contract tests

The goldens in `contract-tests/goldens` are the Kotlin baseline, so they stay as recorded from Kotlin. When a step
differs for a reason that is not behaviour (such as how the test logs in), change the harness so the step is setup and
not compared. Record real differences as D-entries.

## Pull requests

Until the switch-over, branch from `hint-py` and open pull requests against `hint-py`.
