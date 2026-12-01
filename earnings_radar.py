"""earnings_radar.py — EARNINGS RADAR (US terminal). 2026-10-28.

Owner: "why did we miss Vertiv +14.2% pre-market, and today's important Microsoft earnings — why didn't you tell me?"
Facts found: earnings_watch only kept the top-25 "SMCI-like" names (VRT and MSFT were not in it), nothing alerted on
earnings days, and the scan card flag said MSFT "EARNINGS IN 2 DAYS" while it reports tonight (date bug, fixed in intel).

What this does (ALERTS ONLY — no paper trade, because research/earnings_gap_bt_20261028.py found NO day-trade edge in
buying an earnings gap: gap-up >= 6% bought at the open → same-day close −0.1%/trade, 47% win, n=2,213; held 20
sessions +2.0–2.6% avg, edge +0.9–1.1 vs normal days, not quite significant):
  1. EARNINGS TODAY brief (once a day, EARN_BRIEF_TIME 07:35 MYT): every >= $1B US company reporting in the NEXT US
     session — before the open / after the close — biggest first, with its usual reaction size (from 8-K history),
     IV rank, and your holdings marked.
  2. EARNINGS GAP alerts: during US pre-market (04:00–09:30 ET) for companies that reported before the open today or
     after yesterday's close, and during after-hours (16:00–20:00 ET) for today's after-close reporters: live
     pre/after-hours price vs the last close (Moomoo snapshot). |move| >= EARN_GAP_PCT (5%) → one alert per ticker per
     day with the move, the usual move, and the tested base rate. Your holdings alert at >= 3%.
EARN_RADAR=0 off. Telegram bot "news".
"""
from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(os.getcwd())
CAL = ROOT / "earnings_calendar.json"
STATE = ROOT / "earnings_radar_state.json"
BASE_RATE = ("Tested 2015–2026 (2,213 earnings gaps ≥ +6%): buying at the open made −0.1% by the close (47% win) — "
             "no day-trade edge; held 20 sessions +2% avg (not proven). Context, not a buy signal.")
_started = False


def _j(p: Path, d):
    try:
        return json.loads(p.read_text())
    except Exception:
        return d


def _et():
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("America/New_York"))
    except Exception:
        return datetime.utcnow() - timedelta(hours=4)


def _next_session(d):
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def _prev_session(d):
    d -= timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def calendar() -> dict:
    c = _j(CAL, {})
    fresh = c.get("at", "") >= (datetime.now() - timedelta(hours=20)).isoformat(timespec="minutes")
    if not fresh:
        try:
            import earnings_watch
            earnings_watch.build()
            c = _j(CAL, {})
        except Exception as e:
            print(f"[earnings_radar] calendar refresh failed: {e!r}")
    return c.get("rows") or {}


def _held() -> set:
    try:
        import moomoo_bridge
        return {str(p.get("ticker", "")).upper() for p in (moomoo_bridge.get_positions() or [])}
    except Exception:
        return set()


def _line(r: dict, held: set) -> str:
    p = r.get("profile") or {}
    bits = [f"{'⭐ ' if r['ticker'] in held else ''}{r['ticker']} — {(r.get('name') or '')[:28]}"]
    if r.get("cap_b"):
        bits.append(f"${r['cap_b']:.0f}B")
    if p.get("avg_abs"):
        bits.append(f"usually moves ±{p['avg_abs']}% (best {p.get('best', 0):+}%, worst {p.get('worst', 0):+}%)")
    if r.get("iv_rank") is not None:
        bits.append(f"IV rank {r['iv_rank']:.0f}")
    return " · ".join(bits)


def brief() -> str | None:
    rows = calendar()
    if not rows:
        return None
    et = _et()
    day = _next_session(et.date() + (timedelta(days=1) if et.hour >= 16 else timedelta(0)))
    ds = day.isoformat()
    held = _held()
    today = [r for r in rows.values() if str(r.get("date", ""))[:10] == ds]
    if not today:
        return None
    bef = sorted([r for r in today if "BEFORE" in str(r.get("when", "")).upper()], key=lambda r: -(r.get("cap_b") or 0))
    aft = sorted([r for r in today if "AFTER" in str(r.get("when", "")).upper()], key=lambda r: -(r.get("cap_b") or 0))
    other = sorted([r for r in today if r not in bef and r not in aft], key=lambda r: -(r.get("cap_b") or 0))
    L = [f"📅 EARNINGS TODAY — US session {day.strftime('%a %d %b')} ({len(today)} companies ≥ $1B)"]
    mine = [r["ticker"] for r in today if r["ticker"] in held]
    if mine:
        L.append("⭐ YOUR HOLDINGS REPORTING: " + ", ".join(mine))
    for lab, grp in (("BEFORE THE OPEN (results ~18:30–21:30 MYT today):", bef),
                     ("AFTER THE CLOSE (results ~04:00–05:00 MYT tomorrow):", aft), ("TIME NOT GIVEN:", other)):
        if grp:
            L.append(lab)
            L += ["- " + _line(r, held) for r in grp[:12]]
            if len(grp) > 12:
                L.append(f"  + {len(grp) - 12} more: " + ", ".join(r["ticker"] for r in grp[12:30]))
    L.append("Direction is not predictable (34,972 past reports: 52% up) — size is. Gap alerts follow when results land.")
    return "\n".join(L)


def gaps() -> list[dict]:
    """Earnings reporters moving >= EARN_GAP_PCT in pre-market / after-hours right now."""
    import moomoo_data as md
    rows = calendar()
    et = _et()
    hm = (et.hour, et.minute)
    if et.weekday() >= 5:
        return []
    if (4, 0) <= hm < (9, 30):
        today = et.date().isoformat()
        prev = _prev_session(et.date()).isoformat()
        names = [r for r in rows.values() if (str(r.get("date", ""))[:10] == today and "AFTER" not in str(r.get("when", "")).upper())
                 or (str(r.get("date", ""))[:10] == prev and "AFTER" in str(r.get("when", "")).upper())]
        key, ses = "pre_price", "pre-market"
    elif (16, 0) <= hm < (20, 0):
        today = et.date().isoformat()
        names = [r for r in rows.values() if str(r.get("date", ""))[:10] == today and "BEFORE" not in str(r.get("when", "")).upper()]
        key, ses = "after_price", "after-hours"
    else:
        return []
    if not names:
        return []
    held = _held()
    by = {r["ticker"]: r for r in names}
    out = []
    for s in md.snapshot_many(list(by)) or []:
        tk = str(s.get("code", "")).replace("US.", "")
        r = by.get(tk)
        try:
            px, last = float(s.get(key) or 0), float(s.get("last_price") or 0)
        except Exception:
            continue
        if not (r and px > 0 and last > 0):
            continue
        mv = (px / last - 1) * 100
        lim = 3.0 if tk in held else float(os.environ.get("EARN_GAP_PCT", "5"))
        if abs(mv) >= lim:
            out.append({**r, "move": round(mv, 1), "px": px, "last": last, "session": ses, "held": tk in held})
    return sorted(out, key=lambda x: -abs(x["move"]))


def _send(text: str) -> None:
    try:
        import telegram_bridge
        telegram_bridge.send("news", text)
    except Exception as e:
        print(f"[earnings_radar] telegram: {e!r}")


def tick() -> None:
    st = _j(STATE, {})
    now = datetime.now()
    day = now.strftime("%Y-%m-%d")
    if now.weekday() < 5 and now.strftime("%H:%M") >= os.environ.get("EARN_BRIEF_TIME", "07:35") and st.get("brief") != day:
        b = brief()
        if b:
            _send(b)
        st["brief"] = day
    try:
        g = gaps()
    except Exception as e:
        print(f"[earnings_radar] gaps: {e!r}")
        g = []
    sent = st.setdefault("sent", {})
    et_day = _et().date().isoformat()
    for x in g:
        k = f"{et_day}|{x['ticker']}|{x['session']}"
        if k in sent:
            continue
        p = x.get("profile") or {}
        up = x["move"] > 0
        L = [f"{'🚀' if up else '🔻'} EARNINGS GAP {'UP' if up else 'DOWN'} ${x['ticker']} {x['move']:+.1f}% {x['session']}"
             + (" — ⭐ YOU HOLD THIS" if x["held"] else ""),
             f"{x.get('name') or ''} reported ({x.get('when') or 'time n/a'} {x.get('date')}). "
             f"Now ${x['px']:.2f} vs last close ${x['last']:.2f}."]
        if p.get("avg_abs"):
            L.append(f"Usual earnings move ±{p['avg_abs']}% (best {p.get('best', 0):+}%, worst {p.get('worst', 0):+}%, up {p.get('up_pct')}% of the time).")
        L.append(BASE_RATE)
        if x["held"]:
            L.append("Check your plan: Telegram 'hold or sell " + x["ticker"] + "'.")
        _send("\n".join(L))
        sent[k] = datetime.now().isoformat(timespec="minutes")
    st["sent"] = {k: v for k, v in sent.items() if k[:10] >= (datetime.now() - timedelta(days=5)).strftime("%Y-%m-%d")}
    STATE.write_text(json.dumps(st, indent=1))


def _loop():
    time.sleep(30)
    while True:
        try:
            tick()
        except Exception as e:
            print(f"[earnings_radar] {e!r}")
        time.sleep(int(os.environ.get("EARN_RADAR_SEC", "300")))


def start() -> None:
    global _started
    if _started or os.environ.get("XANTHUM_MARKET", "US") != "US" or os.environ.get("EARN_RADAR", "1") == "0":
        return
    _started = True
    threading.Thread(target=_loop, daemon=True, name="earn-radar").start()
    print("[earnings_radar] started — earnings-today brief + pre-market/after-hours earnings gap alerts")


if __name__ == "__main__":
    print(brief())
    print(gaps())
