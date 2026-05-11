#!/usr/bin/env bash
set -euo pipefail

APP_HOME="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CONFIG_PATH="${DISCORD_MOBILE_AGENT_CONFIG:-$HOME/.config/discord-mobile-agent/config.json}"
SKIP_SERVICE=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --config)
      CONFIG_PATH="$2"
      shift 2
      ;;
    --skip-service)
      SKIP_SERVICE=1
      shift
      ;;
    -h|--help)
      cat <<'EOF'
Usage: scripts/check-deploy.sh [--config PATH] [--skip-service]

Validates local deployment prerequisites without starting the bot.
EOF
      exit 0
      ;;
    *)
      echo "unknown argument: $1" >&2
      exit 2
      ;;
  esac
done

fail() {
  echo "deploy_check=failed reason=$*" >&2
  exit 1
}

[[ -d "$APP_HOME" ]] || fail "app home missing"
[[ -x "$APP_HOME/.venv/bin/python" ]] || fail "missing .venv/bin/python; run scripts/bootstrap.sh"
[[ -f "$CONFIG_PATH" ]] || fail "missing config: $CONFIG_PATH"

"$APP_HOME/.venv/bin/python" - "$CONFIG_PATH" <<'PY'
import json
import os
import shutil
import stat
import sys
from pathlib import Path

path = Path(sys.argv[1]).expanduser()
try:
    data = json.loads(path.read_text(encoding="utf-8"))
except Exception as exc:
    print(f"deploy_check=failed reason=invalid config JSON: {exc}", file=sys.stderr)
    raise SystemExit(1)

def fail(message: str) -> None:
    print(f"deploy_check=failed reason={message}", file=sys.stderr)
    raise SystemExit(1)

token = str(data.get("discord_token", "")).strip()
if not token or token.startswith("PASTE_"):
    fail("discord_token is still placeholder")
if "Bot " in token or "Authorization" in token:
    fail("discord_token should contain only the raw token, not an Authorization header")
if not data.get("allowed_user_ids"):
    fail("allowed_user_ids must be non-empty")

mode = stat.S_IMODE(path.stat().st_mode)
if os.name != "nt" and mode & 0o077:
    fail(f"config permissions are too broad: {oct(mode)}; run chmod 600 {path}")

worker = data.get("codex_worker") or {}
codex_path = str(worker.get("codex_path") or "codex")
if "/" in codex_path:
    if not Path(codex_path).expanduser().exists():
        fail(f"codex executable not found: {codex_path}")
else:
    if not shutil.which(codex_path):
        fail(f"codex executable not found on PATH: {codex_path}")

cwd = Path(str(worker.get("cwd") or Path.home())).expanduser()
if not cwd.exists():
    fail(f"codex_worker.cwd does not exist: {cwd}")

commands = data.get("codex_commands") or {}
roots = commands.get("project_roots") or [str(cwd)]
if not isinstance(roots, list) or not roots:
    fail("codex_commands.project_roots must be a non-empty list or omitted")

print("config=ok token=<redacted>")
print(f"codex_path=ok value={codex_path}")
print(f"worker_cwd=ok path={cwd}")
PY

if [[ "$SKIP_SERVICE" -eq 0 ]]; then
  case "$(uname -s)" in
    Darwin)
      if [[ -f "$HOME/Library/LaunchAgents/ai.discord-mobile-agent.plist" ]]; then
        echo "service=launchd-installed"
      else
        echo "service=launchd-not-installed"
      fi
      ;;
    Linux)
      if command -v systemctl >/dev/null 2>&1 && systemctl --user status discord-mobile-agent.service >/dev/null 2>&1; then
        echo "service=systemd-user-active"
      else
        echo "service=systemd-user-not-active"
      fi
      ;;
    *)
      echo "service=unsupported-os"
      ;;
  esac
fi

echo "deploy_check=ok"
