#!/bin/sh
set -eu
if ! command -v python3 >/dev/null 2>&1; then
    echo 'Install Python 3.12+ and python3-venv first.' >&2
    exit 1
fi
exec python3 "$(dirname "$0")/tools/setup_server.py" "$@"
