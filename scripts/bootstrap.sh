#!/usr/bin/env bash
set -euo pipefail

APP_HOME="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CONFIG_PATH="${DISCORD_MOBILE_AGENT_CONFIG:-$HOME/.config/discord-mobile-agent/config.json}"
PYTHON_BIN="${PYTHON_BIN:-python3}"
VENV_PYTHON="$APP_HOME/.venv/bin/python"

mkdir -p "$APP_HOME/var" "$(dirname "$CONFIG_PATH")"

if [[ ! -x "$VENV_PYTHON" ]]; then
  "$PYTHON_BIN" -m venv "$APP_HOME/.venv"
fi

"$VENV_PYTHON" -m pip install --upgrade pip
"$VENV_PYTHON" -m pip install -r "$APP_HOME/requirements.txt"

if [[ ! -f "$CONFIG_PATH" ]]; then
  cp "$APP_HOME/config.example.json" "$CONFIG_PATH"
  chmod 600 "$CONFIG_PATH"
  echo "created_config=$CONFIG_PATH"
  echo "edit_config=Set discord_token, allowed_user_ids, codex_worker.codex_path, codex_worker.cwd, and codex_commands.project_roots."
else
  chmod 600 "$CONFIG_PATH"
  echo "config_exists=$CONFIG_PATH"
fi

echo "bootstrap=ok"
echo "next=Edit $CONFIG_PATH, then run: $APP_HOME/scripts/check-deploy.sh && $APP_HOME/scripts/install-service.sh --start"
