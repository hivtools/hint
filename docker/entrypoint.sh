#!/bin/sh
# Starts the API on 0.0.0.0:8080. Arguments are passed on to `fastapi run` (for example `--workers 2`).
#
# - The old hint image took the argument `--azure` (Azure App Service's startup command). It means nothing here and is
#   dropped, so that a deployment that still sends it starts.
# - With OTEL_EXPORTER_OTLP_ENDPOINT set, the API runs under opentelemetry-instrument and sends its logs and traces
#   there (see "OpenTelemetry, in production" in backend/README.md). Without it, OpenTelemetry is off: it would only
#   log errors, trying to send to localhost.
set -eu

if [ "${1:-}" = "--azure" ]; then
  echo "hint-entrypoint: ignoring the argument --azure" >&2
  shift
fi

launcher=""
if [ -n "${OTEL_EXPORTER_OTLP_ENDPOINT:-}" ]; then
  launcher="opentelemetry-instrument"
  export OTEL_PYTHON_LOGGING_AUTO_INSTRUMENTATION_ENABLED="${OTEL_PYTHON_LOGGING_AUTO_INSTRUMENTATION_ENABLED:-true}"
  export OTEL_SERVICE_NAME="${OTEL_SERVICE_NAME:-hint}"
fi

exec $launcher fastapi run app/main.py --host 0.0.0.0 --port 8080 "$@"
