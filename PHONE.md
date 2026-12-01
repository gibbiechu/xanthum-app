# XANTHUM on your phone — app + notifications (free)

XANTHUM is an installable app (PWA) with its own notifications. It still runs on your Mac; the phone is a window into it.
Telegram keeps working as before — the app is a second channel with the same alerts.

## On the Mac (works today)
1. Start XANTHUM by double-clicking **Start XANTHUM.command**, then open http://localhost:8777 in Chrome or Safari.
2. Click the **bell** (top right) → **Turn on** → allow notifications. A test notification arrives.
3. Optional: Chrome menu → *Install XANTHUM* (or Safari → File → *Add to Dock*) so it opens like an app.

## On your phone (one-time setup, ~10 minutes)
Notifications on a phone need a secure (https) link to your Mac. Tailscale gives you one, privately and free.
1. Install **Tailscale** on the Mac (tailscale.com/download) and on the phone; sign in with the same account on both.
2. On the Mac, in the Tailscale menu-bar app or Terminal: `tailscale serve --bg 8777`
   It shows an address like `https://your-mac.your-tailnet.ts.net`. Do **not** use `tailscale funnel` (that makes it public).
3. Recommended: add a password — put `XANTHUM_ACCESS_TOKEN=some-long-secret` in `.env`, restart XANTHUM, and sign in once on the phone.
4. On the phone (Tailscale switched ON) open that https address.
5. Install it:
   - **iPhone (iOS 16.4 or newer):** Safari → Share → *Add to Home Screen*. Open XANTHUM **from the home-screen icon** (notifications only work there).
   - **Android:** Chrome → menu → *Install app*.
6. In the app tap the **bell** → **Turn on** → Allow. You get a test notification.

## What you get
- Every alert XANTHUM sends to Telegram also lands in the app's **inbox** (bell, top right), filterable by desk
  (Morning Scan, Insider Desk, News Desk, Holdings Watch, Bursa Desk, Macro Desk…), with the PDF file and a one-tap
  **Research** button for each stock named in it.
- A push notification for each alert (Bursa alerts are grouped into one push per Bursa file, like Telegram).
- While XANTHUM is open, new alerts also pop up as small cards in the corner.

## Rules
- The Mac must be on, awake and running XANTHUM — it is the Mac that sends the notifications.
- To pause all app pushes: `NOTIFY_PUSH=0` in `.env` (the inbox keeps filling). `NOTIFY=0` turns the app channel off.
- The app never places orders. Prices/signals are never cached offline (stale numbers are worse than an error).
- Turn notifications off per device with the bell → **Turn off**.
