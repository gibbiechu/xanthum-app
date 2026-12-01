#!/bin/bash
# restart_xanthum.sh — full clean restart, kills every stray copy first.
#
# Why this exists: XANTHUM can end up running more than once (a manual
# "python server.py" plus a LaunchAgent-managed copy, or a leftover process
# from an earlier crash) — that's what caused Telegram replying multiple
# times to one message. This script kills everything, unloads the
# LaunchAgent so it can't auto-relaunch a stale copy mid-restart, confirms
# nothing's left running, then starts exactly one clean process.
#
# Usage:  bash restart_xanthum.sh
set -e

cd "$(dirname "$0")"

echo "→ Stopping any LaunchAgent-managed copy…"
launchctl unload ~/Library/LaunchAgents/com.xanthum.server.plist 2>/dev/null || true

echo "→ Killing any running server.py processes…"
pkill -9 -f "python.*server\.py" 2>/dev/null || true
sleep 1

echo "→ Freeing port 8777 if anything's still holding it…"
lsof -ti:8777 | xargs kill -9 2>/dev/null || true
sleep 1

echo "→ Checking nothing's left running…"
REMAINING=$(ps aux | grep "[s]erver\.py" || true)
if [ -n "$REMAINING" ]; then
  echo "⚠️  Still see a process — stop here and check manually:"
  echo "$REMAINING"
  exit 1
fi
echo "✓ Clean — nothing running."

echo "→ Starting XANTHUM…"
source .venv/bin/activate
python server.py
