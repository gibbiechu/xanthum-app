"""
live_movers.py — LIVE BIG-MOVER ALERT (2026-10-07).

Owner: "OPCH +33%, CIEN, TLN, CEG, VST, CTVA… all missed." The morning scan buys clean breakouts, the early radar only
looks at stocks up <6% with no news, and the news rules need a specific headline shape — a stock already surging on a vague
headline matched nothing. This lane watches for the surge itself, in US hours, every LIVE_MOVER_MIN (5) minutes:

  any US stock ≥ $1B (Yahoo day_gainers / most_actives / small_cap_gainers) up ≥ LIVE_MOVER_PCT (5%) with volume already
  ≥ LIVE_MOVER_VOLX (1.2×) its normal FULL-day volume (or ≥8% on ≥0.6×)
  → 🎯 CATALYST PLAY (kind "mover": alert + $1,000 paper trade, own track record, chart rules never veto)
  → if ≥2 movers share an industry (CEG+VST+TLN = power), SECTOR PLAY: the whole industry's strongest peers (sympathy.py)

No 200-day rule, so new listings (ITG, STDN, INIO, PS…) are covered too. Deduped per ticker (catalyst_plays: 5 days),
max LIVE_MOVER_MAX (6) new alerts per scan. LIVE_MOVERS=0 off. Paper only; chasing is a real risk — tracked as lane
"catalyst:mover".
"""
from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parent
STATE = ROOT / "live_movers_state.json"
_started = False


def _j(p: Path, d):
    try:
        return json.loads(p.read_text())
    except Exception:
        return d


def scan_once(send: bool = True) -> list[dict]:
    import miss_audit
    import catalyst_plays
    import sympathy
    pct = float(__import__("controls").get("LIVE_MOVER_PCT", "5"))
    volx = float(__import__("controls").get("LIVE_MOVER_VOLX", "1.2"))
    try:                                   # Yahoo is often rate-limited — a failure there must not kill the Moomoo list
        rows = [m for m in miss_audit.big_movers(min_pct=pct)
                if m["vol_x"] >= volx or (m["chg"] >= 8 and m["vol_x"] >= 0.6)]
    except Exception as e:
        print(f"[live_movers] yahoo movers failed: {e!r}")
        rows = []
    try:                                  # Moomoo live top-movers (real-time, LV3) merged in ahead of Yahoo's delayed screener
        import moomoo_feed
        seen = {m["ticker"] for m in rows}
        rows = [m for m in moomoo_feed.movers(min_pct=pct) if m["ticker"] not in seen] + rows
    except Exception:
        pass
    st = _j(STATE, {})
    day = datetime.now().strftime("%Y-%m-%d")
    done = st.get(day, [])
    new = [m for m in rows if m["ticker"] not in done][:int(os.environ.get("LIVE_MOVER_MAX", "6"))]
    fired = []
    for m in new:
        tk = m["ticker"]
        done.append(tk)
        try:
            import early_radar
            hl = early_radar.has_news(tk, 24)
        except Exception:
            hl = None
        m["industry"] = sympathy.industry_of(tk)
        head = f"Live mover +{m['chg']}% on {m['vol_x']}× volume (${m['cap_b']}B): {hl or 'no headline found — volume/price surge only'}"
        if catalyst_plays.on_catalyst(tk, head, "", kind="mover", send=send):
            fired.append(m)
    st = {day: done}
    STATE.write_text(json.dumps(st))
    # cluster = ≥2 of today's movers (new or earlier) in one industry → spread to the whole theme
    by: dict[str, list[dict]] = {}
    for m in fired:
        if m.get("industry"):
            by.setdefault(m["industry"], []).append(m)
    for ind, ms in by.items():
        if len(ms) >= 2:
            lead = max(ms, key=lambda x: x["chg"])
            sympathy.expand(lead["ticker"], f"{', '.join(x['ticker'] for x in ms)} all surging today ({ind.split('—')[-1]})", "movers", send=send)
    return fired


def _loop():
    import early_radar
    time.sleep(120)
    every = max(60, int(float(os.environ.get("LIVE_MOVER_MIN", "5")) * 60))
    while True:
        try:
            if True:                                  # pre-market, regular and after-hours (needs a real Moomoo price)
                try:
                    import catalyst_plays
                    catalyst_plays.fill_pending()      # queued catalysts filled at a real tradable price
                except Exception as e:
                    print(f"[live_movers] fill_pending: {e!r}")
            if (early_radar.market_hours() and __import__("controls").get("LIVE_MOVERS", "1") != "0"
                    and "mover" in __import__("controls").get("CATALYST_KINDS", "insider,activist,footprint")):   # 2026-10-09 movers lane off
                scan_once()
        except Exception as e:
            print(f"[live_movers] {e!r}")
        time.sleep(every)


def start() -> None:
    global _started
    if _started or os.environ.get("LIVE_MOVERS", "1") == "0" or os.environ.get("XANTHUM_MARKET", "US") != "US":
        return
    _started = True
    threading.Thread(target=_loop, daemon=True, name="live-movers").start()
    print("[live_movers] started — big US surges → catalyst play + sector spread (US hours, every 5 min)")
