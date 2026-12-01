#!/usr/bin/env python3
"""
MooMoo Bridge — READ-ONLY account sync.

Pulls your real MooMoo positions and account balance so the dashboard and
trade journal can show/verify what you actually hold, instead of relying on
manually-typed entries.

*** THIS MODULE NEVER PLACES, MODIFIES, OR CANCELS ORDERS. ***
It intentionally does not import or wrap `place_order`, `modify_order`,
`cancel_order`, or `unlock_trade` for live trading. If you're looking for
auto-execution, it isn't here on purpose — see CLAUDE.md / README for why.

Requires:
  1. moomoo OpenD gateway running locally (download from moomoo.com/OpenAPI
     or your MooMoo app's help center — NOT auto-downloaded by this script).
     Log into OpenD with your MooMoo credentials; leave it running.
  2. `pip install moomoo-api`
  3. .env: MOOMOO_HOST (default 127.0.0.1), MOOMOO_PORT (default 11111),
     MOOMOO_TRD_ENV (SIMULATE or REAL, default SIMULATE),
     MOOMOO_MARKET (US or HK, default US)

If OpenD isn't running or the SDK isn't installed, every function here
degrades gracefully and returns None / empty data — it never raises up into
run.py or dashboard.py, so the rest of ATLAS keeps working without it.

Public API:
    moomoo_available() -> bool
    get_account_summary() -> dict | None
    get_positions() -> list[dict]
    format_positions_block(positions: list[dict]) -> str

CLI test:
    python moomoo_bridge.py
"""
from __future__ import annotations

import logging
import os
from pathlib import Path

ROOT = Path(__file__).parent

# The moomoo SDK prints every connect/disconnect to the console via its own
# 'FTConsoleLog' logger, spamming "_init_connect_sync"/"on_disconnect" lines
# around each read. Turn the console handler off using the SDK's own API —
# file logging still keeps a record, and real errors surface through our
# return values (None / []). Set MOOMOO_VERBOSE=1 in .env to keep the chatter.
def _quiet_moomoo_logs() -> None:
    if os.environ.get("MOOMOO_VERBOSE", "").strip() in ("1", "true", "True"):
        return
    try:
        from moomoo.common.ft_logger import logger as _ftlog
        _ftlog.enable_console_log(False)
    except Exception:
        # Fallback if the SDK's internals change: mute the logger by name.
        for _n in ("FTConsoleLog", "FTFileLog"):
            _lg = logging.getLogger(_n)
            _lg.setLevel(logging.CRITICAL)
            _lg.propagate = False

# Load .env (same tiny parser used elsewhere in this project)
env_file = ROOT / ".env"
if env_file.exists():
    for line in env_file.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, _, v = line.partition("=")
            os.environ.setdefault(k.strip(), v.strip())

HOST = os.environ.get("MOOMOO_HOST", "127.0.0.1")
PORT = int(os.environ.get("MOOMOO_PORT", "11111"))
TRD_ENV_NAME = os.environ.get("MOOMOO_TRD_ENV", "SIMULATE").upper()  # SIMULATE or REAL
MARKET_NAME = os.environ.get("MOOMOO_MARKET", "US").upper()
# IMPORTANT: the SDK's accinfo_query() defaults to currency=Currency.HKD, so
# balances come back converted to Hong Kong dollars unless you say otherwise.
# Default to the currency matching your market so the dashboard doesn't show
# HKD figures labelled with a "$". Override with MOOMOO_CURRENCY in .env.
_DEFAULT_CCY = {"US": "USD", "HK": "HKD", "MY": "MYR", "SG": "SGD",
                "JP": "JPY", "CN": "CNH", "AU": "AUD", "CA": "CAD"}
CURRENCY_NAME = os.environ.get(
    "MOOMOO_CURRENCY", _DEFAULT_CCY.get(MARKET_NAME, "USD")).upper()

try:
    import moomoo as ft  # type: ignore
    MOOMOO_SDK_AVAILABLE = True
    _quiet_moomoo_logs()
except ImportError:
    ft = None
    MOOMOO_SDK_AVAILABLE = False


def _port_open(timeout: float = 1.5) -> bool:
    """Cheap TCP probe before we hand off to the SDK. Without this, creating
    an OpenSecTradeContext against a closed OpenD blocks for a long time
    (it retries internally), which would hang the whole morning scan."""
    import socket
    try:
        with socket.create_connection((HOST, PORT), timeout=timeout):
            return True
    except Exception:
        return False


# --- shared connection ------------------------------------------------------
# Every function below used to open a brand-new OpenSecTradeContext (a fresh
# TCP+protocol handshake to OpenD) and close it again on every single call.
# A single dashboard page load fires 3 of these back to back
# (moomoo_available -> get_account_summary -> get_positions), on top of the
# 30s portfolio poll and the 15min level-watcher — rapidly opening/closing
# sockets like that is a known way to trigger exactly the kind of transient
# 'disconnected'/'network interruption'/'timeout' errors OpenD was throwing.
# One shared, reused connection (recreated only after it actually fails)
# fixes that connection churn instead of just logging around it.
import threading

# RLock (not Lock): callers now hold this lock across an entire
# call+retry+invalidate sequence, and _invalidate_ctx/_get_ctx also acquire
# it internally — a plain Lock would deadlock the moment the same thread
# re-entered it (e.g. moomoo_available holding the lock while calling
# _get_ctx(), which locks again). RLock allows that safely while still
# blocking OTHER threads out for the whole sequence, which is the actual
# fix: previously _ctx_lock only protected creating/dropping the connection,
# not the query itself, so the 30s dashboard poll, the always-on paper_watcher
# conviction-refresh thread, and position_watcher could all hit the same
# OpenD socket at once — the moomoo SDK isn't safe for concurrent requests on
# one connection, so that produced crossed/wrong responses (e.g. wrong total
# assets), slowness (collisions triggering the 1s retry sleep repeatedly),
# and eventual connection death.
_ctx_lock = threading.RLock()
_ctx = None

# --- short-lived cache -------------------------------------------------
# Added after a real session showed EVERY accinfo_query/position_list_query
# call failing for an extended stretch (NN_ProtoRet_ByDisConnOrCacnel then
# NN_ProtoRet_TimeOut, first try AND retry) — almost always because OpenD's
# "Real Trading" unlock had quietly expired, not a one-off network blip.
# Two effects without this cache: (1) every failing call still pays the 1s
# retry sleep, so the dashboard poll (30s), paper_watcher (5min) and
# position_watcher (15min) all pile up behind the same lock and everything
# feels slow/dead at once; (2) the moment ANY single call fails, the UI
# flashes to "0 positions / — assets" even though nothing about your actual
# account changed. Caching the last GOOD response for a short window means
# a bad patch from OpenD degrades to "slightly stale, correct number"
# instead of "wrong/zero number", and callers stop re-hammering an already
# struggling connection every few seconds.
# Raised from 20s to 3 minutes 2026-09-10 — paired with the circuit breaker
# below: during a real, extended OpenD outage (not just one bad call), this
# keeps showing your last known real numbers marked "stale" instead of
# flickering back to em-dashes every ~20 seconds while the breaker cycles.
_CACHE_TTL = float(os.environ.get("MOOMOO_CACHE_TTL", "180"))
_summary_cache: dict | None = None
_summary_cache_at = 0.0
_positions_cache: list | None = None
_positions_cache_at = 0.0

# --- circuit breaker -----------------------------------------------------
# Added 2026-09-10 after a real session showed EVERY SINGLE accinfo_query/
# position_list_query call failing continuously for an extended stretch —
# not an occasional hiccup, OpenD genuinely stuck. Without this, every one
# of those calls still paid the FULL cost of a failed first try + the 1s
# retry sleep + a failed retry before giving up — and with the dashboard
# polling every 30s, paper_watcher every 5min, and other panels calling in
# too, that 1-2+ seconds per call was compounding into exactly the
# "slow, then lags off entirely" pattern reported. A circuit breaker means:
# after a few consecutive failures, stop actually calling OpenD (and stop
# paying the retry sleep) for a cooldown window — return instantly from
# cache/empty instead — then test with a single real call once the cooldown
# passes, rather than hammering a connection that's already proven broken.
_CIRCUIT_FAIL_THRESHOLD = int(os.environ.get("MOOMOO_CIRCUIT_THRESHOLD", "3"))
_CIRCUIT_COOLDOWN_S = float(os.environ.get("MOOMOO_CIRCUIT_COOLDOWN", "30"))
_consecutive_failures = 0
_circuit_opened_at = 0.0


def _circuit_open() -> bool:
    """True if we should skip calling OpenD entirely right now."""
    import time as _time
    if _consecutive_failures < _CIRCUIT_FAIL_THRESHOLD:
        return False
    return (_time.time() - _circuit_opened_at) < _CIRCUIT_COOLDOWN_S


def _record_failure() -> None:
    global _consecutive_failures, _circuit_opened_at
    import time as _time
    _consecutive_failures += 1
    if _consecutive_failures == _CIRCUIT_FAIL_THRESHOLD:
        _circuit_opened_at = _time.time()
        print(f"[moomoo_bridge] {_CIRCUIT_FAIL_THRESHOLD} failures in a row — "
             f"circuit open for {_CIRCUIT_COOLDOWN_S:.0f}s, skipping real calls "
             f"(serving cache/empty instantly) instead of hammering a broken connection.")


def _record_success() -> None:
    global _consecutive_failures
    if _consecutive_failures >= _CIRCUIT_FAIL_THRESHOLD:
        print("[moomoo_bridge] circuit closed — OpenD answered again.")
    _consecutive_failures = 0


def _get_ctx():
    """Returns the shared OpenSecTradeContext, creating it if needed. Not
    reconnected on every call — only when a query actually fails (see
    _invalidate_ctx below), so a healthy connection stays open and reused."""
    global _ctx
    with _ctx_lock:
        if _ctx is None:
            # REVERTED 2026-09-10: briefly switched this to an unfiltered
            # (TrdMarket.NONE) connection on the theory that filtering to
            # "US" might be excluding a non-US account. That theory turned
            # out to be wrong — this account already spans SIX markets
            # (HK/US/SG/MY/MYFUND/USFUND) on one login, and the LAST known-
            # working read (real balance + 8 real positions, earlier this
            # same troubleshooting session) happened on the ORIGINAL
            # US-filtered connection, before the unfiltered change. Removing
            # the filter most likely made things WORSE for a 6-market
            # account, not better — leaving OpenD without a clear signal of
            # which of the six to answer accinfo_query/position_list_query
            # for, which fits the silent-hang symptom better than a genuine
            # backend permission block (moomoo support confirmed the account
            # itself has no issue on their end). Back to filtering explicitly
            # to MOOMOO_MARKET (still "US" by default); _find_account's
            # explicit acc_id on every query stays as a harmless extra
            # safeguard, not the primary fix.
            _ctx = ft.OpenSecTradeContext(
                filter_trdmarket=getattr(ft.TrdMarket, MARKET_NAME, ft.TrdMarket.US),
                host=HOST, port=PORT,
            )
        return _ctx


def _invalidate_ctx() -> None:
    """Closes and drops the shared context so the next call reconnects fresh
    — called after a query fails, since a connection-level error (disconnect/
    timeout) means the existing socket is no longer trustworthy, but a brand
    new context on the very next call is exactly what let it recover before
    (just wastefully, on every single call instead of only when needed)."""
    global _ctx, _account_cache
    with _ctx_lock:
        if _ctx is not None:
            try:
                _ctx.close()
            except Exception:
                pass
            _ctx = None
        _account_cache = None  # re-detect on the next call — a fresh connection deserves a fresh lookup


def close() -> None:
    """Explicit shutdown — call on process exit if you want a clean
    disconnect. Not required (OpenD tolerates the process just dying), but
    tidy for anything that wants to shut down gracefully."""
    _invalidate_ctx()


def moomoo_available() -> bool:
    """Quick check: is the SDK installed AND OpenD reachable? Never raises."""
    if not MOOMOO_SDK_AVAILABLE or not _port_open():
        return False
    try:
        with _ctx_lock:
            ctx = _get_ctx()
            ret, accs = ctx.get_acc_list()
        if ret != ft.RET_OK:
            print(f"[moomoo_bridge] get_acc_list failed: {accs!r}")
            _invalidate_ctx()
            return False
        # get_acc_list() only proves OpenD is reachable and logged into SOME
        # account — it doesn't confirm there's a REAL-environment account
        # with actual data, which is why "MooMoo Live" can show while
        # accinfo_query/position_list_query still come back empty (see their
        # own logging above for the real reason in that case).
        return True
    except Exception as e:
        print(f"[moomoo_bridge] moomoo_available raised: {e!r}")
        _invalidate_ctx()
        return False


def _trd_env():
    return ft.TrdEnv.REAL if TRD_ENV_NAME == "REAL" else ft.TrdEnv.SIMULATE


# --- account auto-detection ------------------------------------------------
# Added 2026-09-10 after a real session traced accinfo_query/position_list_
# query hanging (never erroring, never answering) down to a market
# mismatch: MOOMOO_MARKET was hardcoded to "US" in .env, but the actual
# account's trading-unlock banner in OpenD read "Moomoo MY account" — a
# Malaysia-domiciled account, not a US one. get_acc_list() succeeded
# regardless (it just lists whatever accounts exist under the login), but
# querying balance/positions through an OpenSecTradeContext filtered for
# "US" never matched the real account, so OpenD silently never responded
# instead of erroring — exactly the "MooMoo live but portfolio never loads"
# symptom. Fix: stop trusting .env's guess and instead read get_acc_list()'s
# own answer for which account actually exists, then pass that account's
# acc_id explicitly to every query below — acc_id disambiguates the account
# directly, so it no longer matters whether the OpenSecTradeContext's own
# market filter happens to match.
_account_cache: dict | None = None


def _find_account():
    """Returns {'acc_id':..., 'trd_env':..., 'trd_market':...} for the
    account matching TRD_ENV_NAME, or None if it can't be determined.
    Cached after the first successful lookup — re-fetched if the context
    gets invalidated (see _invalidate_ctx)."""
    global _account_cache
    if _account_cache is not None:
        return _account_cache
    try:
        ctx = _get_ctx()
        ret, accs = ctx.get_acc_list()
        if ret != ft.RET_OK or accs is None or (hasattr(accs, "empty") and accs.empty):
            return None
        want_env = _trd_env()
        candidates = accs[accs["trd_env"] == want_env] if "trd_env" in accs.columns else accs
        if candidates.empty:
            candidates = accs  # fall back to whatever exists rather than finding nothing
        row = candidates.iloc[0]
        found = {
            "acc_id": int(row.get("acc_id")),
            "trd_env": str(row.get("trd_env", "")),
            "trd_market": str(row.get("trdmarket_auth", row.get("trd_market", ""))),
        }
        print(f"[moomoo_bridge] auto-detected account: acc_id={found['acc_id']} "
             f"trd_env={found['trd_env']} trd_market={found['trd_market']} "
             f"(your .env MOOMOO_MARKET is set to {MARKET_NAME!r} — using the REAL "
             f"account's own id now instead of assuming that market filter is correct)")
        _account_cache = found
        return found
    except Exception as e:
        print(f"[moomoo_bridge] _find_account failed: {e!r}")
        return None


def _query_with_retry(fn_name: str, call):
    """Runs `call()` (a zero-arg closure returning (ret, df)), retrying ONCE
    with a fresh connection on failure. Added 2026-09-09 after a real
    session hit `NN_ProtoRet_TimeOut` on position_list_query despite OpenD
    being connected, logged in, AND Real Trading unlocked — a known flaky-
    first-request pattern in the moomoo SDK/OpenD, not an auth or account
    problem. A query can time out once (e.g. after OpenD's connection has
    been idle a while) and then succeed immediately on retry with a fresh
    context. Deliberately just ONE retry, not a loop — a second real
    failure is worth surfacing and logging, not silently hiding behind
    infinite retries that would mask an actual persistent problem."""
    import time as _time
    if _circuit_open():
        # Skip OpenD entirely — it's failed _CIRCUIT_FAIL_THRESHOLD times in
        # a row already, no point paying another failed-call + 1s-sleep
        # penalty on top of an already-broken connection. Caller (get_
        # account_summary/get_positions) handles this exactly like any other
        # failure: falls back to cache if fresh enough, else None/[].
        return -1, "circuit_open — OpenD has failed repeatedly, skipping real calls for a cooldown"
    with _ctx_lock:
        ret, df = call()
        if ret != ft.RET_OK:
            print(f"[moomoo_bridge] {fn_name} failed on first try (trd_env={TRD_ENV_NAME}, "
                  f"market={MARKET_NAME}): {df!r} — retrying once with a fresh connection")
            _invalidate_ctx()
            _time.sleep(1.0)
            ret, df = call()
    if ret == ft.RET_OK:
        _record_success()
    else:
        _record_failure()
    return ret, df


def get_account_summary() -> dict | None:
    """Read-only account balance/buying-power snapshot. Returns None if
    OpenD/SDK unavailable — callers should treat that as 'not connected',
    not an error. Falls back to the last good reading (marked "stale") for
    up to MOOMOO_CACHE_TTL seconds if OpenD is actively failing, instead of
    flipping the dashboard to zero every time one query hiccups."""
    global _summary_cache, _summary_cache_at
    import time as _time
    if not MOOMOO_SDK_AVAILABLE or not _port_open():
        return None
    try:
        acc = _find_account()
        ret, df = _query_with_retry(
            "accinfo_query",
            lambda: _get_ctx().accinfo_query(
                trd_env=_trd_env(),
                currency=getattr(ft.Currency, CURRENCY_NAME, ft.Currency.USD),
                **({"acc_id": acc["acc_id"]} if acc else {}),
            ),
        )
        # On failure the SDK returns the error message as a STRING in place
        # of the dataframe (not None) — checking ret first, before touching
        # df at all, is required: `df.empty` on a string raises
        # AttributeError, which the outer except then silently swallows to
        # None with zero visibility into what OpenD actually said.
        if ret != ft.RET_OK:
            print(f"[moomoo_bridge] accinfo_query failed twice (trd_env={TRD_ENV_NAME}, "
                  f"market={MARKET_NAME}): {df!r}")
            _invalidate_ctx()
            if _summary_cache is not None and (_time.time() - _summary_cache_at) < _CACHE_TTL:
                return {**_summary_cache, "stale": True}
            return None
        if df is None or df.empty:
            print(f"[moomoo_bridge] accinfo_query returned no rows for trd_env={TRD_ENV_NAME} — "
                  f"OpenD may be logged into a different account/environment than expected")
            return None
        row = df.iloc[0]
        result = {
            "cash": float(row.get("cash", 0) or 0),
            "market_val": float(row.get("market_val", 0) or 0),
            "total_assets": float(row.get("total_assets", 0) or 0),
            "power": float(row.get("power", 0) or 0),  # buying power
            "currency": CURRENCY_NAME,
            "trd_env": TRD_ENV_NAME,
        }
        _summary_cache, _summary_cache_at = result, _time.time()
        return result
    except Exception as e:
        print(f"[moomoo_bridge] get_account_summary raised: {e!r}")
        _invalidate_ctx()
        if _summary_cache is not None and (_time.time() - _summary_cache_at) < _CACHE_TTL:
            return {**_summary_cache, "stale": True}
        return None


def _get_positions_raw() -> list[dict]:
    """Read-only current holdings with live P&L, straight from MooMoo.
    Returns [] if OpenD/SDK unavailable or you hold nothing — never raises.
    Falls back to the last good reading for up to MOOMOO_CACHE_TTL seconds
    if OpenD is actively failing (see get_account_summary for why)."""
    global _positions_cache, _positions_cache_at
    import time as _time
    if not MOOMOO_SDK_AVAILABLE or not _port_open():
        return []
    try:
        acc = _find_account()
        ret, df = _query_with_retry(
            "position_list_query",
            lambda: _get_ctx().position_list_query(
                trd_env=_trd_env(),
                **({"acc_id": acc["acc_id"]} if acc else {}),
            ),
        )
        # Same failure shape as accinfo_query above — check ret BEFORE
        # touching df, since on failure df is the error string, not None.
        if ret != ft.RET_OK:
            print(f"[moomoo_bridge] position_list_query failed twice (trd_env={TRD_ENV_NAME}, "
                  f"market={MARKET_NAME}): {df!r}")
            _invalidate_ctx()
            if _positions_cache is not None and (_time.time() - _positions_cache_at) < _CACHE_TTL:
                return _positions_cache
            return []
        if df is None or df.empty:
            print(f"[moomoo_bridge] position_list_query returned no rows for trd_env={TRD_ENV_NAME} — "
                  f"either you genuinely hold nothing, or OpenD is on a different account/environment")
            return []
        out = []
        for _, row in df.iterrows():
            _code = str(row.get("code", ""))
            _mkt = _code.split(".")[0].upper() if "." in _code else ""
            tk = _code.split(".")[-1]
            if _mkt == "MY":
                tk = f"{tk}.KL"        # Bursa tickers carry .KL everywhere else in XANTHUM
            elif _mkt == "HK" and tk.isdigit():
                tk = f"{int(tk):04d}.HK"   # Moomoo HK.00700 → Yahoo-style 0700.HK
            try:
                import openbb_bridge
                name = openbb_bridge.company_name(tk)
            except Exception:
                name = tk
            out.append({
                "ticker": tk,
                "name": name,
                "qty": float(row.get("qty", 0) or 0),
                "cost_price": float(row.get("cost_price", 0) or 0),
                "current_price": float(row.get("nominal_price", row.get("cur_price", 0)) or 0),
                "market_val": float(row.get("market_val", 0) or 0),
                "pnl_dollar": float(row.get("pl_val", 0) or 0),
                "pnl_pct": float(row.get("pl_ratio", 0) or 0),
                "direction": "LONG" if float(row.get("qty", 0) or 0) >= 0 else "SHORT",
                "market": _mkt,
            })
        _positions_cache, _positions_cache_at = out, _time.time()
        return out
    except Exception as e:
        print(f"[moomoo_bridge] get_positions raised: {e!r}")
        _invalidate_ctx()
        if _positions_cache is not None and (_time.time() - _positions_cache_at) < _CACHE_TTL:
            return _positions_cache
        return []


def get_positions() -> list[dict]:
    """Holdings for THIS terminal only: the Malaysia terminal sees Bursa (MY) positions, the US terminal
    everything except Bursa. One MooMoo account holds both; each terminal must show just its own. Read-only.
    2026-10-13: + holdings typed in by hand (manual_holdings.py) for this market, same shape, source="manual";
    a ticker Moomoo already holds is not added twice. Every lane that watches holdings reads this function."""
    import os
    rows = _get_positions_raw()
    mk = os.environ.get("XANTHUM_MARKET", "US") or "US"
    if mk == "MY":
        out = [p for p in rows if p.get("market") == "MY"]
    elif mk == "HK":
        out = [p for p in rows if p.get("market") == "HK"]
    else:   # US terminal: everything that isn't Bursa or Hong Kong (each has its own terminal now)
        out = [p for p in rows if p.get("market") not in ("MY", "HK")]
    try:
        import manual_holdings
        have = {str(p.get("ticker", "")).upper() for p in out}
        out += [m for m in manual_holdings.positions(mk) if m["ticker"].upper() not in have]
    except Exception as e:
        print(f"[moomoo_bridge] manual holdings skipped: {e!r}")
    return out


def format_positions_block(positions: list[dict] | None = None) -> str:
    """Plain-text block for terminal/journal display."""
    positions = positions if positions is not None else get_positions()
    if not positions:
        return "MOOMOO POSITIONS\n  (not connected — OpenD not running, or no open positions)"
    lines = ["MOOMOO POSITIONS (read-only, live from your account)"]
    for p in positions:
        sign = "+" if p["pnl_dollar"] >= 0 else ""
        lines.append(
            f"  {p['ticker']:<6} {p['direction']:<5} qty {p['qty']:g}  "
            f"cost ${p['cost_price']:.2f}  now ${p['current_price']:.2f}  "
            f"P&L {sign}${p['pnl_dollar']:,.2f} ({sign}{p['pnl_pct']:.1f}%)"
        )
    return "\n".join(lines)


if __name__ == "__main__":
    if not MOOMOO_SDK_AVAILABLE:
        print("moomoo-api not installed. Run: pip install moomoo-api")
    elif not moomoo_available():
        print("moomoo-api installed, but OpenD isn't reachable at "
              f"{HOST}:{PORT}. Start moomoo OpenD and log in, then retry.")
    else:
        print(f"Connected to OpenD ({TRD_ENV_NAME} / {MARKET_NAME}).\n")
        summary = get_account_summary()
        if summary:
            c = summary["currency"]
            print(f"Cash: {summary['cash']:,.2f} {c}   "
                  f"Market value: {summary['market_val']:,.2f} {c}   "
                  f"Total assets: {summary['total_assets']:,.2f} {c}   "
                  f"Buying power: {summary['power']:,.2f} {c}\n")
        print(format_positions_block())
