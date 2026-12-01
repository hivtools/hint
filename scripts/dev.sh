#!/usr/bin/env bash
# One development environment, which is also what the contract tests run against.
#
#   scripts/dev.sh up [--rebuild]                 everything: postgres, redis, hintr (mock model), the Python API, the
#                                                 nginx front door on :8080, and the stubs the tests use. Browse to
#                                                 http://127.0.0.1:8080 and log in with a dev user button
#   scripts/dev.sh up --no-proxy [--rebuild]      the old Kotlin app alone on :8080 instead of Python and nginx, to
#                                                 compare with it or record the contract goldens from it
#   scripts/dev.sh down                           stop and remove everything `up` started (containers, volumes)
#   scripts/dev.sh restart-app                    rebuild and restart the Kotlin app (--no-proxy only)
#   scripts/dev.sh logs [name]                    follow the logs. Without a name: the stubs, the Kotlin app if it runs,
#                                                 and all the containers. With one: kotlin (or app), kotlin-sso, stubs,
#                                                 or a container (db, redis, hintr, python, proxy, ...)
#                                                 The logs and traces of the Python API, and hintr's traces, go to a
#                                                 local OpenTelemetry dashboard, http://127.0.0.1:18888
#                                                 (OTEL=0 scripts/dev.sh up: no dashboard)
#   scripts/dev.sh deps                           only postgres, redis and hintr
#   scripts/dev.sh test [pytest args]             run the contract tests (starts the stack first if needed)
#                                                 e.g. test --record, test -k projects, test -x, test --run-slow
#   scripts/dev.sh test-determinism [N]           N replays, restart the app, one more replay; all must pass
#   scripts/dev.sh test-coverage                  rewrite contract-tests/COVERAGE.md from the goldens
#
# Notes
#   * The apps talk to the stubs (ADR, SSO identity provider, error-report flow) and, through the recording proxy, to
#     hintr. The ADR is the exception: `up` keeps the real ADR, while `test` uses the stub.
#   * The contract tests were recorded from Kotlin, and still log in with its password form (see D22 in
#     docs/porting-checklist.md). `test` starts a second Kotlin app (single sign-on mode) for the sso_mode scenarios.
#   * The tests empty the database between scenarios. They stop if it holds projects, files or ADR keys unless you pass
#     --reset-db.
#   * PORT_OFFSET=10000 scripts/dev.sh up starts a second, independent stack (ports and folders shifted by the offset).
#   * up pulls the latest images (hintr included). NO_PULL=1 skips that.
#   * HINTR_VERSION=<tag> runs that hintr image (e.g. a branch) instead of the one in scripts/hintr_version.
set -eEuo pipefail
# say where it stopped: several steps hide their output
trap 'echo "dev.sh: failed (exit $?) at line $LINENO: $BASH_COMMAND" >&2' ERR

# Windows (Git Bash): paths are kept as C:/... so that java, python and docker understand them too, and the venv and
# the classpath follow Windows conventions
case "$(uname -s)" in MINGW*|MSYS*|CYGWIN*) WINDOWS=1 ;; *) WINDOWS=0 ;; esac
if [ "$WINDOWS" = 1 ]; then CP_SEP=";"; VENV_PY=.venv/Scripts/python.exe; else CP_SEP=":"; VENV_PY=.venv/bin/python; fi

HERE=$(realpath "$(dirname "$0")")
# resolved (no "scripts/.."): paths under $ROOT are handed to docker and to java
ROOT=$(realpath "$HERE/..")
if [ "$WINDOWS" = 1 ]; then ROOT=$(cygpath -m "$ROOT"); fi
CT=$ROOT/contract-tests
APP_DIR=$ROOT/src/app            # the Kotlin app ran here; the dev uploads and results folders are still under it
FRONTEND=$ROOT/frontend

# ---- one stack = one set of ports, folders and state. PORT_OFFSET makes a second one.
PORT_OFFSET=${PORT_OFFSET:-0}
if [ "$PORT_OFFSET" = 0 ]; then SFX=""; else SFX="-$PORT_OFFSET"; fi
PROJECT=hint$SFX                                    # docker compose project
STATE=$ROOT/.dev$SFX                                # pids, logs, generated config, certificates
export UPLOADS_NAME=${UPLOADS_NAME:-uploads$SFX}    # folders under src/app. The names are what hint puts in its
export RESULTS_NAME=${RESULTS_NAME:-results$SFX}    # requests to hintr, which sees them mounted at /<name>
export DB_PORT=${DB_PORT:-$((5432 + PORT_OFFSET))}
export HINTR_PORT=${HINTR_PORT:-$((8888 + PORT_OFFSET))}
export PROXY_PORT=${PROXY_PORT:-$((8080 + PORT_OFFSET))}      # the front door (Kotlin itself with --no-proxy)
SSO_PORT=${SSO_PORT:-$((8085 + PORT_OFFSET))}                 # second Kotlin instance (oauth2_login_method=true), tests only
export FAULT_PORT=${FAULT_PORT:-$((8882 + PORT_OFFSET))}      # recording/faulting proxy in front of hintr (hintr_url)
STUB_PORT=${STUB_PORT:-$((8883 + PORT_OFFSET))}               # stub ADR (/adr/, /adr-sso/) and error-report (/flow)
IDP_PORT=${IDP_PORT:-$((8884 + PORT_OFFSET))}                 # stub OAuth2 identity provider (TLS)
# WriteToDiskEmailManager writes to /tmp/hint_emails, which on Windows is on the drive the app runs from
if [ "$WINDOWS" = 1 ]; then EMAILS_DIR=${APP_DIR:0:2}/tmp/hint_emails; else EMAILS_DIR=/tmp/hint_emails; fi
HINTR_VERSION=${HINTR_VERSION:-$(<"$ROOT/scripts/hintr_version")}
export HINTR_VERSION

# The Python API sends its logs and traces to a local OpenTelemetry dashboard (the `otel` service in docker-compose.yml),
# which runs with the Python API. OTEL=0 turns this off.
if [ "${OTEL:-1}" = 1 ]; then export OTEL=1; else unset OTEL; fi
export OTEL_UI_PORT=${OTEL_UI_PORT:-$((18888 + PORT_OFFSET))}
export OTEL_PORT=${OTEL_PORT:-$((4317 + PORT_OFFSET))}
export OTEL_HTTP_PORT=${OTEL_HTTP_PORT:-$((4318 + PORT_OFFSET))}
# Only with the proxy: that is the mode that runs the Python API (see `up --no-proxy`)
otel_on() { [ "${OTEL:-}" = 1 ] && [ "$(cat "$STATE/mode" 2>/dev/null || echo proxy)" = proxy ]; }
compose() {
  # hintr sends its traces to the dashboard when there is one
  local profile=() exporter=none
  if otel_on; then profile=(--profile otel); exporter=otlp; fi
  HINTR_TRACES_EXPORTER=$exporter docker compose -p "$PROJECT" -f "$ROOT/docker-compose.yml" ${profile[@]+"${profile[@]}"} "$@"
}

# ---- small helpers
alive()     { [ -f "$1" ] && kill -0 "$(cat "$1")" 2>/dev/null; }
port_free() { ! (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null; }   # nothing accepts connections there
need_port() { port_free "$1" || { echo "port $1 is busy (needed for $2). Stop what uses it, or use PORT_OFFSET." >&2; exit 1; }; }
stop_proc() { # $1 = name of a pid file in $STATE
  if alive "$STATE/$1.pid"; then kill "$(cat "$STATE/$1.pid")" 2>/dev/null || true; fi
  rm -f "$STATE/$1.pid"
}
wait_http() { # $1 = label, $2 = url, $3 = seconds
  echo -n "waiting for $1 "
  for _ in $(seq 1 "${3:-120}"); do
    if curl -sf -o /dev/null "$2"; then echo ok; return 0; fi
    echo -n .; sleep 1
  done
  echo; echo "$1 did not answer at $2 (logs are in $STATE and 'docker compose -p $PROJECT logs')" >&2
  return 1
}

# ---- the Python environment of the contract tests, the stub identity provider's certificate
ensure_python_env() {
  (cd "$CT" && unset VIRTUAL_ENV && uv sync -q)
}

ensure_certificate() {
  [ -f "$STATE/idp.pem" ] && return 0
  # MSYS_NO_PATHCONV: Git Bash would otherwise turn "/CN=localhost" into a Windows path
  MSYS_NO_PATHCONV=1 openssl req -x509 -newkey rsa:2048 -nodes -keyout "$STATE/idp.key" -out "$STATE/idp.crt" -days 3650 \
    -subj "/CN=localhost" -addext "subjectAltName=DNS:localhost,IP:127.0.0.1" >/dev/null 2>&1
  cat "$STATE/idp.key" "$STATE/idp.crt" > "$STATE/idp.pem"
  local java_home_dir
  java_home_dir=$(java -XshowSettings:properties -version 2>&1 | awk -F' = ' '/java.home/ {print $2}' | tr -d '\r')
  cp "$java_home_dir/lib/security/cacerts" "$STATE/truststore.jks"; chmod u+w "$STATE/truststore.jks"
  keytool -importcert -noprompt -alias hintcontract -file "$STATE/idp.crt" -keystore "$STATE/truststore.jks" \
    -storepass changeit >/dev/null
}

ensure_stubs() {
  if alive "$STATE/stubs.pid"; then return 0; fi
  for p in "$FAULT_PORT" "$STUB_PORT" "$IDP_PORT"; do need_port "$p" "the stubs and the recording proxy"; done
  # With the nginx proxy, the Python API runs in a container. That container must reach the recording proxy (for hintr)
  # and the ADR stub. Without the nginx proxy, only this machine must reach them.
  local bind=127.0.0.1
  if [ "$(cat "$STATE/mode" 2>/dev/null)" = proxy ]; then bind=0.0.0.0; fi
  ( cd "$CT" && exec nohup "$VENV_PY" -m hintcontract.stubs.server --proxy-port "$FAULT_PORT" --proxy-bind "$bind" --stub-bind "$bind" \
      --upstream "http://127.0.0.1:$HINTR_PORT" --stub-port "$STUB_PORT" --idp-port "$IDP_PORT" \
      --idp-cert "$STATE/idp.pem" --fixtures-dir "$CT/fixtures" ) > "$STATE/stubs.log" 2>&1 < /dev/null &
  echo $! > "$STATE/stubs.pid"
  sleep 1.5
}

# ---- the Kotlin app
# The app reads config.properties from the classpath, overlaid by /etc/hint/config.properties (not writable for us). So
# each instance gets a directory with a full config.properties, put FIRST on the classpath.
write_config() { # $1 = dir, $2 = application_url, $3 = oauth2_login_method
  mkdir -p "$1"
  uv run python - "$APP_DIR/src/main/resources/config.properties" "$1/config.properties" <<PY
import sys
src, dst = sys.argv[1:3]
over = {
 "application_url": "$2", "oauth2_login_method": "$3", "email_mode": "disk",
 "hintr_url": "http://127.0.0.1:$FAULT_PORT",
 "upload_dir": "$UPLOADS_NAME", "results_dir": "$RESULTS_NAME",
 "db_url": "jdbc:postgresql://127.0.0.1:$DB_PORT/hint",
 "issue_report_url": "http://127.0.0.1:$STUB_PORT/flow",
 "oauth2_client_url": "localhost:$IDP_PORT",
}
if "${REAL_ADR:-0}" != "1":
    over["adr_url"] = "http://127.0.0.1:$STUB_PORT/adr/"
    over["oauth2_client_adr_server_url"] = "http://127.0.0.1:$STUB_PORT/adr-sso/"
out = []
for line in open(src).read().splitlines():
    k = line.split("=", 1)[0]
    out.append(f"{k}={over.pop(k)}" if k in over else line)
open(dst, "w").write("\n".join(out) + "\n")
PY
}

# The Python API serves the built front end (src/app/static/public), and Kotlin the login page from it. Built once;
# after that, `npm run build && npm run copy` in src/app/static, or `npm run dev` for hot reload.
ensure_frontend() {
  if [ -f "$FRONTEND/public/index.html" ] && [ -f "$FRONTEND/public/login.ftl" ]; then return 0; fi
  echo "building the frontend (first run)"
  if [ ! -d "$FRONTEND/node_modules" ]; then (cd "$FRONTEND" && npm ci); fi
  (cd "$FRONTEND" && npm run build && npm run copy)
}

resolve_classpath() { # compiles the app if needed
  ensure_frontend
  echo "resolving the app classpath with gradle (compiles the app if needed)"
  (cd "$ROOT/src" && CONTRACT_CLASSPATH_OUT="$STATE/classpath.txt" ./gradlew -q -I "$CT/scripts/classpath.init.gradle" \
      -PhotReload=true app:contractPrintClasspath -x copyAssets -x compileFrontEnd)
}

start_app() { # $1 = name (app | app-sso), $2 = port, $3 = application_url, $4 = oauth2_login_method
  if alive "$STATE/$1.pid"; then echo "$1 already running"; return 0; fi
  need_port "$2" "the Kotlin app ($1)"
  write_config "$STATE/conf-$1" "$3" "$4"
  mkdir -p "$APP_DIR/$UPLOADS_NAME" "$APP_DIR/$RESULTS_NAME"
  ( cd "$APP_DIR" && exec nohup java -Dspring.profiles.active=dev -Dserver.port="$2" \
      -Djavax.net.ssl.trustStore="$STATE/truststore.jks" -Djavax.net.ssl.trustStorePassword=changeit \
      -cp "$STATE/conf-$1$CP_SEP$(cat "$STATE/classpath.txt")" org.imperial.mrc.hint.AppStartKt ) \
      > "$STATE/$1.log" 2>&1 < /dev/null &
  echo $! > "$STATE/$1.pid"
}

# ---- up / down
do_up() { # $1 = pull | nopull, then --no-proxy, --rebuild
  local pull=$1 rebuild=0 mode="" a
  shift
  for a in "$@"; do
    case $a in
      --no-proxy) mode=direct ;;
      --rebuild) rebuild=1 ;;
      *) echo "unknown option $a" >&2; exit 2 ;;
    esac
  done
  mkdir -p "$STATE" "$APP_DIR/$UPLOADS_NAME" "$APP_DIR/$RESULTS_NAME"
  if [ -z "$mode" ]; then mode=$(cat "$STATE/mode" 2>/dev/null || echo proxy); fi
  echo "$mode" > "$STATE/mode"
  if [ "$(cat "$STATE/real_adr" 2>/dev/null || echo 0)" != "${REAL_ADR:-0}" ] && alive "$STATE/app.pid"; then
    echo "restarting the Kotlin app with the $([ "${REAL_ADR:-0}" = 1 ] && echo real ADR || echo ADR stub)"
    stop_proc app; stop_proc app-sso
    sleep 3
  fi
  if [ "${REAL_ADR:-0}" = 1 ]; then echo 1 > "$STATE/real_adr"; else rm -f "$STATE/real_adr"; fi

  # The Python API calls ADR at one address, and gives the same address to the browser (see docker-compose.yml). With the
  # ADR stub, that address is the stub as the container sees it: the stub is on the host. The contract tests treat it as
  # the same address as the one of Kotlin (see normalize.py).
  # The Python API also calls ADR with an API key (see docker-compose.yml). The stub accepts any key. The tests record
  # each key as <UUID:1>, <UUID:2> and so on, in the order they appear. So the key must be the key that the tests save
  # for Kotlin (`API_KEY` in contract-tests/hintcontract/adr.py). If it is not, a call to Kotlin and a call to Python
  # look different.
  # A file to import from ADR has a link to the stub as the host sees it (127.0.0.1), because the tests and Kotlin make
  # the links. The Python API does not use the host of a link: it downloads the path of the link from its own address.
  if [ "${REAL_ADR:-0}" = 1 ]; then
    unset PYTHON_ADR_URL PYTHON_ADR_API_KEY
  else
    export PYTHON_ADR_URL="http://host.docker.internal:$STUB_PORT/adr/"
    PYTHON_ADR_API_KEY=$(sed -n 's/^API_KEY = "\(.*\)"$/\1/p' "$CT/hintcontract/adr.py")
    export PYTHON_ADR_API_KEY
  fi
  # Error reports go to the stub of the Teams flow
  export PYTHON_ISSUE_REPORT_URL="http://host.docker.internal:$STUB_PORT/flow"
  if [ "$pull" = pull ] && [ "${NO_PULL:-0}" != 1 ]; then compose pull -q --ignore-buildable; fi
  # Before the containers start: the Python container mounts the build output, and docker would make a missing folder
  # (as root)
  ensure_frontend
  if [ "$mode" = proxy ]; then compose --profile proxy up -d --build --wait; else compose up -d --wait; fi
  wait_http hintr "http://127.0.0.1:$HINTR_PORT/" 60

  ensure_python_env
  ensure_certificate
  ensure_stubs
  if [ "$mode" = proxy ]; then
    # Kotlin is not routed any more: nothing to start
    stop_proc app
    wait_http "the proxy and the Python API" "http://127.0.0.1:$PROXY_PORT/me" 60
  else
    if [ "$rebuild" = 1 ] || [ ! -s "$STATE/classpath.txt" ]; then resolve_classpath; fi
    start_app app "$PROXY_PORT" "http://127.0.0.1:$PROXY_PORT" false
    wait_http "the Kotlin app" "http://127.0.0.1:$PROXY_PORT/sso" 180
  fi

  # users the database starts with: the tests put them back after emptying the database
  if [ ! -f "$STATE/users_seed.json" ]; then
    (cd "$CT" && "$VENV_PY" -c "
from pathlib import Path
from hintcontract.env import Env
from hintcontract.controls import Db
e = Env(base_url='x', db_url='postgresql://hintuser:changeme@127.0.0.1:$DB_PORT/hint',
        users_seed_file=Path('$STATE/users_seed.json'))
Db(e).snapshot_seed_users()")
  fi
  if [ "$mode" = proxy ]; then
    echo "Ready: http://127.0.0.1:$PROXY_PORT  (the Python API behind nginx, hintr :$HINTR_PORT, postgres :$DB_PORT;" \
         "log in with a dev user button)"
  else
    echo "Ready: http://127.0.0.1:$PROXY_PORT  (Kotlin alone, hintr :$HINTR_PORT, postgres :$DB_PORT;" \
         "test user test.user@example.com / password)"
  fi
  if otel_on; then echo "OpenTelemetry dashboard (the Python API and hintr): http://127.0.0.1:$OTEL_UI_PORT"; fi
}

do_down() {
  stop_proc app; stop_proc app-sso; stop_proc stubs
  # `down` removes the database and redis, so the uploads and results of this stack are orphans: empty them. This is
  # done from inside the hintr container because hintr writes the results as root.
  compose exec -T hintr sh -c "rm -rf /$RESULTS_NAME/* /$UPLOADS_NAME/*" >/dev/null 2>&1 || true
  compose --profile proxy down --remove-orphans -v
  if [ -n "$SFX" ]; then
    rm -rf "$APP_DIR/$UPLOADS_NAME" "$APP_DIR/$RESULTS_NAME" "$STATE"
  else
    rm -f "$STATE/users_seed.json" "$STATE/mode" "$STATE/real_adr"
    rm -rf "$STATE/conf-app" "$STATE/conf-app-sso"
    rm -rf "$EMAILS_DIR"
  fi
}

do_restart_app() {
  stop_proc app; stop_proc app-sso
  sleep 3
  resolve_classpath
  if [ "$(cat "$STATE/mode" 2>/dev/null || echo proxy)" = proxy ]; then return 0; fi
  start_app app "$PROXY_PORT" "http://127.0.0.1:$PROXY_PORT" false
  wait_http "the Kotlin app" "http://127.0.0.1:$PROXY_PORT/sso" 180
}

# ---- logs. Background tails ignore Ctrl+C, so they are stopped when the script ends
do_logs() { # $1 = nothing, kotlin (app), kotlin-sso, stubs, or the name of a container
  trap 'kill $(jobs -p) 2>/dev/null || true' EXIT
  case "${1:-}" in
    "")
      for f in app stubs; do
        if [ -f "$STATE/$f.log" ]; then tail -n 20 -F "$STATE/$f.log" & fi
      done
      compose --profile proxy logs -f
      ;;
    kotlin|app)  tail -n 50 -F "$STATE/app.log" ;;
    kotlin-sso)  tail -n 50 -F "$STATE/app-sso.log" ;;
    stubs)       tail -n 50 -F "$STATE/stubs.log" ;;
    *)
      local services
      services=$(compose --profile proxy config --services)
      if ! grep -qx "$1" <<<"$services"; then
        echo "unknown log '$1'. Use kotlin, kotlin-sso, stubs or one of: $(echo $services | tr '\n' ' ')" >&2
        exit 2
      fi
      compose --profile proxy logs -f --tail 50 "$1"
      ;;
  esac
}

# ---- the tests
ensure_sso_app() {
  if [ ! -s "$STATE/classpath.txt" ]; then resolve_classpath; fi
  start_app app-sso "$SSO_PORT" "http://127.0.0.1:$SSO_PORT" true
  wait_http "the Kotlin app in SSO mode" "http://127.0.0.1:$SSO_PORT/sso" 180
}

run_pytest() (
  unset VIRTUAL_ENV
  if [ -f "$STATE/real_adr" ]; then
    echo "the tests need the ADR stub: run them without REAL_ADR=1" >&2
    exit 1
  fi
  export HINT_BASE_URL=http://127.0.0.1:$PROXY_PORT
  export HINT_DB_URL=postgresql://hintuser:changeme@127.0.0.1:$DB_PORT/hint
  export HINT_PROXY_CONTROL_URL=http://127.0.0.1:$FAULT_PORT
  export HINT_STUB_CONTROL_URL=http://127.0.0.1:$STUB_PORT
  export HINT_APP_PUBLIC_URL=http://127.0.0.1:$PROXY_PORT
  export HINT_ADR_URL=http://127.0.0.1:$STUB_PORT/adr/
  export HINT_ADR_SSO_URL=http://127.0.0.1:$STUB_PORT/adr-sso/
  export HINT_IDP_HOST=localhost:$IDP_PORT
  export HINT_SSO_BASE_URL=http://127.0.0.1:$SSO_PORT
  export HINT_EMAILS_DIR=$EMAILS_DIR
  export HINT_UPLOADS_DIR=$APP_DIR/$UPLOADS_NAME
  export HINT_RESULTS_DIR=$APP_DIR/$RESULTS_NAME
  export HINT_HINTR_UPLOADS_PREFIX=$UPLOADS_NAME
  export HINT_USERS_SEED_FILE=$STATE/users_seed.json
  cd "$CT"
  uv run pytest "$@"
)

# N replays, restart the Kotlin apps, one more replay. Every run must pass. Logs: $STATE/determinism-*.log
do_determinism() {
  local n=${1:-3} fail=0 i rc
  for i in $(seq 1 "$n"); do
    rc=0; run_pytest -q > "$STATE/determinism-$i.log" 2>&1 || rc=$?
    echo "run $i: exit $rc: $(tail -n 1 "$STATE/determinism-$i.log")"; [ "$rc" -ne 0 ] && fail=1
  done
  do_restart_app > "$STATE/determinism-restart.log" 2>&1 || { echo "restart failed"; fail=1; }
  ensure_sso_app > /dev/null 2>&1 || { echo "SSO app failed to start"; fail=1; }
  rc=0; run_pytest -q > "$STATE/determinism-after-restart.log" 2>&1 || rc=$?
  echo "after restart: exit $rc: $(tail -n 1 "$STATE/determinism-after-restart.log")"; [ "$rc" -ne 0 ] && fail=1
  return $fail
}

case "${1:-}" in
  up)
    shift
    REAL_ADR=${REAL_ADR:-1}
    do_up pull "$@"
    ;;
  down)
    do_down
    echo "stack removed"
    ;;
  restart-app)
    # keep the ADR the app was started with
    REAL_ADR=${REAL_ADR:-$(cat "$STATE/real_adr" 2>/dev/null || echo 0)}
    do_restart_app
    ;;
  logs)
    do_logs "${2:-}"
    ;;
  deps)
    mkdir -p "$APP_DIR/$UPLOADS_NAME" "$APP_DIR/$RESULTS_NAME"
    compose pull -q --ignore-buildable
    compose up -d --wait
    echo "Ready: postgres :$DB_PORT, hintr :$HINTR_PORT. Test user: test.user@example.com / password"
    ;;
  test)
    shift
    REAL_ADR=${REAL_ADR:-0}
    do_up nopull
    ensure_sso_app
    run_pytest "$@"
    ;;
  test-determinism)
    shift
    REAL_ADR=${REAL_ADR:-0}
    do_up nopull
    ensure_sso_app
    do_determinism "$@"
    ;;
  test-coverage)
    (cd "$CT" && unset VIRTUAL_ENV && uv run python scripts/gen-coverage.py > COVERAGE.md)
    ;;
  *)
    awk 'NR > 1 && /^#/ { sub(/^# ?/, ""); print; next } NR > 1 { exit }' "$0"
    exit 1
    ;;
esac
