"""Backtest every alert XANTHUM sent from catalyst_plays.json (insider Form 4 buys, 13D, footprint,
news / gov / contract / takeover red flags) as a DAY TRADE using real 5-minute bars (incl. pre-market).
Pointers (Policy radar / 8-K / Missed mover) and void rows are excluded; Voices excluded.
Entry variants: PRE = first 5m bar (04:00-15:55 ET) at/after the alert; OPEN = the 09:30 bar open of the
first session that starts at/after the alert (if the alert came mid-session: next bar open).
Exits: CLOSE = same-session 15:55 bar close; T1/T2 = sell at +1%/+2% if the high reaches it, else close;
D1/D2 = hold 1/2 more sessions, sell at that close. Cost 0.2% round trip. Baseline = SPY same window."""
import json, sys, math
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import pandas as pd, yfinance as yf
MY, ET = ZoneInfo("Asia/Kuala_Lumpur"), ZoneInfo("America/New_York")
COST = 0.2
cp = json.load(open(sys.argv[1]))
rows = []
seen = set()
for r in cp:
    k = r.get("kind"); h = r.get("headline") or ""
    if k not in ("insider", "activist", "footprint", "news", "gov", "contract", "takeover"): continue
    if r.get("void") or r.get("play") is False or h.startswith(("Policy radar", "8-K", "Missed mover")): continue
    t = r["ticker"]
    if "-" in t or not t.isalpha() and "." in t: continue
    at = datetime.fromisoformat(r["at"]).replace(tzinfo=MY).astimezone(ET)
    key = (t, at.date())
    if key in seen: continue
    seen.add(key)
    rows.append({"ticker": t, "kind": k, "at_et": at, "headline": h[:90], "at": r["at"]})
tks = sorted({r["ticker"] for r in rows}) + ["SPY"]
print(len(rows), "alerts", len(tks), "tickers", file=sys.stderr)
data = {}
for i in range(0, len(tks), 40):
    df = yf.download(tks[i:i+40], period="60d", interval="5m", prepost=True, group_by="ticker", progress=False, threads=8, auto_adjust=False)
    for t in tks[i:i+40]:
        try:
            d = df[t].dropna(subset=["Open"])
            d.index = d.index.tz_convert(ET)
            if len(d): data[t] = d
        except Exception: pass
def sessions(d):
    return sorted({x.date() for x in d.index if x.weekday() < 5})
def reg(d, day):
    x = d[(d.index.date == day)]
    return x[(x.index.time >= datetime.strptime("09:30","%H:%M").time()) & (x.index.time < datetime.strptime("16:00","%H:%M").time())]
def path_exit(entry, path, tp, sl, close):
    for _, b in path.iterrows():
        if b["Low"] <= entry*(1-sl/100): return -sl
        if b["High"] >= entry*(1+tp/100): return tp
    return (close/entry-1)*100
out = []
for r in rows:
    d = data.get(r["ticker"]); s = data.get("SPY")
    if d is None: r["skip"] = "no data"; out.append(r); continue
    at = r["at_et"]
    after = d[(d.index >= at) & (d.index.time >= datetime.strptime("04:00","%H:%M").time()) & (d.index.time < datetime.strptime("15:55","%H:%M").time())]
    if not len(after): r["skip"] = "no bar after alert (too recent)"; out.append(r); continue
    pre_ts = after.index[0]; day = pre_ts.date()
    rg = reg(d, day)
    if not len(rg) or rg.index[-1].time() < datetime.strptime("15:50","%H:%M").time():
        r["skip"] = "session not finished"; out.append(r); continue
    close = float(rg["Close"].iloc[-1])
    pre_px = float(after["Open"].iloc[0])
    # OPEN entry: first regular bar at/after alert on that day
    rga = rg[rg.index >= at] if at.date() == day else rg
    if not len(rga): r["skip"] = "alert after last bar"; out.append(r); continue
    op_ts = rga.index[0]; op_px = float(rga["Open"].iloc[0])
    hi_after_op = float(rga["High"].max()); lo_after_op = float(rga["Low"].min())
    pre_window = d[(d.index >= pre_ts) & (d.index.date == day) & (d.index.time < datetime.strptime("16:00","%H:%M").time())]
    hi_after_pre = float(pre_window["High"].max())
    def tgt(entry, path, pct):
        lvl = entry * (1 + pct/100)
        return pct if float(path["High"].max()) >= lvl else (close/entry - 1)*100
    ss = sessions(d); idx = ss.index(day) if day in ss else None
    def later(n):
        if idx is None or idx + n >= len(ss): return None
        x = reg(d, ss[idx+n]);
        return float(x["Close"].iloc[-1]) if len(x) and x.index[-1].time() >= datetime.strptime("15:50","%H:%M").time() else None
    c1, c2 = later(1), later(2)
    spy = reg(s, day)
    spy_r = (float(spy["Close"].iloc[-1]) / float(spy[spy.index >= op_ts]["Open"].iloc[0]) - 1)*100 if len(spy[spy.index >= op_ts]) else None
    r.update(day=str(day), entry_session="pre" if pre_ts.time() < datetime.strptime("09:30","%H:%M").time() else "regular",
             pre_px=pre_px, open_px=op_px, close=close,
             PRE_close=(close/pre_px-1)*100 - COST, OPEN_close=(close/op_px-1)*100 - COST,
             OPEN_T1=tgt(op_px, rga, 1) - COST, OPEN_T2=tgt(op_px, rga, 2) - COST,
             PRE_T2=tgt(pre_px, pre_window, 2) - COST,
             max_up_from_open=(hi_after_op/op_px-1)*100, max_down_from_open=(lo_after_op/op_px-1)*100,
             max_up_from_pre=(hi_after_pre/pre_px-1)*100,
             OPEN_D1=(c1/op_px-1)*100 - COST if c1 else None, OPEN_D2=(c2/op_px-1)*100 - COST if c2 else None,
             spy=spy_r,
             PRE_T1=tgt(pre_px, pre_window, 1) - COST,
             PRE_D1=(c1/pre_px-1)*100 - COST if c1 else None,
             PRE_T2S3=path_exit(pre_px, pre_window, 2, 3, close) - COST,
             PRE_T3S3=path_exit(pre_px, pre_window, 3, 3, close) - COST,
             OPEN_T2S3=path_exit(op_px, rga, 2, 3, close) - COST)
    out.append(r)
for r in out: r["at_et"] = str(r["at_et"])
json.dump(out, open(sys.argv[2], "w"), indent=1, default=str)
