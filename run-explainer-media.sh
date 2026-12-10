#!/usr/bin/env sh
# Runs the daemon from this checkout's venv. An installed copy runs with: explainer-media serve
set -e
here=$(cd "$(dirname "$0")" && pwd)
exec "$here/.venv/bin/python" -m explainer_media serve
