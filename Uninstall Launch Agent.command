#!/usr/bin/env bash
# Double-click to stop XANTHUM from auto-starting at login.
# (Doesn't delete anything else — your trades.json, signals_log.md etc.
# are untouched. This only removes the login auto-start.)
set -e
PLIST_NAME="com.xanthum.server.plist"
DEST="$HOME/Library/LaunchAgents/$PLIST_NAME"

if [ -f "$DEST" ]; then
  launchctl unload "$DEST" 2>/dev/null || true
  rm -f "$DEST"
  echo "Removed. XANTHUM will no longer start automatically at login."
  echo "(If it's currently running, use Stop XANTHUM.command to stop it too.)"
else
  echo "No auto-start was installed — nothing to do."
fi
sleep 3
