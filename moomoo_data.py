#!/usr/bin/env python3
"""
moomoo_data.py — EVERYTHING OpenD will give us, READ-ONLY (2026-10-07).

Owner: "whatever source you can get from moomoo through OpenD, get it."
OpenQuoteContext (market data only — same safe surface as moomoo_quotes.py) exposes far more than quotes: US pre/after/
overnight rankings, intraday top movers, hot list, insider trades, institution holding changes, short interest, daily short
volume, analyst consensus + rating changes, earnings + economic calendars, FedWatch odds, option chains / option rank /
unusual derivative + technical + financial moves, capital flow & distribution, order book, ticks, broker queue, news search,
plates (sectors) and their members.

SAFETY: only the quote context is used. call() runs ONLY a whitelist of getters (get_* / request_history_*). Anything that
writes (modify_user_security, set_price_reminder, set_option_event_alert …) is refused by name. No trade context here;
moomoo_bridge.py stays the only account reader and has no order code. Fail-soft: every function returns None / [] on any
problem (OpenD down, no quote right for that market, wrong args) and never raises.

    python3 moomoo_data.py probe        # tries ~40 endpoints, prints WORKS / NO RIGHT / ERROR, saves moomoo_probe.json
    python3 moomoo_data.py pre          # US pre-market movers
    python3 moomoo_data.py insider NVDA # insider trades
Probe first: it tells us which of these your account (US/MY quote rights, OpenD version) can actually use.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timedelta
from pathlib import Path

import moomoo_quotes as mq

ROOT = Path(__file__).parent
PROBE = ROOT / "moomoo_probe.json"
_BLOCK = ("modify_", "set_", "place_", "cancel_", "unlock", "place_order")        # never, by name (belt and braces:
_ALLOW_ODD: set[str] = set()                                                      # only get_* / request_history_* run at all)


def _ft():
    return mq.ft


def _ok() -> bool:
    return bool(mq.MOOMOO_SDK_AVAILABLE and mq._port_open())


def call(method: str, *args, **kw):
    """Run one whitelisted read-only OpenQuoteContext getter. Returns (data, err). data is a DataFrame / list / dict /
    None; err is None on success else a short string. Never raises."""
    if not (method.startswith("get_") or method.startswith("request_history")):
        return None, f"{method}: not a read-only getter — refused"
    if any(b in method for b in _BLOCK) and method not in _ALLOW_ODD:
        return None, f"{method}: blocked (could change account/orders) — refused"
    if not _ok():
        return None, "OpenD not reachable / moomoo SDK missing"
    try:
        with mq._ctx_lock:
            ctx = mq._get_qctx()
            fn = getattr(ctx, method, None)
            if fn is None:
                return None, f"{method}: not in this SDK version"
            res = fn(*args, **kw)
        if not isinstance(res, tuple):
            return res, None
        if res[0] != _ft().RET_OK:
            msg = str(res[1])[:200]
            if "connect" in msg.lower() or "socket" in msg.lower():
                mq._invalidate_qctx()
            return None, msg
        return res[1], None
    except Exception as e:
        mq._invalidate_qctx()
        return None, f"{type(e).__name__}: {str(e)[:160]}"


def rows(df, n: int = 50) -> list[dict]:
    """DataFrame → list of plain dicts (NaN dropped, capped)."""
    try:
        if df is None:
            return []
        if isinstance(df, tuple):                       # some endpoints reply (data, next_page_key/total)
            df = next((x for x in df if hasattr(x, "to_dict") or isinstance(x, (list, dict))), None)
            if df is None:
                return []
        if isinstance(df, dict):                        # rank / consensus endpoints return a dict wrapping the list
            return [df] if not any(isinstance(v, list) for v in df.values()) else \
                   [r for v in df.values() if isinstance(v, list) for r in v][:n]
        if hasattr(df, "to_dict"):
            out = df.head(n).to_dict("records")
            return [{k: v for k, v in r.items() if v == v} for r in out]
        return list(df)[:n]
    except Exception:
        return []


def _code(t: str) -> str | None:
    return mq._moomoo_code(t)


# ── typed helpers (all fail-soft, return list[dict]) ────────────────────────────────────────────────────────────
def snapshot_many(tickers: list[str]) -> list[dict]:
    """Batch live snapshot (up to ~400 codes): price, volume, turnover, market cap, PE, 52w hi/lo, pre/after-hours price."""
    codes = [c for c in (_code(t) for t in tickers) if c]
    out: list[dict] = []
    for i in range(0, len(codes), 300):
        d, _ = call("get_market_snapshot", codes[i:i + 300])
        out += rows(d, 300)
    return out


def us_pre_market(count: int = 30, sort_dir=None) -> list[dict]:
    d, _ = call("get_us_pre_market_rank", *(([sort_dir] if sort_dir is not None else [])), count=count)
    return rows(d, count)


def us_after_hours(count: int = 30) -> list[dict]:
    d, _ = call("get_us_after_hours_rank", count=count)
    return rows(d, count)


def us_overnight(count: int = 30) -> list[dict]:
    d, _ = call("get_us_overnight_rank", count=count)
    return rows(d, count)


def top_movers(market: str = "US", count: int = 40) -> list[dict]:
    d, _ = call("get_top_movers_rank", getattr(_ft().Market, market, market), count=count)
    return rows(d, count)


def hot_list(market: str = "US", count: int = 30) -> list[dict]:
    d, _ = call("get_hot_list", getattr(_ft().Market, market, market), count=count)
    return rows(d, count)


def insider_trades(ticker: str, num: int = 30) -> list[dict]:
    c = _code(ticker)
    d, _ = call("get_insider_trade_list", c, num=num) if c else (None, None)
    return rows(d, num)


def short_interest(ticker: str, num: int = 12) -> list[dict]:
    c = _code(ticker)
    d, _ = call("get_short_interest", c, num=num) if c else (None, None)
    return rows(d, num)


def daily_short_volume(ticker: str, num: int = 20) -> list[dict]:
    c = _code(ticker)
    d, _ = call("get_daily_short_volume", c, num=num) if c else (None, None)
    return rows(d, num)


def analyst_consensus(ticker: str) -> list[dict]:
    c = _code(ticker)
    d, _ = call("get_research_analyst_consensus", c) if c else (None, None)
    return rows(d, 10)


def rating_changes(market: str = "US", count: int = 40) -> list[dict]:
    d, _ = call("get_rating_change", getattr(_ft().Market, market, market), count=count)
    return rows(d, count)


def earnings_calendar(days: int = 6, market: str = "US") -> list[dict]:
    days = min(days, 6)                                  # OpenD: "Date range must not exceed 7 days" (7 inclusive-days fails)
    a = datetime.now().strftime("%Y-%m-%d")
    b = (datetime.now() + timedelta(days=days)).strftime("%Y-%m-%d")
    d, _ = call("get_earnings_calendar", getattr(_ft().Market, market, market), begin_date=a, end_date=b)
    return rows(d, 300)


def economic_calendar(days: int = 7) -> list[dict]:
    a = datetime.now().strftime("%Y-%m-%d")
    b = (datetime.now() + timedelta(days=days)).strftime("%Y-%m-%d")
    d, _ = call("get_economic_calendar", a, b)
    return rows(d, 200)


def fed_watch() -> list[dict]:
    d, _ = call("get_fed_watch_target_rate")
    return rows(d, 20)


def option_unusual(ticker: str) -> list[dict]:
    c = _code(ticker)
    d, _ = call("get_derivative_unusual", c) if c else (None, None)
    return rows(d, 30)


def technical_unusual(ticker: str) -> list[dict]:
    c = _code(ticker)
    d, _ = call("get_technical_unusual", c) if c else (None, None)
    return rows(d, 30)


def financial_unusual(ticker: str) -> list[dict]:
    c = _code(ticker)
    d, _ = call("get_financial_unusual", c) if c else (None, None)
    return rows(d, 30)


def capital_flow(ticker: str) -> list[dict]:
    c = _code(ticker)
    d, _ = call("get_capital_flow", c) if c else (None, None)
    return rows(d, 60)


def capital_distribution(ticker: str) -> list[dict]:
    c = _code(ticker)
    d, _ = call("get_capital_distribution", c) if c else (None, None)
    return rows(d, 5)


def institution_changes(market: str = "US", count: int = 40) -> list[dict]:
    d, _ = call("get_institution_holding_change", getattr(_ft().Market, market, market), count=count)
    return rows(d, count)


def news_search(keyword: str, n: int = 20) -> list[dict]:
    d, _ = call("get_search_news", keyword, n)
    return rows(d, n)


def option_expirations(ticker: str) -> list[dict]:
    c = _code(ticker)
    d, _ = call("get_option_expiration_date", c) if c else (None, None)
    return rows(d, 40)


def option_chain(ticker: str, expiry: str | None = None) -> list[dict]:
    c = _code(ticker)
    if not c:
        return []
    if not expiry:
        ex = option_expirations(ticker)
        if not ex:
            return []
        expiry = str(ex[0].get("strike_time") or ex[0].get("expiration_date") or "")[:10]
    d, _ = call("get_option_chain", c, start=expiry, end=expiry)
    return rows(d, 400)


def plates(market: str = "US") -> list[dict]:
    d, _ = call("get_plate_list", getattr(_ft().Market, market, market), _ft().Plate.INDUSTRY)
    return rows(d, 500)


def plate_members(plate_code: str) -> list[dict]:
    d, _ = call("get_plate_stock", plate_code)
    return rows(d, 500)


def live_book(ticker: str, num: int = 10) -> dict:
    """Level-2 style: order book + latest ticks + broker queue (needs a subscription; released right after)."""
    c = _code(ticker)
    if not c or not _ok():
        return {}
    ft = _ft()
    out: dict = {}
    try:
        with mq._ctx_lock:
            ctx = mq._get_qctx()
            ret, _ = ctx.subscribe([c], [ft.SubType.ORDER_BOOK, ft.SubType.TICKER, ft.SubType.QUOTE], subscribe_push=False)
            if ret != ft.RET_OK:
                return {}
            time.sleep(0.4)
            r1 = ctx.get_order_book(c, num=num)
            r2 = ctx.get_rt_ticker(c, num=50)
            ctx.unsubscribe([c], [ft.SubType.ORDER_BOOK, ft.SubType.TICKER, ft.SubType.QUOTE])
        if r1[0] == ft.RET_OK:
            out["book"] = r1[1]
        if r2[0] == ft.RET_OK:
            out["ticks"] = rows(r2[1], 50)
    except Exception:
        mq._invalidate_qctx()
    return out


# ── added 2026-10-11 — helpers for the endpoints the 10.11 probe confirmed WORK (US; MY quotes need the paid MY right) ──
def option_overview(ticker: str) -> dict:
    """IV, IV rank/percentile, 30d HV (+percentile), call/put volume and open interest for one stock."""
    c = _code(ticker)
    d, _ = call("get_option_underlying_overview", [c]) if c else (None, None)
    r = rows(d, 1)
    return r[0] if r else {}


def iv_history(ticker: str) -> list[dict]:
    c = _code(ticker)
    d, _ = call("get_option_underlying_his_volatility", c) if c else (None, None)
    return rows(d, 260)


def put_call_history(market: str = "US_SECURITY", kind: str = "VOLUME") -> list[dict]:
    d, _ = call("get_option_market_statistic", getattr(_ft().OptionMarket, market), getattr(_ft().OptionStatisticDataType, kind))
    return rows(d, 260)


def option_underlying_rank(sort: str = "IV_RANK", count: int = 20) -> list[dict]:
    d, _ = call("get_option_underlying_rank", _ft().OptionMarket.US_SECURITY, getattr(_ft().UnderlyingRankSortType, sort), count=count)
    return rows(d, count)


def zero_dte(count: int = 20) -> list[dict]:
    d, _ = call("get_option_zero_dte_screener", _ft().OptionMarket.US_SECURITY, count=count)
    return rows(d, count)


def earnings_options(count: int = 20) -> list[dict]:
    d, _ = call("get_option_earnings_screener", _ft().OptionMarket.US_SECURITY, count=count)
    return rows(d, count)


def seller_screen(kind: str = "COVERED_CALL") -> list[dict]:
    d, _ = call("get_option_seller_screener", _ft().OptionMarket.US_SECURITY, getattr(_ft().SellerType, kind))
    return rows(d, 100)


def option_events(count: int = 30) -> list[dict]:
    d, _ = call("get_option_event", _ft().OptionMarket.US_SECURITY, count=count)
    return rows(d, count)


def earnings_beats(kind: str = "EPS", count: int = 20) -> list[dict]:
    d, _ = call("get_earnings_beat_rank", _ft().Market.US, getattr(_ft().BeatType, kind), count=count)
    return rows(d, count)


def ark_trades(count: int = 20) -> list[dict]:
    d, _ = call("get_ark_active_transaction", count=count)
    return rows(d, count)


def industry_chains(keyword: str | None = None, count: int = 10) -> list[dict]:
    d, _ = call("get_industrial_chain_list", _ft().Market.US, keyword=keyword, count=count)
    return rows(d, count)


def macro_indicators(region: str = "US") -> list[dict]:
    d, _ = call("get_macro_indicator_list", getattr(_ft().MacroRegion, region))
    return rows(d, 60)


def macro_history(indicator_id, max_count: int = 60) -> list[dict]:
    d, _ = call("get_macro_indicator_history", indicator_id, max_count=max_count)
    return rows(d, max_count)


def statements(ticker: str, num: int = 8) -> list[dict]:
    c = _code(ticker)
    d, _ = call("get_financials_statements", c, num=num) if c else (None, None)
    return rows(d, num)


def revenue_breakdown(ticker: str) -> list[dict]:
    c = _code(ticker)
    d, _ = call("get_financials_revenue_breakdown", c) if c else (None, None)
    return rows(d, 40)


def holder_changes(ticker: str, num: int = 10) -> list[dict]:
    c = _code(ticker)
    d, _ = call("get_shareholders_holding_changes", c, num=num) if c else (None, None)
    return rows(d, num)


def find(keyword: str, n: int = 5) -> list[dict]:
    """Keyword → tickers (market, code, name). Candidate replacement for fragile headline→ticker matching."""
    d, _ = call("get_search_quote", keyword, n)
    return rows(d, n)


# ── probe: which endpoints does THIS account/OpenD actually serve? ─────────────────────────────────────────────
def probe() -> dict:
    if not mq.MOOMOO_SDK_AVAILABLE:
        return {"error": "The moomoo Python package is NOT installed in this venv (OpenD itself is fine). "
                         "Run:  .venv/bin/pip install moomoo-api   then probe again."}
    if not mq._port_open():
        return {"error": f"Can't open {mq.HOST}:{mq.PORT}. OpenD window must show Connected and API Port {mq.PORT}; "
                         f"check MOOMOO_HOST/MOOMOO_PORT in .env."}
    ft = _ft()
    M = ft.Market
    tests = {
        "snapshot US.NVDA": lambda: call("get_market_snapshot", ["US.NVDA"]),
        "snapshot MY.1155": lambda: call("get_market_snapshot", ["MY.1155"]),
        "market_state": lambda: call("get_market_state", ["US.NVDA", "MY.1155"]),
        "history_kline US": lambda: call("request_history_kline", "US.NVDA", start=(datetime.now() - timedelta(days=30)).strftime("%Y-%m-%d"), max_count=5),
        "us_pre_market_rank": lambda: call("get_us_pre_market_rank", count=10),
        "us_after_hours_rank": lambda: call("get_us_after_hours_rank", count=10),
        "us_overnight_rank": lambda: call("get_us_overnight_rank", count=10),
        "top_movers_rank US": lambda: call("get_top_movers_rank", M.US, count=10),
        "hot_list US": lambda: call("get_hot_list", M.US, count=10),
        "period_change_rank": lambda: call("get_period_change_rank", M.US, count=10),
        "insider_trade_list": lambda: call("get_insider_trade_list", "US.NVDA", num=5),
        "short_interest": lambda: call("get_short_interest", "US.NVDA", num=3),
        "daily_short_volume": lambda: call("get_daily_short_volume", "US.NVDA", num=3),
        "analyst_consensus": lambda: call("get_research_analyst_consensus", "US.NVDA"),
        "rating_change": lambda: call("get_rating_change", M.US, count=5),
        "earnings_calendar": lambda: call("get_earnings_calendar", M.US, begin_date=datetime.now().strftime("%Y-%m-%d"), end_date=(datetime.now() + timedelta(days=6)).strftime("%Y-%m-%d")),
        "economic_calendar": lambda: call("get_economic_calendar", datetime.now().strftime("%Y-%m-%d"), (datetime.now() + timedelta(days=7)).strftime("%Y-%m-%d")),
        "fed_watch_target_rate": lambda: call("get_fed_watch_target_rate"),
        "derivative_unusual": lambda: call("get_derivative_unusual", "US.NVDA"),
        "technical_unusual": lambda: call("get_technical_unusual", "US.NVDA"),
        "financial_unusual": lambda: call("get_financial_unusual", "US.NVDA"),
        "capital_flow": lambda: call("get_capital_flow", "US.NVDA"),
        "capital_distribution": lambda: call("get_capital_distribution", "US.NVDA"),
                        "corporate_actions_buybacks HK": lambda: call("get_corporate_actions_buybacks", "HK.00700", num=3),
        "search_news": lambda: call("get_search_news", "NVDA", 5),
        "option_expiration_date": lambda: call("get_option_expiration_date", "US.NVDA"),
                "option_underlying_overview": lambda: call("get_option_underlying_overview", ["US.NVDA"]),
                "plate_list US": lambda: call("get_plate_list", M.US, ft.Plate.INDUSTRY),
        "rise_fall_distribution": lambda: call("get_rise_fall_distribution", market=M.US),
        "ipo_list US": lambda: call("get_ipo_list", M.US),
        "company_profile": lambda: call("get_company_profile", "US.NVDA"),
        "valuation_detail": lambda: call("get_valuation_detail", "US.NVDA"),
        "financials_statements": lambda: call("get_financials_statements", "US.NVDA"),
        "my_snapshot_myr": lambda: call("get_market_snapshot", ["MY.5099"]),
        "user_security_group (your watchlists)": lambda: call("get_user_security_group"),
        # ── added 2026-10-11 (SDK 10.11.7108), arguments taken from the real signatures (moomoo_sigs.txt) ──
        "search_quote": lambda: call("get_search_quote", "NVIDIA", 5),
        "indicator_list": lambda: call("get_indicator_list"),
        "option_volatility": lambda: call("get_option_volatility", "US.NVDA"),
        "option_underlying_his_volatility": lambda: call("get_option_underlying_his_volatility", "US.NVDA"),
        "option_zero_dte_screener": lambda: call("get_option_zero_dte_screener", ft.OptionMarket.US_SECURITY, count=5),
        "option_earnings_screener": lambda: call("get_option_earnings_screener", ft.OptionMarket.US_SECURITY, count=5),
        "option_seller_screener": lambda: call("get_option_seller_screener", ft.OptionMarket.US_SECURITY, ft.SellerType.COVERED_CALL),
        "option_exercise_probability": lambda: call("get_option_exercise_probability", "US.NVDA"),
        "option_rank (fixed args)": lambda: call("get_option_rank", ft.OptionMarket.US_SECURITY, ft.OptionRankType.VOLUME, count=5),
        "option_underlying_rank": lambda: call("get_option_underlying_rank", ft.OptionMarket.US_SECURITY, ft.UnderlyingRankSortType.IV_RANK, count=5),
        "option_market_statistic (fixed)": lambda: call("get_option_market_statistic", ft.OptionMarket.US_SECURITY, ft.OptionStatisticDataType.VOLUME),
        "option_event (unusual options feed)": lambda: call("get_option_event", ft.OptionMarket.US_SECURITY, count=10),
        "industrial_chain_list": lambda: call("get_industrial_chain_list", M.US, count=5),
        "macro_indicator_list US": lambda: call("get_macro_indicator_list", ft.MacroRegion.US),
        "macro_indicator_list MY": lambda: call("get_macro_indicator_list", ft.MacroRegion.MY),
        "institution_list": lambda: call("get_institution_list", M.US, count=5),
        "ark_stock_dynamic": lambda: call("get_ark_stock_dynamic", "US.TSLA"),
        "ark_active_transaction": lambda: call("get_ark_active_transaction", count=5),
        "earnings_beat_rank": lambda: call("get_earnings_beat_rank", M.US, ft.BeatType.EPS, count=5),
        "dividend_calendar": lambda: call("get_dividend_calendar", M.US, datetime.now().strftime("%Y-%m-%d"), count=5),
        "dividend_rank": lambda: call("get_dividend_rank", M.US, ft.DividendRankType.HIGH_YIELD, count=5),
        "financials_revenue_breakdown": lambda: call("get_financials_revenue_breakdown", "US.NVDA"),
        "financials_earnings_price_move": lambda: call("get_financials_earnings_price_move", "US.NVDA"),
        "shareholders_overview": lambda: call("get_shareholders_overview", "US.NVDA"),
        "shareholders_holding_changes": lambda: call("get_shareholders_holding_changes", "US.NVDA", num=5),
        "holding_change_list (big holders)": lambda: call("get_holding_change_list", "US.NVDA", "INSTITUTION"),
        "event_contract_category": lambda: call("get_event_contract_category"),
        "research_rating_summary": lambda: call("get_research_rating_summary", "US.NVDA"),
        "morningstar_report": lambda: call("get_research_morningstar_report", "US.NVDA"),
        "short_selling_rank": lambda: call("get_short_selling_rank", M.US, count=5),
        "company_executives": lambda: call("get_company_executives", "US.NVDA"),
        "corporate_actions_dividends": lambda: call("get_corporate_actions_dividends", "US.AAPL"),
        "heat_map_data": lambda: call("get_heat_map_data", M.US, count=5),
        "top_ten_buy_sell_brokers (HK only?)": lambda: call("get_top_ten_buy_sell_brokers", "HK.00700"),
        "KL company_profile (MY right?)": lambda: call("get_company_profile", "MY.1155"),
    }
    res: dict = {}
    for name, fn in tests.items():
        try:
            d, err = fn()
        except Exception as e:
            d, err = None, f"{type(e).__name__}: {str(e)[:120]}"
        if err:
            low = err.lower()
            status = "NO RIGHT" if any(w in low for w in ("permission", "right", "auth", "no quote", "qualif")) else "ERROR"
            res[name] = {"status": status, "detail": err[:160]}
        else:
            n = len(d) if hasattr(d, "__len__") else 1
            cols = list(d.columns)[:12] if hasattr(d, "columns") else None
            res[name] = {"status": "WORKS" if n else "EMPTY", "rows": n, "columns": cols}
        time.sleep(0.35)                                   # OpenD rate limits (30 req / 30s on many endpoints)
    PROBE.write_text(json.dumps({"at": datetime.now().isoformat(timespec="seconds"), "results": res}, indent=1, default=str))
    return res


if __name__ == "__main__":
    import sys
    cmd = sys.argv[1] if len(sys.argv) > 1 else "probe"
    arg = sys.argv[2] if len(sys.argv) > 2 else "NVDA"
    if cmd == "probe":
        r = probe()
        if "error" in r:
            print(r["error"])
        else:
            w = [k for k, v in r.items() if v["status"] == "WORKS"]
            print(f"\n✅ WORKS ({len(w)}): " + ", ".join(w))
            for k, v in r.items():
                if v["status"] != "WORKS":
                    print(f"  {v['status']:9} {k}: {v.get('detail', 'returned no rows')}")
            print("\nsaved → moomoo_probe.json (send it to me and I'll wire the working ones into the scan/alerts)")
    elif cmd == "sigs":                                  # real argument lists of every read-only getter → moomoo_sigs.txt
        import inspect
        ctx_cls = _ft().OpenQuoteContext
        with open(ROOT / "moomoo_sigs.txt", "w") as f:
            for n in sorted(x for x in dir(ctx_cls) if x.startswith(("get_", "request_history"))):
                try:
                    doc = (inspect.getdoc(getattr(ctx_cls, n)) or "").strip().splitlines()
                    f.write(f"{n}{inspect.signature(getattr(ctx_cls, n))}\n    {doc[0][:160] if doc else ''}\n")
                except Exception as e:
                    f.write(f"{n}  (no signature: {e})\n")
        print("saved → moomoo_sigs.txt  (no OpenD needed for this one)")
    elif cmd == "dump":                                # writes moomoo_raw.txt (flushed per call) so no copy-paste is needed
        import threading
        M = _ft().Market
        jobs = [("get_us_pre_market_rank", (), {"count": 5}), ("get_us_overnight_rank", (), {"count": 5}),
                ("get_top_movers_rank", (M.US,), {"count": 5}), ("get_hot_list", (M.US,), {"count": 5}),
                ("get_period_change_rank", (M.US,), {"count": 5}),
                ("get_derivative_unusual", ("US.NVDA",), {}), ("get_technical_unusual", ("US.NVDA",), {}),
                ("get_financial_unusual", ("US.NVDA",), {}), ("get_research_analyst_consensus", ("US.NVDA",), {}),
                ("get_insider_trade_list", ("US.NVDA",), {"num": 3}), ("get_rating_change", (M.US,), {"count": 3}),
                ("get_earnings_calendar", (M.US,), {"begin_date": datetime.now().strftime("%Y-%m-%d"), "end_date": (datetime.now() + timedelta(days=6)).strftime("%Y-%m-%d")}),
                ("get_fed_watch_target_rate", (), {}),
                ("get_capital_distribution", ("US.NVDA",), {}), ("get_option_underlying_overview", (["US.NVDA"],), {})]
        with open(ROOT / "moomoo_raw.txt", "w") as f:
            for m, a, k in jobs:
                box: list = []
                t = threading.Thread(target=lambda: box.append(call(m, *a, **k)), daemon=True)
                t.start(); t.join(20)
                f.write(f"\n=== {m} {a} {k}\n")
                if not box:
                    f.write("TIMEOUT 20s (call hung)\n")
                else:
                    d, err = box[0]
                    parts = d if isinstance(d, tuple) else (d,)
                    f.write(f"ERR: {err}\n" if err else "".join(
                        f"[part {i}] {type(p).__name__}\n" + (p.head(4).to_string()[:1800] if hasattr(p, "head") else str(p)[:1800]) + "\n"
                        for i, p in enumerate(parts)))
                f.flush()
        print("done → moomoo_raw.txt")
        import os
        os._exit(0)                                      # OpenD socket threads would otherwise keep the process alive
    elif cmd == "raw":                                 # python moomoo_data.py raw <method> [US.NVDA]  → exact reply shape
        m = arg if len(sys.argv) > 2 else "get_us_pre_market_rank"
        a = [sys.argv[3]] if len(sys.argv) > 3 else []
        d, err = call(m, *a)
        if err:
            print("ERR:", err)
        else:
            parts = d if isinstance(d, tuple) else (d,)
            for i, p in enumerate(parts):
                print(f"[part {i}] {type(p).__name__}")
                print(p.head(5).to_string()[:1500] if hasattr(p, "head") else str(p)[:1500])
    else:
        fn = {"pre": us_pre_market, "after": us_after_hours, "overnight": us_overnight, "movers": top_movers,
              "hot": hot_list, "ratings": rating_changes, "earnings": earnings_calendar, "econ": economic_calendar,
              "fed": fed_watch}.get(cmd)
        if fn:
            print(json.dumps(fn(), indent=1, default=str)[:4000])
        else:
            fn = {"insider": insider_trades, "short": short_interest, "analyst": analyst_consensus,
                  "unusual": option_unusual, "flow": capital_flow, "news": news_search}.get(cmd)
            print(json.dumps(fn(arg), indent=1, default=str)[:4000] if fn else f"unknown command {cmd}")
