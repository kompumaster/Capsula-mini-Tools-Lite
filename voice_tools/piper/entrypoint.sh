#!/bin/sh
set -eu

VOICE="${PIPER_VOICE:-ru_RU-irina-medium}"
DATA_DIR="${PIPER_DATA_DIR:-/data}"
PORT="${PIPER_PORT:-8763}"

exec python3 -m piper_tts.http_server \
    --host 0.0.0.0 \
    --port "$PORT" \
    --data-dir "$DATA_DIR" \
    -m "$VOICE"
