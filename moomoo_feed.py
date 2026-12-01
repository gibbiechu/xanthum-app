"""
moomoo_feed.py — Moomoo/OpenD data wired into XANTHUM's lanes (2026-10-07). READ-ONLY, fail-soft, quote context only.

Built from the real probe output (moomoo_probe.json / moomoo_raw.txt), US quote right LV3:
  movers()   Moomoo intraday top-movers (live, not Yahoo's delayed screener) → live_movers.py merges these in
  premarket()  US pre-market leaders with real size (filters out the OTC/penny/test-symbol noise in the raw rank)
  facts(tk)  one-glance Moomoo facts for a catalyst alert: analyst consensus vs price, recent insider trades,
             short interest, last-7-days unusual option flow (net bullish/bearish $), capital flow (big money in/out)
Every call has a hard timeout; any failure returns [] / {} and never blocks an alert.
"""
from __future__ import annotations

import re
import threading

import moomoo_data as md

_BAD_NAME = ("UNSP", " ADR", "GDR", "SPON", " ORD", "EACH REP", "TEST")


def _timed(fn, *a, timeout: float = 8.0, default=None, **k):
    box: list = []
    t = threading.Thread(target=lambda: box.append(fn(*a, **k)), daemon=True)
    t.start()
    t.join(timeout)
    return box[0] if box else default


def _clean(name: str) -> bool:
    n = (name or "").upper()
    return not any(b in n for b in _BAD_NAME)


def movers(min_pct: float = 5.0, min_cap_b: float = 1.0, min_volx: float = 1.5, count: int = 60) -> list[dict]:
    """Same shape as miss_audit.big_movers rows: {ticker, chg, vol_x, cap_b, name, price, src}."""
    d, _ = _timed(md.call, "get_top_movers_rank", md._ft().Market.US, count=count, default=(None, "timeout")) or (None, None)
    out = []
    for r in md.rows(d, count):
        try:
            tk = str(r["security"]).split(".", 1)[1]
            cap = float(r.get("market_cap") or 0) / 1e9
            chg = float(r.get("change_ratio") or 0)
            vx = float(r.get("volume_ratio") or 0)
            if not tk.isalpha() or len(tk) > 5 or not _clean(r.get("name", "")):
                continue
            if chg >= min_pct and cap >= min_cap_b and vx >= min_volx and float(r.get("cur_price") or 0) >= 3:
                out.append({"ticker": tk, "chg": round(chg, 1), "vol_x": round(vx, 2), "cap_b": round(cap, 1),
                            "name": r.get("name", ""), "price": float(r["cur_price"]), "src": "moomoo"})
        except Exception:
            continue
    return out


def premarket(min_pct: float = 4.0, min_usd: float = 3e6, min_price: float = 3.0, count: int = 80) -> list[dict]:
    """US pre-market leaders that are actually tradable: price ≥ $3 and ≥ $3M traded pre-market."""
    d, _ = _timed(md.call, "get_us_pre_market_rank", count=count, default=(None, "timeout")) or (None, None)
    out = []
    for r in md.rows(d, count):
        try:
            tk = str(r["security"]).split(".", 1)[1]
            if (tk.isalpha() and len(tk) <= 5 and _clean(r.get("name", "")) and float(r["pre_market_price"]) >= min_price
                    and float(r["pre_market_change_ratio"]) >= min_pct and float(r["pre_market_turnover"]) >= min_usd):
                out.append({"ticker": tk, "pre_chg": round(float(r["pre_market_change_ratio"]), 1),
                            "price": float(r["pre_market_price"]), "usd": round(float(r["pre_market_turnover"]))})
        except Exception:
            continue
    return out


def ext_on() -> bool:
    """2026-12-01 EXTENDED US HOURS (Nasdaq / NYSE Arca 23x5, target launch 2026-12-06, exact hours unconfirmed).
    US_EXTENDED_HOURS = 0 (default, old windows) | 1 (on) | auto (on from US_EXTENDED_START, default 2026-12-06).
    Window (ET) is US_EXT_OPEN (Sunday evening start, default 21:00) to US_EXT_CLOSE (Friday end, default 20:00)."""
    import os
    from datetime import datetime
    v = os.environ.get("US_EXTENDED_HOURS", "0").strip().lower()
    if v == "1":
        return True
    if v == "auto":
        try:
            from zoneinfo import ZoneInfo
            return datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d") >= os.environ.get("US_EXTENDED_START", "2026-12-06")
        except Exception:
            return False
    return False


def _hm(name: str, default: str) -> tuple[int, int]:
    import os
    try:
        h, m = os.environ.get(name, default).split(":")
        return int(h), int(m)
    except Exception:
        h, m = default.split(":")
        return int(h), int(m)


def session() -> str:
    """US session right now (ET): pre (04:00-09:30), regular, after (16:00-20:00), overnight, or closed (weekend).
    With extended hours on, the week opens Sunday US_EXT_OPEN and ends Friday US_EXT_CLOSE; overnight = open..04:00."""
    from datetime import datetime, timezone, timedelta
    try:
        from zoneinfo import ZoneInfo
        n = datetime.now(ZoneInfo("America/New_York"))
    except Exception:
        n = datetime.now(timezone.utc) - timedelta(hours=4)
    hm = (n.hour, n.minute)
    if ext_on():
        o, c = _hm("US_EXT_OPEN", "21:00"), _hm("US_EXT_CLOSE", "20:00")
        wd = n.weekday()
        if wd == 5 or (wd == 6 and hm < o) or (wd == 4 and hm >= c):
            return "closed"
    elif n.weekday() >= 5 and not (n.weekday() == 6 and hm >= (20, 0)):
        return "closed"
    if (4, 0) <= hm < (9, 30):
        return "pre"
    if (9, 30) <= hm < (16, 0):
        return "regular"
    if (16, 0) <= hm < (20, 0):
        return "after"
    return "overnight"


def best_price(row: dict) -> tuple[float | None, str]:
    """The price you could actually trade at NOW from one Moomoo snapshot row: pre-market price in pre-market.
    2026-10-11 owner: paper trading = pre-market + regular only, so after-hours / overnight prices are NOT used and
    stops/targets can't trigger on them. With US_EXTENDED_HOURS on, after-hours and overnight prices are used too."""
    ses = session()
    keys = {"pre": "pre_price"}
    if ext_on():
        keys.update({"after": "after_price", "overnight": "overnight_price"})
    key = keys.get(ses)
    for k in ([key] if key else []) + ["last_price"]:
        try:
            v = float(row.get(k) or 0)
            if v > 0:
                return v, (ses if k != "last_price" else "regular" if ses == "regular" else "last close")
        except Exception:
            continue
    return None, ses


def live_price(ticker: str) -> tuple[float | None, str]:
    rows = _timed(md.snapshot_many, [ticker], default=[]) or []
    return best_price(rows[0]) if rows else (None, session())


_OPT = re.compile(r"出现一笔(买入|卖出|中性)(看涨|看跌)期权交易.*?交易金额为(\d+)USD")


def option_flow(tk: str) -> dict:
    """Last-7-days unusual option prints → net bullish $: buy call / sell put = bullish, buy put / sell call = bearish.
    'Neutral' prints are ignored (no side known)."""
    d, _ = _timed(md.call, "get_derivative_unusual", md._code(tk), default=(None, None)) or (None, None)
    txt = (d or {}).get("content", "") if isinstance(d, dict) else ""
    bull = bear = n = 0
    for side, kind, usd in _OPT.findall(txt):
        usd = int(usd)
        if side == "中性":
            continue
        n += 1
        if (side, kind) in (("买入", "看涨"), ("卖出", "看跌")):
            bull += usd
        else:
            bear += usd
    return {"bull_usd": bull, "bear_usd": bear, "net_usd": bull - bear, "n": n}


def facts(tk: str, price: float | None = None) -> list[str]:
    """Short human lines for an alert. Never raises; empty list if OpenD is down."""
    out: list[str] = []
    if not md._ok():
        return out
    try:
        a, _ = _timed(md.call, "get_research_analyst_consensus", md._code(tk), default=(None, None)) or (None, None)
        if isinstance(a, dict) and a.get("total"):
            line = f"Analysts ({a['total']}): {a.get('rating')} · avg target ${a['average']:,.0f} (range ${a['lowest']:,.0f}–${a['highest']:,.0f})"
            if price:
                line += f" → {a['average'] / price * 100 - 100:+.0f}% vs now"
            out.append(line)
    except Exception:
        pass
    try:
        ins = _timed(md.insider_trades, tk, 10, default=[]) or []
        buys = [r for r in ins if r.get("trade_shares", 0) > 0 and "Open Market" in str(r.get("transaction_type", ""))]
        sells = [r for r in ins if r.get("trade_shares", 0) < 0 and "Open Market" in str(r.get("transaction_type", ""))]
        if buys or sells:
            out.append(f"Insiders (last {len(ins)} Form 4s): {len(buys)} open-market buys, {len(sells)} open-market sells"
                       + (f" — latest sale {sells[0]['name']} ({sells[0].get('title', '')})" if sells else ""))
    except Exception:
        pass
    try:
        si = _timed(md.short_interest, tk, 2, default=[]) or []
        if si:
            out.append(f"Short interest {float(si[0].get('short_percent', 0)):.1f}% of float · {float(si[0].get('days_to_cover', 0)):.1f} days to cover")
    except Exception:
        pass
    try:
        of = option_flow(tk)
        if of["n"]:
            out.append(f"Unusual options (7d, {of['n']} big prints): net {'BULLISH' if of['net_usd'] > 0 else 'BEARISH'} "
                       f"${abs(of['net_usd']) / 1e6:,.1f}M (bull ${of['bull_usd'] / 1e6:,.1f}M vs bear ${of['bear_usd'] / 1e6:,.1f}M)")
    except Exception:
        pass
    try:                                                  # 2026-10-11: ready-made IV / HV / put-call from OpenD 10.11
        ov = _timed(md.option_overview, tk, default={}) or {}
        if ov.get("iv") is not None:
            cv, pv = float(ov.get("call_volume") or 0), float(ov.get("put_volume") or 0)
            pc = f" · put/call volume {pv / cv:.2f}" if cv > 0 else ""
            out.append(f"Options: IV {float(ov['iv']):.0f}% (IV rank {float(ov.get('iv_rank') or 0):.0f}, 30d HV pctile "
                       f"{float(ov.get('hv_30d_percentile') or 0):.0f}){pc}")
    except Exception:
        pass
    try:
        cd = _timed(md.capital_distribution, tk, default=[]) or []
        if cd:
            c = cd[0]
            big_in = c["capital_in_super"] + c["capital_in_big"]
            big_out = c["capital_out_super"] + c["capital_out_big"]
            out.append(f"Big-money flow today: in ${big_in / 1e6:,.0f}M vs out ${big_out / 1e6:,.0f}M ({'net IN' if big_in > big_out else 'net OUT'})")
    except Exception:
        pass
    return out


if __name__ == "__main__":
    import sys
    tk = sys.argv[1] if len(sys.argv) > 1 else "NVDA"
    print("movers:", movers())
    print("premarket:", premarket())
    print("\n".join(facts(tk)) or "no facts (OpenD down?)")
    import os
    os._exit(0)
