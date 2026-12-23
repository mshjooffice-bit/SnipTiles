#!/bin/sh
# Install into the checkout only. GTK and PyGObject come from the Linux distribution.
set -eu
cd "$(dirname "$0")"
if ! python3 -I -c 'import sys,gi,cairo; gi.require_version("Gtk","3.0"); from gi.events import GLibEventLoopPolicy; from gi.repository import Gtk; assert sys.version_info >= (3,11)' 2>/dev/null; then
    echo "Use system Python 3.11+ with GTK 3, PyGObject 3.50+ and GI Cairo. See README.md." >&2
    exit 1
fi
if [ ! -x .venv/bin/python ]; then
    python3 -m venv --system-site-packages .venv
fi
.venv/bin/python -I -m pip install --disable-pip-version-check --only-binary=:all: -c constraints.txt .
.venv/bin/python -I -m sniptiles --version
printf '%s\n' 'Ready. Run ./run.sh --demo for a board made entirely from sample data.'
