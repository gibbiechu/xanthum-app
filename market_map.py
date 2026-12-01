"""
market_map.py — competitor-gap features (2026-10-03), all data-only, no LLM cost:

  sector_map()     Finviz-style market heatmap: 11 SPDR sector ETFs + ~70 large caps grouped by sector,
                   1-day / 5-day / 1-month % change, sized by market cap. 10-minute cache.
  score(ticker)    XANTHUM Score 1-10 for ANY ticker (Danelfin / TipRanks Smart Score style) with the factor
                   breakdown that produced it: trend, relative strength vs SPY, momentum, RSI zone, volume,
                   distance from 52-week high, volatility. Rule-based and transparent. Its historical bucket
                   separation is measured by validate() and shown next to the score — it is NOT a promise.
  alerts           price alerts on any ticker ("tell me when NVDA > 250"), checked every 5 min, sent to the
                   'levels' Telegram bot. Stored in price_alerts.json (per terminal).
Read-only. Never places orders.
"""
from __future__ import annotations

import json
import math
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parent
ALERTS = ROOT / "price_alerts.json"
VALID = ROOT / "xscore_validation.json"
_cache: dict = {}
_lock = threading.Lock()

SECTORS = {
    "Technology": ("XLK", ["AAPL", "MSFT", "NVDA", "AVGO", "ORCL", "AMD", "CRM", "ADBE", "CSCO", "MU", "QCOM", "INTC"]),
    "Communication": ("XLC", ["GOOGL", "META", "NFLX", "DIS", "TMUS", "VZ"]),
    "Consumer Disc.": ("XLY", ["AMZN", "TSLA", "HD", "MCD", "NKE", "SBUX", "BKNG"]),
    "Financials": ("XLF", ["JPM", "V", "MA", "BAC", "GS", "MS", "COIN", "HOOD"]),
    "Health Care": ("XLV", ["LLY", "UNH", "JNJ", "ABBV", "MRK", "PFE", "TMO"]),
    "Industrials": ("XLI", ["GE", "CAT", "BA", "RTX", "HON", "UBER", "RKLB"]),
    "Consumer Staples": ("XLP", ["WMT", "COST", "PG", "KO", "PEP"]),
    "Energy": ("XLE", ["XOM", "CVX", "COP", "OXY"]),
    "Utilities": ("XLU", ["NEE", "SO", "DUK", "CEG", "VST"]),
    "Real Estate": ("XLRE", ["PLD", "AMT", "EQIX"]),
    "Materials": ("XLB", ["LIN", "FCX", "NEM"]),
}


def _cached(key: str, ttl: int, fn):
    with _lock:
        c = _cache.get(key)
        if c and time.time() - c[0] < ttl:
            return c[1]
    v = fn()
    with _lock:
        _cache[key] = (time.time(), v)
    return v


def _pct(a, b):
    try:
        return round((float(a) / float(b) - 1) * 100, 2) if b and not math.isnan(float(b)) and not math.isnan(float(a)) else None
    except Exception:
        return None


# ───────────────────────── heatmap ─────────────────────────
def _build_map() -> dict:
    import yfinance as yf
    tick = []
    for etf, names in SECTORS.values():
        tick += [etf] + names
    tick += ["SPY", "QQQ"]
    px = yf.download(sorted(set(tick)), period="2mo", auto_adjust=True, progress=False, threads=8)["Close"]
    px = px.dropna(how="all")

    def chg(t):
        if t not in px:
            return None, None, None, None
        s = px[t].dropna()
        if len(s) < 22:
            return None, None, None, None
        return float(s.iloc[-1]), _pct(s.iloc[-1], s.iloc[-2]), _pct(s.iloc[-1], s.iloc[-6]), _pct(s.iloc[-1], s.iloc[-22])

    caps = {}
    try:
        for t in tick:
            fi = yf.Ticker(t).fast_info
            caps[t] = float(fi.get("marketCap") or fi.get("market_cap") or 0) if hasattr(fi, "get") else 0
    except Exception:
        pass
    sectors = []
    for sec, (etf, names) in SECTORS.items():
        p, d1, d5, m1 = chg(etf)
        stocks = []
        for n in names:
            sp, s1, s5, sm = chg(n)
            if sp is None:
                continue
            stocks.append({"t": n, "price": round(sp, 2), "d1": s1, "d5": s5, "m1": sm, "cap": caps.get(n) or 0})
        sectors.append({"sector": sec, "etf": etf, "d1": d1, "d5": d5, "m1": m1,
                        "stocks": sorted(stocks, key=lambda x: -(x["cap"] or 0))})
    idx = {}
    for t in ("SPY", "QQQ"):
        p, d1, d5, m1 = chg(t)
        idx[t] = {"price": p and round(p, 2), "d1": d1, "d5": d5, "m1": m1}
    return {"sectors": sorted(sectors, key=lambda s: -(s["d1"] or -99)), "index": idx,
            "as_of": datetime.now().strftime("%Y-%m-%d %H:%M"), "note": "Yahoo data, may be ~15 min delayed."}


def sector_map() -> dict:
    try:
        return _cached("map", 600, _build_map)
    except Exception as e:
        return {"error": f"market map unavailable: {e!r}"}


# ───────────────────────── XANTHUM Score ─────────────────────────
def _rsi(close, n=14):
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn.replace(0, 1e-9))


def factors(close, volume, spy) -> dict | None:
    """Factor points from price/volume history ending at the last bar (no look-ahead). Each factor -1..+1."""
    if len(close) < 210 or len(spy) < 130:
        return None
    c = float(close.iloc[-1])
    sma50, sma200 = float(close.iloc[-50:].mean()), float(close.iloc[-200:].mean())
    sma200_prev = float(close.iloc[-220:-20].mean()) if len(close) >= 220 else sma200
    r63, r126 = c / float(close.iloc[-64]) - 1, c / float(close.iloc[-127]) - 1
    s126 = float(spy.iloc[-1]) / float(spy.iloc[-127]) - 1
    rsi = float(_rsi(close).iloc[-1])
    hi252 = float(close.iloc[-252:].max())
    vol20 = float(close.pct_change().iloc[-20:].std() * math.sqrt(252))
    vratio = float(volume.iloc[-20:].mean() / max(1.0, volume.iloc[-60:].mean())) if volume is not None and len(volume) >= 60 else 1.0
    f = {
        "trend": (1.0 if c > sma50 > sma200 else 0.5 if c > sma200 else -0.5 if c > sma50 else -1.0)
                 + (0.0 if sma200 >= sma200_prev else -0.3),
        "relative_strength": max(-1.0, min(1.0, (r126 - s126) / 0.25)),
        "momentum": max(-1.0, min(1.0, r63 / 0.20)),
        "rsi_zone": 1.0 if 50 <= rsi <= 68 else 0.3 if 45 <= rsi < 50 or 68 < rsi <= 75 else -0.5 if rsi > 75 else -1.0,
        "near_high": 1.0 if c >= 0.95 * hi252 else 0.3 if c >= 0.85 * hi252 else -0.5 if c >= 0.70 * hi252 else -1.0,
        "volume": 0.5 if vratio > 1.2 and r63 > 0 else -0.5 if vratio > 1.2 and r63 < 0 else 0.0,
        "volatility": -0.5 if vol20 > 0.90 else 0.0,
    }
    f["trend"] = max(-1.0, min(1.0, f["trend"]))
    f["_raw"] = {"price": round(c, 2), "sma50": round(sma50, 2), "sma200": round(sma200, 2), "rsi": round(rsi, 1),
                 "ret_3m_pct": round(r63 * 100, 1), "ret_6m_pct": round(r126 * 100, 1), "spy_6m_pct": round(s126 * 100, 1),
                 "pct_from_52w_high": round((c / hi252 - 1) * 100, 1), "vol_ann_pct": round(vol20 * 100), "vol_ratio": round(vratio, 2)}
    return f


WEIGHTS = {"trend": 2.0, "relative_strength": 2.0, "momentum": 1.0, "rsi_zone": 1.0, "near_high": 1.5, "volume": 0.5, "volatility": 1.0}
LABELS = {"trend": "Trend (price vs 50/200-day)", "relative_strength": "Relative strength vs S&P 500 (6m)",
          "momentum": "3-month momentum", "rsi_zone": "RSI zone (not overbought/oversold)",
          "near_high": "Distance from 52-week high", "volume": "Volume confirming the move", "volatility": "Volatility penalty"}


def to_score(f: dict) -> int:
    tot = sum(WEIGHTS[k] * f[k] for k in WEIGHTS)
    mx = sum(WEIGHTS.values())
    return int(max(1, min(10, round(5.5 + 4.5 * tot / mx))))


def score(ticker: str) -> dict:
    t = ticker.upper().strip()

    def _do():
        import yfinance as yf
        h = yf.Ticker(t).history(period="2y", auto_adjust=True)
        spy = yf.Ticker("SPY").history(period="2y", auto_adjust=True)["Close"]
        if h is None or h.empty:
            return {"ticker": t, "error": "no price data for this ticker"}
        f = factors(h["Close"], h.get("Volume"), spy)
        if not f:
            return {"ticker": t, "error": "needs ~1 year of price history"}
        s = to_score(f)
        raw = f.pop("_raw")
        parts = [{"factor": LABELS[k], "key": k, "value": round(f[k], 2), "weight": WEIGHTS[k],
                  "points": round(WEIGHTS[k] * f[k], 2)} for k in WEIGHTS]
        out = {"ticker": t, "score": s, "label": ("Strong" if s >= 8 else "Positive" if s >= 6 else "Neutral" if s >= 5 else "Weak"),
               "factors": sorted(parts, key=lambda p: -abs(p["points"])), "data": raw,
               "as_of": datetime.now().strftime("%Y-%m-%d %H:%M")}
        try:
            out["validation"] = json.loads(VALID.read_text())
        except Exception:
            out["validation"] = None
        return out
    try:
        return _cached("score:" + t, 1800, _do)
    except Exception as e:
        return {"ticker": t, "error": f"{e!r}"}


def validate(px, horizon: int = 20, step: int = 10) -> dict:
    """Honest check: score every stock every `step` days on data up to that day only, then measure the next
    `horizon`-day return minus SPY's. Reports average excess return per score bucket."""
    import pandas as pd
    spy = px["SPY"].dropna()
    rows = []
    for t in px.columns:
        if t in ("SPY", "QQQ", "TQQQ"):
            continue
        s = px[t].dropna()
        for i in range(260, len(s) - horizon, step):
            d = s.index[i]
            sp = spy.loc[:d]
            f = factors(s.iloc[:i + 1], None, sp)
            if not f:
                continue
            fwd = float(s.iloc[i + horizon] / s.iloc[i] - 1)
            j = spy.index.get_indexer([d])[0]
            if j < 0 or j + horizon >= len(spy):
                continue
            ex = fwd - float(spy.iloc[j + horizon] / spy.iloc[j] - 1)
            rows.append((to_score(f), ex))
    df = pd.DataFrame(rows, columns=["score", "excess"])
    b = {}
    for name, lo, hi in (("1-3", 1, 3), ("4-5", 4, 5), ("6-7", 6, 7), ("8-10", 8, 10)):
        x = df[(df.score >= lo) & (df.score <= hi)].excess
        if len(x):
            b[name] = {"n": int(len(x)), "avg_excess_pct": round(float(x.mean()) * 100, 2),
                       "beat_spy_pct": round(float((x > 0).mean()) * 100, 1)}
    return {"horizon_days": horizon, "buckets": b, "samples": int(len(df)),
            "caveat": "Large-cap US stocks 2014-2026, survivor-biased list (today's winners) — real edge is smaller. Not advice.",
            "made": datetime.now().strftime("%Y-%m-%d")}


# ───────────────────────── price alerts ─────────────────────────
def _load_alerts() -> list:
    try:
        return json.loads(ALERTS.read_text())
    except Exception:
        return []


def _save_alerts(a: list) -> None:
    ALERTS.write_text(json.dumps(a, indent=1))


def list_alerts() -> list:
    return _load_alerts()


def add_alert(ticker: str, op: str, price: float, note: str = "") -> dict:
    if op not in (">", "<"):
        return {"error": "op must be > or <"}
    a = _load_alerts()
    al = {"id": uuid.uuid4().hex[:8], "ticker": ticker.upper().strip(), "op": op, "price": float(price),
          "note": note[:120], "created": datetime.now().strftime("%Y-%m-%d %H:%M"), "fired": None}
    a.append(al)
    _save_alerts(a)
    return al


def delete_alert(aid: str) -> bool:
    a = _load_alerts()
    b = [x for x in a if x["id"] != aid]
    _save_alerts(b)
    return len(b) != len(a)


def check_alerts() -> int:
    a = _load_alerts()
    live = [x for x in a if not x.get("fired")]
    if not live:
        return 0
    fired = 0
    try:
        from atlas_bridge import get_stock_data
    except Exception:
        return 0
    for x in live:
        try:
            p = get_stock_data(x["ticker"]).get("price")
        except Exception:
            p = None
        if not p:
            continue
        if (x["op"] == ">" and p > x["price"]) or (x["op"] == "<" and p < x["price"]):
            x["fired"] = datetime.now().strftime("%Y-%m-%d %H:%M")
            x["fired_price"] = round(float(p), 2)
            fired += 1
            try:
                import telegram_bridge
                telegram_bridge.send("levels", f"🔔 PRICE ALERT: {x['ticker']} is ${p:,.2f} "
                                               f"({'above' if x['op'] == '>' else 'below'} your ${x['price']:,.2f})"
                                               + (f"\n{x['note']}" if x.get("note") else "") + "\nPrices may be ~15 min delayed.")
            except Exception:
                pass
    if fired:
        _save_alerts(a)
    return fired


_started = False


def start_alert_watcher(every_s: int = 300) -> None:
    global _started
    if _started:
        return
    _started = True

    def loop():
        time.sleep(30)
        while True:
            try:
                check_alerts()
            except Exception as e:
                print(f"[price_alerts] check failed: {e!r}")
            time.sleep(every_s)
    threading.Thread(target=loop, daemon=True, name="price-alerts").start()
    print("[price_alerts] watcher started — checking every 5 min")
