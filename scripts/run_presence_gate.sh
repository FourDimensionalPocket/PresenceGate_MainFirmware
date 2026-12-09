#!/bin/sh
set -eu
PROJECT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
PYTHON="${PRESENCE_GATE_PYTHON:-$HOME/.venvs/presencegate/bin/python}"
if [ ! -x "$PYTHON" ]; then
    printf '%s\n' "Pi Python environment not found: $PYTHON" >&2
    exit 1
fi
cd "$PROJECT_DIR"
export QT_QPA_PLATFORM=xcb
export PYTHONDONTWRITEBYTECODE=1
exec "$PYTHON" "$PROJECT_DIR/PresenceGate.py" "$@"
