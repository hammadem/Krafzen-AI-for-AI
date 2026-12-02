#!/bin/sh
set -eu
# An explicitly configured approved external scanner must remain authoritative.
# Do not silently switch to the local scanner when its configuration is invalid.
if [ -n "${PRIVATE_SCANNER_URL:-}" ] || [ -n "${PRIVATE_SCANNER_TOKEN:-}" ]; then
    exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
fi
exec sh /app/docker/scanner_refresh_and_run.sh uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
