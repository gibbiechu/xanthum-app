#!/bin/bash
# Double-click to start XANTHUM (all three terminals). Close this window or press Ctrl+C to stop.
cd "$(dirname "$0")" || exit 1
exec .venv/bin/python xanthum.py
