#!/usr/bin/env bash
# Double-click ONCE to make XANTHUM start automatically every time you log
# into your Mac — no Terminal, no double-clicking a launcher, ever again.
#
# What this does:
#   1. Registers a macOS LaunchAgent (com.xanthum.server) that runs
#      server.py in the background at login, and restarts it automatically
#      if it ever crashes.
#   2. Starts it right now too, so you don't have to log out/in to test it.
#
# After this, the dashboard is simply always running at
# http://localhost:8777 — bookmark that URL, or keep using
# "Launch XANTHUM.command" to open it (it'll just open the browser since
# the server's already up).
#
# To undo this later, double-click "Uninstall Launch Agent.command".

set -e
cd "$(dirname "$0")"
PROJECT_DIR="$(pwd)"
PLIST_NAME="com.xanthum.server.plist"
DEST="$HOME/Library/LaunchAgents/$PLIST_NAME"

if [ -x "$PROJECT_DIR/.venv/bin/python" ]; then
  PYTHON_BIN="$PROJECT_DIR/.venv/bin/python"
else
  PYTHON_BIN="$(command -v python3)"
fi

echo "Project dir: $PROJECT_DIR"
echo "Python:      $PYTHON_BIN"

mkdir -p "$HOME/Library/LaunchAgents"

# Fill in the two placeholders and write the real plist to LaunchAgents.
sed -e "s|__PYTHON__|$PYTHON_BIN|g" \
    -e "s|__PROJECT_DIR__|$PROJECT_DIR|g" \
    "$PROJECT_DIR/$PLIST_NAME" > "$DEST"

# Unload first in case it's already installed (avoids "already loaded" noise
# on a re-run), then load it fresh.
launchctl unload "$DEST" 2>/dev/null || true
launchctl load "$DEST"

echo ""
echo "Installed. XANTHUM will now start automatically every time you log in."
echo "Starting it now too..."
sleep 2
open "http://localhost:8777"
echo ""
echo "If that didn't load, give it a few more seconds and refresh — check"
echo "$PROJECT_DIR/xanthum_server.log if it still doesn't come up."
sleep 4
