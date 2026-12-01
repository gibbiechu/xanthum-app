#!/bin/bash
cd "$(dirname "$0")" || exit 1
.venv/bin/python -m pip install reportlab pillow
echo
echo "Done. Now run Stop XANTHUM.command, then Start XANTHUM.command."
read -n 1 -s -r -p "Press any key to close"
