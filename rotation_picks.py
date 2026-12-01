"""rotation_picks.py — "where is the money going, and what do I buy there?" for the Morning Scan (2026-10-15).

Owner: the Morning Scan must tell me WHAT TO BUY NOW from the sector rotation, and what to do about the stocks I hold.
Three parts, all attached to the scan result (result["rotation"]) and shown in the dashboard + Telegram:
  1. IN groups (money arriving, from rotation_radar) -> the strongest leaders of each: above the 50-day, RSI < 72,
     not already +15% in 5 days, >= $20M/day, ranked by 20-day strength vs the S&P. Entry / stop / T1 / T2.
  2. OUT groups (money leaving) -> named, with a warning; scan cards and holdings in them are flagged (never blocked).
  3. Holdings check -> every position you hold: engine action (trend-break / no-add / take-profit aware), P&L, group state.
Context, not a proven timing signal (SMH 2000-2026: after sharp 1-week drops the next 5-10d were +1..+2% vs S&P, 20d -3%,
none significant). Picks are logged (rotation_picks_log.json) and graded at 5/20 sessions vs SPY — judge on that record.
ROTATION_PICKS=0 off. Alerts/log only; never places an order.
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

import numpy as np

ROOT = Path(__file__).parent
LOG = ROOT / "rotation_picks_log.json"
SECTOR_CACHE = ROOT / "sector_cache.json"

LEADERS = {
    "Energy": ["XOM", "CVX", "COP", "EOG", "SLB", "OXY", "PSX", "MPC", "VLO", "WMB", "KMI", "HAL", "BKR", "FANG", "DVN"],
    "Staples": ["PG", "KO", "PEP", "COST", "WMT", "PM", "MO", "MDLZ", "CL", "KMB", "GIS", "KDP", "STZ", "HSY", "TGT"],
    "Health care": ["LLY", "JNJ", "ABBV", "MRK", "UNH", "TMO", "ABT", "AMGN", "ISRG", "PFE", "GILD", "VRTX", "REGN", "BSX", "SYK", "MDT"],
    "Utilities": ["NEE", "SO", "DUK", "CEG", "VST", "AEP", "SRE", "D", "EXC", "XEL", "PEG", "NRG", "ED"],
    "Real estate": ["PLD", "AMT", "EQIX", "WELL", "SPG", "PSA", "O", "DLR", "CCI", "VICI"],
    "Financials": ["JPM", "BAC", "WFC", "GS", "MS", "C", "SCHW", "BLK", "AXP", "V", "MA", "BRK-B", "COF", "USB", "PGR"],
    "Materials": ["LIN", "SHW", "FCX", "NEM", "APD", "ECL", "NUE", "DOW", "CTVA", "MLM", "VMC"],
    "Industrials": ["GE", "CAT", "RTX", "HON", "UNP", "BA", "DE", "LMT", "ETN", "UPS", "GD", "NOC", "PH", "WM"],
    "Consumer disc.": ["AMZN", "TSLA", "HD", "MCD", "NKE", "LOW", "SBUX", "BKNG", "TJX", "CMG", "ABNB", "ORLY"],
    "Communication": ["GOOGL", "META", "NFLX", "DIS", "TMUS", "VZ", "T", "CMCSA", "EA", "TTWO"],
    "Biotech": ["VRTX", "REGN", "GILD", "AMGN", "MRNA", "BIIB", "ALNY", "INSM", "NTRA", "SMMT"],
    "Regional banks": ["RF", "KEY", "HBAN", "CFG", "FITB", "MTB", "TFC", "ZION"],
    "Gold": ["NEM", "AEM", "GOLD", "WPM", "FNV", "KGC", "AU"],
}
SKIP_ETF_GROUPS = {"Long bonds", "Gold", "Bitcoin proxy", "Nasdaq-100", "Small caps"}   # no single-stock leaders to list

SECTOR_TO_GROUP = {"Energy": "Energy", "Healthcare": "Health care", "Financial Services": "Financials",
                   "Consumer Defensive": "Staples", "Consumer Cyclical": "Consumer disc.", "Utilities": "Utilities",
                   "Real Estate": "Real estate", "Basic Materials": "Materials", "Industrials": "Industrials",
                   "Communication Services": "Communication", "Technology": "Tech (XLK)"}


def _j(p, d):
    try:
        return json.loads(Path(p).read_text())
    except Exception:
        return d


def _num(env, d):
    try:
        return float(os.environ.get(env, d))
    except Exception:
        return d


def group_of(tk: str, lookup: bool = True) -> str | None:
    """Rotation group for ANY ticker: hand map -> leader lists -> cached Yahoo sector/industry."""
    tk = str(tk).upper()
    try:
        import rotation_radar
        g = rotation_radar.IMPLIED_HELD.get(tk)
        if g:
            return g
    except Exception:
        pass
    for g, L in LEADERS.items():
        if tk in L:
            return g
    cache = _j(SECTOR_CACHE, {})
    if tk in cache:
        return cache[tk] or None
    if not lookup:
        return None
    g = None
    try:
        import yfinance as yf
        info = yf.Ticker(tk).info or {}
        sec, ind = info.get("sector") or "", (info.get("industry") or "")
        if "Semiconductor" in ind:
            g = "Semiconductors"
        elif "Software" in ind or "Information Technology Services" in ind:
            g = "Software"
        elif "Biotech" in ind:
            g = "Biotech"
        else:
            g = SECTOR_TO_GROUP.get(sec)
    except Exception:
        return None
    try:
        cache[tk] = g or ""
        SECTOR_CACHE.write_text(json.dumps(cache))
    except Exception:
        pass
    return g


def _rsi(c, n=14):
    d = c.diff()
    up, dn = d.clip(lower=0).rolling(n).mean(), (-d.clip(upper=0)).rolling(n).mean()
    rs = up / dn.replace(0, np.nan)
    return float((100 - 100 / (1 + rs)).iloc[-1])


def _leaders_scan(groups: list[str]) -> dict:
    import yfinance as yf
    tickers = sorted({t for g in groups for t in LEADERS.get(g, [])})
    if not tickers:
        return {}
    d = yf.download(tickers + ["SPY"], period="1y", interval="1d", auto_adjust=True, progress=False,
                    threads=8, group_by="column")
    C, H, L, V = d["Close"], d["High"], d["Low"], d["Volume"]
    spy = C["SPY"].dropna()
    spy20 = float(spy.iloc[-1] / spy.iloc[-21] - 1) * 100
    out = {}
    for g in groups:
        rows = []
        for t in LEADERS.get(g, []):
            try:
                c = C[t].dropna()
                if len(c) < 210:
                    continue
                px = float(c.iloc[-1])
                s50, s200 = float(c.rolling(50).mean().iloc[-1]), float(c.rolling(200).mean().iloc[-1])
                r5, r20 = float(c.iloc[-1] / c.iloc[-6] - 1) * 100, float(c.iloc[-1] / c.iloc[-21] - 1) * 100
                tr = (H[t] - L[t]).combine((H[t] - C[t].shift()).abs(), max).combine((L[t] - C[t].shift()).abs(), max)
                atr = float(tr.rolling(14).mean().iloc[-1])
                dv = float((C[t] * V[t]).rolling(20).mean().iloc[-1])
                rsi = _rsi(c)
                why_not = None
                if px < s50:
                    why_not = "below 50-day"
                elif rsi >= 72:
                    why_not = f"RSI {rsi:.0f} (hot)"
                elif r5 >= 15:
                    why_not = f"already +{r5:.0f}% in 5 days"
                elif dv < _num("ROT_MIN_DOLLAR_VOL", 20e6):
                    why_not = "thin volume"
                dist = min(0.10 * px, max(2.0 * atr, 0.05 * px))
                stop = px - dist
                rows.append({"ticker": t, "group": g, "price": round(px, 2), "r5": round(r5, 1), "r20": round(r20, 1),
                             "rs20": round(r20 - spy20, 1), "rsi": round(rsi, 0), "above_200d": px > s200,
                             "sma50": round(s50, 2), "stop": round(stop, 2), "t1": round(px + 2 * dist, 2),
                             "t2": round(px + 3 * dist, 2), "risk_pct": round(dist / px * 100, 1),
                             "dollar_vol_m": round(dv / 1e6), "skip": why_not})
            except Exception:
                continue
        out[g] = rows
    return out


def build(snapshot: dict | None = None, holdings: list[dict] | None = None) -> dict:
    import rotation_radar
    sn = snapshot or rotation_radar._j(rotation_radar.CACHE, {}) or rotation_radar.snapshot()
    ins = [r for r in sn.get("in", []) if r["group"] not in SKIP_ETF_GROUPS]
    outs = sn.get("out", [])
    scan = _leaders_scan([r["group"] for r in ins][:5])
    picks = []
    for r in ins[:5]:
        rows = sorted([x for x in scan.get(r["group"], []) if not x["skip"]], key=lambda x: -(x["rs20"] + 0.5 * x["r5"]))
        for x in rows[:3]:
            x["group_rs5"] = round(r["rs5"], 1)
            picks.append(x)
    picks = sorted(picks, key=lambda x: -x["group_rs5"])[:int(_num("ROT_PICKS_MAX", 8))]
    # holdings check
    hold = []
    try:
        import holdings_review
        hr = holdings_review.get(False) or {}
    except Exception:
        hr = {}
    rows_by_group = {r["group"]: r for r in sn.get("rows", [])}
    for p in holdings or []:
        tk = (p.get("ticker") or "").upper()
        if not tk:
            continue
        v = hr.get(tk) or {}
        g = group_of(tk)
        gs = rows_by_group.get(g or "", {})
        hold.append({"ticker": tk, "group": g, "group_state": gs.get("state", "—"), "group_rs5": gs.get("rs5"),
                     "verdict": v.get("verdict"), "action": v.get("action"), "price": v.get("price") or p.get("price"),
                     "step": (v.get("steps") or [""])[0], "pnl_pct": p.get("pnl_pct")})
    res = {"at": datetime.now().isoformat(timespec="minutes"), "spy_5d": sn.get("spy", {}).get("5d"),
           "in": [{"group": r["group"], "etf": r["etf"], "rs5": round(r["rs5"], 1)} for r in ins],
           "out": [{"group": r["group"], "etf": r["etf"], "rs5": round(r["rs5"], 1),
                    "warnings": r.get("warnings", [])[:2]} for r in outs],
           "picks": picks, "holdings": hold,
           "note": "Context, not a proven timing signal — judge on the logged record."}
    _log(picks)
    return res


def _log(picks):
    try:
        log = _j(LOG, [])
        day = datetime.now().strftime("%Y-%m-%d")
        seen = {(x["day"], x["ticker"]) for x in log}
        for p in picks:
            if (day, p["ticker"]) not in seen:
                log.append({"day": day, "ticker": p["ticker"], "group": p["group"], "price": p["price"]})
        LOG.write_text(json.dumps(log[-2000:]))
    except Exception:
        pass


def lines(res: dict, cur: str = "$") -> list[str]:
    if not res:
        return []
    L = ["\n🔄 WHERE THE MONEY IS GOING (vs the S&P, 5 days)"]
    if res.get("in"):
        L.append("IN: " + ", ".join(f"{r['group']} {r['rs5']:+.1f}" for r in res["in"][:6]))
    if res.get("out"):
        L.append("OUT: " + ", ".join(f"{r['group']} {r['rs5']:+.1f}" for r in res["out"][:5]))
    if res.get("picks"):
        L.append("🛒 Leaders in the groups getting money (⚠ UNTESTED as a buy rule — 2026-10-18 ETF test: buying the group already ahead of the S&P had NO edge, 25% of years positive):")
        for p in res["picks"]:
            L.append(f"🟢 {p['ticker']} ({p['group']}) {cur}{p['price']} · stop {cur}{p['stop']} (-{p['risk_pct']}%) · "
                     f"T1 {cur}{p['t1']} · T2 {cur}{p['t2']} · +{p['rs20']}% vs S&P 20d, RSI {p['rsi']:.0f}")
    else:
        L.append("No clean buy in the groups getting money today (all too extended or below their 50-day).")
    if res.get("holdings"):
        L.append("\n📦 YOUR HOLDINGS")
        for h in res["holdings"]:
            tag = {"OUT": "⚠ group being SOLD", "IN": "group getting money"}.get(h["group_state"], "")
            L.append(f"• {h['ticker']}: {h.get('action') or h.get('verdict') or '?'}" + (f" — {h['step'][:110]}" if h.get("step") else "")
                     + (f" [{tag}]" if tag else ""))
    L.append("(Rotation is context, not a buy signal. Tested: the groups being SOLD tended to bounce slightly more than the ones being bought.)")
    return L


def run_for_scan() -> dict | None:
    if os.environ.get("ROTATION_PICKS", "1") == "0":
        return None
    try:
        import moomoo_bridge
        pos = moomoo_bridge.get_positions() or []
    except Exception:
        pos = []
    try:
        return build(holdings=pos)
    except Exception as e:
        print(f"[rotation_picks] failed (non-fatal): {e!r}")
        return None


if __name__ == "__main__":
    r = build()
    print("\n".join(lines(r)))
