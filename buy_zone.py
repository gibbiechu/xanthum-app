"""buy_zone.py — weekly BUY ZONE limit-order lane (2026-10-18, owner: "like @berttrading — mark the zone on Sunday, only buy
when price comes down to it; swing every trading day but never force").

Tested in research/us_buyzone_bt_20261018.py (976 largest US stocks 2016→2026, rules fixed before running, next-day limit
fills at min(open, limit), 0.2% cost, edge vs 'buy that day's open' of all liquid stocks the same month, month-clustered bands):
  ZONE 200-day avg, hold 20 : OOS 4,014 fills, +1.77%/trade, 55% win, edge +1.13% (±0.62), IS edge +1.01, 91% of years positive.
  ZONE 100-day avg, hold 20 : OOS 4,965 fills, +1.60%/trade, 54% win, edge +0.87% (±0.68), IS edge +1.05, 91% of years positive.
  (50-day zone and the 'strong RS' variants did not pass — bands too wide.) Survivor-biased universe → evidence, not proof.
  Fill rate is low on purpose (6% / 4% of weekly orders): most weeks the price never comes down, and those stocks rose only
  ~1.6% in the next 20 days on average — missing them is cheap. That IS the "don't chase" discipline.

How it runs (US terminal only, BUY_ZONE=0 off):
  • PLAN — after each Friday close (first check Saturday ≥ BUY_ZONE_PLAN_TIME 07:40 local, or at start if this week has no plan):
    every liquid uptrend stock (price ≥ $5, ≥ $20M/day, close > 200d, 50d > 200d) gets a BUY LIMIT at its 100-day average when
    the price is ≥ 3% above it, and at its 200-day average when ≥ 3% above that. Orders live for the next 5 sessions.
    Telegram (top5 bot): "🎯 BUY ZONES this week" — the 15 stocks closest to their zone.
  • FILL — every BUY_ZONE_CHECK_MIN (5) minutes in the US regular session: live price (Moomoo, else one batched Yahoo call)
    ≤ limit → $BUY_ZONE_USD (1,000) paper buy at the live price, hold 20 sessions (sell_by), −25% disaster stop (the test had
    none), strategy_id "zone:sma100" / "zone:sma200" → Paper Trade category "Buy zone". Max BUY_ZONE_PER_DAY (4) fills/day,
    BUY_ZONE_MAX_OPEN (12) open. One ✅ Telegram per fill. Unfilled orders simply expire — nothing is forced.
Paper only — never an order.
"""
from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).parent
PLAN = ROOT / "buy_zone_plan.json"
LOG = ROOT / "buy_zone_log.json"
_started = False
_lock = threading.Lock()


TRIAL_REVIEW = "2026-10-25"
TRIAL = f"🧪 TRIAL LANE — on probation; owner reviews it {TRIAL_REVIEW} and may remove it."


def _j(p, d):
    try:
        return json.loads(Path(p).read_text())
    except Exception:
        return d


def _w(p, v):
    tmp = Path(str(p) + ".tmp")
    tmp.write_text(json.dumps(v, indent=1, default=str))
    os.replace(tmp, p)


def build_plan() -> dict:
    import numpy as np
    import pandas as pd
    import yfinance as yf
    import us_edge, etf_universe
    tks = us_edge.universe()
    if os.environ.get("BUY_ZONE_ETFS", "1") != "0":
        # 2026-10-18 ETF test: ETF 200-day zone touch, hold 20 — OOS 393 trades, edge +1.57% (±1.25), 73% yrs (PASS);
        # ETF 100-day zone did NOT pass (+0.79 ±1.15) → ETFs get the 200-day zone only.
        tks = tks + [e for e in etf_universe.ETFS if e not in tks]
    frames = {}
    for i in range(0, len(tks), 150):
        ch = tks[i:i + 150]
        try:
            df = yf.download(ch, period="1y", interval="1d", auto_adjust=True, group_by="ticker", progress=False, threads=8)
        except Exception as e:
            print(f"[buy_zone] download: {e!r}")
            continue
        for tk in ch:
            try:
                x = df[tk].dropna(subset=["Close"])
                if len(x) >= 210:
                    frames[tk] = x
            except Exception:
                pass
        time.sleep(1)
    if not frames:
        return {"error": "no price data"}
    C = pd.DataFrame({k: v["Close"] for k, v in frames.items()}).sort_index()
    V = pd.DataFrame({k: v["Volume"] for k, v in frames.items()}).reindex(C.index)
    try:
        from zoneinfo import ZoneInfo
        et = datetime.now(ZoneInfo("America/New_York"))
        if C.index[-1].date() >= et.date() and et.hour < 16 and et.weekday() < 5:
            C, V = C.iloc[:-1], V.iloc[:-1]                 # today's bar still forming
    except Exception:
        pass
    last = C.index[-1]
    px = C.loc[last]
    dv = (C * V).rolling(20).median().shift(1).loc[last]
    s50, s100, s200 = (C.rolling(n).mean().loc[last] for n in (50, 100, 200))
    orders = []
    for t in C.columns:
        p = float(px[t])
        if not (np.isfinite(p) and p >= 5 and float(dv.get(t, 0) or 0) >= 20e6 and p > s200[t] and s50[t] > s200[t]):
            continue
        is_etf = etf_universe.is_etf(t)
        zones = (("sma200", float(s200[t])),) if is_etf else (("sma100", float(s100[t])), ("sma200", float(s200[t])))
        for zone, lvl in zones:
            if np.isfinite(lvl) and p >= lvl * 1.03:
                orders.append({"ticker": t, "zone": zone, "limit": round(lvl, 2), "close": round(p, 2),
                               "dist_pct": round((p / lvl - 1) * 100, 1), "filled": False, "etf": is_etf})
    orders.sort(key=lambda o: o["dist_pct"])
    plan = {"week_of": str(last.date()), "built": datetime.now().isoformat(timespec="minutes"),
            "valid_sessions": 5, "orders": orders, "fills": []}
    with _lock:
        _w(PLAN, plan)
    return plan


def _send(text: str) -> None:
    try:
        import telegram_bridge
        telegram_bridge.send("top5", text)
    except Exception as e:
        print(f"[buy_zone] telegram: {e!r}")


def announce(plan: dict) -> None:
    near = [o for o in plan.get("orders", []) if o["zone"] == "sma100"][:10] + \
           [o for o in plan.get("orders", []) if o["zone"] == "sma200"][:5]
    if not near:
        return
    L = [TRIAL, f"🎯 BUY ZONES this week (plan from {plan['week_of']} close) — {len(plan['orders'])} limit orders, valid 5 sessions.",
         "Rule: uptrend stock, buy ONLY if price comes down to its 100-day or 200-day average; otherwise skip — never chase.",
         "Tested 2016→2026: 200-day zone +1.77%/trade (hold 20d, 55% win, beat the average stock by +1.1%); 100-day zone +1.60%.",
         "Closest to filling:"]
    L += [f"• ${o['ticker']} {o['zone'].replace('sma', '')}-day zone ${o['limit']} (now ${o['close']}, {o['dist_pct']}% above)" for o in near]
    L.append("Paper only, not advice. Base rates, not certainties.")
    _send("\n".join(L))


def _live_prices(tickers: list[str]) -> dict:
    out = {}
    try:
        import moomoo_data
        import moomoo_feed
        for i in range(0, len(tickers), 200):
            for r in moomoo_data.snapshot_many(tickers[i:i + 200]) or []:
                try:
                    tk = str(r["code"]).split(".", 1)[1]
                    p, _ = moomoo_feed.best_price(r)
                    if p:
                        out[tk] = float(p)
                except Exception:
                    continue
    except Exception:
        pass
    rest = [t for t in tickers if t not in out]
    if rest and len(rest) > len(tickers) * 0.5:                 # OpenD down → one batched Yahoo call
        try:
            import yfinance as yf
            df = yf.download(rest, period="1d", interval="5m", progress=False, group_by="ticker", threads=8, auto_adjust=True)
            for t in rest:
                try:
                    col = df[t]["Close"].dropna()
                    if len(col):
                        out[t] = float(col.iloc[-1])
                except Exception:
                    continue
        except Exception:
            pass
    return out


def check_fills(send: bool = True) -> list[dict]:
    import paper_trades
    import moomoo_feed
    if moomoo_feed.session() != "regular":
        return []
    with _lock:
        plan = _j(PLAN, {})
    if not plan.get("orders"):
        return []
    # orders expire after 5 sessions from the plan date (≈ 7 calendar days)
    try:
        if datetime.now().date() > datetime.fromisoformat(plan["week_of"]).date() + timedelta(days=8):
            return []
    except Exception:
        pass
    usd = float(os.environ.get("BUY_ZONE_USD", "1000"))
    per_day = int(os.environ.get("BUY_ZONE_PER_DAY", "4"))
    max_open = int(os.environ.get("BUY_ZONE_MAX_OPEN", "12"))
    book = paper_trades._load()
    today = datetime.now().strftime("%Y-%m-%d")
    mine_open = [t for t in book if str(t.get("strategy_id", "")).startswith("zone:") and t.get("status") == "open"]
    filled_today = [f for f in plan.get("fills", []) if f.get("at", "")[:10] == today]
    room = max(0, min(per_day - len(filled_today), max_open - len(mine_open)))
    if room <= 0:
        return []
    held = {t["ticker"] for t in book if t.get("status") == "open"}
    pend = [o for o in plan["orders"] if not o.get("filled") and o["ticker"] not in held]
    if not pend:
        return []
    live = _live_prices(sorted({o["ticker"] for o in pend}))
    done = []
    for o in sorted(pend, key=lambda o: (o["zone"] != "sma200", o["dist_pct"])):     # deeper 200-day zone first
        if room <= 0:
            break
        p = live.get(o["ticker"])
        if not p or p > o["limit"] or o["ticker"] in held:
            continue
        t = paper_trades.add_trade(o["ticker"], p, round(usd / p, 4),
                                   source=f"🧪 TRIAL · Buy zone · {o['zone'].replace('sma', '')}-day average ${o['limit']} reached — hold 20 sessions",
                                   direction="LONG", stop=round(p * 0.75, 2), strategy_id=f"zone:{o['zone']}",
                                   extra={"hold_days": 28, "exit_rule": "time exit (20 sessions) · −25% disaster stop",
                                          "zone_limit": o["limit"], "trial": True})
        if t.get("id"):
            o["filled"] = True
            held.add(o["ticker"])
            room -= 1
            f = {"ticker": o["ticker"], "zone": o["zone"], "limit": o["limit"], "price": round(p, 2),
                 "at": datetime.now().isoformat(timespec="minutes")}
            plan.setdefault("fills", []).append(f)
            done.append(f)
    if done:
        with _lock:
            cur = _j(PLAN, {})
            if cur.get("week_of") == plan.get("week_of"):
                _w(PLAN, plan)
        log = _j(LOG, [])
        log += done
        _w(LOG, log[-1000:])
        if send:
            _send(TRIAL + "\n✅ BUY ZONE filled (paper):\n" + "\n".join(
                f"• ${f['ticker']} @ ${f['price']} — reached its {f['zone'].replace('sma', '')}-day zone ${f['limit']}; hold 20 sessions"
                for f in done) + "\nPaper only, not advice.")
    return done


def record() -> dict:
    """Trial scorecard: closed AND open zone trades (open marked at the last cached price) — for the owner's weekly review."""
    import paper_trades
    px = _j(ROOT / "paper_price_cache.json", {})
    out = {"trial": True, "review_on": TRIAL_REVIEW}
    for z in ("sma100", "sma200"):
        ts = [t for t in paper_trades._load() if t.get("strategy_id") == f"zone:{z}" and t.get("entry_price")]
        cl = [t for t in ts if t.get("status") == "closed" and t.get("exit_price")]
        op = [t for t in ts if t.get("status") != "closed"]
        r = [(t["exit_price"] / t["entry_price"] - 1) * 100 for t in cl]
        ro = [((px.get(t["ticker"]) or t["entry_price"]) / t["entry_price"] - 1) * 100 for t in op]
        out[z] = {"closed": len(r), "win": round(100 * sum(x > 0 for x in r) / len(r)) if r else None,
                  "avg": round(sum(r) / len(r), 2) if r else None,
                  "open": len(ro), "open_avg": round(sum(ro) / len(ro), 2) if ro else None}
    plan = _j(PLAN, {})
    out["fills_this_plan"] = len(plan.get("fills", []))
    out["orders_this_plan"] = len(plan.get("orders", []))
    return out


def _need_plan() -> bool:
    plan = _j(PLAN, {})
    if not plan.get("week_of"):
        return True
    try:
        age = (datetime.now().date() - datetime.fromisoformat(plan["week_of"]).date()).days
    except Exception:
        return True
    now = datetime.now()
    at = os.environ.get("BUY_ZONE_PLAN_TIME", "07:40")
    # new plan once the next Friday's bar is complete: Saturday morning local (MYT) or later
    # new plan once Friday's bar is complete: Saturday/Sunday morning local (MYT), or Monday+ if XANTHUM was off all weekend
    return (now.weekday() in (5, 6) and now.strftime("%H:%M") >= at and age >= 6) or age >= 8


def _loop():
    time.sleep(90)
    every = max(60, int(float(os.environ.get("BUY_ZONE_CHECK_MIN", "5")) * 60))
    while True:
        try:
            if _need_plan():
                plan = build_plan()
                if plan.get("orders") is not None:
                    print(f"[buy_zone] plan {plan['week_of']}: {len(plan['orders'])} limit orders")
                    announce(plan)
            check_fills()
        except Exception as e:
            print(f"[buy_zone] {e!r}")
        time.sleep(every)


def start() -> None:
    global _started
    if _started or os.environ.get("XANTHUM_MARKET", "US") != "US" or os.environ.get("BUY_ZONE", "1") == "0":
        return
    _started = True
    threading.Thread(target=_loop, daemon=True, name="buy-zone").start()
    print("[buy_zone] started — weekly 100/200-day buy-zone limit orders (fill only if price comes down), hold 20 sessions")


if __name__ == "__main__":
    p = build_plan()
    print(p.get("week_of"), len(p.get("orders", [])))
    for o in p.get("orders", [])[:20]:
        print(o)
