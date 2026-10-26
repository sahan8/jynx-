#!/usr/bin/env bash
# One-time setup for the desktop app: Python venv (using the system GTK4) + Jynx's voice.
# The whisper "base" speech model downloads itself into models/ on first mic use.
set -euo pipefail
cd "$(dirname "$0")"
python3 -m venv --system-site-packages .venv
.venv/bin/pip install -q -r requirements.txt
.venv/bin/python -m piper.download_voices --download-dir models en_US-lessac-high
echo "Done. Run bin/jynx"
