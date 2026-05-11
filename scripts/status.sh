#!/usr/bin/env bash
set -euo pipefail

APP_HOME="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CONFIG_PATH="${DISCORD_MOBILE_AGENT_CONFIG:-$HOME/.config/discord-mobile-agent/config.json}"
LABEL="ai.discord-mobile-agent"
PID_PATH="$APP_HOME/var/discord-mobile-agent.pid"
BOT_LOG="$APP_HOME/var/bot.log"
LAUNCHD_OUT="$APP_HOME/var/launchd.out.log"
LAUNCHD_ERR="$APP_HOME/var/launchd.err.log"

echo "app_home=$APP_HOME"
echo "config_path=$CONFIG_PATH"

if launchctl print "gui/$(id -u)/$LABEL" >/dev/null 2>&1; then
  echo "launchagent=loaded label=$LABEL"
else
  echo "launchagent=not-loaded label=$LABEL"
fi

if [[ -f "$PID_PATH" ]]; then
  echo "pidfile=$(cat "$PID_PATH")"
else
  echo "pidfile=missing"
fi

PIDS="$(pgrep -f "[Pp]ython.*-m discord_mobile_agent" || true)"
if [[ -n "$PIDS" ]]; then
  echo "process=running"
  echo "$PIDS" | while IFS= read -r pid; do
    ps -p "$pid" -o pid=,ppid=,etime=,command= || echo "process_detail_unavailable pid=$pid"
  done
else
  echo "process=not-running"
fi

"$APP_HOME/.venv/bin/python" - "$CONFIG_PATH" <<'PY'
import json
import sys
from pathlib import Path

path = Path(sys.argv[1])
if not path.exists():
    print("config=missing")
    raise SystemExit(0)

try:
    data = json.loads(path.read_text(encoding="utf-8"))
except Exception as exc:
    print(f"config=invalid error={exc}")
    raise SystemExit(0)

worker = data.get("codex_worker") or {}
bridge = data.get("codex_bridge") or {}
print("config=present token=<redacted>")
print(f"proxy_url={data.get('proxy_url') or ''}")
print(f"allowed_user_ids_count={len(data.get('allowed_user_ids') or [])}")
print(f"allowed_channel_ids_count={len(data.get('allowed_channel_ids') or [])}")
print(f"codex_worker.enabled={bool(worker.get('enabled'))}")
print(f"codex_worker.codex_path={worker.get('codex_path') or ''}")
print(f"codex_worker.cwd={worker.get('cwd') or ''}")
print(f"codex_worker.run_dir={worker.get('run_dir') or ''}")
print(f"codex_bridge.enabled={bool(bridge.get('enabled'))}")
print(f"codex_bridge.dm_plain_text_to_codex={bool(bridge.get('dm_plain_text_to_codex'))}")
PY

for log in "$BOT_LOG" "$LAUNCHD_OUT" "$LAUNCHD_ERR"; do
  if [[ -f "$log" ]]; then
    echo "log=$(basename "$log") size=$(wc -c < "$log") path=$log"
  else
    echo "log=$(basename "$log") missing path=$log"
  fi
done
