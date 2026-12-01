"""
bursa_watcher.py — background loop that runs Bursa Watch on its own, without
needing a manual scan or the full XANTHUM morning-scan pipeline.

Added 2026-09-21 per direct request: "it should be automated, I don't wanna
do it manually for bursa watch, I just need to know when I should enter and
once enter when come out, it should let me know I should buy."

Before this, pre_earnings_watch.scan_watchlist() (the entry check) and
resolve_all_pending() (the exit check) only ran piggybacked at the end of a
full job_scan() — i.e. once a day at AUTO_SCAN_TIMES (09:35), or whenever you
manually clicked "Run Morning Scan." That's fine for the heavy TradingAgents
debate pipeline (genuinely expensive, no reason to run it more than once a
day), but Bursa Watch itself is cheap (no LLM debate involved — just a
volume-ratio + earnings-date check per ticker) and benefits from checking
more than once a day: moomoo_quotes.live_volume_ratio() can see an in-
progress spike day intraday, not just at end-of-day close.

This loop decouples Bursa Watch from the morning-scan cadence entirely: it
runs check_ticker()/resolve on its own interval, all day, and pushes a
Telegram alert (via telegram_bridge's "bursa" bot — same channel as other
per-ticker real-money nudges) the moment something actually fires or
resolves. The alerts themselves (telegram_bridge.format_bursa_entry/exit)
carry the real, current win_rate() numbers inline every time, since this
project has NO backtest evidence of a proven edge yet on this strategy (see
pre_earnings_watch.py's own docstring) — an automated "enter now" nudge on
real money must say so, not just look confident.

No-op if the "bursa" bot isn't configured in .env. Fails soft throughout —
one bad ticker fetch never kills the loop for the rest.
"""
from __future__ import annotations

import os
import threading
import time

INTERVAL_S = int(os.environ.get("BURSA_WATCH_INTERVAL_MIN", "30")) * 60

_started = False


def daily_digest() -> None:
    """Once a day: tell the user where the 60-day window stands, so silence never means 'broken'."""
    import json
    from datetime import datetime
    from pathlib import Path
    f = Path(__file__).parent / "bursa_digest_sent.json"
    today = datetime.now().strftime("%Y-%m-%d")
    try:
        if json.loads(f.read_text()).get("date") == today:
            return
    except Exception:
        pass
    import pre_earnings_watch as p
    import scanner
    from bursa_earnings import get_earnings_date
    import telegram_bridge
    rows = []
    for tk in scanner.MY_MIDCAP_UNIVERSE:
        try:
            r = p.check_ticker(tk)
        except Exception:
            continue
        rows.append(r)
    near = [r for r in rows if r.get("category") == "near_report"]
    watching = [r for r in rows if r.get("category") == "watching"]
    nodate = [r for r in rows if r.get("category") in ("no_date", "outside_window")]
    nxt = sorted([r for r in watching if r.get("days_to_earnings") is not None], key=lambda r: r["days_to_earnings"])[:5]
    lines = [f"🇲🇾 Bursa Watch — {today}",
             f"{len(rows)} stocks tracked · {len(near)} in the 30-day entry zone · {len(watching)} inside the 60-day window (waiting) · {len(nodate)} no usable date.",
             "Entry rule: volume ≥2× normal AND a green close, only in the last 30 days before results — so no alert yet is normal until the dates below get close."]
    for r in near:
        lines.append(f"🔔 {r['ticker']} {r.get('company_name') or ''} — reports in {r['days_to_earnings']}d · volume {r.get('volume_ratio')}× · {'FIRING' if r.get('flagged') else 'not firing'}")
    for r in nxt:
        lines.append(f"⏳ {r['ticker']} {r.get('company_name') or ''} — reports {r['earnings_date']} ({r['days_to_earnings']}d), enters the 30-day zone ~{max(0, r['days_to_earnings'] - 30)}d from now")
    lines.append("⚠ Analysis only — not financial advice.")
    telegram_bridge.send("bursa", "\n".join(lines))
    f.write_text(json.dumps({"date": today}))


def run_once() -> None:
    import telegram_bridge
    if not telegram_bridge.configured("bursa"):
        return
    try:
        daily_digest()
    except Exception as e:
        print(f"[bursa_watcher] digest failed (non-fatal): {e}")
    try:
        import pre_earnings_watch
        # Resolve first (closes anything that hit target/deadline since the
        # last tick and fires the exit alert), then scan (opens any new
        # fire and fires the entry alert) — same order job_scan() already
        # used, kept consistent so nothing behaves differently just because
        # it's running on this loop instead of piggybacked on a morning scan.
        pre_earnings_watch.resolve_all_pending()
        pre_earnings_watch.scan_watchlist()
    except Exception as e:
        print(f"[bursa_watcher] tick failed (non-fatal): {e}")


def _loop():
    while True:
        try:
            run_once()
        except Exception as e:
            print(f"[bursa_watcher] loop error: {e}")
        time.sleep(INTERVAL_S)


def start():
    """Starts the background watcher thread once. Safe to call multiple
    times — only the first call actually starts it. No-op if the 'levels'
    bot isn't configured, so an idle unconfigured install doesn't spin a
    useless loop."""
    global _started
    if _started or os.environ.get("XANTHUM_MARKET", "US") != "MY":
        # 2026-10-08: the US terminal ran its own copy of Bursa Watch with its own track record → every BURSA BUY
        # was sent twice ("[🇺🇸 US] 🟢 BURSA BUY …") and dedupe couldn't see the other terminal's alerts.
        return
    import telegram_bridge
    if not telegram_bridge.configured("bursa"):
        return
    _started = True
    threading.Thread(target=_loop, daemon=True).start()
    print(f"[bursa_watcher] started — checking Bursa Watch entries/exits every {INTERVAL_S // 60} min, "
          "alerts on the 'levels' Telegram bot")


if __name__ == "__main__":
    run_once()
