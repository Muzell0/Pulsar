#!/usr/bin/env sh
# Pulsar launcher for macOS/Linux. First run sets everything up.
set -e
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  echo "Setting up Pulsar for the first time..."
  python3 -m venv .venv
  .venv/bin/python -m pip install --upgrade pip
  .venv/bin/python -m pip install -r requirements.txt
fi
[ -f pulsar.toml ] || cp pulsar.example.toml pulsar.toml
command -v deno >/dev/null || command -v node >/dev/null || echo "YouTube playback needs Deno: https://deno.com (local files work without it)"
exec .venv/bin/python -m pulsar --open "$@"
