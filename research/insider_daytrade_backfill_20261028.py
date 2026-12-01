"""Writes the backtested day trades into markets/us/paper_trades.json as CLOSED paper trades flagged
backfilled=True (simulated from real 5-minute prices, NOT live). Same rules as daytrade_lane.py:
entry = first 5-min bar after the alert (pre-market allowed); news/takeover/fda -> next session close;
others -> +2% / -3% / same-day close. Trades whose exit day hasn't finished stay OPEN for the live lane."""
import json, sys, os, uuid
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
MY, ET = ZoneInfo("Asia/Kuala_Lumpur"), ZoneInfo("America/New_York")
COST = 0.2
rows = json.load(open(sys.argv[1]))
book = sys.argv[2]
cp = {(r["ticker"], r["at"]): r for r in json.load(open(sys.argv[3]))}
trades = json.load(open(book))
have = {(t.get("ticker"), t.get("alert_at")) for t in trades if str(t.get("strategy_id", "")).startswith("daytrade:")}
NEWS = {"news", "takeover", "fda"}
def nxt(d):
    d += timedelta(days=1)
    while d.weekday() >= 5: d += timedelta(days=1)
    return d
def myt(day, hm):
    return datetime.fromisoformat(f"{day}T{hm}").replace(tzinfo=ET).astimezone(MY).strftime("%Y-%m-%d %H:%M")
added = []
for r in rows:
    if "PRE_close" not in r or (r["ticker"], r["at"]) in have: continue
    px = r["pre_px"]; k = r["kind"]; news = k in NEWS
    day = datetime.fromisoformat(r["day"]).date()
    exit_day = nxt(day) if news else day
    t = {"id": f"pt_bf_{uuid.uuid4().hex[:12]}", "ticker": r["ticker"], "market": "US", "name": r["ticker"],
         "entry_price": round(px, 4), "entry_date": r["at"].replace("T", " "), "qty": round(1000 / px, 4),
         "notional": 1000.0, "direction": "LONG", "horizon": "SHORT", "strategy_id": f"daytrade:{k}",
         "source": f"Day trade (BACKFILLED from real 5-min prices) · {k} · {r['headline'][:80]}",
         "backfilled": True, "alert_at": r["at"], "entry_session": r.get("entry_session"),
         "dt_exit_day": exit_day.isoformat(), "stop": round(px * 0.75, 4),
         "exit_rule": "day-trade lane: " + ("sell at the next session close (news hold)" if news else "+2% take profit / -3% stop, else sell at today's close"),
         "fill_quality": "backfill: first 5-min bar after the alert"}
    if news:
        if r.get("PRE_D1") is None:
            t.update(status="open", dt_tp=None, dt_sl=None)
        else:
            t.update(status="closed", exit_price=round(px * (1 + (r["PRE_D1"] + COST) / 100), 4),
                     exit_date=myt(exit_day.isoformat(), "15:55"), close_reason="day-trade: sold at the next close (backfilled)")
    else:
        res = r["PRE_T2S3"] + COST
        reason = "take profit +2%" if abs(res - 2) < 1e-9 else "stop -3%" if abs(res + 3) < 1e-9 else "sold at the close"
        t.update(status="closed", dt_tp=round(px * 1.02, 4), dt_sl=round(px * 0.97, 4),
                 exit_price=round(px * (1 + res / 100), 4), exit_date=myt(day.isoformat(), "15:55"),
                 close_reason=f"day-trade: {reason} (backfilled)")
    trades.append(t); added.append(t)
json.dump(trades, open(book, "w"), indent=1)
print(len(added), "added", sum(t["status"] == "open" for t in added), "left open")
