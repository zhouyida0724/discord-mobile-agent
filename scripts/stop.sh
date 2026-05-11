#!/usr/bin/env bash
set -euo pipefail

APP_HOME="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PID_PATH="$APP_HOME/var/discord-mobile-agent.pid"
LABEL="ai.discord-mobile-agent"
PLIST_PATH="$HOME/Library/LaunchAgents/$LABEL.plist"

if launchctl print "gui/$(id -u)/$LABEL" >/dev/null 2>&1; then
  echo "unloading LaunchAgent $LABEL"
  launchctl bootout "gui/$(id -u)" "$PLIST_PATH"
  exit 0
fi

if [[ -f "$PID_PATH" ]]; then
  PID="$(cat "$PID_PATH")"
  if [[ "$PID" =~ ^[0-9]+$ ]] && kill -0 "$PID" 2>/dev/null; then
    echo "stopping pid $PID"
    kill "$PID"
    rm -f "$PID_PATH"
    exit 0
  fi
  rm -f "$PID_PATH"
fi

PIDS="$(pgrep -f "[Pp]ython.*-m discord_mobile_agent" || true)"
if [[ -z "$PIDS" ]]; then
  echo "discord-mobile-agent is not running"
  exit 0
fi

echo "Refusing to stop process(es) not started from pidfile or LaunchAgent:"
echo "$PIDS"
echo "Stop them manually after confirming they are safe to terminate."
exit 2
