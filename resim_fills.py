#!/usr/bin/env python3
"""resim_fills.py — one-off correction of paper trades that were "filled" outside tradable hours (2026-10-11, owner:
"remove all weekend fills — Bursa only in market hours, US only pre-market + regular").

For every paper trade whose entry time was NOT inside a tradable session (Bursa Mon-Fri 09:00-12:30 / 14:30-17:00 MYT,
US Mon-Fri 04:00-16:00 ET) it
  1. moves the fill to the OPEN of the first real session after the entry time (real daily bar, Yahoo),
  2. keeps the stop / targets at the same % distance from the new entry (same rule as paper_trades.add_trade),
  3. replays the daily bars from that day: stop first when one bar spans stop and target, a gap through a level exits at
     the open, Bursa 'sell_by' date exits at that day's open,
  4. keeps the old values in `original_fill` / `original_exit` and writes a backup before touching the file.
Trades closed manually / by a trailing stop, SHORTs and 3-6 month (LONG-horizon) trades are left alone. Daily bars can't
see intraday order, so this is an honest approximation, labelled `resim_note`.

    python3 resim_fills.py markets/my            # dry run (prints before/after)
    python3 resim_fills.py markets/my --write    # applies it (backup first)
"""
from __future__ import annotations

import json
import shutil
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import yfinance as yf

MYT, ET = ZoneInfo("Asia/Kuala_Lumpur"), ZoneInfo("America/New_York")


def in_session(tk: str, ts: str) -> bool:
    dt = datetime.strptime(ts[:16], "%Y-%m-%d %H:%M").replace(tzinfo=MYT)
    if tk.endswith(".KL"):
        hm = dt.hour * 60 + dt.minute
        return dt.weekday() < 5 and (540 <= hm < 750 or 870 <= hm < 1020)
    e = dt.astimezone(ET)
    hm = e.hour * 60 + e.minute
    return e.weekday() < 5 and 240 <= hm < 960


def next_session_day(tk: str, ts: str) -> str:
    """Calendar date (market-local) of the first session open at/after ts."""
    dt = datetime.strptime(ts[:16], "%Y-%m-%d %H:%M").replace(tzinfo=MYT)
    if tk.endswith(".KL"):
        local = dt
        open_hm = 540
    else:
        local = dt.astimezone(ET)
        open_hm = 570                                   # regular open 09:30 ET (daily bars only give the regular open)
    hm = local.hour * 60 + local.minute
    day = local.date()
    if hm >= open_hm:                                   # today's open already passed -> next weekday
        day += timedelta(days=1)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return day.strftime("%Y-%m-%d")


def pnl(t: dict) -> float:
    if t.get("status") == "open" or not t.get("exit_price"):
        return 0.0
    return (float(t["exit_price"]) - float(t["entry_price"])) * float(t["qty"])


def main() -> None:
    folder = Path(sys.argv[1])
    write = "--write" in sys.argv
    f = folder / "paper_trades.json"
    trades = json.loads(f.read_text())
    cand = []
    for t in trades:
        tk = t["ticker"]
        if (t.get("direction") or "LONG").upper() != "LONG" or (t.get("horizon") or "SHORT").upper() == "LONG":
            continue
        if t.get("original_fill") or "live" in str(t.get("fill_quality", "")):
            continue                                    # already corrected to a real price earlier
        if in_session(tk, t["entry_date"]):
            continue
        if t["status"] == "closed" and t.get("close_reason") not in ("stop", "target", None) and not str(t.get("close_reason", "")).startswith("sell-by"):
            continue                                    # manual / trailing exits: leave alone
        cand.append(t)
    print(f"{folder}: {len(trades)} trades, {len(cand)} filled outside tradable hours")
    if not cand:
        return
    tks = sorted({t["ticker"] for t in cand})
    start = min(t["entry_date"][:10] for t in cand)
    bars = {}
    for i in range(0, len(tks), 40):
        d = yf.download(tks[i:i + 40], start=(datetime.strptime(start, "%Y-%m-%d") - timedelta(days=5)).strftime("%Y-%m-%d"),
                        progress=False, auto_adjust=False, group_by="ticker", threads=False)
        for tk in tks[i:i + 40]:
            try:
                x = (d[tk] if len(tks[i:i + 40]) > 1 else d[tk]).dropna(subset=["Close"])
                bars[tk] = x
            except Exception:
                pass
    before = sum(pnl(t) for t in cand)
    changed, skipped, dropped = [], [], []
    for t in cand:
        tk = t["ticker"]
        b = bars.get(tk)
        if b is None or b.empty:
            skipped.append((tk, "no price data"))
            continue
        fday = next_session_day(tk, t["entry_date"])
        _sb = str(t.get("sell_by") or "")[:10]
        if _sb and _sb <= fday:                         # sell-by date already passed when the market opened: invalid trade
            t["_drop"] = True
            dropped.append(tk)
            continue
        idx = b.index.strftime("%Y-%m-%d")
        sub = b[idx >= fday]
        if sub.empty:
            skipped.append((tk, "session not in data yet"))                # e.g. next open hasn't happened
            continue
        old = {"entry_price": t["entry_price"], "entry_date": t["entry_date"], "stop": t.get("stop"),
               "target_1": t.get("target_1"), "target_2": t.get("target_2"), "status": t["status"],
               "exit_price": t.get("exit_price"), "exit_date": t.get("exit_date"), "close_reason": t.get("close_reason")}
        new_in = round(float(sub.iloc[0]["Open"]), 4)
        k = new_in / float(t["entry_price"])
        stop = round(float(t["stop"]) * k, 4) if t.get("stop") else None
        t1 = round(float(t["target_1"]) * k, 4) if t.get("target_1") else None
        t2 = float(t["target_2"]) * k if t.get("target_2") else None
        sell_by = str(t.get("sell_by") or "")[:10]
        ex_price = ex_day = reason = None
        for n, (dt_, r) in enumerate(sub.iterrows()):
            day = dt_.strftime("%Y-%m-%d")
            o, h, l = round(float(r["Open"]), 4), round(float(r["High"]), 4), round(float(r["Low"]), 4)   # Yahoo float32 noise
            if sell_by and day >= sell_by and n > 0:
                ex_price, ex_day, reason = o, day, "sell-by date (before report)"
                break
            if stop and (o <= stop if n > 0 else False):
                ex_price, ex_day, reason = o, day, "stop"
                break
            if stop and l <= stop:
                ex_price, ex_day, reason = stop, day, "stop"
                break
            if t1 and (o >= t1 if n > 0 else False):
                ex_price, ex_day, reason = o, day, "target"
                break
            if t1 and h >= t1:
                ex_price, ex_day, reason = t1, day, "target"
                break
        t["original_fill"] = old
        t["entry_price"] = round(new_in, 4)
        t["entry_date"] = f"{sub.index[0].strftime('%Y-%m-%d')} {'09:00' if tk.endswith('.KL') else '22:30'}"
        t["notional"] = round(new_in * float(t["qty"]), 2)
        t["stop"] = round(stop, 4) if stop else None
        t["target_1"] = round(t1, 4) if t1 else None
        t["target_2"] = round(t2, 4) if t2 else None
        t["fill_quality"] = "re-filled at next session open (resim_fills 2026-10-11)"
        if ex_price is not None:
            t["status"], t["exit_price"], t["close_reason"] = "closed", round(ex_price, 4), reason
            t["exit_date"] = f"{ex_day} 12:00"
        else:
            t["status"], t["exit_price"], t["exit_date"], t["close_reason"] = "open", None, None, None
        t["resim_note"] = "daily-bar replay: stop first, gaps exit at the open; was filled outside tradable hours"
        changed.append((tk, old, t))
    after = sum(pnl(t) for _, _, t in changed)
    print(f"re-filled {len(changed)}, skipped {len(skipped)}: {skipped[:6]}; REMOVED (invalid, sell-by already passed): {dropped}")
    print(f"realized P&L of those trades: before {before:+,.0f} -> after {after:+,.0f}")
    for tk, o, t in changed:
        st = f"{o['status']}->{t['status']}"
        print(f"  {tk:8} in {o['entry_price']} -> {t['entry_price']}  {st:14} exit {o.get('exit_price')} -> {t.get('exit_price')} {t.get('close_reason') or ''}")
    if write:
        shutil.copy(f, folder / "paper_trades_backup_20261011_before_resim.json")
        f.write_text(json.dumps([t for t in trades if not t.get("_drop")], indent=2, default=str))
        print("written (backup: paper_trades_backup_20261011_before_resim.json)")
    else:
        print("dry run — add --write to apply")


if __name__ == "__main__":
    main()
