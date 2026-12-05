#!/bin/sh
set -eu
exec sh /scanner/scanner_refresh_and_run.sh uvicorn server:app --host 0.0.0.0 --port "${PORT:-8080}" --workers 1 --no-access-log
