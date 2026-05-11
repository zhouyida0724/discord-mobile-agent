#!/usr/bin/env bash
set -euo pipefail

APP_HOME="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CONFIG_PATH="${DISCORD_MOBILE_AGENT_CONFIG:-$HOME/.config/discord-mobile-agent/config.json}"
VENV_PYTHON="$APP_HOME/.venv/bin/python"
CODEX_NODE_BIN_DIR="${CODEX_NODE_BIN_DIR:-}"

if [[ ! -x "$VENV_PYTHON" ]]; then
  echo "Missing virtualenv python: $VENV_PYTHON" >&2
  echo "Run: cd $APP_HOME && python3 -m venv .venv && .venv/bin/python -m pip install -r requirements.txt" >&2
  exit 1
fi

mkdir -p "$APP_HOME/var" "$APP_HOME/var/codex-runs"
cd "$APP_HOME"

export PYTHONUNBUFFERED="${PYTHONUNBUFFERED:-1}"
if [[ -n "$CODEX_NODE_BIN_DIR" && -d "$CODEX_NODE_BIN_DIR" ]]; then
  export PATH="$CODEX_NODE_BIN_DIR:$PATH"
fi

if CERT_PATH="$("$VENV_PYTHON" -c 'import certifi; print(certifi.where())' 2>/dev/null)"; then
  export SSL_CERT_FILE="${SSL_CERT_FILE:-$CERT_PATH}"
  export REQUESTS_CA_BUNDLE="${REQUESTS_CA_BUNDLE:-$SSL_CERT_FILE}"
fi

if [[ -f "$CONFIG_PATH" ]]; then
  PROXY_URL="$("$VENV_PYTHON" - "$CONFIG_PATH" <<'PY'
import json
import sys
from pathlib import Path

path = Path(sys.argv[1])
try:
    data = json.loads(path.read_text(encoding="utf-8"))
except Exception:
    print("")
else:
    print(str(data.get("proxy_url", "")).strip())
PY
)"
  if [[ -n "$PROXY_URL" ]]; then
    export HTTP_PROXY="${HTTP_PROXY:-$PROXY_URL}"
    export HTTPS_PROXY="${HTTPS_PROXY:-$PROXY_URL}"
    export ALL_PROXY="${ALL_PROXY:-$PROXY_URL}"
    export http_proxy="${http_proxy:-$PROXY_URL}"
    export https_proxy="${https_proxy:-$PROXY_URL}"
    export all_proxy="${all_proxy:-$PROXY_URL}"
    export NO_PROXY="${NO_PROXY:-localhost,127.0.0.1,::1}"
    export no_proxy="${no_proxy:-$NO_PROXY}"
  fi
fi

exec "$VENV_PYTHON" -m discord_mobile_agent
