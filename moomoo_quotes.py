#!/usr/bin/env python3
"""
moomoo_quotes.py — READ-ONLY live market-data bridge, added 2026-09-19.

This is deliberately a SEPARATE module from moomoo_bridge.py. moomoo_bridge.py
wraps OpenSecTradeContext (account balance + positions) and CLAUDE.md is
explicit that no trading capability may ever be added there. This module
wraps moomoo's OTHER context — OpenQuoteContext — which is pure market data
(snapshots, klines, real-time ticks). It has no order-placing methods at
all; there is nothing here to accidentally wire into a trade path. Same
read-only spirit, different (and inherently safer) API surface.

Why this exists: pre_earnings_watch.py's volume-anomaly check currently
uses yfinance daily bars (get_stock_data / yf.Ticker().history()), which
for Bursa tickers usually arrive delayed and only give one data point a
day. If you're logged into MooMoo with live MY quote permissions, OpenD's
OpenQuoteContext can give the SAME volume-ratio check using MooMoo's own
live tick/kline feed instead — same math, better data freshness. This is
genuinely optional: every function here fails soft to None if OpenD isn't
running, the SDK isn't installed, or your account doesn't have live MY
quote permission (quote permissions are separate from trading permissions
and are NOT guaranteed just because moomoo_bridge.py can read positions).

Ticker format: moomoo's own code format is "MARKET.CODE", e.g. "MY.8907"
for a Bursa numeric code, "US.AAPL" for a US ticker. `_moomoo_code()`
converts XANTHUM's own "8907.KL" / "AAPL" forms into that.

Public API:
    moomoo_quotes_available() -> bool
    live_volume_ratio(ticker: str, lookback: int = 20) -> tuple[float|None, dict]
        Same shape/semantics as pre_earnings_watch._volume_ratio(), so it's
        a drop-in alternative data source, not a separate code path to
        maintain in parallel.

CLI test:
    python3 moomoo_quotes.py 8907.KL
"""
from __future__ import annotations

import os
import socket
import threading
from pathlib import Path

ROOT = Path(__file__).parent

try:
    import moomoo as ft  # type: ignore
    MOOMOO_SDK_AVAILABLE = True
except ImportError:
    ft = None
    MOOMOO_SDK_AVAILABLE = False

env_file = ROOT / ".env"
if env_file.exists():
    for line in env_file.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, _, v = line.partition("=")
            os.environ.setdefault(k.strip(), v.strip())

HOST = os.environ.get("MOOMOO_HOST", "127.0.0.1")
PORT = int(os.environ.get("MOOMOO_PORT", "11111"))

_MARKET_SUFFIX = {"KL": "MY", "HK": "HK", "SI": "SG", "T": "JP"}

_ctx_lock = threading.RLock()
_qctx = None


def _port_open(timeout: float = 1.5) -> bool:
    try:
        with socket.create_connection((HOST, PORT), timeout=timeout):
            return True
    except Exception:
        return False


def _moomoo_code(ticker: str) -> str | None:
    """'8907.KL' -> 'MY.8907'. Plain US tickers with no suffix -> 'US.<ticker>'.
    Returns None for anything not recognized rather than guessing wrong."""
    ticker = ticker.upper()
    if "." in ticker:
        code, suffix = ticker.rsplit(".", 1)
        market = _MARKET_SUFFIX.get(suffix)
        if not market:
            return None
        if market == "HK" and code.isdigit():
            code = code.zfill(5)                 # Yahoo 0700.HK → Moomoo HK.00700
        return f"{market}.{code}"
    if ticker.isalpha():
        return f"US.{ticker}"
    return None


def _get_qctx():
    global _qctx
    with _ctx_lock:
        if _qctx is None:
            _qctx = ft.OpenQuoteContext(host=HOST, port=PORT)
        return _qctx


def _invalidate_qctx() -> None:
    global _qctx
    with _ctx_lock:
        if _qctx is not None:
            try:
                _qctx.close()
            except Exception:
                pass
            _qctx = None


def moomoo_quotes_available() -> bool:
    """SDK installed + OpenD reachable. Doesn't confirm live MY quote
    permission specifically — that only surfaces as an empty/error result
    from an actual query, checked per-call below."""
    if not MOOMOO_SDK_AVAILABLE or not _port_open():
        return False
    try:
        with _ctx_lock:
            ctx = _get_qctx()
            ret, _ = ctx.get_global_state()
        if ret != ft.RET_OK:
            _invalidate_qctx()
            return False
        return True
    except Exception as e:
        print(f"[moomoo_quotes] availability check raised: {e!r}")
        _invalidate_qctx()
        return False


def live_volume_ratio(ticker: str, lookback: int = 20) -> tuple[float | None, dict]:
    """Today's volume vs the trailing `lookback`-day average, sourced from
    MooMoo's own live/EOD kline feed instead of yfinance. Returns
    (ratio, detail) with the SAME shape as pre_earnings_watch._volume_ratio()
    — ratio is None (with a reason in detail) if quotes aren't available,
    the ticker's market isn't supported, or there's not enough history.
    Never raises — every failure mode degrades to (None, {...})."""
    code = _moomoo_code(ticker)
    if not code:
        return None, {"reason": f"unrecognized ticker format for moomoo: {ticker}"}
    if not MOOMOO_SDK_AVAILABLE or not _port_open():
        return None, {"reason": "moomoo SDK not installed or OpenD not reachable"}

    try:
        with _ctx_lock:
            ctx = _get_qctx()
            ret, df = ctx.get_cur_kline(code, num=lookback + 2, ktype=ft.KLType.K_DAY,
                                         autype=ft.AuType.QFQ)
        if ret != ft.RET_OK:
            _invalidate_qctx()
            return None, {"reason": f"get_cur_kline failed (likely no live quote permission for this market): {df!r}"}
        if df is None or len(df) < lookback + 1:
            return None, {"reason": "not enough kline history from moomoo for this ticker"}

        today_vol = float(df["volume"].iloc[-1])
        trailing_avg = float(df["volume"].iloc[-(lookback + 1):-1].mean())
        if trailing_avg <= 0:
            return None, {"reason": "zero trailing volume"}
        ratio = today_vol / trailing_avg
        return ratio, {
            "today_volume": today_vol, "trailing_avg_volume": round(trailing_avg, 0),
            "last_price": round(float(df["close"].iloc[-1]), 4),
            "source": "moomoo_live",
        }
    except Exception as e:
        _invalidate_qctx()
        return None, {"reason": f"moomoo live_volume_ratio raised: {e!r}"}


# ── added 2026-10-01: richer OpenD data for Bursa Watch (READ-ONLY, fail-soft) ─────────────
def history_df(ticker: str, days: int = 150):
    """Daily OHLCV from OpenD (request_history_kline — no subscription needed) as a DataFrame with the
    SAME columns pre_earnings_watch._history() returns (Date/Open/High/Low/Close/Volume). None if OpenD
    isn't reachable or the account lacks MY quote rights. Never raises."""
    code = _moomoo_code(ticker)
    if not code or not MOOMOO_SDK_AVAILABLE or not _port_open():
        return None
    try:
        from datetime import datetime, timedelta
        import pandas as pd
        start = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
        with _ctx_lock:
            ctx = _get_qctx()
            ret, df, _ = ctx.request_history_kline(code, start=start, ktype=ft.KLType.K_DAY,
                                                    autype=ft.AuType.QFQ, max_count=300)
        if ret != ft.RET_OK or df is None or df.empty:
            _invalidate_qctx()
            return None
        out = pd.DataFrame({"Date": pd.to_datetime(df["time_key"]), "Open": df["open"], "High": df["high"],
                            "Low": df["low"], "Close": df["close"], "Volume": df["volume"]})
        return out.reset_index(drop=True)
    except Exception:
        _invalidate_qctx()
        return None


def snapshot(ticker: str) -> dict | None:
    """Live snapshot from OpenD: today's volume/turnover (updated through the session), market cap,
    TTM net profit, EPS, P/E, net assets, shares. TTM figures are the ONLY financials OpenD exposes —
    there is no quarterly income-statement or earnings-date API in OpenD. None if unavailable."""
    code = _moomoo_code(ticker)
    if not code or not MOOMOO_SDK_AVAILABLE or not _port_open():
        return None
    try:
        with _ctx_lock:
            ctx = _get_qctx()
            ret, df = ctx.get_market_snapshot([code])
        if ret != ft.RET_OK or df is None or df.empty:
            _invalidate_qctx()
            return None
        r = df.iloc[0]
        g = lambda k: (None if k not in df.columns or r[k] != r[k] else r[k])
        return {"source": "moomoo", "last_price": g("last_price"), "volume": g("volume"), "turnover": g("turnover"),
                "turnover_rate": g("turnover_rate"), "market_cap": g("total_market_val"),
                "net_profit_ttm": g("net_profit"), "eps": g("earning_per_share"), "pe_ttm": g("pe_ttm_ratio"),
                "net_asset": g("net_asset"), "shares": g("issued_shares") or g("outstanding_shares"),
                "updated": str(g("update_time"))}
    except Exception:
        _invalidate_qctx()
        return None


if __name__ == "__main__":
    import sys
    tk = sys.argv[1] if len(sys.argv) > 1 else "8907.KL"
    if not MOOMOO_SDK_AVAILABLE:
        print("moomoo-api not installed.")
    elif not moomoo_quotes_available():
        print(f"OpenD not reachable at {HOST}:{PORT}, or SDK unavailable.")
    else:
        ratio, detail = live_volume_ratio(tk)
        print(f"{tk}: ratio={ratio}, detail={detail}")
        h = history_df(tk)
        print("history rows:", None if h is None else len(h), "| last bar:", None if h is None else h.iloc[-1].to_dict())
        print("snapshot:", snapshot(tk))
        # raw OpenD replies — shows the real error text when the above are None
        code = _moomoo_code(tk)
        c = ft.OpenQuoteContext(host=HOST, port=PORT)
        try:
            print("code sent:", code)
            print("snapshot raw:", c.get_market_snapshot([code]))
            from datetime import datetime, timedelta
            st = (datetime.now() - timedelta(days=30)).strftime("%Y-%m-%d")
            r = c.request_history_kline(code, start=st, ktype=ft.KLType.K_DAY, max_count=5)
            print("kline raw:", r[0], r[1] if r[0] != ft.RET_OK else r[1].tail(2))
            print("tip: if it says no quote right, open the moomoo app > Market > Malaysia and check 'MY market' quote access")
        finally:
            c.close()
