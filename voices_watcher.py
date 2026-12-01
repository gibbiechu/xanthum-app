"""
voices_watcher.py — pushes "someone you watch just said BUY" to Telegram.

Added 2026-09-26 per direct request: every time Trump, Serenity or anyone
on the Notable Voices list says buy / is bullish on a stock, send it to the
Morning Scan bot ('top5' in telegram_bridge) — "especially the Serenity
fella".

Runs voices_agent.scan() on its own every VOICES_ALERT_INTERVAL_MIN
(default 60), then alerts on NEW items only where the person bought, or the
post/story reads bullish for a specific, real listed ticker. Serenity (or
anyone in VOICES_PRIORITY) is flagged ⭐ and listed first.

Cost stays bounded: X reads obey the RM daily budget in voices_agent
(X pauses when it's used; news keeps going, free), and already-classified
posts are never re-sent to the LLM (voices_enrich_cache.json).

Every message says plainly that this is someone's opinion, not a XANTHUM
signal — the point is "go look at this", not "buy this". Notification
only: nothing here can place, modify or cancel an order.
No-op if the top5 bot isn't configured.
"""
from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).parent
SENT_FILE = ROOT / "voices_alerted.json"
BOT = "top5"
_started = False


def _interval_s() -> int:
    return max(15, int(os.environ.get("VOICES_ALERT_INTERVAL_MIN", "60") or 60)) * 60


def _priority() -> set[str]:
    raw = os.environ.get("VOICES_PRIORITY", "Serenity,aleabitoreddit")
    return {p.strip().lower() for p in raw.split(",") if p.strip()}


def _load_sent() -> list[str]:
    try:
        return json.loads(SENT_FILE.read_text())
    except Exception:
        return []


def _is_buy(it: dict) -> list[dict]:
    """The tickers this item is a buy signal for (empty = not a buy)."""
    # Tightened 2026-09-27 per direct feedback: only EXPLICIT calls — the
    # person bought / is buying / says "buy this". Commentary like "AI spend
    # will hit trillions" is classified call="none" and never alerts.
    if it.get("call") != "buy":
        return []
    tks = [t for t in it.get("tickers", []) if t.get("stance") != "bearish"]
    return [t for t in tks if t.get("price") is not None]  # only real, priced tickers


def _recent(it: dict, hours: int = 18) -> bool:
    try:
        d = datetime.fromisoformat((it.get("date") or "").replace("Z", "+00:00"))
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        return datetime.now(timezone.utc) - d <= timedelta(hours=hours)
    except Exception:
        return False


def _fmt(it: dict, tks: list[dict], star: bool) -> str:
    src = "𝕏" if it.get("source_type") == "x" else (it.get("publisher") or "news")
    verb = "BOUGHT" if it.get("action") == "bought" else "bullish on"
    tk = ", ".join(f"${t['symbol']}" + (f" ({t['chg_pct']:+.1f}% today)" if t.get("chg_pct") is not None else "")
                   for t in tks)
    lines = [f"{'⭐ ' if star else ''}🟢 {it['person']} — {verb} {tk}  [{src}]",
             f"“{it['title'][:280]}”"]
    if it.get("why"):
        lines.append(f"→ {it['why']}")
    # X links are short and go straight to the post; Google News links are
    # 300+ characters of redirect junk, so news items just name the source.
    if it.get("source_type") == "x":
        lines.append(it.get("url") or "")
    return "\n".join(l for l in lines if l)


def run_once() -> int:
    import telegram_bridge
    import voices_agent
    if not telegram_bridge.configured(BOT):
        return 0
    try:
        res = voices_agent.scan(days=2, lang="en", use_cache=False)
    except Exception as e:
        print(f"[voices_watcher] scan failed (non-fatal): {e}")
        return 0
    sent = _load_sent()
    seen = set(sent)
    pri = _priority()
    new = []
    for it in res.get("feed", []):
        key = it.get("url") or it["title"]
        if key in seen or not _recent(it):
            continue
        tks = _is_buy(it)
        if not tks:
            continue
        star = (it.get("person", "").lower() in pri) or ((it.get("handle") or "").lower() in pri)
        new.append((star, it, tks, key))
    # The same story syndicated by several outlets (e.g. "Berkshire buys
    # Lennar" ×3) → one alert per person + ticker set; the rest are still
    # marked sent so they don't come back next hour.
    uniq, dup_keys, seen_pt = [], [], set()
    for row in sorted(new, key=lambda x: x[1].get("date") or "", reverse=True):
        pt = (row[1].get("person"), tuple(sorted(t["symbol"] for t in row[2])))
        if pt in seen_pt:
            dup_keys.append(row[3])
            continue
        seen_pt.add(pt)
        uniq.append(row)
    new = uniq
    if not new:
        return 0
    # Priority people (⭐ Serenity) first, newest first within each group.
    new.sort(key=lambda x: x[1].get("date") or "", reverse=True)
    new.sort(key=lambda x: not x[0])
    body = "\n\n".join(_fmt(it, tks, star) for star, it, tks, _ in new[:8])
    extra = f"\n\n(+{len(new) - 8} more in Notable Voices)" if len(new) > 8 else ""
    text = (f"📣 NOTABLE VOICES — {len(new)} new buy call{'s' if len(new) != 1 else ''}\n\n{body}{extra}\n\n"
            "⚠ These are other people's opinions, not a XANTHUM signal. Run Research / Deep Dive "
            "on the ticker before buying anything.")
    if telegram_bridge.send(BOT, text):
        sent += [k for _, _, _, k in new] + dup_keys
        try:
            SENT_FILE.write_text(json.dumps(sent[-1000:]))
        except Exception:
            pass
        return len(new)
    return 0


def _loop():
    time.sleep(90)  # let the server finish starting before the first scan
    while True:
        # No scans on Saturday/Sunday (markets shut, and it saves X credits
        # + LLM calls) — per direct request 2026-09-27.
        if datetime.now().weekday() >= 5 and os.environ.get("VOICES_WEEKENDS", "0") != "1":
            time.sleep(_interval_s())
            continue
        try:
            n = run_once()
            if n:
                print(f"[voices_watcher] sent {n} new buy call(s) to Telegram")
        except Exception as e:
            print(f"[voices_watcher] loop error: {e}")
        time.sleep(_interval_s())


def start():
    global _started
    if _started:
        return
    import telegram_bridge
    if not telegram_bridge.configured(BOT):
        return
    if os.environ.get("VOICES_ALERTS", "1").strip().lower() in ("0", "false", "off"):
        return
    _started = True
    threading.Thread(target=_loop, daemon=True).start()
    print(f"[voices_watcher] started — Notable Voices buy calls → Telegram '{BOT}' bot every "
          f"{_interval_s() // 60} min (priority: {', '.join(sorted(_priority()))})")


if __name__ == "__main__":
    print(run_once(), "sent")
