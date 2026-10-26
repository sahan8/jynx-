#!/usr/bin/env bash
# Installs and starts the always-on Jynx Remote Control service (systemd user unit).
# First run `claude remote-control` once in ~/Projects/jynx and answer "y" to enable Remote Control.
set -euo pipefail
mkdir -p ~/.config/systemd/user
ln -sf "$(realpath "$(dirname "$0")/jynx-remote.service")" ~/.config/systemd/user/jynx-remote.service
systemctl --user daemon-reload
systemctl --user enable --now jynx-remote.service
systemctl --user --no-pager status jynx-remote.service | head -5
