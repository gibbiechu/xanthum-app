#!/bin/bash
# XANTHUM on your phone — double-click me AFTER XANTHUM is running and Tailscale is installed + signed in.
# It shares http://localhost:8777 privately (only YOUR Tailscale devices) as an https address the phone can open.
cd "$(dirname "$0")"
echo "=== XANTHUM phone setup ==="
TS=""
for c in tailscale /Applications/Tailscale.app/Contents/MacOS/Tailscale /usr/local/bin/tailscale /opt/homebrew/bin/tailscale; do
  if command -v "$c" >/dev/null 2>&1 || [ -x "$c" ]; then TS="$c"; break; fi
done
if [ -z "$TS" ]; then
  echo "Tailscale is not installed on this Mac yet."
  echo "1) Install it: https://tailscale.com/download (free) and sign in."
  echo "2) Install Tailscale on your phone too and sign in with the SAME account."
  echo "3) Double-click this file again."
  open "https://tailscale.com/download/mac"
  read -n 1 -s -r -p "Press any key to close…"; exit 0
fi
if ! curl -s -o /dev/null -m 3 http://localhost:8777/; then
  echo "XANTHUM is not running. Double-click 'Start XANTHUM.command' first, wait ~30 s, then run me again."
  read -n 1 -s -r -p "Press any key to close…"; exit 0
fi
echo "Turning on private sharing… (if a link appears below, open it, click Enable/Approve, then come back)"
"$TS" serve --bg 8777 2>&1 | tee "$HOME/xanthum_tailscale.txt"
DNS=$("$TS" status --json 2>/dev/null | /usr/bin/python3 -c "import sys,json;print(json.load(sys.stdin)['Self']['DNSName'].rstrip('.'))" 2>/dev/null)
echo
if [ -n "$DNS" ]; then
  echo "✅ Your private XANTHUM address:  https://$DNS"
  echo "$DNS" > phone_address.txt
else
  echo "Couldn't read the address automatically — it is shown above (https://…ts.net)."
fi
echo
echo "On your phone (Tailscale switched ON):"
echo "  1. Open that https address in Safari (iPhone) or Chrome (Android)."
echo "  2. iPhone: Share → Add to Home Screen → open XANTHUM from the new icon."
echo "     Android: menu → Install app."
echo "  3. Tap the bell (top right) → Turn on → Allow."
echo
echo "To stop sharing later:  $TS serve --https=443 off"
read -n 1 -s -r -p "Press any key to close…"
