#!/usr/bin/env bash
# Start MCP after resolving a live ADB serial (phone wireless / USB / MuMu).
# Use as the MCP "command" in Cursor/Codex — do NOT pin a stale MANO_DEVICE_SERIAL
# in MCP env unless you intend to force that device (stale values are ignored).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

# Cursor / agent-host often inject HTTP(S)_PROXY / ALL_PROXY / SOCKS* into child
# processes. adb and u2 then fail (ready → ok:false or opaque "Error executing tool").
# Clear them for this MCP process only; do not touch the parent IDE env.
unset HTTP_PROXY HTTPS_PROXY ALL_PROXY http_proxy https_proxy all_proxy \
  SOCKS_PROXY SOCKS5_PROXY socks_proxy socks5_proxy \
  GIT_HTTP_PROXY GIT_HTTPS_PROXY 2>/dev/null || true

# Prefer project venv / uv-managed binary when present.
if [[ -x "$ROOT/.venv/bin/mau-mcp" ]]; then
  MAU_MCP="$ROOT/.venv/bin/mau-mcp"
elif command -v mau-mcp >/dev/null 2>&1; then
  MAU_MCP="$(command -v mau-mcp)"
else
  echo "mau-mcp not found; run: uv sync --extra dev" >&2
  exit 1
fi

# Resolve serial every MCP start: keep env only if still "device", else re-pick.
# shellcheck disable=SC1091
eval "$(bash "$ROOT/scripts/resolve-adb-serial.sh")"

if [[ -z "${MAU_TRACES_DIR:-}" ]]; then
  if [[ -n "${MAU_RUNS_DIR:-}" ]]; then
    export MAU_TRACES_DIR="$(dirname "$MAU_RUNS_DIR")/traces"
  else
    export MAU_TRACES_DIR="$ROOT/traces"
  fi
fi
exec "$MAU_MCP" "$@"
