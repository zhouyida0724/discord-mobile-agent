#!/usr/bin/env bash
set -euo pipefail

APP_HOME="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
START=0
LABEL="ai.discord-mobile-agent"
SERVICE_NAME="discord-mobile-agent.service"
SERVICE_PATH="${SERVICE_PATH:-$PATH}"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --start)
      START=1
      shift
      ;;
    -h|--help)
      cat <<'EOF'
Usage: scripts/install-service.sh [--start]

Installs a per-user service for the current OS.
- macOS: ~/Library/LaunchAgents/ai.discord-mobile-agent.plist
- Linux: ~/.config/systemd/user/discord-mobile-agent.service
EOF
      exit 0
      ;;
    *)
      echo "unknown argument: $1" >&2
      exit 2
      ;;
  esac
done

render_template() {
  local template="$1"
  local output="$2"
  "$APP_HOME/.venv/bin/python" - "$template" "$output" "$APP_HOME" "$SERVICE_PATH" <<'PY'
from pathlib import Path
import sys

template, output, app_home, service_path = sys.argv[1:5]
text = Path(template).read_text(encoding="utf-8")
text = text.replace("__APP_HOME__", app_home)
text = text.replace("__SERVICE_PATH__", service_path)
Path(output).write_text(text, encoding="utf-8")
PY
}

[[ -x "$APP_HOME/.venv/bin/python" ]] || {
  echo "missing .venv/bin/python; run scripts/bootstrap.sh first" >&2
  exit 1
}

mkdir -p "$APP_HOME/var"

case "$(uname -s)" in
  Darwin)
    DEST="$HOME/Library/LaunchAgents/$LABEL.plist"
    mkdir -p "$(dirname "$DEST")"
    render_template "$APP_HOME/launchd/$LABEL.plist" "$DEST"
    echo "installed=$DEST"
    if [[ "$START" -eq 1 ]]; then
      launchctl bootout "gui/$(id -u)" "$DEST" >/dev/null 2>&1 || true
      launchctl bootstrap "gui/$(id -u)" "$DEST"
      launchctl kickstart -k "gui/$(id -u)/$LABEL"
      echo "started=$LABEL"
    fi
    ;;
  Linux)
    DEST="$HOME/.config/systemd/user/$SERVICE_NAME"
    mkdir -p "$(dirname "$DEST")"
    render_template "$APP_HOME/systemd/$SERVICE_NAME" "$DEST"
    echo "installed=$DEST"
    systemctl --user daemon-reload
    systemctl --user enable "$SERVICE_NAME"
    if [[ "$START" -eq 1 ]]; then
      systemctl --user restart "$SERVICE_NAME"
      echo "started=$SERVICE_NAME"
    fi
    ;;
  *)
    echo "unsupported OS: $(uname -s)" >&2
    exit 1
    ;;
esac
