"""analyst_view.py — Wall Street analyst rating for a stock, from data feeds (not from an LLM).  2026-10-13

Owner: "include analyst rating against holding stocks". One place every lane reads it from:
  1. Moomoo OpenD get_research_analyst_consensus (US/HK; real broker data feed: rating, % buy/hold/sell,
     number of analysts, average/high/low target, update date)
  2. Yahoo (recommendationKey, numberOfAnalystOpinions, targetMean/High/LowPrice) when OpenD is down or has no data
     — Bursa (.KL) normally comes from here.
  3. Recent rating changes for the ticker from Moomoo get_rating_change (upgrade/downgrade + new target).
Cached 12h per ticker in analyst_cache.json. Fail-soft: returns None when no feed has it.

line(tk, price) → one plain sentence for Telegram / Portfolio Manager / holdings review, e.g.
  "Analysts: BUY · 32 analysts, 100% buy · avg target $325 (+43%), range $275–$465 · 2026-10-06 (Moomoo)"
plus warnings like "price is ABOVE the highest target".
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path

ROOT = Path(__file__).parent
CACHE = ROOT / "analyst_cache.json"
TTL = 12 * 3600
_lock = threading.Lock()
_CHG: dict = {"ts": 0.0, "rows": []}


def _jload() -> dict:
    try:
        return json.loads(CACHE.read_text())
    except Exception:
        return {}


def _f(x):
    try:
        v = float(x)
        return v if v == v and v > 0 else None
    except Exception:
        return None


def _moomoo(tk: str) -> dict | None:
    if tk.upper().endswith(".KL"):
        return None                                        # no MY quote right on this account
    try:
        import moomoo_data as md
        rows = md.analyst_consensus(tk) or []
        r = rows[0] if rows else None
        if not r or not (r.get("total") or r.get("average")):
            return None
        return {"source": "Moomoo", "rating": str(r.get("rating") or "").upper() or None,
                "n": int(r.get("total") or 0) or None,
                "buy_pct": _f(r.get("buy")), "hold_pct": r.get("hold"), "sell_pct": r.get("sell"),
                "target_avg": _f(r.get("average")), "target_high": _f(r.get("highest")), "target_low": _f(r.get("lowest")),
                "as_of": r.get("update_time_str")}
    except Exception:
        return None


def _yahoo(tk: str) -> dict | None:
    try:
        import yfinance as yf
        info = yf.Ticker(tk).info or {}
        tgt = _f(info.get("targetMeanPrice"))
        if not tgt and not info.get("recommendationKey"):
            return None
        rk = str(info.get("recommendationKey") or "").replace("_", " ").upper() or None
        if rk == "NONE":
            rk = None
        return {"source": "Yahoo", "rating": rk, "n": info.get("numberOfAnalystOpinions"),
                "buy_pct": None, "hold_pct": None, "sell_pct": None,
                "target_avg": tgt, "target_high": _f(info.get("targetHighPrice")), "target_low": _f(info.get("targetLowPrice")),
                "as_of": time.strftime("%Y-%m-%d"),
                "price": _f(info.get("currentPrice") or info.get("regularMarketPrice"))}
    except Exception:
        return None


def _changes(tk: str) -> list[dict]:
    """Recent upgrades/downgrades for this ticker (Moomoo US list, refreshed every 30 min)."""
    if tk.upper().endswith((".KL", ".HK")):
        return []
    try:
        if time.time() - _CHG["ts"] > 1800:
            import moomoo_data as md
            _CHG["rows"] = md.rating_changes("US", 200) or []
            _CHG["ts"] = time.time()
        out = []
        for r in _CHG["rows"]:
            code = str(r.get("code") or r.get("security") or r.get("stock_code") or "")
            if code.split(".")[-1].upper() != tk.upper():
                continue
            out.append({k: r.get(k) for k in r if any(w in k.lower() for w in
                        ("org", "broker", "institution", "rating", "target", "date", "time", "action", "change"))})
        return out[:3]
    except Exception:
        return []


def rating(tk: str, refresh: bool = False) -> dict | None:
    tk = tk.upper().strip()
    with _lock:
        c = _jload()
        hit = c.get(tk)
        if hit and not refresh and time.time() - hit.get("_ts", 0) < TTL:
            return hit.get("data")
    d = _moomoo(tk) or _yahoo(tk)
    if d:
        d["changes"] = _changes(tk)
    with _lock:
        c = _jload()
        c[tk] = {"_ts": time.time(), "data": d}
        if len(c) > 1500:
            c = dict(sorted(c.items(), key=lambda kv: kv[1].get("_ts", 0))[-1000:])
        CACHE.write_text(json.dumps(c))
    return d


def _cur(tk: str) -> str:
    return "RM" if tk.upper().endswith(".KL") else ("HK$" if tk.upper().endswith(".HK") else "$")


def line(tk: str, price: float | None = None) -> str | None:
    d = rating(tk)
    if not d:
        return None
    cur = _cur(tk)
    px = _f(price) or d.get("price")
    bits = [f"Analysts: {d.get('rating') or 'no rating'}"]
    if d.get("n"):
        bits.append(f"{d['n']} analysts" + (f", {d['buy_pct']:.0f}% buy" if d.get("buy_pct") is not None else ""))
    if d.get("target_avg"):
        t = f"avg target {cur}{d['target_avg']:,.2f}"
        if px:
            t += f" ({(d['target_avg'] / px - 1) * 100:+.0f}%)"
        if d.get("target_low") and d.get("target_high"):
            t += f", range {cur}{d['target_low']:,.2f}–{cur}{d['target_high']:,.2f}"
        bits.append(t)
    bits.append(f"{d.get('as_of') or ''} ({d['source']})".strip())
    s = " · ".join(bits)
    if px and d.get("target_high") and px > d["target_high"]:
        s += " ⚠️ price is ABOVE the highest target"
    elif px and d.get("target_avg") and px > d["target_avg"]:
        s += " · price already above the average target"
    for ch in d.get("changes") or []:
        s += " · latest change: " + ", ".join(f"{v}" for v in ch.values() if v not in (None, ""))[:120]
        break
    return s


def disagreement(tk: str, verdict: str | None, price: float | None = None) -> str | None:
    """Engine says SELL/TRIM while Street says BUY (or the reverse) — worth showing the owner."""
    d = rating(tk)
    if not d or not verdict:
        return None
    r, v = (d.get("rating") or "").upper(), verdict.upper()
    street_bull = "BUY" in r or "OUTPERFORM" in r or "OVERWEIGHT" in r
    street_bear = "SELL" in r or "UNDERPERFORM" in r or "UNDERWEIGHT" in r
    if street_bull and v in ("SELL", "TRIM"):
        return f"Engine says {v} but the Street rates it {r}"
    if street_bear and v in ("ADD", "BUY", "HOLD"):
        return f"Engine says {v} but the Street rates it {r}"
    return None


if __name__ == "__main__":
    import sys
    for t in sys.argv[1:] or ["NVDA"]:
        print(t, "→", line(t))
