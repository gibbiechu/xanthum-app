"""earnings_watch.py — "next SMCI / Tesla" earnings watch (US terminal). 2026-10-21. INFO ONLY: no trades, no gate.

Upcoming reports come from Moomoo OpenD get_earnings_calendar (read-only; max 6 days per call, so it loops windows
over the next EARN_WATCH_DAYS=21 days). Each name is profiled from XANTHUM's own history (backtest_data_us/earn_dates.json
= SEC 8-K 2.02 times + daily bars): average |move| on the reaction day, biggest up/down, relative strength, IV rank
from the calendar. Score = how SMCI/TSLA-like the stock is (big historical reactions, high IV, strong 6m strength).
Size of the move is predictable, direction is not (10-21 study) — the list says so. Output: earnings_watch.json.
EARN_WATCH=0 off. Python earnings_watch.py = run once and print.
"""
from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).parent
OUT = ROOT / "earnings_watch.json"
DATA = ROOT / "backtest_data_us" if (ROOT / "backtest_data_us").exists() else Path(__file__).resolve().parent / "backtest_data_us"   # 2026-10-25: terminal folder has no research data
_started = False


def _calendar(days: int) -> list[dict]:
    import moomoo_data as md
    out, seen = [], set()
    start = datetime.now()
    for off in range(0, days, 7):
        a = (start + timedelta(days=off)).strftime("%Y-%m-%d")
        b = (start + timedelta(days=min(off + 6, days))).strftime("%Y-%m-%d")
        d, _ = md.call("get_earnings_calendar", md._ft().Market.US, begin_date=a, end_date=b)
        for r in md.rows(d, 500):
            k = (r.get("security"), r.get("earnings_date"))
            if k not in seen:
                seen.add(k)
                out.append(r)
    return out


def _profiles(tickers: set[str]) -> dict:
    hist = json.loads((DATA / "earn_dates.json").read_text())
    px = {}
    for f in sorted(DATA.glob("px_*.pkl")):
        for tk, df in pd.read_pickle(f).items():
            if tk in tickers and tk in hist:
                px[tk] = df
    prof = {}
    for tk, df in px.items():
        c = df["Close"].dropna()
        if getattr(c.index, "tz", None) is not None:
            c.index = c.index.tz_localize(None)
        mv = []
        for ts in hist[tk]:
            t = pd.Timestamp(ts).tz_convert("America/New_York")
            day = pd.Timestamp(t.date())
            if t.hour * 60 + t.minute >= 9 * 60 + 30:
                day = day + pd.Timedelta(days=1)
            i = c.index.searchsorted(day)
            if 0 < i < len(c):
                mv.append(float(c.iloc[i] / c.iloc[i - 1] - 1))
        if len(mv) < 6:
            continue
        s = pd.Series(mv)
        r6 = float(c.iloc[-1] / c.iloc[-127] - 1) if len(c) > 130 else None
        prof[tk] = {"n": len(mv), "avg_abs": round(float(s.abs().mean()) * 100, 1),
                    "best": round(float(s.max()) * 100, 1), "worst": round(float(s.min()) * 100, 1),
                    "up_pct": round(float((s > 0).mean()) * 100), "ret_6m": None if r6 is None else round(r6 * 100)}
    return prof


def build() -> dict:
    days = int(os.environ.get("EARN_WATCH_DAYS", "21"))
    cal = _calendar(days)
    if not cal:
        return {"error": "no calendar data (OpenD down?)", "at": datetime.now().isoformat(timespec="minutes")}
    tks = {str(r["security"]).replace("US.", "") for r in cal if r.get("security")}
    prof = _profiles(tks)
    rows = []
    for r in cal:
        tk = str(r.get("security", "")).replace("US.", "")
        cap = float(r.get("market_cap") or 0)
        if cap < 1e9:
            continue
        p = prof.get(tk)
        ivr = r.get("iv_rank")
        try:
            ivr = float(ivr)
        except Exception:
            ivr = None
        score = 0.0
        if p:
            score += min(p["avg_abs"], 15) / 3                       # up to 5
            score += 1.5 if p["best"] >= 15 else 0
            score += 1.0 if (p["ret_6m"] or 0) >= 30 else 0
        if ivr is not None:
            score += ivr / 50                                         # up to 2
        rows.append({"ticker": tk, "name": r.get("name"), "date": r.get("earnings_date"), "when": r.get("pub_type"),
                     "period": r.get("period_text"), "price": r.get("price"), "cap_b": round(cap / 1e9, 1),
                     "iv_rank": ivr, "eps_est": r.get("eps_predict"), "profile": p, "score": round(score, 1)})
    rows.sort(key=lambda x: -x["score"])
    res = {"at": datetime.now().isoformat(timespec="minutes"), "count": len(rows), "top": rows[:25],
           "note": "Size of the earnings move is predictable, direction is not. Info only — not a signal."}
    OUT.write_text(json.dumps(res, indent=1, default=str))
    # 2026-10-28: FULL calendar (every >=$1B name, not just the top 25) for intel.earnings_flag + earnings_radar
    # (VRT +14% pre-market / MSFT after-close report were invisible: neither was in the top-25 list).
    full = {}
    for x in rows:
        if x.get("date"):
            full.setdefault(x["ticker"], x)
    (ROOT / "earnings_calendar.json").write_text(json.dumps({"at": res["at"], "rows": full}, default=str))
    return res


def _loop():
    while True:
        try:
            if datetime.now().weekday() < 5 and datetime.now().hour >= 7:
                st = OUT.exists() and datetime.fromtimestamp(OUT.stat().st_mtime).date() == datetime.now().date()
                if not st:
                    r = build()
                    print(f"[earnings_watch] {r.get('count', r.get('error'))}")
        except Exception as e:
            print(f"[earnings_watch] {e!r}")
        time.sleep(3600)


def start() -> None:
    global _started
    if _started or os.environ.get("XANTHUM_MARKET", "US") != "US" or os.environ.get("EARN_WATCH", "1") == "0":
        return
    _started = True
    threading.Thread(target=_loop, daemon=True, name="earn-watch").start()


if __name__ == "__main__":
    r = build()
    for x in r.get("top", [])[:15]:
        print(x["ticker"], x["date"], x["when"], x["score"], x["profile"])
    if r.get("error"):
        print(r["error"])
