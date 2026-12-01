"""
market_review.py — daily market-breadth snapshot ("how is the overall
market doing today"), separate from any individual ticker's signal.

Right up until now, XANTHUM only ever talked about specific tickers — there
was no "how is the market doing today, overall" view. That context actually
matters: a LONG signal means something different in a broad rally than in a
broad selloff, and this is the piece that was missing to tell the
difference.

Free data only (yfinance, same source as everything else here):
  - major index % moves (S&P 500, Nasdaq, Dow)
  - sector ETF % moves, ranked leaders/laggards (XLK/XLF/XLE/etc. are the
    standard SPDR sector ETFs — a free, real proxy for sector breadth,
    the same technique the linked daily_stock_analysis project uses)
  - advancers/decliners breadth from whatever the morning scan's universe
    already pulled (best-effort — only meaningful right after a scan has run)
"""
from __future__ import annotations

INDICES = {"^GSPC": "S&P 500", "^IXIC": "Nasdaq", "^DJI": "Dow Jones"}
try:   # 2026-10-11 market filter: local indices first on the Malaysia / Hong Kong dashboard (S&P kept for context)
    import market_cfg as _mc
    INDICES = {"MY": {"^KLSE": "FBM KLCI", "^GSPC": "S&P 500"},
               "HK": {"^HSI": "Hang Seng", "^HSCE": "HS China Ent.", "^GSPC": "S&P 500"}}.get(_mc.MARKET, INDICES)
except Exception:
    pass

SECTOR_ETFS = {
    "XLK": "Technology", "XLF": "Financials", "XLE": "Energy", "XLV": "Health Care",
    "XLY": "Consumer Discretionary", "XLP": "Consumer Staples", "XLI": "Industrials",
    "XLB": "Materials", "XLU": "Utilities", "XLRE": "Real Estate", "XLC": "Communication Services",
}
try:   # 2026-10-11: no sector ETFs on Bursa / HKEX → one large-cap bellwether per sector instead
    import market_cfg as _mc2
    SECTOR_ETFS = {
        "MY": {"1155.KL": "Banks (Maybank)", "5347.KL": "Utilities (Tenaga)", "6888.KL": "Telecom (Axiata)",
               "5183.KL": "Chemicals (PChem)", "7113.KL": "Gloves (Top Glove)", "5225.KL": "Healthcare (IHH)",
               "4715.KL": "Gaming (Genting Malaysia)", "0166.KL": "Tech (Inari)", "5398.KL": "Construction (Gamuda)",
               "5681.KL": "Oil & gas (Petronas Dagangan)"},
        "HK": {"0700.HK": "Internet (Tencent)", "0005.HK": "Banks (HSBC)", "0883.HK": "Energy (CNOOC)",
               "0941.HK": "Telecom (China Mobile)", "1299.HK": "Insurance (AIA)", "0388.HK": "Exchanges (HKEX)",
               "9988.HK": "E-commerce (Alibaba)", "1211.HK": "EV / autos (BYD)", "0016.HK": "Property (SHKP)",
               "2318.HK": "Financials (Ping An)"},
    }.get(_mc2.MARKET, SECTOR_ETFS)
except Exception:
    pass


def _pct_change(symbol: str) -> float | None:
    try:
        import yfinance as yf
        df = yf.Ticker(symbol).history(period="5d", interval="1d").dropna(subset=["Close"])
        if df is None or len(df) < 2:
            return None
        prev, last = float(df["Close"].iloc[-2]), float(df["Close"].iloc[-1])
        return round((last - prev) / prev * 100, 2) if prev else None
    except Exception:
        return None


# 2026-10-11: the Dashboard "Market Review" is now a dotted world map — these are the pins on it (same for every terminal).
WORLD = {"^IXIC": "NASDAQ", "^GSPC": "S&P 500", "^DJI": "Dow Jones", "^FTSE": "FTSE 100", "^GDAXI": "DAX",
         "^FCHI": "CAC 40", "000001.SS": "Shanghai", "^KS11": "Korea", "^HSI": "HSI", "^N225": "Nikkei 225",
         "^KLSE": "Malaysia", "^STI": "Singapore", "^AXJO": "ASX 200"}
_WORLD_CACHE = {"t": 0.0, "rows": []}


def world() -> list[dict]:
    """One batched Yahoo download for all 13 indices, cached 5 min. Last two real closes per index
    (each market closes at a different time, so this is 'its latest session vs the one before')."""
    import time
    if time.time() - _WORLD_CACHE["t"] < 300 and _WORLD_CACHE["rows"]:
        return _WORLD_CACHE["rows"]
    rows = []
    try:
        import yfinance as yf
        df = yf.download(list(WORLD), period="7d", interval="1d", progress=False, threads=4, group_by="ticker",
                         auto_adjust=False)
        for sym, name in WORLD.items():
            try:
                c = df[sym]["Close"].dropna()
                if len(c) >= 2 and float(c.iloc[-2]):
                    prev, last = float(c.iloc[-2]), float(c.iloc[-1])
                    rows.append({"symbol": sym, "name": name, "change_pct": round((last - prev) / prev * 100, 2),
                                 "level": round(last, 2)})
            except Exception:
                continue
    except Exception:
        rows = []
    if not rows:   # batch failed (rate limit) → one by one
        for sym, name in WORLD.items():
            chg = _pct_change(sym)
            if chg is not None:
                rows.append({"symbol": sym, "name": name, "change_pct": chg})
    if rows:
        _WORLD_CACHE.update(t=time.time(), rows=rows)
    return rows


_SECTOR_CACHE = {"t": 0.0, "rows": []}


def sectors_now() -> list[dict]:
    """2026-10-19: sector moves for the dashboard globe (owner: sectors instead of world indices). ONE batched download,
    5-min cache — the old one-call-per-ETF loop was often empty because Yahoo rate-limits XANTHUM."""
    import time
    if time.time() - _SECTOR_CACHE["t"] < 300 and _SECTOR_CACHE["rows"]:
        return _SECTOR_CACHE["rows"]
    rows = []
    try:
        import yfinance as yf
        df = yf.download(list(SECTOR_ETFS), period="7d", interval="1d", progress=False, threads=4, group_by="ticker",
                         auto_adjust=False)
        for sym, name in SECTOR_ETFS.items():
            try:
                c = df[sym]["Close"].dropna()
                if len(c) >= 2 and float(c.iloc[-2]):
                    rows.append({"symbol": sym, "name": name,
                                 "change_pct": round((float(c.iloc[-1]) / float(c.iloc[-2]) - 1) * 100, 2)})
            except Exception:
                continue
    except Exception:
        rows = []
    if not rows:
        for sym, name in SECTOR_ETFS.items():
            chg = _pct_change(sym)
            if chg is not None:
                rows.append({"symbol": sym, "name": name, "change_pct": chg})
    rows.sort(key=lambda r: r["change_pct"], reverse=True)
    if rows:
        _SECTOR_CACHE.update(t=time.time(), rows=rows)
    return rows


def build(scan_universe: list[dict] | None = None) -> dict:
    """Fails soft on every sub-fetch — a symbol that errors just gets
    dropped, never blocks the rest. scan_universe (optional): a list of
    {"ticker", "change_pct"} from the morning scan's candidate pool, used
    for the advancers/decliners count if available."""
    indices = []
    for sym, name in INDICES.items():
        chg = _pct_change(sym)
        if chg is not None:
            indices.append({"symbol": sym, "name": name, "change_pct": chg})

    sectors = sectors_now()

    breadth = None
    if scan_universe:
        ups = sum(1 for t in scan_universe if (t.get("change_pct") or 0) > 0)
        downs = sum(1 for t in scan_universe if (t.get("change_pct") or 0) < 0)
        total = ups + downs
        if total:
            breadth = {"advancers": ups, "decliners": downs, "total": total,
                      "advancers_pct": round(ups / total * 100, 1)}

    # A simple, transparent overall read — not a forecast, just a plain
    # description of what already happened today, same honesty rule as
    # everything else here.
    tone = None
    if indices:
        avg = sum(i["change_pct"] for i in indices) / len(indices)
        tone = ("broad rally" if avg > 0.5 else "broad selloff" if avg < -0.5
                else "flat / mixed")

    world_rows = []   # 2026-10-19: the globe shows sectors now; world() kept for other callers
    return {
        "world": world_rows,
        "indices": indices,
        "sectors": sectors,
        "leaders": sectors[:3],
        "laggards": sectors[-3:][::-1] if len(sectors) >= 3 else [],
        "breadth": breadth,
        "tone": tone,
    }
