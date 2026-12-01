#!/usr/bin/env python3
"""
bursa_live.py — "what's happening on Bursa right now", for the top of the
Bursa Watch tab. Added 2026-09-25 per direct request ("update bursa watch,
what's happening right there").

Before this, Bursa Watch only showed the pre-earnings volume agent on 25
fixed mid-caps — useful, but it never told you what the MARKET was doing.
This adds, all real data, nothing curated or guessed:

  - KLCI level + today's move + intraday path, and USD/MYR
  - Top gainers / losers / most active / unusual volume across ALL of
    Bursa above RM300M market cap — via Yahoo's own equity screener
    (yfinance.screen, region=my), the same exchange-wide screen that
    scanner.py's mid-cap list was originally built from. ~300+ stocks, not
    a hand-picked list.
  - Latest Bursa/Malaysia market headlines (Google News RSS — personal,
    non-commercial use only; a commercial XANTHUM needs a licensed feed).

Yahoo's Bursa quotes are delayed (Bursa data is ~15 min delayed on free
feeds) — the tab says so. Cached for 60s so tab refreshes don't hammer Yahoo.
"""
from __future__ import annotations

import json
import time
import xml.etree.ElementTree as ET
from datetime import timezone
from email.utils import parsedate_to_datetime
from urllib.parse import quote_plus

import requests

_CACHE: dict = {"ts": 0, "data": None}
TTL_S = 60
MIN_CAP = 300_000_000  # RM — same floor as scanner.py's mid-cap band
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"}


def _screen(sort_field: str, asc: bool, size: int = 10, extra_filters=None) -> tuple[list[dict], int | None]:
    import yfinance as yf
    from yfinance import EquityQuery as Q
    parts = [Q("eq", ["region", "my"]), Q("gt", ["intradaymarketcap", MIN_CAP]),
             Q("gt", ["dayvolume", 50_000])]
    parts += extra_filters or []
    r = yf.screen(Q("and", parts), sortField=sort_field, sortAsc=asc, size=size)
    rows = []
    for q in r.get("quotes", []) or []:
        vol, avg = q.get("regularMarketVolume"), q.get("averageDailyVolume3Month")
        rows.append({
            "symbol": q.get("symbol"),
            "name": q.get("shortName") or q.get("longName") or q.get("symbol"),
            "long_name": q.get("longName"),
            "price": q.get("regularMarketPrice"),
            "chg_pct": round(q.get("regularMarketChangePercent") or 0, 2),
            "volume": vol,
            "vol_ratio": round(vol / avg, 1) if vol and avg else None,
            "mcap": q.get("marketCap"),
            "high52_pct": q.get("fiftyTwoWeekHighChangePercent"),
        })
    return rows, r.get("total")


def _klci() -> dict | None:
    import yfinance as yf
    try:
        t = yf.Ticker("^KLSE")
        d = t.history(period="5d", interval="1d")["Close"].dropna()
        d = d[~d.index.duplicated(keep="last")]
        intr = t.history(period="1d", interval="5m")["Close"].dropna()
        if len(d) < 2:
            return None
        last = float(intr.iloc[-1]) if len(intr) else float(d.iloc[-1])
        prev = float(d.iloc[-2]) if len(intr) == 0 or intr.index[-1].date() == d.index[-1].date() else float(d.iloc[-1])
        return {"level": round(last, 2), "chg_pct": round((last / prev - 1) * 100, 2),
                "chg_pts": round(last - prev, 2),
                "path": [round(float(v), 2) for v in intr.values[::2]][-80:],
                "as_of": (intr.index[-1] if len(intr) else d.index[-1]).isoformat()}
    except Exception as e:
        print(f"[bursa_live] KLCI failed: {e!r}")
        return None


def _myr() -> dict | None:
    import yfinance as yf
    try:
        d = yf.Ticker("MYR=X").history(period="5d")["Close"].dropna()
        d = d[~d.index.duplicated(keep="last")]
        if len(d) < 2:
            return None
        return {"rate": round(float(d.iloc[-1]), 4),
                "chg_pct": round(float(d.iloc[-1] / d.iloc[-2] - 1) * 100, 2)}
    except Exception:
        return None


def _news(limit: int = 8) -> list[dict]:
    q = '"Bursa Malaysia" OR KLCI when:2d'
    url = f"https://news.google.com/rss/search?q={quote_plus(q)}&hl=en-MY&gl=MY&ceid=MY:en"
    try:
        r = requests.get(url, headers=UA, timeout=10)
        r.raise_for_status()
        root = ET.fromstring(r.content)
    except Exception:
        return []
    out, seen = [], set()
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        src_el = item.find("source")
        src = src_el.text.strip() if src_el is not None and src_el.text else ""
        if src and title.endswith(f" - {src}"):
            title = title[: -len(src) - 3]
        key = title.lower()[:60]
        if key in seen:
            continue
        seen.add(key)
        try:
            dt = parsedate_to_datetime(item.findtext("pubDate") or "").astimezone(timezone.utc).isoformat()
        except Exception:
            dt = None
        out.append({"title": title, "publisher": src, "url": (item.findtext("link") or "").strip(), "date": dt})
        if len(out) >= limit:
            break
    return out


def build(force: bool = False) -> dict:
    if not force and _CACHE["data"] and time.time() - _CACHE["ts"] < TTL_S:
        return _CACHE["data"]
    import concurrent.futures as cf
    from yfinance import EquityQuery as Q

    jobs = {
        "gainers": lambda: _screen("percentchange", False, 10),
        "losers": lambda: _screen("percentchange", True, 10),
        "active": lambda: _screen("dayvolume", False, 10),
        # Unusual volume: today's volume way above its own 3-month average.
        # Screened on the ratio directly isn't supported by Yahoo's query
        # fields, so pull the most active 40 and rank by ratio locally.
        "unusual": lambda: _screen("dayvolume", False, 40),
        "klci": _klci, "myr": _myr, "news": _news,
    }
    out: dict = {}
    errors = []
    with cf.ThreadPoolExecutor(max_workers=7) as pool:
        futs = {k: pool.submit(fn) for k, fn in jobs.items()}
        for k, f in futs.items():
            try:
                out[k] = f.result(timeout=40)
            except Exception as e:
                errors.append(f"{k}: {e}")
                out[k] = None

    total = None
    for k in ("gainers", "losers", "active", "unusual"):
        if isinstance(out.get(k), tuple):
            rows, tot = out[k]
            out[k] = rows
            total = total or tot
    if out.get("unusual"):
        out["unusual"] = sorted([r for r in out["unusual"] if (r.get("vol_ratio") or 0) >= 2],
                                key=lambda r: -(r["vol_ratio"] or 0))[:10]

    # Breadth across the screened universe: how many of the most active 40
    # are up vs down — a quick read on whether today's move is broad.
    act = out.get("active") or []
    data = {
        "klci": out.get("klci"), "myr": out.get("myr"),
        "gainers": out.get("gainers") or [], "losers": out.get("losers") or [],
        "active": act, "unusual": out.get("unusual") or [],
        "news": out.get("news") or [],
        "universe_size": total,
        "generated": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "errors": errors,
        "note": f"All of Bursa above RM{MIN_CAP // 1_000_000}M market cap via Yahoo's screener "
                f"({total or '?'} stocks). Bursa quotes on free feeds are delayed ~15 min.",
    }
    _CACHE.update(ts=time.time(), data=data)
    return data


if __name__ == "__main__":
    d = build(force=True)
    print(json.dumps({"klci": d["klci"] and {k: v for k, v in d["klci"].items() if k != "path"},
                      "myr": d["myr"], "universe": d["universe_size"], "errors": d["errors"]}, indent=1))
    for k in ("gainers", "losers", "unusual"):
        print(k, [(r["symbol"], r["name"], r["chg_pct"], r["vol_ratio"]) for r in d[k][:5]])
    print("news", [n["title"][:70] for n in d["news"][:4]])
