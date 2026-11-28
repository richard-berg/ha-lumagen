#!/usr/bin/env bash
# Run the local Home Assistant set up by dev_setup.sh. Extra arguments are
# passed to Home Assistant, e.g. --debug.
#
# Identical in every integration repo; see dev_setup.sh.
#
# Runs in the foreground until stopped. Home Assistant writes its log to
# home-assistant.log in the config directory, so a background run can be
# followed there.
#
# A restart from Home Assistant (Settings, or homeassistant.restart) exits
# with code 100 and expects a supervisor to start it again; this script does.
set -uo pipefail

repo=$(cd "$(dirname "$0")/.." && pwd)
core=${HA_CORE:-/workspaces/core}
config=${HA_CONFIG:-$core/config}

if [ -x "$core/.venv/bin/python" ]; then
    python=$core/.venv/bin/python
elif [ -n "${VIRTUAL_ENV:-}" ]; then
    python=$VIRTUAL_ENV/bin/python
else
    echo "No Python environment found; set HA_CORE" >&2
    exit 1
fi

lib_name=$("$python" -c '
import json, re, sys
from pathlib import Path

manifest = json.loads(next(Path(sys.argv[1], "custom_components").glob("*/manifest.json")).read_text())
print(re.split(r"[=<>\[ ]", manifest["requirements"][0])[0])
' "$repo")

echo "Starting Home Assistant from $config; log: $config/home-assistant.log"
while true; do
    "$python" -m homeassistant -c "$config" \
        --skip-pip-packages "$lib_name" "$@"
    code=$?
    [ "$code" -eq 100 ] || exit "$code"
    echo "Home Assistant asked to restart; starting it again" >&2
done
