# /// script
# requires-python = ">=3.12"
# # Tab completion uses Typer's internals (see the end of this file), so the version is fixed
# dependencies = ["typer==0.29.3"]
# ///
"""The development commands of hint: `./dev <command>` (`dev <command>` in Windows' cmd or PowerShell).

`./dev` runs this file with `uv run`, which installs Typer the first time. `./dev --help` lists the commands, and
`./dev <command> --help` says more about one.
"""

import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any, NoReturn

import typer
from typer.core import TyperGroup

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"
BACKEND = ROOT / "backend"
# The pre-commit config is at the root, but it only checks backend/
PRE_COMMIT = ["uv", "run", "pre-commit"]
PRE_COMMIT_CONFIG = ["-c", "../.pre-commit-config.yaml"]

# The commands for every day come first in `./dev --help`, and the others after them
COMMON_COMMANDS = ["install", "up", "down", "logs", "test", "lint"]


class HelpGroup(TyperGroup):
    """Lists the commands in two groups, each with its whole one-line description."""

    def format_commands(self, ctx: Any, formatter: Any) -> None:
        rows = {name: command.get_short_help_str(limit=1000) for name, command in self.commands.items()}
        others = [name for name in rows if name not in COMMON_COMMANDS]
        for title, names in (("Commands", COMMON_COMMANDS), ("Other commands", others)):
            with formatter.section(title):
                formatter.write_dl([(name, rows[name]) for name in names])


app = typer.Typer(
    cls=HelpGroup,
    help=__doc__.split("\n\n")[0],
    context_settings={"max_content_width": 120},
    no_args_is_help=True,
    add_completion=False,
    pretty_exceptions_enable=False,
    rich_markup_mode=None,
)


# ---- running things


def run(*cmd: str, cwd: Path = ROOT, env: dict[str, str] | None = None, check: bool = True) -> int:
    """Runs a command, with the output on this terminal. Stops `./dev` with the command's exit code if it fails."""
    # On Windows, npm is npm.cmd, which subprocess does not find from "npm" alone
    exe = shutil.which(cmd[0])
    if exe is None:
        fail(f"cannot find `{cmd[0]}`. Is it installed, and on your PATH?")
    try:
        code = subprocess.call([exe, *cmd[1:]], cwd=cwd, env={**child_env(), **(env or {})})
    except KeyboardInterrupt:
        code = 130
    if check and code != 0:
        raise typer.Exit(code)
    return code


def child_env() -> dict[str, str]:
    """This environment without the venv that `uv run scripts/dev.py` made for Typer, so that `uv run` in backend/ uses the
    backend's venv without a warning."""
    env = {name: value for name, value in os.environ.items() if name != "VIRTUAL_ENV"}
    script_bin = str(Path(sys.prefix) / ("Scripts" if sys.platform == "win32" else "bin"))
    env["PATH"] = os.pathsep.join(p for p in env.get("PATH", "").split(os.pathsep) if p != script_bin)
    return env


def fail(message: str, code: int = 1) -> NoReturn:
    typer.echo(f"dev: {message}", err=True)
    raise typer.Exit(code)


def npm(*args: str, env: dict[str, str] | None = None) -> None:
    run("npm", *args, cwd=FRONTEND, env=env)


def uv(*args: str) -> None:
    run("uv", *args, cwd=BACKEND)


# ---- the stack: docker-compose.yml, with the ports and folders of this stack


@dataclass
class Start:
    """How `up` and `deps` start the stack (their options). The other commands use the defaults."""

    real_model: bool = False
    stubs: bool = False
    auth0: bool = False
    otel: bool = False
    pull: bool = True
    hintr_version: str | None = None
    # None: on Windows only
    watch_polling: bool | None = None


class Stack:
    """One stack = one set of ports, folders and containers. PORT_OFFSET, from your shell, makes a second one: it is an
    environment variable, not an option, because every command (up, down, logs, test, ...) must use the same stack."""

    def __init__(self, start: Start | None = None) -> None:
        start = start or Start()
        self.start = start
        offset = int(os.environ.get("PORT_OFFSET", "0"))
        suffix = "" if offset == 0 else f"-{offset}"
        self.project = f"hint{suffix}"
        # docker-compose.yml takes the folder relative to itself, which docker understands on every OS
        self.dev_dir = f"./.dev{suffix}"
        self.state = ROOT / f".dev{suffix}"

        polling = start.watch_polling if start.watch_polling is not None else sys.platform == "win32"

        def port(name: str, default: int) -> str:
            return os.environ.get(name) or str(default + offset)

        self.otel = start.otel
        self.stubs = start.stubs
        self.db_port = port("DB_PORT", 5432)
        self.hintr_port = port("HINTR_PORT", 8888)
        self.app_port = port("APP_PORT", 8080)
        self.vite_port = port("VITE_PORT", 5173)
        self.otel_ui_port = port("OTEL_UI_PORT", 18888)
        self.env = {
            "DEV_DIR": self.dev_dir,
            "DB_PORT": self.db_port,
            "HINTR_PORT": self.hintr_port,
            "APP_PORT": self.app_port,
            "VITE_PORT": self.vite_port,
            "OTEL_UI_PORT": self.otel_ui_port,
            "OTEL_PORT": port("OTEL_PORT", 4317),
            "OTEL_HTTP_PORT": port("OTEL_HTTP_PORT", 4318),
            "HINTR_VERSION": start.hintr_version or (ROOT / "scripts" / "hintr_version").read_text().strip(),
            # Docker Desktop on Windows does not tell the containers about changes to the files on C:, so the API and
            # the dev server look for them every so often instead
            "WATCH_POLLING": "true" if polling else "",
            # The Python API sends its logs and traces to the dashboard (the `otel` service), and so does hintr
            "OTEL": "1" if self.otel else "",
            "HINTR_TRACES_EXPORTER": "otlp" if self.otel else "none",
            # A change recreates the `frontend` container at the next `up`, which then installs the new packages
            "PACKAGE_LOCK_SHA256": hashlib.sha256((FRONTEND / "package-lock.json").read_bytes()).hexdigest(),
            "USE_MOCK_MODEL": "false" if start.real_model else "true",
        }
        if self.stubs:
            self.env |= {
                "HINT_ADR_URL": "http://stubs:8080/adr/",
                "HINT_ADR_API_KEY": "stub-key",
                "HINT_ISSUE_REPORT_URL": "http://stubs:8080/freshdesk",
                "HINT_FRESHDESK_API_KEY": "stub-key",
            }
        if start.auth0:
            self.env |= auth0_env(self.state)

    @property
    def optional_profiles(self) -> list[str]:
        """The profiles that the options ask for."""
        return [name for name, on in (("otel", self.otel), ("stubs", self.stubs)) if on]

    def compose_cmd(self, *args: str, profiles: list[str]) -> list[str]:
        profile_args = [arg for name in profiles for arg in ("--profile", name)]
        compose_file = str(ROOT / "docker-compose.yml")
        return ["docker", "compose", "-p", self.project, "-f", compose_file, *profile_args, *args]

    def compose(self, *args: str, profiles: list[str], check: bool = True) -> int:
        return run(*self.compose_cmd(*args, profiles=profiles), env=self.env, check=check)

    def services(self) -> list[str]:
        cmd = self.compose_cmd("config", "--services", profiles=EVERY_PROFILE)
        result = subprocess.run(cmd, capture_output=True, text=True, env={**child_env(), **self.env}, check=False)
        return result.stdout.split()

    def make_dirs(self) -> None:
        # Before the containers start: docker would make a missing folder that it mounts, as root
        (self.state / "uploads").mkdir(parents=True, exist_ok=True)
        (self.state / "results").mkdir(parents=True, exist_ok=True)
        # The `backend` container mounts the front-end build, and the `frontend` container mounts a volume over
        # node_modules. Made now, so that they belong to you and not to root.
        (FRONTEND / "dist").mkdir(exist_ok=True)
        (FRONTEND / "node_modules").mkdir(exist_ok=True)

    def pull(self, profiles: list[str]) -> None:
        if self.start.pull:
            self.compose("pull", "-q", "--ignore-buildable", profiles=profiles)


# Every profile of docker-compose.yml, so that `down` and `logs` see every container
EVERY_PROFILE = ["app", "frontend", "otel", "stubs"]


def wait_http(label: str, url: str, seconds: int) -> None:
    typer.echo(f"waiting for {label} ", nl=False)
    for _ in range(seconds):
        try:
            with urllib.request.urlopen(url, timeout=2):
                typer.echo("ok")
                return
        except OSError:  # not answering yet, or an error status
            typer.echo(".", nl=False)
            time.sleep(1)
    typer.echo()
    fail(f"{label} did not answer at {url} (see `./dev logs`)")


# ---- login with Auth0 (`up --auth0`), as the staging app does


AVENIR_AUTH_URL = "https://api.authadmin.avenirhealth.org/v1/api/roles/fetchuserskeys"
# The staging app's Auth0 application (hint-deploy-azure, config/environments.json): its tenant and audience are there,
# and its id and secret are on the Avenir auth server, under these names. It goes with the dev ADR, which the stack
# uses already.
AUTH0_DOMAIN = "dev-udfgla0l.eu.auth0.com"
AUTH0_AUDIENCE = "https://dev.adr.fjelltopp.org"
AUTH0_SECRETS = {
    "HINT_AUTH0_CLIENT_ID": "AVENIR_NM_OAUTH2_CLIENT_ID_STAGING",
    "HINT_AUTH0_CLIENT_SECRET": "AVENIR_NM_OAUTH2_CLIENT_SECRET_STAGING",
}


def fetch_avenir_secrets(*names: str) -> dict[str, str]:
    """The values of these secrets on the Avenir auth server, which gives them for the AVENIR_ACCESS_TOKEN in your
    shell. Never print them."""
    token = os.environ.get("AVENIR_ACCESS_TOKEN")
    if not token:
        fail("--auth0 reads the secrets of Auth0 from the Avenir auth server: set AVENIR_ACCESS_TOKEN in your shell.")
    request = urllib.request.Request(
        AVENIR_AUTH_URL,
        data=json.dumps({"keyAccessToken": token}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            content = json.load(response)
    except urllib.error.HTTPError as e:
        fail(f"the Avenir auth server answered HTTP {e.code} (is AVENIR_ACCESS_TOKEN right?)")
    except urllib.error.URLError as e:
        fail(f"cannot reach the Avenir auth server ({AVENIR_AUTH_URL}): {e.reason}")
    except ValueError:
        fail("the answer of the Avenir auth server is not JSON")
    values = {key["name"]: key["value"] for key in content.get("keys", []) if key.get("name") in names}
    missing = [name for name in names if not values.get(name)]
    if missing:
        fail(f"the Avenir auth server has no {', '.join(missing)} for your AVENIR_ACCESS_TOKEN")
    return values


def auth0_env(state: Path) -> dict[str, str]:
    """The settings of the API for a login with the staging app's Auth0 application, instead of the dev login."""
    secrets = fetch_avenir_secrets(*AUTH0_SECRETS.values())
    return {
        "HINT_DEV_USERS": "",
        "HINT_AUTH0_DOMAIN": AUTH0_DOMAIN,
        "HINT_AUTH0_AUDIENCE": AUTH0_AUDIENCE,
        **{setting: secrets[name] for setting, name in AUTH0_SECRETS.items()},
        "HINT_SESSION_ENCRYPTION_KEYS": session_encryption_key(state),
    }


def session_encryption_key(state: Path) -> str:
    """The Fernet key that encrypts the users' Auth0 tokens in the database. Kept in the stack's folder, so that the
    logins survive a restart of the API; `down` deletes it with the database."""
    path = state / "session-encryption-key"
    if not path.is_file():
        state.mkdir(parents=True, exist_ok=True)
        # What Fernet.generate_key() does
        path.write_text(base64.urlsafe_b64encode(os.urandom(32)).decode())
    return path.read_text().strip()


# ---- the front-end build


def frontend_build_is_stale() -> bool:
    """True when frontend/dist is missing, or older than a file that goes into it."""
    built = FRONTEND / "dist" / "index.html"
    if not built.is_file():
        return True
    sources = [FRONTEND / name for name in ("index.html", "package-lock.json", "vite.config.ts")]
    for folder in ("src", "public"):
        sources.extend(path for path in (FRONTEND / folder).rglob("*") if path.is_file())
    newest = max(path.stat().st_mtime for path in sources if path.exists())
    return newest > built.stat().st_mtime


def ensure_frontend_packages() -> None:
    if not (FRONTEND / "node_modules" / ".package-lock.json").is_file():
        npm("ci", "--no-audit", "--no-fund")


def build_frontend() -> None:
    ensure_frontend_packages()
    npm("run", "build")


# ---- commands


@app.command(short_help="Install the dependencies on your machine, and the git hook.")
def install() -> None:
    """Install the dependencies of the backend (uv sync) and of the front end (npm ci), and the git hooks."""
    uv("sync")
    npm("ci", "--no-audit", "--no-fund")
    run(*PRE_COMMIT, "install", *PRE_COMMIT_CONFIG, cwd=BACKEND)


RealModel = Annotated[
    bool,
    typer.Option(
        "--real-model", help="hintr runs the real Naomi model instead of the mock one. A fit then takes minutes."
    ),
]
NoPull = Annotated[
    bool, typer.Option("--no-pull", help="Do not pull the latest images of hintr, the database, ... first.")
]
HintrVersion = Annotated[
    str | None,
    typer.Option(
        "--hintr-version", metavar="TAG", help="Run this hintr image (e.g. a branch), not scripts/hintr_version."
    ),
]


@app.command(short_help="Start the stack, with hot reload: http://localhost:5173")
def up(
    built: Annotated[
        bool,
        typer.Option(
            "--built",
            help="The front end as it is deployed: built into frontend/dist (when it is out of date) and served by "
            "the API on :8080, with no Vite dev server and no hot reload for it. CI uses this for the integration and "
            "browser tests.",
        ),
    ] = False,
    real_model: RealModel = False,
    stubs: Annotated[
        bool,
        typer.Option(
            "--stubs",
            help="Stand-ins for ADR (no datasets) and Freshdesk (scripts/stubs.py) instead of the real ones, "
            "as in CI.",
        ),
    ] = False,
    auth0: Annotated[
        bool,
        typer.Option(
            "--auth0",
            help="Log in with Auth0 (single sign-on), as the staging app does, instead of the dev user buttons. ADR is "
            "then called as you. It reads the secrets from the Avenir auth server, with AVENIR_ACCESS_TOKEN from your "
            "shell.",
        ),
    ] = False,
    no_otel: Annotated[bool, typer.Option("--no-otel", help="No OpenTelemetry dashboard.")] = False,
    no_pull: NoPull = False,
    hintr_version: HintrVersion = None,
    watch_polling: Annotated[
        bool | None,
        typer.Option(
            "--watch-polling/--no-watch-polling",
            show_default=False,
            help="Look for changed files every half second, instead of waiting to be told. The default on Windows, "
            "where docker is not told about changes to files on C:.",
        ),
    ] = None,
) -> None:
    """Start the whole stack: postgres (migrated, with the dev users), redis, hintr (mock model), the Python API and
    the Vite dev server. The API and the front end reload when you change their code. Run it again after a change to
    the dependencies (uv.lock, package-lock.json): it installs them in the containers.

    Browse to http://localhost:5173 (the hot-reloaded front end) and log in with a dev user button.

    PORT_OFFSET=10000 in your shell gives a second, independent stack: every port and folder is shifted by the offset.
    Set it for the other commands too (down, logs, test, ...), e.g. with `export PORT_OFFSET=10000` in that terminal.
    """
    if auth0 and stubs:
        fail("--auth0 and --stubs do not go together: the users of Auth0 are on the real ADR, not the stand-in.", 2)
    start = Start(real_model, stubs, auth0, not no_otel, not no_pull, hintr_version, watch_polling)
    stack = Stack(start)
    profiles = ["app", *([] if built else ["frontend"]), *stack.optional_profiles]
    stack.pull(profiles)
    stack.make_dirs()
    if built and frontend_build_is_stale():
        typer.echo("building the front end (frontend/dist is missing or out of date)")
        build_frontend()
    stack.compose("up", "-d", "--build", "--wait", profiles=profiles)
    wait_http("the Python API", f"http://127.0.0.1:{stack.app_port}/me", 60)
    login = "log in with single sign-on" if auth0 else "log in with a dev user button"
    if built:
        typer.echo(f"Ready: http://localhost:{stack.app_port}  (the built front end; {login})")
    else:
        typer.echo(f"Ready: http://localhost:{stack.vite_port}  (hot reload; {login})")
        typer.echo(f"       The API is on :{stack.app_port}, and serves the last `./dev build` there.")
    if auth0:
        typer.echo(f"       Auth0 sends you back to :{stack.app_port} after the login. The login works on both ports.")
    model = "the real model" if real_model else "mock model"
    typer.echo(f"       hintr :{stack.hintr_port} ({model}), postgres :{stack.db_port}")
    if stack.otel:
        typer.echo(f"OpenTelemetry dashboard (the Python API and hintr): http://localhost:{stack.otel_ui_port}")


@app.command(short_help="Start only postgres, redis and hintr.")
def deps(real_model: RealModel = False, no_pull: NoPull = False, hintr_version: HintrVersion = None) -> None:
    """Start only postgres (migrated, with the dev users), redis and hintr: e.g. for the backend tests on Postgres, or
    for `./dev backend`."""
    stack = Stack(Start(real_model=real_model, pull=not no_pull, hintr_version=hintr_version))
    stack.pull([])
    stack.make_dirs()
    stack.compose("up", "-d", "--wait", profiles=[])
    typer.echo(f"Ready: postgres :{stack.db_port}, hintr :{stack.hintr_port}")


@app.command(short_help="Stop the stack and delete its data.")
def down() -> None:
    """Stop and remove everything `up` started: the containers, the database, and the uploads and results.

    It keeps the front-end packages of the `frontend` container (a docker volume), so the next `up` starts quickly.
    """
    stack = Stack()
    every = EVERY_PROFILE
    # The database and redis go, so the uploads and results of this stack are orphans: delete them. From inside the
    # hintr container, because hintr writes the results as root.
    stack.compose("exec", "-T", "hintr", "sh", "-c", "rm -rf /results/* /uploads/*", profiles=every, check=False)
    # `rm -v` removes the containers with their anonymous volumes (the database, redis). Not `down -v`, which would
    # also remove the named volume of the front-end packages.
    stack.compose("rm", "--stop", "--force", "-v", profiles=every)
    stack.compose("down", "--remove-orphans", profiles=every)
    shutil.rmtree(stack.state, ignore_errors=True)
    if stack.state.exists():
        typer.echo(f"could not delete everything in {stack.state} (files written by hintr as root?)", err=True)
    typer.echo("stack removed")


@app.command(short_help="Follow the logs of the stack, or of one container.")
def logs(
    service: Annotated[
        str | None,
        typer.Argument(help="backend, frontend, hintr, db, redis, ...", autocompletion=lambda: Stack().services()),
    ] = None,
) -> None:
    """Follow the logs of every container of the stack, or of one."""
    stack = Stack()
    if service is None:
        stack.compose("logs", "-f", profiles=EVERY_PROFILE)
        return
    services = stack.services()
    if service not in services:
        fail(f"unknown container '{service}'. Use one of: {' '.join(services)}", 2)
    stack.compose("logs", "-f", "--tail", "50", service, profiles=EVERY_PROFILE)


@app.command(short_help="Run the Vite dev server on your machine, not in docker.")
def frontend() -> None:
    """Run the Vite dev server on this machine (not in docker), against the API of the stack. `./dev up` runs one in
    docker already: this is for when you want it outside, e.g. with `./dev up --built`."""
    stack = Stack()
    ensure_frontend_packages()
    npm("run", "dev", env={"HINT_BACKEND_URL": f"http://localhost:{stack.app_port}"})


@app.command(short_help="Build the front end for the API to serve on :8080.")
def build() -> None:
    """Build the front end into frontend/dist, which the API serves on :8080 (type check and build at the same
    time)."""
    build_frontend()


@app.command(short_help="Run the Python API on your machine, not in docker.")
def backend(
    otel: Annotated[bool, typer.Option("--otel", help="Send the logs and traces to the local dashboard.")] = False,
) -> None:
    """Run the Python API on this machine (not in docker) with auto reload, on :8000. Interactive API docs at /docs.
    It needs postgres, redis and hintr: `./dev deps`."""
    fastapi = ["fastapi", "dev", "app/main.py"]
    # Development, unless your shell says otherwise: a production API does not start without the settings of a deployment
    env = {"HINT_ENVIRONMENT": os.environ.get("HINT_ENVIRONMENT", "development")}
    if not otel:
        run("uv", "run", *fastapi, cwd=BACKEND, env=env)
        return
    stack = Stack()
    stack.compose("up", "-d", "--wait", "otel", profiles=["otel"])
    typer.echo(f"Dashboard: http://localhost:{stack.otel_ui_port}")
    env |= {
        "OTEL_SERVICE_NAME": "hint",
        "OTEL_PYTHON_LOGGING_AUTO_INSTRUMENTATION_ENABLED": "true",
        "OTEL_EXPORTER_OTLP_ENDPOINT": f"http://localhost:{stack.env['OTEL_PORT']}",
    }
    run("uv", "run", "opentelemetry-instrument", *fastapi, cwd=BACKEND, env=env)


class Part(StrEnum):
    frontend = "frontend"
    backend = "backend"


@app.command(short_help="Lint, format and type check, fixing what can be fixed.")
def lint(
    part: Annotated[Part | None, typer.Argument(help="Only this part. Both when left out.")] = None,
    check: Annotated[bool, typer.Option("--check", help="Do not change any file, only report (as CI does).")] = False,
) -> None:
    """Lint, format and type check, fixing what can be fixed. The backend runs the pre-commit hooks over every file
    (they always fix what they can), and checks that uv.lock is up to date."""
    if part in (None, Part.backend):
        uv("lock", "--check")
        run(*PRE_COMMIT, "run", "-a", *PRE_COMMIT_CONFIG, cwd=BACKEND)
    if part in (None, Part.frontend):
        npm("run", "lint:check" if check else "lint")
        npm("run", "type-check")


class Tests(StrEnum):
    frontend = "frontend"
    backend = "backend"
    integration = "integration"
    e2e = "e2e"
    adr = "adr"
    adr_integration = "adr-integration"
    github = "github"


TESTS_HELP = """Run tests: these, or the unit tests of both the backend and the front end when no name is given.

\b
  backend           pytest, with coverage
  frontend          the front-end unit tests (Vitest), once
  integration       the front end against the API of the stack (`./dev up`)
  e2e               Playwright, against the built front end (`./dev up --built`)
  adr               the backend against the real dev ADR (needs ADR_TEST_KEY, and an IP address that the dev ADR
                    accepts or ADR_WAF_BYPASS_SECRET)
  adr-integration   the front end against the stack and the real dev ADR (`./dev up`, with ADR_TEST_KEY)
  github            the backend against the real GitHub API (needs HINT_GITHUB_TEST_TOKEN)"""


@app.command(
    help=TESTS_HELP,
    short_help="Run the unit tests, or other tests by name.",
    context_settings={"allow_extra_args": True, "ignore_unknown_options": True},
    epilog="Anything after the name goes to the test runner, e.g. `./dev test backend -k login` or "
    "`./dev test e2e smoke.spec.ts`.",
)
def test(
    ctx: typer.Context, tests: Annotated[Tests | None, typer.Argument(show_choices=False, metavar="[NAME]")] = None
) -> None:
    extra = list(ctx.args)
    if tests is None and extra:
        fail("name the tests that the extra arguments are for, e.g. `./dev test backend -k login`", 2)
    stack = Stack()
    # The tests that call the stack find it at these addresses, which PORT_OFFSET changes
    app_url = {"HINT_APP_URL": f"http://localhost:{stack.app_port}", "baseURL": f"http://localhost:{stack.app_port}"}
    app_url = {name: os.environ.get(name, value) for name, value in app_url.items()}
    pytest = ["uv", "run", "pytest"]
    match tests:
        case None:
            run(*pytest, "--cov", "--cov-report=term-missing", "--cov-report=xml", cwd=BACKEND)
            npm("run", "test:unit", "--", "--run")
        case Tests.backend:
            run(*pytest, "--cov", "--cov-report=term-missing", "--cov-report=xml", *extra, cwd=BACKEND)
        case Tests.frontend:
            npm("run", "test:unit", "--", "--run", *extra)
        case Tests.integration:
            npm("run", "test:integration", "--", *extra, env=app_url)
        case Tests.e2e:
            if frontend_build_is_stale():
                typer.echo("warning: frontend/dist is missing or out of date (`./dev build`)", err=True)
            npm("run", "test:e2e", "--", *extra, env=app_url)
        case Tests.adr:
            run(*pytest, "-m", "adr_live", *extra, cwd=BACKEND)
        case Tests.adr_integration:
            npm("run", "test:adr-integration", "--", *extra, env=app_url)
        case Tests.github:
            run(*pytest, "-m", "github_live", *extra, cwd=BACKEND)


@app.command(short_help="Build the docker image that is deployed.")
def image(tag: Annotated[str, typer.Option(help="The tag of the image.")] = "hint") -> None:
    """Build the docker image that is deployed: the Python API with the built front end."""
    run("docker", "build", "-f", "docker/Dockerfile", "-t", tag, ".")


# ---- tab completion
#
# The shell asks `./dev` for completions by running it with COMPLETE_VAR set, and Typer answers. Typer's own
# --install-completion cannot be used: it names everything after the program, and "./dev" makes an invalid variable
# name. So these scripts are ours. Each runs `./dev` (or `dev` on your PATH) only when it is hint's: pressing Tab after
# another project's ./dev must not run that one.

COMPLETE_VAR = "_DEV_COMPLETE"

BASH_SCRIPT = r"""# Tab completion for hint's ./dev (written by `./dev --install-completion`)
_hint_dev_completion() {
    local cmd
    cmd=$(command -v -- "$1") || return 0
    [ -f "$(dirname -- "$cmd")/scripts/dev.py" ] || return 0
    local IFS=$'\n'
    COMPREPLY=( $(env COMP_WORDS="${COMP_WORDS[*]}" COMP_CWORD="$COMP_CWORD" _DEV_COMPLETE=complete_bash "$cmd") )
}
complete -o default -F _hint_dev_completion ./dev dev
"""

ZSH_SCRIPT = r"""# Tab completion for hint's ./dev (written by `./dev --install-completion`)
if (( ! $+functions[compdef] )); then
    autoload -Uz compinit && compinit
fi
_hint_dev_completion() {
    local cmd
    cmd=$(command -v -- "${words[1]}") || return 0
    [[ -f "${cmd:h}/scripts/dev.py" ]] || return 0
    eval $(env _TYPER_COMPLETE_ARGS="${words[1,$CURRENT]}" _DEV_COMPLETE=complete_zsh "$cmd")
}
compdef _hint_dev_completion ./dev dev
"""

# The script, and the startup file that sources it, for each shell
COMPLETION_FILES = {
    "bash": (BASH_SCRIPT, ".bash_completions/hint-dev.sh", ".bashrc"),
    "zsh": (ZSH_SCRIPT, ".zsh_completions/hint-dev.zsh", ".zshrc"),
}


def install_completion(install: bool) -> None:
    if not install:
        return
    shell = Path(os.environ.get("SHELL", "")).name.removesuffix(".exe")  # Git Bash on Windows: /usr/bin/bash.exe
    if shell not in COMPLETION_FILES:
        fail(f"tab completion is only for bash and zsh, and your shell is {shell or 'not known ($SHELL is empty)'}.")
    script, script_path, rc_path = COMPLETION_FILES[shell]
    script_file = Path.home() / script_path
    script_file.parent.mkdir(parents=True, exist_ok=True)
    script_file.write_text(script, newline="\n")  # not CRLF on Windows: bash cannot read it
    rc_file = Path.home() / rc_path
    line = f"source ~/{script_path}"
    if line not in (rc_file.read_text() if rc_file.exists() else ""):
        with rc_file.open("a", newline="\n") as rc:
            rc.write(f"\n# Tab completion for hint's ./dev\n{line}\n")
    typer.echo(f"Tab completion for {shell} is in ~/{script_path}, which ~/{rc_path} sources. Open a new terminal.")
    raise typer.Exit()


@app.callback()
def main(
    _install: Annotated[
        bool,
        typer.Option(
            "--install-completion",
            is_eager=True,
            expose_value=False,
            callback=install_completion,
            help="Install tab completion of the commands, options, test names and containers (bash or zsh).",
        ),
    ] = False,
) -> None:
    pass


if __name__ == "__main__":
    # The answers to the shell's questions (Typer does this itself only with add_completion, see above)
    from typer._completion_classes import completion_init

    completion_init()
    if os.environ.get(COMPLETE_VAR):
        sys.stdout.reconfigure(newline="\n")  # On Windows, a \r would end each answer and become part of it
    app(prog_name="./dev", complete_var=COMPLETE_VAR)
