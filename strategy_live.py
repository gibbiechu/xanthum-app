"""
strategy_live.py — runs the Strategy Search winner LIVE on paper, every weekday, so the 70%-win / 20%-a-year
claim is proven (or disproven) with real forward results on the Track Record page (2026-10-03).

  daily (after STRATEGY_LIVE_TIME, default 07:20 local, weekdays): read 1 year of prices for the tested universe,
  find today's signals for the current winner (strategy_search_result.json -> "winner", falls back to S1),
  open paper trades for the best-ranked ones up to STRATEGY_MAX_POS (5) open at once, each 1/5 of the paper
  capital (risk_engine.equity()), with the strategy's own stop and target. Time stop = its max_hold (20 days).
  Telegram (top5 bot) on every entry. Trades are tagged strategy_id="search:<name>" and source
  "Strategy Search · <name>", so they are graded separately from the AI scan.
  monthly: re-runs strategy_search.run() so the winner can change if a better one appears out-of-sample.
Paper only. Never places orders.
"""
from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).parent
STATE = ROOT / "strategy_live_state.json"
DEFAULT = "S1 Strong breakout (vol≥2×, market up) → 0.5R target, 3ATR stop"
_started = False


def _state() -> dict:
    try:
        return json.loads(STATE.read_text())
    except Exception:
        return {}


def _save(s: dict) -> None:
    STATE.write_text(json.dumps(s, indent=1))


def current_name() -> str:
    import strategy_search as ss
    w = (ss.latest() or {}).get("winner")
    return w if w in ss.STRATS else DEFAULT


def _send(msg: str) -> None:
    try:
        import telegram_bridge
        telegram_bridge.send("top5", msg)
    except Exception:
        pass


def run_today(force: bool = False) -> dict:
    import pandas as pd
    import paper_trades as pt
    import risk_engine
    import strategy_search as ss
    st = _state()
    today = datetime.now().strftime("%Y-%m-%d")
    if st.get("last_run") == today and not force:
        return {"skipped": "already ran today"}
    name = current_name()
    s = ss.STRATS[name]
    tag = f"search:{name[:40]}"
    trades = pt.list_trades()
    mine = [t for t in trades if str(t.get("strategy_id", "")).startswith("search:")]
    # time stop for open strategy trades
    closed = []
    for t in mine:
        if t["status"] == "open":
            age = (datetime.now() - datetime.strptime(t["entry_date"][:10], "%Y-%m-%d")).days
            if age >= int(s.get("max_hold", 20) * 1.45):        # trading days -> calendar days
                try:
                    from atlas_bridge import get_stock_data
                    px = get_stock_data(t["ticker"]).get("price")
                    if px:
                        pt.close_trade(t["id"], float(px))
                        closed.append(t["ticker"])
                except Exception:
                    pass
    open_now = [t for t in pt.list_trades() if str(t.get("strategy_id", "")).startswith("search:") and t["status"] == "open"]
    max_pos = int(os.environ.get("STRATEGY_MAX_POS", "5"))
    data = ss.load(period="2y", min_rows=260)
    if "SPY" not in data:
        st["error"] = "price download failed (no SPY) — will retry"
        _save(st)
        return st
    spy = data["SPY"]["Close"]
    sigs = []
    for tk, df in data.items():
        if tk == "SPY":
            continue
        f = ss.features(df, spy)
        if len(f) < 210:
            continue
        e = s["entry"](f).fillna(False)
        if bool(e.iloc[-1]) and f["atr"].iloc[-1] == f["atr"].iloc[-1]:
            r = s["rank"](f).iloc[-1]
            sigs.append({"tk": tk, "rank": float(r) if r == r else 0.0, "px": float(f["c"].iloc[-1]), "atr": float(f["atr"].iloc[-1])})
    sigs.sort(key=lambda x: x["rank"])
    cap, basis = risk_engine.equity()
    opened = []
    for g in sigs:
        if len(open_now) + len(opened) >= max_pos:
            break
        if any(t["ticker"] == g["tk"] for t in open_now):
            continue
        px, atr = g["px"], g["atr"]
        stop = round(px - (s.get("stop_atr") or 3) * atr, 2) if s.get("stop_atr") else None
        tgt = round(px + s.get("target_r", 0.5) * (s.get("stop_atr") or 3) * atr, 2) if s["exit"] == "target_r" else None
        qty = int((cap / max_pos) / px)
        if qty < 1:
            continue
        t = pt.add_trade(g["tk"], px, qty, source=f"Strategy Search · {name}", direction="LONG", stop=stop,
                         target_1=tgt, strategy_id=tag)
        if t.get("strategy_id") != tag:
            continue                      # an AI-scan trade already holds this ticker — don't double count
        opened.append(t)
        _send(f"🧪 STRATEGY SEARCH entry — {g['tk']}\n{name}\nPaper: {qty} sh @ ${px:,.2f} (~${qty*px:,.0f}, 1/{max_pos} of ${cap:,.0f})"
              + (f" · stop ${stop:,.2f}" if stop else "") + (f" · target ${tgt:,.2f}" if tgt else "")
              + f" · time stop {s.get('max_hold', 20)} trading days.\nBacktest bar: 70% win / 20%+ a year — this live record is the real test. "
                "Prices may be ~15 min delayed. Not advice.")
    st.pop("error", None)
    st.update(last_run=today, strategy=name, signals=len(sigs), opened=[t["ticker"] for t in opened], time_closed=closed)
    # monthly re-search
    if not st.get("last_search") or (datetime.now() - datetime.strptime(st["last_search"], "%Y-%m-%d")).days >= 30:
        try:
            ss.run(ss.load())
            st["last_search"] = today
        except Exception as e:
            st["search_error"] = repr(e)
    _save(st)
    return st


def live_stats() -> dict:
    import paper_trades as pt
    rows = [t for t in pt.list_trades() if str(t.get("strategy_id", "")).startswith("search:")]
    closed = [t for t in rows if t["status"] == "closed" and t.get("exit_price")]
    rets = [(float(t["exit_price"]) / float(t["entry_price"]) - 1 - 0.001) for t in closed]
    pnl = sum((float(t["exit_price"]) - float(t["entry_price"])) * float(t["qty"]) for t in closed)
    first = min((t["entry_date"] for t in rows), default=None)
    try:
        import risk_engine
        cap = risk_engine.equity()[0]
    except Exception:
        cap = None
    days = (datetime.now() - datetime.strptime(first[:10], "%Y-%m-%d")).days if first else 0
    acct = (pnl / cap * 100) if cap else None
    return {"strategy": _state().get("strategy") or current_name(), "since": first, "open": sum(t["status"] == "open" for t in rows),
            "closed": len(closed), "win_rate": round(100 * sum(r > 0 for r in rets) / len(rets), 1) if rets else None,
            "avg_trade_pct": round(100 * sum(rets) / len(rets), 2) if rets else None, "profit_usd": round(pnl, 2),
            "account_return_pct": round(acct, 2) if acct is not None else None,
            "annualized_pct": round(((1 + acct / 100) ** (365 / days) - 1) * 100, 1) if acct is not None and days >= 30 else None,
            "trades": [{"ticker": t["ticker"], "entry": t["entry_date"], "status": t["status"], "entry_price": t["entry_price"],
                        "exit_price": t.get("exit_price"), "reason": t.get("close_reason")} for t in rows[-30:]],
            "enough_data": len(closed) >= 30}


def _loop():
    time.sleep(90)
    hhmm = os.environ.get("STRATEGY_LIVE_TIME", "07:20")
    while True:
        try:
            now = datetime.now()
            if now.weekday() < 5 and now.strftime("%H:%M") >= hhmm:
                r = run_today()
                if not r.get("skipped"):
                    print(f"[strategy_live] {r.get('strategy')}: {r.get('signals')} signal(s), opened {r.get('opened')}")
        except Exception as e:
            print(f"[strategy_live] failed: {e!r}")
        time.sleep(900)


def start() -> None:
    global _started
    if _started or os.environ.get("STRATEGY_LIVE", "1") == "0" or os.environ.get("XANTHUM_MARKET", "US") != "US":
        return
    _started = True
    threading.Thread(target=_loop, daemon=True, name="strategy-live").start()
    print("[strategy_live] started — Strategy Search winner paper-traded every weekday")
