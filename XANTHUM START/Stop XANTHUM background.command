#!/bin/bash
cd "$(dirname "$0")" || exit 1
# this file lives in the "XANTHUM START" folder — the project root is one level up
[ -f xanthum.py ] || cd .. || exit 1
[ -f xanthum.py ] || { echo "Cannot find xanthum.py — keep this file inside the XANTHUM-App folder."; exit 1; }
launchctl bootout "gui/$(id -u)/com.xanthum.all" 2>/dev/null
.venv/bin/python xanthum.py stop
