"""Insider & catalyst DAY-TRADE paper lane (2026-10-28, owner: "paper trade the insider/catalyst alerts the day
they are recommended, sell the same day; RCL-type news can hold 1-2 days").

Backtest first (research/insider_daytrade_bt_20261028.py, 89 alerts Oct 5-27, real 5-minute bars incl.
pre-market, 0.2% cost):
  company NEWS (earnings beat/raise, partnership, FDA, takeover) — buy the first price after the alert
      (pre-market allowed), sell at the close: +1.63%/trade, median +2.05%, 62% win (n=16, band ±1.14);
      hold to the next close +1.87% (n=8).                                   -> rule NEWS: hold to next close
  INSIDER Form 4 buys — same day: open->close +0.48% avg but median -0.20%, 42% win (n=38, one +25% IRIX);
      +2% target / -3% stop -0.17% avg, 55% win.                           -> coin flip, NOT proven
  13D activist (n=12) and government deals (n=22): negative day trades.    -> NOT proven
All kinds are paper-traded (owner wants the live record), each under its own strategy_id so the record
per kind stays separate. Rules are fixed here, not tuned live.

Rules
  entry  : first live price after the alert, pre-market (04:00 ET) or regular session; alerts after the
           close wait for the next pre-market. $DAYTRADE_USD per trade (default 1,000), price >= $1.
  exit   : NEWS kinds (news, takeover, fda)      -> sell at the NEXT session's close (~15:55 ET)
           all other kinds (insider, activist, footprint, gov, contract)
                                                 -> +2% take profit, -3% stop, else sell at today's close
  max DAYTRADE_MAX_PER_DAY (10) new per day, one per ticker per day. Paper only. DAYTRADE=0 off.
No Telegram (owner rule: no paper-trade messages)."""
from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

try:
    from zoneinfo import ZoneInfo
    ET = ZoneInfo("America/New_York")
except Exception:          # pragma: no cover
    ET = None

ROOT = Path(os.getcwd())
QUEUE = ROOT / "daytrade_queue.json"
NEWS_KINDS = {"news", "takeover", "fda"}
# 2026-10-28 owner: "insider buying doesn't work — stop it; government deals and catalyst news only"
DT_KINDS = {"gov", "contract"} | NEWS_KINDS
TP, SL = 2.0, 3.0
_lock = threading.Lock()


def _on() -> bool:
    return os.environ.get("DAYTRADE", "1") != "0" and os.environ.get("XANTHUM_MARKET", "US") == "US"


def _j(p: Path, d):
    try:
        return json.loads(p.read_text())
    except Exception:
        return d


def _now_et() -> datetime:
    return datetime.now(ET) if ET else datetime.utcnow() - timedelta(hours=4)


def submit(ticker: str, kind: str, headline: str) -> None:
    """Called by catalyst_plays.on_catalyst for every alert it sends."""
    if not _on() or kind not in DT_KINDS or not ticker or ticker.endswith(".KL"):
        return
    with _lock:
        q = _j(QUEUE, [])
        if any(r["ticker"] == ticker.upper() and r["at"][:10] == datetime.now().strftime("%Y-%m-%d") for r in q):
            return
        q.append({"ticker": ticker.upper(), "kind": kind, "headline": headline[:160],
                  "at": datetime.now().isoformat(timespec="minutes"), "at_et": _now_et().isoformat(timespec="minutes"),
                  "state": "queued"})
        QUEUE.write_text(json.dumps(q[-400:], indent=1))


def _price(tk: str) -> float | None:
    try:
        import moomoo_feed
        p, _ = moomoo_feed.live_price(tk)
        if p:
            return float(p)
    except Exception:
        pass
    try:
        import yfinance as yf
        h = yf.Ticker(tk).history(period="1d", interval="1m", prepost=True)["Close"].dropna()
        return float(h.iloc[-1]) if len(h) else None
    except Exception:
        return None


def _next_session(d):
    d = d + timedelta(days=1)
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def _open_new(n: datetime) -> None:
    import paper_trades
    usd = float(os.environ.get("DAYTRADE_USD", "1000"))
    cap = int(os.environ.get("DAYTRADE_MAX_PER_DAY", "10"))
    with _lock:
        q = _j(QUEUE, [])
        today = n.strftime("%Y-%m-%d")
        done_today = sum(1 for r in q if r.get("state") == "opened" and r.get("opened_et", "")[:10] == today)
        changed = False
        for r in q:
            if r.get("state") != "queued":
                continue
            age_h = (datetime.now() - datetime.fromisoformat(r["at"])).total_seconds() / 3600
            if age_h > 40:
                r["state"] = "expired"; changed = True; continue
            if done_today >= cap:
                break
            px = _price(r["ticker"])
            if not px or px < 1:
                r["state"] = "skipped"; r["why"] = "no live price" if not px else "under $1"; changed = True; continue
            news = r["kind"] in NEWS_KINDS
            exit_day = (_next_session(n.date()) if news else n.date()).isoformat()
            rule = ("sell at the next session close (news hold)" if news
                    else f"+{TP:g}% take profit / -{SL:g}% stop, else sell at today's close")
            t = paper_trades.add_trade(r["ticker"], px, round(usd / px, 4),
                                       source=f"Day trade · {r['kind']} · {r['headline'][:90]}",
                                       direction="LONG", stop=round(px * 0.75, 4),
                                       strategy_id=f"daytrade:{r['kind']}",
                                       extra={"dt_exit_day": exit_day, "dt_tp": None if news else round(px * (1 + TP / 100), 4),
                                              "dt_sl": None if news else round(px * (1 - SL / 100), 4),
                                              "exit_rule": "day-trade lane: " + rule, "alert_at": r["at"],
                                              "entry_session": "pre-market" if n.hour < 9 or (n.hour == 9 and n.minute < 30) else "regular"})
            r["state"] = "opened" if str(t.get("strategy_id", "")).startswith("daytrade:") else "blocked"
            r["opened_et"] = n.isoformat(timespec="minutes"); r["trade_id"] = t.get("id")
            done_today += r["state"] == "opened"; changed = True
        if changed:
            QUEUE.write_text(json.dumps(q[-400:], indent=1))


def _manage(n: datetime) -> None:
    import paper_trades
    trades = [t for t in paper_trades.list_trades()
              if t.get("status") == "open" and str(t.get("strategy_id", "")).startswith("daytrade:")]
    if not trades:
        return
    eod = (n.hour, n.minute) >= (15, 55)
    for t in trades:
        px = _price(t["ticker"])
        if not px:
            continue
        reason = None
        if t.get("dt_sl") and px <= t["dt_sl"]:
            reason = f"day-trade stop -{SL:g}%"
        elif t.get("dt_tp") and px >= t["dt_tp"]:
            reason = f"day-trade take profit +{TP:g}%"
        elif eod and t.get("dt_exit_day", "") <= n.date().isoformat():
            reason = "day-trade: sold at the close"
        if reason:
            c = paper_trades.close_trade(t["id"], px)
            if c:
                _set_reason(t["id"], reason)


def _set_reason(tid: str, reason: str) -> None:
    import paper_trades
    trades = paper_trades._load()
    for t in trades:
        if t["id"] == tid:
            t["close_reason"] = reason
    paper_trades._save(trades)


def tick() -> None:
    if not _on():
        return
    n = _now_et()
    if n.weekday() >= 5 or not ((4, 0) <= (n.hour, n.minute) < (16, 0)):
        return
    try:
        _open_new(n)
    except Exception as e:
        print(f"[daytrade] open: {e!r}")
    try:
        _manage(n)
    except Exception as e:
        print(f"[daytrade] manage: {e!r}")


def _loop():
    while True:
        tick()
        time.sleep(int(os.environ.get("DAYTRADE_SEC", "60")))


def start() -> None:
    if _on():
        threading.Thread(target=_loop, daemon=True, name="daytrade").start()
        print("[daytrade] insider & catalyst day-trade lane running")


def record() -> dict:
    """Live + backfilled record per kind (backfilled = simulated from real 5-minute prices, kept separate)."""
    import paper_trades
    out: dict = {}
    for t in paper_trades.list_trades():
        sid = str(t.get("strategy_id", ""))
        if not sid.startswith("daytrade:") or t.get("status") != "closed":
            continue
        k = (sid.split(":", 1)[1], "backfilled" if t.get("backfilled") else "live")
        r = (t["exit_price"] / t["entry_price"] - 1) * 100
        o = out.setdefault(f"{k[0]} ({k[1]})", {"n": 0, "wins": 0, "sum": 0.0})
        o["n"] += 1; o["wins"] += r > 0; o["sum"] += r
    for o in out.values():
        o["avg_pct"] = round(o.pop("sum") / o["n"], 2); o["win_pct"] = round(100 * o["wins"] / o["n"])
    return out
