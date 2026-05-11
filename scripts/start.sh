#!/usr/bin/env bash
set -euo pipefail

APP_HOME="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PID_PATH="$APP_HOME/var/discord-mobile-agent.pid"
LOG_PATH="$APP_HOME/var/bot.log"

existing_pids() {
  pgrep -f "[Pp]ython.*-m discord_mobile_agent" || true
}

mkdir -p "$APP_HOME/var"

PIDS="$(existing_pids)"
if [[ -n "$PIDS" ]]; then
  echo "discord-mobile-agent already appears to be running:"
  echo "$PIDS"
  exit 0
fi

cd "$APP_HOME"
nohup "$APP_HOME/scripts/run.sh" >> "$LOG_PATH" 2>&1 &
PID="$!"
echo "$PID" > "$PID_PATH"

sleep 1
if kill -0 "$PID" 2>/dev/null; then
  echo "started discord-mobile-agent pid=$PID log=$LOG_PATH"
else
  echo "discord-mobile-agent failed to stay running; inspect $LOG_PATH" >&2
  exit 1
fi
