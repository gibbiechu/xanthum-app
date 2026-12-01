"""
congress_sweep.py — market-wide Congress buying, not just per-stock (2026-09-30).

Why: 'Pelosi bought VST' was only visible if VST already happened to be in the
scan universe. This sweeps the whole recent disclosure feed (CongressInvests,
free, Senate eFD + House Clerk) and flags any stock that
  • 2+ different members bought in the last 60 days, or
  • a watched name (Pelosi, etc.) bought in the last 60 days,
whatever the stock. Flagged tickers are added to the scan universe, shown in the
Morning Scan / Telegram / PDF, and lift the stock's card via `congress_read`.

Honest limits: Congress reports up to 45 days AFTER the trade (STOCK Act), so this
is slow money, not a timing signal. Trump's trades are OGE 278-T filings and
Peter Thiel's are quarterly SEC 13F filings — neither is in this feed.
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timedelta
from pathlib import Path

CACHE = Path(__file__).parent / "congress_sweep_cache.json"
TTL_S = 6 * 3600
WATCH = [w.strip().lower() for w in os.environ.get(
    "CONGRESS_WATCH", "pelosi,tuberville,mccaul,khanna").split(",") if w.strip()]
_AMT_LO = {"$1,001": 1e3, "$15,001": 15e3, "$50,001": 50e3, "$100,001": 100e3, "$250,001": 250e3,
           "$500,001": 500e3, "$1,000,001": 1e6, "$5,000,001": 5e6}


def _lo(amount: str) -> float:
    a = (amount or "").split(" - ")[0].strip()
    return _AMT_LO.get(a, 0.0)


def _fetch(pages: int = 4) -> list[dict]:
    import requests
    import openbb_bridge as o
    out = []
    for i in range(pages):
        try:
            r = requests.get(o.CONGRESSINVESTS_BASE + "/trades/recent", params={"limit": 200, "offset": i * 200}, timeout=25)
            r.raise_for_status()
            j = r.json()
        except Exception as e:
            print(f"[congress_sweep] page {i} failed: {e!r}")
            break
        out += j.get("trades") or []
        if not j.get("has_more"):
            break
    return out


def sweep(days: int = 60, use_cache: bool = True) -> dict:
    try:
        c = json.loads(CACHE.read_text())
        if use_cache and time.time() - c.get("ts", 0) < TTL_S and c.get("days") == days:
            return c
    except Exception:
        pass
    cutoff = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
    by: dict[str, dict] = {}
    for t in _fetch():
        tk = (t.get("ticker") or "").upper().strip()
        if not tk or (t.get("tx_date") or "") < cutoff or (t.get("tx_date") or "") > datetime.now().strftime("%Y-%m-%d"):
            continue
        d = by.setdefault(tk, {"ticker": tk, "buyers": {}, "sellers": {}})
        side = "buyers" if (t.get("trade_type") or "").lower().startswith("b") or (t.get("trade_type") or "").lower() == "purchase" else \
               "sellers" if (t.get("trade_type") or "").lower().startswith("s") else None
        if side:
            m = d[side].setdefault(t.get("member") or "?", {"n": 0, "usd": 0.0, "last": ""})
            m["n"] += 1
            m["usd"] += _lo(t.get("amount"))
            m["last"] = max(m["last"], t.get("tx_date") or "")
    flagged = []
    for tk, d in by.items():
        buyers, sellers = d["buyers"], d["sellers"]
        watched = [m for m in buyers if any(w in m.lower() for w in WATCH) and buyers[m]["usd"] >= 15000]
        if len(buyers) >= 2 or watched:
            names = sorted(buyers, key=lambda m: -buyers[m]["usd"])
            flagged.append({"ticker": tk, "buyers": names, "n_buyers": len(buyers), "n_sellers": len(sellers), "watched": watched,
                            "usd_min": sum(v["usd"] for v in buyers.values()),
                            "last_trade": max(v["last"] for v in buyers.values()),
                            "why": f"{len(buyers)} member(s) of Congress bought in the last {days}d ({', '.join(names[:3])})"
                                   + (f" vs {len(sellers)} selling" if sellers else "")
                                   + (f" — includes watched: {', '.join(watched)}" if watched else "")})
    flagged.sort(key=lambda f: (-len(f["watched"]), -f["n_buyers"], -f["usd_min"]))
    res = {"ts": time.time(), "days": days, "generated": datetime.now().isoformat(timespec="minutes"), "flagged": flagged[:25],
           "note": "Congress discloses up to 45 days late — slow money, not a timing signal."}
    try:
        CACHE.write_text(json.dumps(res))
    except Exception:
        pass
    return res


def tickers() -> list[str]:
    try:
        return [f["ticker"] for f in sweep()["flagged"]]
    except Exception:
        return []


if __name__ == "__main__":
    r = sweep(use_cache=False)
    for f in r["flagged"][:15]:
        print(f["ticker"], f["why"])
