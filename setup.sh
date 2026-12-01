#!/usr/bin/env bash
# Gold & Stocks Signal Agent — one-shot setup
# Installs: tradingview-mcp (Node), TradingAgents (Python), optional Vibe-Trading
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"

echo "==> Checking prerequisites..."
command -v node >/dev/null || { echo "ERROR: Node.js 18+ required. Install from https://nodejs.org"; exit 1; }
command -v git  >/dev/null || { echo "ERROR: git required"; exit 1; }
PY=python3; command -v $PY >/dev/null || { echo "ERROR: Python 3.11+ required"; exit 1; }

# ---------- 1. TradingView MCP ----------
if [ ! -d vendor/tradingview-mcp ]; then
  echo "==> Cloning tradingview-mcp..."
  git clone https://github.com/tradesdontlie/tradingview-mcp.git vendor/tradingview-mcp
fi
echo "==> Installing tradingview-mcp deps..."
(cd vendor/tradingview-mcp && npm install)

# ---------- 2. TradingAgents ----------
if [ ! -d vendor/TradingAgents ]; then
  echo "==> Cloning TradingAgents..."
  git clone https://github.com/TauricResearch/TradingAgents.git vendor/TradingAgents
fi
echo "==> Creating Python venv + installing TradingAgents..."
if [ ! -d .venv ]; then $PY -m venv .venv; fi
source .venv/bin/activate
pip install --upgrade pip -q
pip install -q ./vendor/TradingAgents
pip install -q -r requirements-stocks.txt   # openbb + rest of the stack

# ---------- 2b. Hermes Agent (orchestration layer) ----------
# hermes-agent's build backend refuses a normal wheel/sdist build (its
# maintainers only support their shell installer, Docker, Nix, or an
# editable install) — so it can't sit in requirements-stocks.txt. Clone +
# editable-install it here instead, same pattern as TradingAgents/Kronos.
if [ ! -d vendor/HermesAgent ]; then
  echo "==> Cloning hermes-agent..."
  git clone https://github.com/NousResearch/hermes-agent.git vendor/HermesAgent
fi
echo "==> Installing hermes-agent (editable)..."
pip install -q -e vendor/HermesAgent || echo "   WARNING: hermes-agent install failed — hermes_bridge.py will just no-op without it."

# ---------- 3. Optional: Vibe-Trading ----------
read -r -p "Install Vibe-Trading too (backtests, shadow account, journal)? [y/N] " VT || VT=n
if [[ "${VT:-n}" =~ ^[Yy]$ ]]; then
  pip install -q vibe-trading-ai
  echo "   Run 'vibe-trading init' later to configure its .env"
fi

# ---------- 4. Write MCP config ----------
echo "==> Writing .mcp.json (project-level Claude Code MCP config)..."
cat > .mcp.json <<EOF
{
  "mcpServers": {
    "tradingview": {
      "command": "node",
      "args": ["$ROOT/vendor/tradingview-mcp/src/server.js"]
    }
  }
}
EOF

# ---------- 5. Done ----------
cat <<'EOM'

============================================================
Setup complete. Next steps:

1. Copy .env.example to .env and add your API keys.

2. Launch TradingView Desktop with the debug port:
     macOS:   ./vendor/tradingview-mcp/scripts/launch_tv_debug_mac.sh
     Windows: vendor\tradingview-mcp\scripts\launch_tv_debug.bat
     Linux:   ./vendor/tradingview-mcp/scripts/launch_tv_debug_linux.sh

3. Start Claude Code in THIS folder:
     claude

4. Verify: ask Claude "run tv_health_check"

5. First signal: ask Claude "full signal check on gold"
============================================================
EOM
