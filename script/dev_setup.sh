#!/usr/bin/env bash
# Set up a local Home Assistant that runs this custom integration.
#
# Identical in every integration repo: the domain, library and logger names
# come from the integration's manifest.json. Installs the library editable from
# a sibling checkout, symlinks the integration into Home Assistant's config and
# writes a lean configuration.yaml if there is none. Safe to run again.
#
# HA_CORE     Home Assistant core checkout  (default: /workspaces/core)
# HA_CONFIG   config directory               (default: $HA_CORE/config)
# LIB_DIR     library checkout               (default: sibling of this repo)
set -euo pipefail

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

read -r domain lib_name lib_loggers < <("$python" -c '
import json, re, sys
from pathlib import Path

manifest = json.loads(next(Path(sys.argv[1], "custom_components").glob("*/manifest.json")).read_text())
requirement = re.split(r"[=<>\[ ]", manifest["requirements"][0])[0]
print(manifest["domain"], requirement, " ".join(manifest.get("loggers", [])))
' "$repo")

lib=${LIB_DIR:-$(dirname "$repo")/$lib_name}
[ -f "$lib/pyproject.toml" ] || { echo "No $lib_name checkout at $lib; set LIB_DIR" >&2; exit 1; }

# The manifest pins a released version, which would make Home Assistant replace
# this editable install from PyPI; dev_hass.sh skips that for the same reason.
uv pip install --python "$python" \
    -c "$core/homeassistant/package_constraints.txt" -e "$lib"
echo "Installed $lib_name (editable) from $lib"

mkdir -p "$config/custom_components"
ln -sfn "$repo/custom_components/$domain" "$config/custom_components/$domain"
echo "Linked $repo/custom_components/$domain into $config/custom_components/"

if [ ! -f "$config/configuration.yaml" ]; then
    # Lean on purpose: default_config pulls in Bluetooth, streaming and more.
    {
        cat <<YAML
frontend:
config:
history:
logbook:
usb:

logger:
  default: info
  logs:
    custom_components.$domain: debug
YAML
        for logger in $lib_loggers; do
            echo "    $logger: debug"
        done
    } > "$config/configuration.yaml"
    echo "Wrote $config/configuration.yaml"
else
    echo "Kept existing $config/configuration.yaml"
fi

echo "Ready. Start Home Assistant with script/dev_hass.sh."
echo "It runs in the foreground; its log is $config/home-assistant.log"
