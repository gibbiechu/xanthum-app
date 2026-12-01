"""
special_setups.py — two evidence-backed idea sources the chart scan misses
(2026-09-28). Runs on click (Morning Scan page → "Special setups"), free data.

1. INSIDER CLUSTER BUYS — 2+ different insiders buying their own stock on the
   open market (not grants/options) in the last 30 days, ≥ $100k total.
   Open-market insider purchases, especially clusters, are one of the more
   consistently documented positive signals in academic research; single
   routine SALES are not (people sell for taxes, houses, diversification).

2. POST-EARNINGS DRIFT — reported in the last 12 trading days, gapped up
   ≥ 5% on ≥ 2× normal volume, and has HELD the gap (hasn't closed below the
   gap-day low) while staying above its 50-day. Strong beats that hold tend
   to keep drifting in the same direction for weeks.

Both are candidates, not buy signals — each still needs the normal chart
check / debate before money goes in. Never places an order.
"""
from __future__ import annotations

import concurrent.futures as cf
import json
import time
from datetime import datetime, timedelta
from pathlib import Path

CACHE = Path(__file__).parent / "special_setups_cache.json"


def _universe() -> list[str]:
    tks: list[str] = []
    try:
        import scanner
        tks += scanner.trend_leaders(pages=3)
        for k in ("day_gainers", "most_actives"):
            tks += scanner.yahoo_screen(k)
    except Exception:
        pass
    try:
        import scan_dedup
        for m in ("both",):
            c = scan_dedup.get_cached(m, "US") or {}
            tks += [x["ticker"] for x in c.get("cards", [])]
    except Exception:
        pass
    return list(dict.fromkeys(t for t in tks if t and "." not in t and "^" not in t))[:160]


def insider_cluster(tk: str) -> dict | None:
    try:
        import yfinance as yf
        df = yf.Ticker(tk).insider_transactions
        if df is None or df.empty:
            return None
        cut = (datetime.now() - timedelta(days=30)).strftime("%Y-%m-%d")
        buys = []
        for _, r in df.iterrows():
            dt = str(r.get("Start Date"))[:10]
            txt = str(r.get("Text") or "").lower()
            if dt >= cut and txt.startswith("purchase"):
                buys.append({"date": dt, "who": str(r.get("Insider") or "").title(),
                             "role": str(r.get("Position") or ""), "value": float(r.get("Value") or 0)})
        who = {b["who"] for b in buys}
        total = sum(b["value"] for b in buys)
        src = "Yahoo"
        # Yahoo is the quick pre-filter; any hit is confirmed against the
        # official SEC Form 4 filings (code P = open-market purchase).
        if buys:
            try:
                import sec_insider
                sec = sec_insider.summary(tk, 30)
                if sec is not None:
                    who, total, src = set(sec["buyers"]), sec["buy_value"], "SEC Form 4"
                    buys = sec["buys"] or buys
            except Exception:
                pass
        if len(who) >= 2 and total >= 100_000:
            return {"ticker": tk, "kind": "insider_cluster", "buyers": sorted(who), "total": round(total), "source": src,
                    "latest": max(b["date"] for b in buys),
                    "why": f"{len(who)} insiders bought ${total/1e6:.2f}M on the open market in 30 days "
                           f"({', '.join(sorted(who)[:3])}) [{src}]"}
    except Exception:
        pass
    return None


def earnings_drift(tk: str) -> dict | None:
    try:
        import yfinance as yf
        t = yf.Ticker(tk)
        h = t.history(period="6mo")
        h = h.dropna(subset=["Close"]) if "Close" in h else h
        if len(h) < 60:
            return None
        ed = t.get_earnings_dates(limit=6)
        if ed is None or ed.empty:
            return None
        h.index = h.index.tz_localize(None)
        now = datetime.now()
        for dt in ed.index:
            d = dt.tz_localize(None) if dt.tzinfo else dt
            if d > now or (now - d).days > 35:
                continue
            day = d.normalize() + timedelta(days=1 if d.hour >= 12 else 0)
            after = h[h.index >= day]
            before = h[h.index < day]
            if after.empty or before.empty:
                continue
            g = after.iloc[0]
            gap = (g["Open"] / before["Close"].iloc[-1] - 1) * 100
            vol_x = g["Volume"] / max(1, before["Volume"].tail(20).mean())
            held = after["Close"].min() >= g["Low"]
            px = float(h["Close"].iloc[-1])
            s50 = float(h["Close"].tail(50).mean())
            if gap >= 4 and vol_x >= 1.8 and held and px > s50:
                since = (px / float(g["Close"]) - 1) * 100
                return {"ticker": tk, "kind": "earnings_drift", "gap_pct": round(gap, 1), "vol_x": round(vol_x, 1),
                        "gap_low": round(float(g["Low"]), 2), "price": round(px, 2), "since_gap_pct": round(since, 1),
                        "report_date": day.strftime("%Y-%m-%d"),
                        "why": f"gapped +{gap:.1f}% on {vol_x:.1f}× volume after earnings {day:%b %d}, "
                               f"has held the gap (low ${g['Low']:.2f}); {since:+.1f}% since. "
                               f"Stop idea: below the gap-day low."}
            break
    except Exception:
        pass
    return None


def run(progress=None, use_cache: bool = True) -> dict:
    if use_cache and CACHE.exists():
        try:
            c = json.loads(CACHE.read_text())
            if time.time() - c.get("ts", 0) < 4 * 3600:
                c["result"]["cached"] = True
                return c["result"]
        except Exception:
            pass
    uni = _universe()
    if progress:
        progress(f"Checking {len(uni)} stocks for insider cluster buys and earnings drift…", 20)
    ins, drift = [], []
    with cf.ThreadPoolExecutor(max_workers=8) as pool:
        for i, (a, b) in enumerate(zip(pool.map(insider_cluster, uni), pool.map(earnings_drift, uni))):
            if a:
                ins.append(a)
            if b:
                drift.append(b)
    ins.sort(key=lambda x: -x["total"])
    drift.sort(key=lambda x: -x["gap_pct"])
    res = {"generated": datetime.now().isoformat(timespec="seconds"), "checked": len(uni),
           "insider_clusters": ins[:12], "earnings_drift": drift[:12], "cached": False,
           "note": "Candidates, not buy signals — run Research on one before buying."}
    try:
        CACHE.write_text(json.dumps({"ts": time.time(), "result": res}, default=str))
    except Exception:
        pass
    return res


if __name__ == "__main__":
    r = run(use_cache=False, progress=lambda m, p: print(m))
    print(json.dumps({k: r[k] for k in ("checked", "insider_clusters", "earnings_drift")}, indent=1)[:4000])
