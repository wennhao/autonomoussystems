#!/bin/bash
# Launches the operator GUI with the Tk 9.0 interpreter (.venv-gui), never the
# system Python 3.9.6 whose old Tk 8.5 fails on this macOS. Double-clickable in
# Finder, or run from a terminal. Args are passed through (e.g. --host ...).
set -e
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(dirname "$HERE")"
PY="$ROOT/.venv-gui/bin/python"

if [ ! -x "$PY" ]; then
    echo "GUI venv not found at $PY"
    echo "Create it once with:"
    echo "  /opt/homebrew/bin/python3.14 -m venv \"$ROOT/.venv-gui\""
    echo "  \"$PY\" -m pip install -r \"$HERE/requirements.txt\""
    exit 1
fi

exec "$PY" "$HERE/server_gui.py" --host localhost --port 1883 "$@"
