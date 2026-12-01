"""Pre-earnings momentum context for Bursa Watch (from the pro-trader pre-earnings article, 2026-10-02).
INFORMATION ONLY — never blocks and never changes conviction (no evidence yet that it should).
  1. own_history: how this stock moved into its last reports (14 trading days before -> 3 days before)
  2. breakout: today's close above the prior 20-day high after a tight (<=15%) consolidation
  3. peers: same-sector Bursa stocks that already reported a newer quarter, and how they graded
Cached 12h; every part is fail-soft."""
from __future__ import annotations
import json, time
from pathlib import Path

CACHE = Path(__file__).parent / "bursa_runup_cache.json"
TTL_S = 12 * 3600


def _load():
    try:
        return json.loads(CACHE.read_text())
    except Exception:
        return {}


def own_history(ticker: str, n: int = 8) -> dict | None:
    import yfinance as yf
    t = yf.Ticker(ticker)
    ed = t.get_earnings_dates(limit=n + 4)
    if ed is None or ed.empty:
        return None
    h = t.history(period="5y", interval="1d")
    if h is None or h.empty:
        return None
    h.index = h.index.tz_localize(None)
    now = time.time()
    moves = []
    for d in ed.index:
        d = d.tz_localize(None) if d.tzinfo else d
        if d.timestamp() > now:
            continue
        pre = h[h.index < d - __import__("pandas").Timedelta(days=2)]   # up to 3 days before the report
        if len(pre) < 20:
            continue
        end, start = float(pre["Close"].iloc[-1]), float(pre["Close"].iloc[-15])
        moves.append(round((end / start - 1) * 100, 1))
        if len(moves) >= n:
            break
    if len(moves) < 3:
        return None
    up = sum(1 for m in moves if m > 0)
    return {"n": len(moves), "avg_pct": round(sum(moves) / len(moves), 1), "up": up, "moves": moves}


def breakout(ticker: str, hist=None) -> dict | None:
    import yfinance as yf
    h = hist if hist is not None else yf.Ticker(ticker).history(period="3mo", interval="1d")
    if h is None or len(h) < 25:
        return None
    c = h["Close"].astype(float)
    prior = c.iloc[-21:-1]
    rng = (prior.max() - prior.min()) / prior.min() if prior.min() else 1
    return {"breakout": bool(c.iloc[-1] > prior.max() and rng <= 0.15), "range_pct": round(rng * 100, 1)}


def peers(ticker: str) -> dict | None:
    import yfinance as yf
    fc = {}
    try:
        fc = json.loads((Path(__file__).parent / "bursa_fundamentals_cache.json").read_text())
    except Exception:
        return None
    sc = _load().setdefault("_sector", {})

    def sector(tk):
        if tk not in sc:
            try:
                sc[tk] = yf.Ticker(tk).info.get("industry") or yf.Ticker(tk).info.get("sector") or ""
            except Exception:
                sc[tk] = ""
        return sc[tk]
    mine = sector(ticker)
    if not mine:
        return None
    me = (fc.get(ticker) or {}).get("data", {}).get("quarters") or []
    my_last = me[-1]["period"] if me else ""
    out = []
    for tk, v in fc.items():
        if tk == ticker:
            continue
        d = v.get("data") or {}
        qs = d.get("quarters") or []
        if qs and qs[-1]["period"] > my_last and sector(tk) == mine:
            out.append({"ticker": tk, "grade": d.get("grade")})
    full = _load(); full["_sector"] = sc
    try: CACHE.write_text(json.dumps(full))
    except Exception: pass
    return {"industry": mine, "reported": out} if out else None


def context(ticker: str, hist=None) -> dict:
    c = _load()
    hit = c.get(ticker)
    if hit and time.time() - hit.get("ts", 0) < TTL_S:
        return hit["data"]
    out = {}
    for k, fn in (("history", lambda: own_history(ticker)), ("breakout", lambda: breakout(ticker, hist)),
                  ("peers", lambda: peers(ticker))):
        try:
            out[k] = fn()
        except Exception as e:
            out[k] = None
    c = _load(); c[ticker] = {"ts": time.time(), "data": out}
    try: CACHE.write_text(json.dumps(c))
    except Exception: pass
    return out


def lines(ticker: str, hist=None) -> tuple[list[str], list[str]]:
    """(positive notes, warnings) in plain words for the card/alert."""
    pos, warn = [], []
    x = context(ticker, hist)
    h = x.get("history")
    if h:
        txt = f"into its last {h['n']} reports it rose {h['up']}/{h['n']} times (avg {h['avg_pct']:+.1f}% over the 2 weeks before)"
        (pos if h["up"] / h["n"] >= 0.6 and h["avg_pct"] > 0 else warn if h["up"] / h["n"] <= 0.4 else pos).append(
            ("run-up history: " if True else "") + txt)
    b = x.get("breakout")
    if b and b.get("breakout"):
        pos.append(f"breakout above its 20-day high after a tight {b['range_pct']}% range")
    p = x.get("peers")
    if p:
        g = [f"{r['ticker']} {r['grade']}" for r in p["reported"][:4]]
        pos.append(f"peers in {p['industry']} already reported a newer quarter: " + ", ".join(g))
    return pos, warn
