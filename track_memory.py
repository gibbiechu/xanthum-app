"""track_memory.py — "last time this happened" (2026-10-29, owner picked idea #2 from the open-source scan;
idea taken from mnemox-ai/tradememory-protocol, built on XANTHUM's OWN records, no LLM, no cost).

Every action in the cockpit gets one honest line about how XANTHUM did the last times it said the same thing:

  verdict_line(ticker, verdict, price)
      - this stock: when XANTHUM first said <verdict> in the current streak, at what price, and what it has done since
      - all stocks: the graded record of that verdict (holding_verdict_log.json, graded at 10 sessions vs S&P via
        holding_engine.verdict_record — run in the background, cached 6 h)
  idea_line(card)
      - closed paper trades of the same setup / lane (book + archive, so removed losers still count)
      - past closed paper trades in this ticker
  Fewer than MIN_N graded cases → says so instead of a percentage.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

ROOT = Path(os.getcwd())
CACHE = ROOT / "track_memory_cache.json"
MIN_N = int(os.environ.get("MEMORY_MIN_N", "5"))
_bg = {"on": False}
_trades = {"t": 0.0, "rows": []}

# card.setup → paper-trade strategy_id that trades the same rule
SETUP_LANE = {"shock": "edge:shock", "leader_dip": "edge:dip", "power": "edge:power", "etf_dip": "edge:etf",
              "vrev": "edge:vrev", "small_shock": "edge:small", "rs_leader": "edge:rsl"}
SETUP_NAME = {"edge:shock": "shock (+8% day on 2× volume)", "edge:dip": "leader-dip", "edge:power": "power",
              "edge:etf": "ETF-dip", "edge:vrev": "V-reversal", "edge:small": "small-shock", "edge:rsl": "RS-leader",
              "swing": "Morning Scan swing", "data": "swing data-lane", "zone": "buy-zone", "b52": "52-week-high"}


def _j(p: Path, d):
    try:
        return json.loads(p.read_text())
    except Exception:
        return d


# ------------------------------------------------------------------ verdicts
def _refresh_verdicts():
    try:
        import holding_engine
        rec = holding_engine.verdict_record(grade=True)
        CACHE.write_text(json.dumps({"_ts": time.time(), "verdicts": rec}, default=str))
    except Exception as e:
        print(f"[track_memory] verdict grading: {e!r}")
    finally:
        _bg["on"] = False


def _verdict_stats() -> dict:
    c = _j(CACHE, {})
    if (not c or time.time() - (c.get("_ts") or 0) > 6 * 3600) and not _bg["on"]:
        _bg["on"] = True
        threading.Thread(target=_refresh_verdicts, daemon=True).start()
    return (c.get("verdicts") or {}).get("by_verdict") or {}


def _vkey(verdict: str) -> str:
    v = str(verdict or "HOLD").upper()
    for k in ("SELL", "TRIM", "ADD", "HOLD"):
        if v.startswith(k) or (k == "ADD" and v.startswith("DCA")):
            return k
    return v.split(" —")[0]


def verdict_line(ticker: str, verdict: str, price: float | None = None) -> str:
    k = _vkey(verdict)
    parts = []
    log = [r for r in _j(ROOT / "holding_verdict_log.json", []) if r.get("ticker") == ticker]
    log.sort(key=lambda r: r.get("date", ""))
    if log:
        start = None
        for r in reversed(log):
            if _vkey(r.get("verdict")) == k:
                start = r
            else:
                break
        if start and start.get("price") and price:
            ch = (price / float(start["price"]) - 1) * 100
            if start.get("date") != log[-1].get("date") or len(log) == 1:
                parts.append(f"XANTHUM first said {k} on {ticker} on {start['date'][5:]} at ${float(start['price']):,.2f} → "
                             f"now ${price:,.2f} ({ch:+.1f}%).")
    st = _verdict_stats().get(k) or {}
    d = st.get("r10") or st.get("r5")
    days = 10 if st.get("r10") else 5
    if d and d.get("n", 0) >= MIN_N:
        if k in ("SELL", "TRIM"):
            parts.append(f"Past {k} calls: the stock lagged the S&P in {d['right_pct']}% of {d['n']} cases over {days} days "
                         f"(avg {d['avg_vs_spy']:+.1f}% vs S&P).")
        else:
            parts.append(f"Past {k} calls: the stock kept up with the S&P in {d['right_pct']}% of {d['n']} cases over {days} days "
                         f"(avg {d['avg_vs_spy']:+.1f}% vs S&P).")
    else:
        n = (d or {}).get("n", 0)
        parts.append(f"No graded {k} calls yet (grading starts 10 sessions after each call)." if not n else
                     f"Only {n} graded {k} call{'s' if n != 1 else ''} so far — too few to judge how reliable it is.")
    return " ".join(parts)


# ------------------------------------------------------------------ paper trades
def _closed() -> list:
    if time.time() - _trades["t"] < 600:
        return _trades["rows"]
    rows, seen = [], set()
    for f in ("paper_trades.json", "paper_trades_deleted.json"):
        for t in _j(ROOT / f, []):
            if t.get("status") != "closed" or t.get("id") in seen or t.get("backfilled"):
                continue
            seen.add(t.get("id"))
            try:
                e, x = float(t["entry_price"]), float(t["exit_price"])
                r = (x / e - 1) * (-1 if t.get("direction") == "SHORT" else 1) * 100
            except Exception:
                continue
            sid = str(t.get("strategy_id") or "")
            try:
                import paper_trades
                cat = paper_trades.category_of(t)
            except Exception:
                cat = ""
            rows.append({"ticker": t.get("ticker"), "ret": r, "sid": sid, "cat": cat})
    _trades.update(t=time.time(), rows=rows)
    return rows


def _summ(rs: list) -> str:
    n = len(rs)
    w = sum(1 for r in rs if r["ret"] > 0)
    avg = sum(r["ret"] for r in rs) / n
    return f"{n} closed, {w} won ({100 * w // n}%), avg {avg:+.1f}%"


def idea_line(card: dict) -> str:
    rows = _closed()
    tk = card.get("ticker")
    lane = SETUP_LANE.get(str(card.get("setup") or ""), "")
    parts = []
    if lane:
        rs = [r for r in rows if r["sid"].startswith(lane)]
    else:
        lane = "swing"
        rs = [r for r in rows if r["cat"] == "swing"]
    name = SETUP_NAME.get(lane, lane)
    if len(rs) >= MIN_N:
        parts.append(f"XANTHUM's past {name} paper trades: {_summ(rs)}.")
    else:
        parts.append(f"No closed {name} paper trades yet — live record too young." if not rs else
                     f"Only {len(rs)} closed {name} paper trade{'s' if len(rs) != 1 else ''} so far ({_summ(rs)}) — too few to judge.")
    mine = [r for r in rows if r["ticker"] == tk]
    if mine:
        parts.append(f"In {tk} before: {_summ(mine)}.")
    return " ".join(parts)
