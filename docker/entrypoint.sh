#!/bin/sh
# Starts the API on 0.0.0.0:8080 with uvicorn. Arguments are passed on to uvicorn (for example `--workers 2`).
#
# - --timeout-keep-alive 300: uvicorn closes a connection that has been idle for 5 seconds by default. The proxy in
#   front of the app (Azure App Service's front end) keeps idle connections open for longer and reuses them, so now and
#   then it sent a request down a connection that uvicorn had just closed, and answered 502 without the request reaching
#   the app. The connection must stay open longer than the proxy keeps it (App Service drops idle connections at 240
#   seconds), so that the proxy is always the one that closes it.
# - The proxy's address is trusted for X-Forwarded-* through FORWARDED_ALLOW_IPS, which uvicorn reads.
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

exec $launcher uvicorn app.main:app --host 0.0.0.0 --port 8080 --proxy-headers --timeout-keep-alive 300 "$@"
