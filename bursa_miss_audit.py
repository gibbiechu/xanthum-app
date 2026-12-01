"""
bursa_miss_audit.py — Bursa twin of miss_audit.py (2026-10-24, owner: "make sure we don't miss opportunities like Foodie
anymore, for both US and Malaysia").

Every weekday after the Bursa close (≥ 17:20 MYT, MY terminal only) it takes the day's biggest Bursa gainers
(Yahoo screener, region=my, up ≥ BURSA_MISS_MIN_PCT 10%, price ≥ RM0.20, traded value ≥ RM300k, plain 4-digit codes)
and asks, for each one: did ANY XANTHUM lane see it first?
  CAUGHT          Bursa Watch BUY / volume screen candidate / 52-week-high signal / director buy / scan card in the
                  last 3 days
  NOT IN UNIVERSE the stock is not in bursa_universe (the Foodie bug) → code added to bursa_extra_codes.json
  QUIET MOVE      volume < 1.5× its 3-month average → ordinary volatility, not counted as a miss
  MISSED          in the universe, volume move, but no lane flagged it → with the reason we can see
One report per day goes on the bursa bot (it is batched into the next Bursa Desk file) + bursa_miss_log.json.
Never trades. BURSA_MISS_AUDIT=0 off.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).parent          # the terminal folder (markets/my) — NOT resolved, symlinks keep data per terminal
LOG = HERE / "bursa_miss_log.json"
STATE = HERE / "bursa_miss_state.json"
_started = False


def _j(p: Path, d):
    try:
        return json.loads(p.read_text())
    except Exception:
        return d


def movers() -> list[dict]:
    import yfinance as yf
    from yfinance import EquityQuery as Q
    mn = float(os.environ.get("BURSA_MISS_MIN_PCT", "10"))
    q = Q("and", [Q("eq", ["region", "my"]), Q("gt", ["percentchange", mn])])
    r = yf.screen(q, size=100, sortField="percentchange", sortAsc=False) or {}
    out = []
    for x in r.get("quotes", []):
        sym = str(x.get("symbol", ""))
        if not re.fullmatch(r"\d{4}\.KL", sym):
            continue                      # warrants, rights, preference shares, ETFs
        px = float(x.get("regularMarketPrice") or 0)
        vol = float(x.get("regularMarketVolume") or 0)
        avg = float(x.get("averageDailyVolume3Month") or 0)
        if px < 0.20 or px * vol < float(os.environ.get("BURSA_MISS_MIN_VALUE", "300000")):
            continue
        out.append({"ticker": sym, "name": x.get("shortName") or x.get("longName") or "", "chg": round(float(x.get("regularMarketChangePercent") or 0), 1),
                    "price": px, "value_rm": round(px * vol), "vol_x": round(vol / avg, 1) if avg else None})
    return out


def _hits(tk: str, since: str) -> list[str]:
    """Which lanes mentioned this ticker on/after `since` (YYYY-MM-DD)."""
    code = tk.replace(".KL", "")
    pat = re.compile(r"(?<![0-9A-Z])" + re.escape(code) + r"(\.KL)?(?![0-9])")
    found = []
    sources = {"Bursa Watch": "pre_earnings_track_record.json", "Bursa Watch log": "pre_earnings_watch_log.json",
               "52-week high": "bursa_52w_log.json", "Director buy": "bursa_insider_log.json",
               "Engine": "engine_events.json", "Paper trade": "paper_trades.json"}
    for lab, f in sources.items():
        d = _j(HERE / f, [])
        recs = d if isinstance(d, list) else [d]
        for r in recs:
            s = json.dumps(r, default=str)
            if not pat.search(s):
                continue
            dates = re.findall(r"20\d\d-\d\d-\d\d", s)
            if dates and max(dates) >= since:
                found.append(lab)
                break
    sc = _j(HERE / "bursa_screen.json", {})
    if any(c.get("ticker") == tk for c in sc.get("candidates") or []):
        found.append("volume screen")
    return sorted(set(found))


def audit(send: bool = True) -> dict:
    import bursa_universe
    uni = bursa_universe.universe()
    since = (datetime.now() - timedelta(days=4)).strftime("%Y-%m-%d")
    rows = []
    for m in movers():
        code = m["ticker"].replace(".KL", "")
        if m["vol_x"] is not None and m["vol_x"] < 1.5:
            m.update(status="QUIET", why=f"volume only {m['vol_x']}× normal — ordinary volatility")
        elif code not in uni:
            m.update(status="MISSED", category="NOT IN UNIVERSE", why="not in bursa_universe — added to bursa_extra_codes.json")
            extra = _j(HERE / "bursa_extra_codes.json", [])
            if code not in extra:
                (HERE / "bursa_extra_codes.json").write_text(json.dumps(extra + [code]))
        else:
            h = _hits(m["ticker"], since)
            if h:
                m.update(status="CAUGHT", why=" · ".join(h))
            else:
                m.update(status="MISSED", category="NO LANE FLAGGED IT",
                         why="in the universe; no volume-screen / Bursa Watch / 52-week-high / director-buy hit in 4 days")
        rows.append(m)
    day = datetime.now().strftime("%Y-%m-%d")
    log = _j(LOG, [])
    log = [x for x in log if x.get("date") != day] + [{"date": day, "movers": rows}]
    LOG.write_text(json.dumps(log[-120:], indent=1))
    real = [r for r in rows if r["status"] == "MISSED"]
    caught = [r for r in rows if r["status"] == "CAUGHT"]
    quiet = [r for r in rows if r["status"] == "QUIET"]
    if send and rows:
        L = [f"🔍 BURSA MISS REPORT — {len(rows)} Bursa stocks up ≥{os.environ.get('BURSA_MISS_MIN_PCT', '10')}% today "
             f"(≥RM0.20, ≥RM300k traded): caught {len(caught)} · missed {len(real)} · quiet moves {len(quiet)}", ""]
        for r in caught:
            L.append(f"✅ {r['ticker']} {r['name']} +{r['chg']}% — {r['why']}")
        for r in real:
            L.append(f"❌ {r['ticker']} {r['name']} +{r['chg']}% ({r['vol_x']}× vol, RM{r['value_rm']/1e3:,.0f}k) — {r['category']}: {r['why']}")
        if quiet:
            L.append("Quiet moves (not counted): " + ", ".join(f"{r['ticker']} +{r['chg']}%" for r in quiet[:10]))
        try:
            import telegram_bridge
            telegram_bridge.send("bursa", "\n".join(L))
        except Exception as e:
            print(f"[bursa_miss_audit] telegram: {e!r}")
    return {"date": day, "caught": len(caught), "missed": len(real), "quiet": len(quiet), "rows": rows}


def _loop():
    time.sleep(300)
    while True:
        try:
            now = datetime.now()   # the Mac runs on MYT
            st = _j(STATE, {})
            day = now.strftime("%Y-%m-%d")
            if now.weekday() < 5 and (now.hour, now.minute) >= (17, 20) and st.get("last") != day:
                audit()
                STATE.write_text(json.dumps({"last": day}))
        except Exception as e:
            print(f"[bursa_miss_audit] {e!r}")
        time.sleep(600)


def start() -> None:
    global _started
    if _started or os.environ.get("BURSA_MISS_AUDIT", "1") == "0" or os.environ.get("XANTHUM_MARKET", "US") != "MY":
        return
    _started = True
    threading.Thread(target=_loop, daemon=True, name="bursa-miss-audit").start()
    print("[bursa_miss_audit] started — daily self-audit of big Bursa winners XANTHUM missed (17:20 MYT)")


if __name__ == "__main__":
    print(json.dumps(audit(send=False), indent=1)[:3000])
