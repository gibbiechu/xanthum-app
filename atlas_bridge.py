#!/usr/bin/env python3
"""
ATLAS Bridge — stock data connector.

Primary path: ATLAS Desk (vendor/tradingview-mcp) via its `tv` CLI, which talks
to TradingView Desktop over the Chrome DevTools Protocol (CDP). This gives
live, real-time OHLCV/quote/indicator reads straight off your TradingView chart.

Fallback: if ATLAS/CDP isn't reachable (TradingView Desktop not running, debug
port not open, or the ATLAS folder isn't found), transparently falls back to
OpenBB (openbb_bridge.py) so the rest of the pipeline (scanner, signals,
journal) never breaks.

Public API:
    get_stock_data(ticker: str) -> dict

CLI test:
    python atlas_bridge.py META
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parent

import openbb_bridge

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

def load_config() -> dict:
    cfg_path = ROOT / "config.json"
    if cfg_path.exists():
        try:
            return json.loads(cfg_path.read_text())
        except Exception:
            pass
    return {
        "atlas_path": str(ROOT / "vendor" / "tradingview-mcp"),
        "data_source": "yfinance",
        "atlas_cdp_enabled": True,
        "scan_universe": "dynamic",
        "max_scan_tickers": 30,
        "min_market_cap": 500_000_000,
    }


CONFIG = load_config()
ATLAS_PATH = Path(CONFIG.get("atlas_path", ROOT / "vendor" / "tradingview-mcp"))
TV_CLI = ATLAS_PATH / "src" / "cli" / "index.js"

TIMEFRAMES = {"15m": "15", "1H": "60", "4H": "240", "Daily": "D"}


# ---------------------------------------------------------------------------
# Low-level: ATLAS CDP bridge (via `tv` CLI, JSON over stdout)
# ---------------------------------------------------------------------------

def _tv(*args: str, timeout: float = 8.0) -> dict | None:
    """Run a `tv <args>` CLI command against ATLAS Desk. Returns parsed JSON or
    None if ATLAS isn't reachable (missing folder, CDP down, timeout, bad JSON)."""
    if not TV_CLI.exists():
        return None
    # 2026-10-11: config.json has "atlas_cdp_enabled": false, but this function ignored it and still spawned
    # `node …/tradingview-mcp` (a script that attaches to a browser over the Chrome DevTools debug port) on every
    # chart read. Prime suspect for macOS XProtect's "Malicious Script Blocked" kills: attaching to a browser's
    # debug port is exactly what info-stealers do. Now it only runs when explicitly enabled.
    if not CONFIG.get("atlas_cdp_enabled", False) or os.environ.get("ATLAS_CDP", "0") != "1":
        return None
    try:
        proc = subprocess.run(
            ["node", str(TV_CLI), *args],
            cwd=str(ATLAS_PATH),
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
        return None
    raw = proc.stdout.strip() or proc.stderr.strip()
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if proc.returncode != 0:
        return None
    return data


def atlas_health_check() -> bool:
    """True if ATLAS Desk is reachable via CDP (TradingView Desktop running
    with the debug port open)."""
    result = _tv("status", timeout=5.0)
    return bool(result and result.get("connected", result.get("success")))


def _atlas_rsi_for_timeframe(symbol: str, tf_code: str) -> float | None:
    """Set the chart timeframe and read RSI off the data window."""
    _tv("timeframe", tf_code)
    values = _tv("values")
    if not values:
        return None
    # data window values come back as a dict of indicator name -> value(s)
    for key, val in (values.get("values") or values).items():
        if "rsi" in key.lower():
            if isinstance(val, (int, float)):
                return round(float(val), 2)
            if isinstance(val, dict) and "value" in val:
                return round(float(val["value"]), 2)
    return None


def get_stock_data_atlas(ticker: str) -> dict | None:
    """Pull price, SMA 10/50/200, multi-timeframe RSI, and volume for a ticker
    from ATLAS Desk (TradingView Desktop via CDP). Returns None if unavailable."""
    if not atlas_health_check():
        return None

    sym_result = _tv("symbol", ticker)
    if not sym_result:
        return None

    quote = _tv("quote", ticker) or {}
    ohlcv_daily = _tv("ohlcv", "-n", "250", "--summary") or {}

    rsi = {}
    for label, code in TIMEFRAMES.items():
        r = _atlas_rsi_for_timeframe(ticker, code)
        if r is not None:
            rsi[label] = r
    # leave chart on Daily when done
    _tv("timeframe", "D")

    sma = {}
    values = _tv("values") or {}
    for key, val in (values.get("values") or values).items():
        low = key.lower()
        for period in ("10", "50", "200"):
            if "sma" in low and period in low:
                sma[f"SMA{period}"] = round(float(val), 2) if isinstance(val, (int, float)) else val

    price = quote.get("price") or quote.get("last") or ohlcv_daily.get("close")
    volume = quote.get("volume") or ohlcv_daily.get("volume")

    if price is None:
        return None

    return {
        "ticker": ticker,
        "source": "atlas_cdp",
        "price": price,
        "sma": sma,
        "rsi": rsi,
        "volume": volume,
        "raw_quote": quote,
    }


# ---------------------------------------------------------------------------
# Fallback: OpenBB Platform (routes to its free "yfinance" provider plugin
# unless a paid provider/PAT is configured — see openbb_bridge.py)
# ---------------------------------------------------------------------------

def _rsi_from_series(closes, period: int = 14) -> float | None:
    if len(closes) < period + 1:
        return None
    deltas = [closes[i] - closes[i - 1] for i in range(1, len(closes))]
    gains = [d if d > 0 else 0.0 for d in deltas]
    losses = [-d if d < 0 else 0.0 for d in deltas]
    avg_gain = sum(gains[-period:]) / period
    avg_loss = sum(losses[-period:]) / period
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return round(100 - (100 / (1 + rs)), 2)


def get_stock_data_openbb(ticker: str) -> dict | None:
    if not openbb_bridge.openbb_available():
        return None

    try:
        daily = openbb_bridge.get_price_history(ticker, interval="1d", period_days=365)
        if not daily:
            return None
        closes = [float(b["close"]) for b in daily if b.get("close") is not None and float(b["close"]) == float(b["close"])]
        if not closes:
            return None
        price = round(closes[-1], 2)
        volume = int(daily[-1].get("volume") or 0)

        sma = {}
        for period in (10, 50, 200):
            if len(closes) >= period:
                sma[f"SMA{period}"] = round(sum(closes[-period:]) / period, 2)

        rsi = {"Daily": _rsi_from_series(closes)}
        try:
            intraday = openbb_bridge.get_price_history(ticker, interval="15m", period_days=200)
            if intraday:
                ic = [float(b["close"]) for b in intraday if b.get("close") is not None]
                rsi["15m"] = _rsi_from_series(ic)
        except Exception:
            pass
        try:
            hourly = openbb_bridge.get_price_history(ticker, interval="1h", period_days=400)
            if hourly:
                hc = [float(b["close"]) for b in hourly if b.get("close") is not None]
                rsi["1H"] = _rsi_from_series(hc)
                rsi["4H"] = _rsi_from_series(hc[::4]) if len(hc) >= 60 else None
        except Exception:
            pass

        # Last 90 daily closes, for the dashboard's price chart. Real data —
        # the dashboard plots this rather than any simulated movement.
        series = [round(c, 2) for c in closes[-90:]]

        return {
            "ticker": ticker,
            "source": "openbb",
            "price": price,
            "sma": sma,
            "rsi": {k: v for k, v in rsi.items() if v is not None},
            "volume": volume,
            "series": series,
            "raw_quote": {"price": price, "volume": volume},
        }
    except Exception:
        return None


def get_stock_data_yfinance(ticker: str) -> dict | None:
    """Last-resort fallback straight to yfinance, bypassing OpenBB's provider
    layer entirely. Exists because OpenBB's "yfinance" provider plugin
    occasionally comes back empty for some non-US listings (e.g. Bursa
    Malaysia .KL tickers) even though a direct yfinance call for the exact
    same symbol works fine — this keeps a single quirky provider call from
    turning into a hard "no data" for the user."""
    try:
        import yfinance as yf
        hist = yf.Ticker(ticker).history(period="1y", interval="1d")
        if hist is None or hist.empty:
            return None
        closes = [float(c) for c in hist["Close"].tolist() if c is not None and float(c) == float(c)]
        if not closes:
            return None
        price = round(closes[-1], 2)
        volume = int(hist["Volume"].iloc[-1]) if "Volume" in hist else None

        sma = {}
        for period in (10, 50, 200):
            if len(closes) >= period:
                sma[f"SMA{period}"] = round(sum(closes[-period:]) / period, 2)

        rsi = {"Daily": _rsi_from_series(closes)}
        series = [round(c, 2) for c in closes[-90:]]

        return {
            "ticker": ticker,
            "source": "yfinance_direct",
            "price": price,
            "sma": sma,
            "rsi": {k: v for k, v in rsi.items() if v is not None},
            "volume": volume,
            "series": series,
            "raw_quote": {"price": price, "volume": volume},
        }
    except Exception:
        return None


def clean_closes(vals) -> list[float]:
    """Drops None/NaN — a trailing pre/after-hours bar with volume but no close
    made MU 'have no price' and vanish from the 2026-09-30 scan."""
    out = []
    for v in vals:
        try:
            f = float(v)
        except (TypeError, ValueError):
            continue
        if f == f:
            out.append(f)
    return out


_GOOD = Path(__file__).parent / "last_good_prices.json"


def _remember_good(data: dict) -> None:
    """Keep the last complete chart read per ticker (used only if every live source fails)."""
    try:
        import json as _j, time as _t
        d = _j.loads(_GOOD.read_text()) if _GOOD.exists() else {}
        slim = {k: v for k, v in data.items() if k in ("ticker", "price", "sma", "rsi", "volume", "series")}
        slim["saved"] = _t.time()
        d[data["ticker"]] = slim
        _GOOD.write_text(_j.dumps(d))
    except Exception:
        pass


def _last_good(ticker: str, max_age_days: float = 5) -> dict | None:
    try:
        import json as _j, time as _t
        r = _j.loads(_GOOD.read_text()).get(ticker)
        if r and _t.time() - r["saved"] < max_age_days * 86400 and r.get("price"):
            r = dict(r)
            r.update(source="cache_stale", stale_days=round((_t.time() - r.pop("saved")) / 86400, 1))
            r["raw_quote"] = {"price": r["price"]}
            return r
    except Exception:
        pass
    return None


def get_stock_data_raw_chart(ticker: str) -> dict | None:
    """Independent path: Yahoo's chart endpoint called directly (no yfinance/OpenBB)."""
    try:
        import json as _j, urllib.request as _u
        req = _u.Request(f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}?range=1y&interval=1d",
                         headers={"User-Agent": "Mozilla/5.0"})
        with _u.urlopen(req, timeout=15) as r:
            res = _j.loads(r.read())["chart"]["result"][0]
        closes = clean_closes(res["indicators"]["quote"][0]["close"])
        meta_px = res.get("meta", {}).get("regularMarketPrice")
        if not closes and not meta_px:
            return None
        price = round(float(meta_px or closes[-1]), 2)
        sma = {f"SMA{n}": round(sum(closes[-n:]) / n, 2) for n in (10, 50, 200) if len(closes) >= n}
        return {"ticker": ticker, "source": "yahoo_chart_raw", "price": price, "sma": sma,
                "rsi": {"Daily": _rsi_from_series(closes)} if closes else {}, "volume": None,
                "series": [round(c, 2) for c in closes[-90:]], "raw_quote": {"price": price}}
    except Exception:
        return None


def get_stock_data_fast_quote(ticker: str) -> dict | None:
    """Last resort: yfinance download() + fast_info — a different request path
    than Ticker.history(), so it often works when that one is throttled."""
    try:
        import yfinance as yf
        df = yf.download(ticker, period="1y", interval="1d", progress=False, auto_adjust=True, threads=False)
        closes = []
        if df is not None and not df.empty:
            col = df["Close"]
            if hasattr(col, "columns"):
                col = col.iloc[:, 0]
            closes = [float(c) for c in col.dropna().tolist()]
        if not closes:
            p = getattr(yf.Ticker(ticker).fast_info, "last_price", None)
            if not p:
                return None
            return {"ticker": ticker, "source": "yfinance_fast", "price": round(float(p), 2), "sma": {}, "rsi": {},
                    "volume": None, "series": [], "raw_quote": {"price": float(p)}}
        sma = {f"SMA{n}": round(sum(closes[-n:]) / n, 2) for n in (10, 50, 200) if len(closes) >= n}
        return {"ticker": ticker, "source": "yfinance_download", "price": round(closes[-1], 2), "sma": sma,
                "rsi": {"Daily": _rsi_from_series(closes)}, "volume": None,
                "series": [round(c, 2) for c in closes[-90:]], "raw_quote": {"price": closes[-1]}}
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def _scrub_nan(data: dict) -> dict:
    """Replaces any NaN float leaking out of a chart-data dict with None,
    recursively through price/sma/rsi/series/raw_quote — added 2026-09-22
    after a real reported bug: a Telegram profit-protect alert went out
    reading 'up +6.4% right now at nan... Price $nan is below the 50-day
    ($nan)'. Root cause: get_stock_data_openbb()/_yfinance() build `closes`
    by filtering `is not None`, but a provider can return a genuine NaN
    float (not None) for a thin/missing bar — NaN passes that filter clean,
    then poisons `sum(closes)/period` (SMA) and `closes[-1]` (price) alike,
    and every downstream consumer's existing `if price:`/`if s50:` truthy
    check does NOT catch it, since `bool(float('nan'))` is True in Python —
    only an explicit isnan() check does. Rather than patch every individual
    f-string site across analysis.py/telegram_bridge.py/run.py/webui.py that
    formats a price or SMA into text, this is the ONE place all three fetch
    paths (ATLAS/OpenBB/yfinance) funnel through before anything downstream
    ever sees the result — scrub once, here, and every existing `if price:`
    guard everywhere else starts working correctly for free."""
    import math

    def _clean(v):
        if isinstance(v, float) and math.isnan(v):
            return None
        if isinstance(v, dict):
            return {k: _clean(x) for k, x in v.items()}
        if isinstance(v, list):
            return [_clean(x) for x in v]
        return v

    return _clean(data)


def get_stock_data(ticker: str) -> dict:
    """Returns price, SMAs (10/50/200), RSI (15m/1H/4H/Daily), and volume for
    `ticker`. Tries ATLAS Desk (CDP into TradingView Desktop) first, then
    OpenBB, then falls back straight to yfinance if OpenBB's provider comes
    back empty for this particular symbol."""
    ticker = ticker.upper().strip()

    data = get_stock_data_atlas(ticker) if CONFIG.get("atlas_cdp_enabled", True) else None
    if data:
        data = _scrub_nan(data)
        if data.get("price") is not None:
            _remember_good(data)
            return data

    # 2026-09-30: "research MU" answered "No price data" — every source failed
    # at that instant (a rate-limit / network blip, not a bad symbol). Retry
    # the free sources with backoff before giving up.
    import time as _time
    for attempt in range(3):
        for fn in (get_stock_data_openbb, get_stock_data_yfinance, get_stock_data_fast_quote, get_stock_data_raw_chart):
            data = fn(ticker)
            if data and data.get("price") is not None and data["price"] == data["price"]:
                data = _scrub_nan(data)
                if data.get("price") is not None:
                    _remember_good(data)
                    return data
        _time.sleep(2 * (attempt + 1))

    # Every live source failed: use the last complete read (<5 days old), clearly
    # marked stale, rather than dropping the stock.
    stale = _last_good(ticker)
    if stale:
        return stale

    return {
        "ticker": ticker,
        "source": "unavailable",
        "price": None,
        "sma": {},
        "rsi": {},
        "volume": None,
        "error": "ATLAS (CDP), OpenBB, and yfinance all failed to return data "
                 "for this ticker. Double-check the symbol — Bursa Malaysia "
                 "tickers need the .KL suffix (e.g. 1155.KL), and some "
                 "symbols simply aren't covered by the free data tier.",
    }


def _print_summary(data: dict) -> None:
    print(f"\n{'=' * 50}")
    print(f"  {data['ticker']}  —  source: {data['source']}")
    print(f"{'=' * 50}")
    if data.get("error"):
        print(f"  ERROR: {data['error']}")
        return
    price = data.get("price")
    print(f"  Price:  {'$' + format(price, ',.2f') if isinstance(price, (int, float)) else price}")
    vol = data.get("volume")
    print(f"  Volume: {format(vol, ',') if isinstance(vol, (int, float)) else vol}")
    sma = data.get("sma") or {}
    print(f"  SMA10:  {sma.get('SMA10', 'n/a')}   SMA50: {sma.get('SMA50', 'n/a')}   SMA200: {sma.get('SMA200', 'n/a')}")
    rsi = data.get("rsi") or {}
    print(f"  RSI     15m: {rsi.get('15m', 'n/a')}   1H: {rsi.get('1H', 'n/a')}   4H: {rsi.get('4H', 'n/a')}   Daily: {rsi.get('Daily', 'n/a')}")
    print(f"{'=' * 50}\n")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("Usage: python atlas_bridge.py TICKER")
    _print_summary(get_stock_data(sys.argv[1]))
