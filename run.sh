#!/bin/sh
set -eu
root=$(CDPATH='' cd "$(dirname "$0")" && pwd)
if [ ! -x "$root/.venv/bin/python" ]; then
    echo "Run $root/setup.sh first." >&2
    exit 1
fi
# Load this checkout and leave relative --key and --cert paths relative to the caller.
export PYTHONPATH="$root" PYTHONNOUSERSITE=1
exec "$root/.venv/bin/python" -P -m sniptiles "$@"
