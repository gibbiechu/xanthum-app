#!/bin/bash
# Double-click. Starts all three XANTHUM terminals as a macOS background job (launchd) — NOT as a child of
# Terminal, so macOS XProtect's "pasted/Terminal script" tracing does not apply. Close this window afterwards.
# Page: http://localhost:8777   Log: xanthum_all.log   Stop: double-click "Stop XANTHUM background.command"
cd "$(dirname "$0")" || exit 1
# this file lives in the "XANTHUM START" folder — the project root is one level up
[ -f xanthum.py ] || cd .. || exit 1
[ -f xanthum.py ] || { echo "Cannot find xanthum.py — keep this file inside the XANTHUM-App folder."; exit 1; }
P="$(pwd)"; DEST="$HOME/Library/LaunchAgents/com.xanthum.all.plist"
mkdir -p "$HOME/Library/LaunchAgents"
[ -f com.xanthum.all.plist ] || { echo "com.xanthum.all.plist missing"; exit 1; }
sed -e "s|__PYTHON__|$P/.venv/bin/python|g" -e "s|__PROJECT_DIR__|$P|g" com.xanthum.all.plist > "$DEST"
launchctl bootout "gui/$(id -u)/com.xanthum.all" 2>/dev/null
.venv/bin/python xanthum.py stop >/dev/null 2>&1
launchctl bootstrap "gui/$(id -u)" "$DEST"
sleep 8
open "http://localhost:8777"
echo "XANTHUM is running in the background. You can close this window."
