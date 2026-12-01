#!/usr/bin/env bash
# The development stack: postgres (migrated, with the dev users), redis, hintr (mock model) and the Python API, which
# serves the app.
#
#   scripts/dev.sh up            start everything, and build the front end the first time. Browse to
#                                http://127.0.0.1:8080 and log in with a dev user button
#   scripts/dev.sh deps          only postgres (migrated, with the dev users), redis and hintr, e.g. for the backend tests
#                                on Postgres (see backend/README.md)
#   scripts/dev.sh down          stop and remove everything `up` started (containers, volumes, uploads and results)
#   scripts/dev.sh logs [name]   follow the logs of all the containers, or of one (backend, hintr, db, redis, ...)
#
# Notes
#   * The logs and traces of the Python API, and hintr's traces, go to a local OpenTelemetry dashboard,
#     http://127.0.0.1:18888. OTEL=0 scripts/dev.sh up: no dashboard.
#   * The API calls the real dev ADR with the key in HINT_ADR_API_KEY, or else ADR_TEST_KEY, from your shell (and the
#     firewall header ADR_WAF_BYPASS_SECRET, if set).
#   * STUBS=1 scripts/dev.sh up: stand-ins for ADR (with no datasets) and for the error-report flow instead
#     (scripts/stubs.py), as the browser and integration tests use in CI.
#   * Error reports go to HINT_ISSUE_REPORT_URL from your shell. Without it, sending a report is an unexpected error.
#   * PORT_OFFSET=10000 scripts/dev.sh up starts a second, independent stack (ports and folders shifted by the offset).
#   * up pulls the latest images (hintr included). NO_PULL=1 skips that.
#   * HINTR_VERSION=<tag> runs that hintr image (e.g. a branch) instead of the one in scripts/hintr_version.
#   * After a change to the front end, run `npm run build && npm run copy` in frontend/: the API serves the new build at
#     once. Or use `npm run dev` there for hot reload (see frontend/README.md).
set -eEuo pipefail
# say where it stopped: several steps hide their output
trap 'echo "dev.sh: failed (exit $?) at line $LINENO: $BASH_COMMAND" >&2' ERR

HERE=$(realpath "$(dirname "$0")")
ROOT=$(realpath "$HERE/..")
# Windows (Git Bash): keep paths as C:/... so that docker understands them too
case "$(uname -s)" in MINGW*|MSYS*|CYGWIN*) ROOT=$(cygpath -m "$ROOT") ;; esac
FRONTEND=$ROOT/frontend

# ---- one stack = one set of ports, folders and containers. PORT_OFFSET makes a second one.
PORT_OFFSET=${PORT_OFFSET:-0}
if [ "$PORT_OFFSET" = 0 ]; then SFX=""; else SFX="-$PORT_OFFSET"; fi
PROJECT=hint$SFX                                    # docker compose project
# The uploads and results of this stack. docker-compose.yml takes the path relative to itself, which also works on
# Windows (Git Bash), where docker does not understand /c/... paths
export DEV_DIR=./.dev$SFX
STATE=$ROOT/.dev$SFX
export DB_PORT=${DB_PORT:-$((5432 + PORT_OFFSET))}
export HINTR_PORT=${HINTR_PORT:-$((8888 + PORT_OFFSET))}
export APP_PORT=${APP_PORT:-$((8080 + PORT_OFFSET))}
HINTR_VERSION=${HINTR_VERSION:-$(<"$ROOT/scripts/hintr_version")}
export HINTR_VERSION

# The Python API sends its logs and traces to a local OpenTelemetry dashboard (the `otel` service in docker-compose.yml).
# OTEL=0 turns this off.
if [ "${OTEL:-1}" = 1 ]; then export OTEL=1; else unset OTEL; fi
export OTEL_UI_PORT=${OTEL_UI_PORT:-$((18888 + PORT_OFFSET))}
export OTEL_PORT=${OTEL_PORT:-$((4317 + PORT_OFFSET))}
export OTEL_HTTP_PORT=${OTEL_HTTP_PORT:-$((4318 + PORT_OFFSET))}
# STUBS=1: the API calls stand-ins (scripts/stubs.py) for ADR, instead of the real dev ADR, and for the error-report flow
if [ "${STUBS:-0}" = 1 ]; then
  export HINT_ADR_URL=http://stubs:8080/adr/
  export HINT_ADR_API_KEY=stub-key
  export HINT_ISSUE_REPORT_URL=http://stubs:8080/flow
fi
compose() {
  # hintr sends its traces to the dashboard when there is one
  local profile=() exporter=none
  if [ "${OTEL:-}" = 1 ]; then profile=(--profile otel); exporter=otlp; fi
  if [ "${STUBS:-0}" = 1 ]; then profile+=(--profile stubs); fi
  HINTR_TRACES_EXPORTER=$exporter docker compose -p "$PROJECT" -f "$ROOT/docker-compose.yml" ${profile[@]+"${profile[@]}"} "$@"
}

wait_http() { # $1 = label, $2 = url, $3 = seconds
  echo -n "waiting for $1 "
  for _ in $(seq 1 "${3:-120}"); do
    if curl -sf -o /dev/null "$2"; then echo ok; return 0; fi
    echo -n .; sleep 1
  done
  echo; echo "$1 did not answer at $2 (see 'scripts/dev.sh logs')" >&2
  return 1
}

# The Python API serves the built front end (frontend/public). Built once; after that, `npm run build && npm run copy`
# in frontend/, or `npm run dev` for hot reload.
ensure_frontend() {
  if [ -f "$FRONTEND/public/index.html" ]; then return 0; fi
  echo "building the frontend (first run)"
  if [ ! -d "$FRONTEND/node_modules" ]; then (cd "$FRONTEND" && npm ci); fi
  (cd "$FRONTEND" && npm run build && npm run copy)
}

# Before the containers start: docker would make a missing folder that it mounts (as root)
make_dirs() {
  mkdir -p "$STATE/uploads" "$STATE/results"
}

do_up() {
  if [ "${NO_PULL:-0}" != 1 ]; then compose --profile app pull -q --ignore-buildable; fi
  make_dirs
  ensure_frontend
  compose --profile app up -d --build --wait
  wait_http "the Python API" "http://127.0.0.1:$APP_PORT/me" 60
  echo "Ready: http://127.0.0.1:$APP_PORT  (hintr :$HINTR_PORT, postgres :$DB_PORT; log in with a dev user button)"
  if [ "${OTEL:-}" = 1 ]; then echo "OpenTelemetry dashboard (the Python API and hintr): http://127.0.0.1:$OTEL_UI_PORT"; fi
}

do_deps() {
  if [ "${NO_PULL:-0}" != 1 ]; then compose pull -q --ignore-buildable; fi
  make_dirs
  compose up -d --wait
  echo "Ready: postgres :$DB_PORT, hintr :$HINTR_PORT"
}

do_down() {
  # `down` removes the database and redis, so the uploads and results of this stack are orphans: delete them. This is
  # done from inside the hintr container because hintr writes the results as root.
  compose exec -T hintr sh -c "rm -rf /results/* /uploads/*" >/dev/null 2>&1 || true
  compose --profile app --profile otel --profile stubs down --remove-orphans -v
  rm -rf "$STATE" 2>/dev/null || echo "could not delete everything in $STATE (files written by hintr as root?)" >&2
}

do_logs() { # $1 = nothing, or the name of a container
  if [ -z "${1:-}" ]; then
    compose --profile app logs -f
    return
  fi
  local services
  services=$(compose --profile app config --services)
  if ! grep -qx "$1" <<<"$services"; then
    echo "unknown container '$1'. Use one of: $(echo $services | tr '\n' ' ')" >&2
    exit 2
  fi
  compose --profile app logs -f --tail 50 "$1"
}

case "${1:-}" in
  up)
    do_up
    ;;
  deps)
    do_deps
    ;;
  down)
    do_down
    echo "stack removed"
    ;;
  logs)
    do_logs "${2:-}"
    ;;
  *)
    awk 'NR > 1 && /^#/ { sub(/^# ?/, ""); print; next } NR > 1 { exit }' "$0"
    exit 1
    ;;
esac
