"""bursa_52w.py — Bursa "52-week high on volume" paper lane (MY terminal only).  2026-10-13

The only Bursa rule that passed the 2026-10-13 strategy search (research/bursa_strategy_search.py, 37 variants,
chosen on 2018–2022, judged on 2023→): a stock closing at a new 52-week high on ≥1.5× its 20-day volume keeps
outperforming for ~20 trading days (out-of-sample edge +1.96%/trade vs "buy anything", ±1.65; positive in 7/8 years).
Portfolio stress test (research/bursa_52w_portfolio.py, RM100k, 10 slots, 0.5% costs): with the market-regime filter
(equal-weight liquid Bursa above its 200-day) and a −12% stop → +10.3%/yr, max drop −27.9%, every year 2019–2026
positive; KLCI −0.4%/yr, equal-weight Bursa +5.2%/yr (DD −46%). Survivor-biased data and 8 portfolio variants tried →
treat as the best candidate to PAPER-trade, not as proof.

Rules (exactly as tested):
  signal  : yesterday's close ≥ highest close of the prior 252 sessions AND volume ≥ 1.5× prior 20-day average
  filters : price ≥ RM0.20 · median traded value (20d) ≥ RM500k · regime: equal-weight liquid index > its 200-day avg
  rank    : 6-month return, best first; 10 slots (BURSA_52W_SLOTS), each 1/10 of BURSA_52W_CAPITAL (RM100k), whole lots
  entry   : ~09:10 MYT next session (BURSA_52W_TIME) at the live price
  exit    : −12% stop, or the close of the 20th trading day (sell_by = entry + 28 calendar days)
Telegram (bursa bot) lists the buys; every signal is logged to bursa_52w_log.json. BURSA_52W=0 turns it off.
Paper only — never places an order.
"""
from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).parent
LOG = ROOT / "bursa_52w_log.json"
STATE = ROOT / "bursa_52w_state.json"
SID = "bursa52w"
SID_LT = "bursa52w_lt"
LOT = 100
_started = False


def _j(p: Path, d):
    try:
        return json.loads(p.read_text())
    except Exception:
        return d


def _bars(codes: list[str]) -> dict[str, pd.DataFrame]:
    import yfinance as yf
    out = {}
    for i in range(0, len(codes), 80):
        chunk = codes[i:i + 80]
        try:
            df = yf.download(chunk, period="2y", interval="1d", auto_adjust=True, group_by="ticker",
                             progress=False, threads=8)
        except Exception as e:
            print(f"[bursa_52w] download failed: {e!r}")
            continue
        for tk in chunk:
            try:
                x = df[tk].dropna(subset=["Close"]) if len(chunk) > 1 else df.dropna(subset=["Close"])
                if len(x) >= (60 if os.environ.get("BURSA_52W_YOUNG", "1") != "0" else 261):
                    out[tk] = x[["Open", "High", "Low", "Close", "Volume"]]
            except Exception:
                pass
        time.sleep(1)
    return out


def signals() -> dict:
    """Signals on the last COMPLETE session (today's bar dropped while Bursa is still trading)."""
    import bursa_universe
    codes = [c if c.endswith(".KL") else f"{c}.KL" for c in bursa_universe.universe()]
    bars = _bars(codes)
    if not bars:
        return {"error": "no price data"}
    C = pd.DataFrame({k: v["Close"] for k, v in bars.items()}).sort_index()
    V = pd.DataFrame({k: v["Volume"] for k, v in bars.items()}).reindex(C.index)
    today = pd.Timestamp(datetime.now().date())
    if C.index[-1].normalize() >= today and datetime.now().hour < 17:
        C, V = C.iloc[:-1], V.iloc[:-1]                    # today's bar is still forming
    val = (C * V).rolling(20).median().shift(1)
    liq = (C >= 0.20) & (val >= 500_000)
    ew = C.pct_change().where(liq.shift(1)).clip(-0.5, 0.5).mean(axis=1).fillna(0)
    idx = (1 + ew).cumprod()
    regime_ok = bool(idx.iloc[-1] > idx.rolling(200).mean().iloc[-1])
    hi = C.rolling(252).max().shift(1)
    if os.environ.get("BURSA_52W_YOUNG", "1") != "0":
        # 2026-10-24 (research/bursa_52w_v2_20261024.py): listings with 60–252 sessions use the HIGH SINCE LISTING
        # (they can never make a 52-week high, so BUSCAP 0455 +97% / other new ACE names were invisible).
        # Backtest: CAGR +10.3% → +14.1%, maxDD −27.9% → −26.2%, 8/8 years positive (gain mostly 2019).
        n = C.notna().cumsum()
        hi = hi.where(n > 252, C.cummax().shift(1).where(n >= 60))
    vavg = V.rolling(20).mean().shift(1)
    last = C.index[-1]
    sig = (C.loc[last] >= hi.loc[last]) & (V.loc[last] >= 1.5 * vavg.loc[last]) & liq.loc[last]
    rank = (C.loc[last] / C.shift(126).loc[last] - 1)
    picks = [{"ticker": tk, "close": round(float(C.loc[last, tk]), 3), "vol_x": round(float(V.loc[last, tk] / vavg.loc[last, tk]), 2),
              "ret_6m": round(float(rank[tk]) * 100, 1), "value_rm": round(float(val.loc[last, tk]))}
             for tk in sig[sig.fillna(False)].index]
    picks.sort(key=lambda r: -r["ret_6m"])
    return {"date": str(last.date()), "regime_ok": regime_ok, "regime_index_vs_200d":
            round(float(idx.iloc[-1] / idx.rolling(200).mean().iloc[-1] - 1) * 100, 1), "picks": picks}


def run_once(send: bool = True) -> dict:
    import paper_trades
    res = signals()
    if res.get("error"):
        return res
    log = _j(LOG, [])
    log.append({"at": datetime.now().isoformat(timespec="minutes"), **res})
    LOG.write_text(json.dumps(log[-400:], indent=1))
    # 2026-10-28 (research/bursa_portfolio2_20261028.py, 1,047 stocks 2018->): 20 slots of capital/20 while the
    # Bursa market filter is ON, HALF size (capital/40, up to 40 positions) while it is OFF instead of not buying at all.
    # Backtest: CAGR +17.7%/yr, maxDD -33%, 7/9 years up, 2023-> +86% vs equal-weight Bursa +24% (survivor-biased).
    slots = int(os.environ.get("BURSA_52W_SLOTS", "20"))
    capital = float(os.environ.get("BURSA_52W_CAPITAL", "100000"))   # 2026-11-04: short-term lane = minority (30%), long-term lane = 70%
    half_off = os.environ.get("BURSA_52W_OFF_MODE", "half") == "half"
    book = paper_trades._load()
    mine = [t for t in book if t.get("strategy_id") == SID and t.get("status") == "open"]
    held = {t["ticker"] for t in book if t.get("status") == "open"}
    realized = sum((float(t.get("exit_price") or 0) - float(t["entry_price"])) * float(t["qty"])
                   for t in book if t.get("strategy_id") == SID and t.get("status") == "closed")
    cash = capital + realized - sum(float(t["entry_price"]) * float(t["qty"]) for t in mine)
    opened, skipped = [], []
    if not res["regime_ok"] and not half_off:
        skipped.append(f"market filter OFF (Bursa equal-weight index {res['regime_index_vs_200d']:+.1f}% vs its 200-day) — no new buys")
    else:
        size_rm = (capital + realized) / (slots if res["regime_ok"] else 2 * slots)
        if not res["regime_ok"]:
            skipped.append(f"market filter OFF ({res['regime_index_vs_200d']:+.1f}% vs 200-day) — buying at HALF size")
        free = 2 * slots - len(mine)
        for p in res["picks"]:
            if free <= 0:
                skipped.append(f"{p['ticker']}: all slots full")
                continue
            if p["ticker"] in held:
                skipped.append(f"{p['ticker']}: already held")
                continue
            try:   # fill at the LIVE price, never yesterday's close (2026-10-10 stale-fill lesson)
                import bursa_paper
                live = (bursa_paper._live_prices([p["ticker"]]) or {}).get(p["ticker"])
            except Exception:
                live = None
            if not live:
                skipped.append(f"{p['ticker']}: no live price yet")
                continue
            p["close"] = round(float(live), 3)
            lots = int(min(size_rm, cash) // (p["close"] * LOT))
            if lots < 1:
                skipped.append(f"{p['ticker']}: not enough lane cash for one lot")
                continue
            t = paper_trades.add_trade(p["ticker"], p["close"], lots * LOT,
                                       source=f"Bursa 52-week high (vol {p['vol_x']}x, 6m {p['ret_6m']:+.0f}%)",
                                       direction="LONG", stop=round(p["close"] * 0.88, 3), strategy_id=SID,
                                       extra={"hold_days": 28, "exit_rule": "−12% stop or 20 trading days",
                                              "size_mode": "full" if res["regime_ok"] else "half (market filter off)"})
            if not t.get("id"):
                continue
            cash -= lots * LOT * p["close"]
            opened.append(p)
            free -= 1
    # 2026-11-04 LONG-TERM LANE (owner: "bursa focus majority on long term"). research/bursa_longterm_20261104.py: the SAME
    # 52-week-high-on-volume signal held 60/120/180 sessions PASSES the pass rule (hold 120: OOS 850 trades net +5.2%, edge +5.2
    # (±4.0), 70% yrs+; hold 180: +7.3% (±5.0)); trend+RS+low-vol stack passes at 180. Tested with NO stop -> the -25% stop here is
    # an untested disaster stop. Survivor-biased, wide bands, trades overlap in time -> trial. BURSA_LT=0 off.
    lt_opened = []
    if os.environ.get("BURSA_LT", "0") == "1":
        lt_cap = float(os.environ.get("BURSA_LT_CAPITAL", "70000"))
        lt_slots = int(os.environ.get("BURSA_LT_SLOTS", "20"))
        book = paper_trades._load()
        lt_open = [t for t in book if t.get("strategy_id") == SID_LT and t.get("status") == "open"]
        lt_held = {t["ticker"] for t in lt_open}
        lt_real = sum((float(t.get("exit_price") or 0) - float(t["entry_price"])) * float(t["qty"])
                      for t in book if t.get("strategy_id") == SID_LT and t.get("status") == "closed")
        lt_cash = lt_cap + lt_real - sum(float(t["entry_price"]) * float(t["qty"]) for t in lt_open)
        lt_size = (lt_cap + lt_real) / lt_slots
        for p in res["picks"]:
            if len(lt_open) + len(lt_opened) >= lt_slots or p["ticker"] in lt_held:
                continue
            try:
                import bursa_paper
                live = (bursa_paper._live_prices([p["ticker"]]) or {}).get(p["ticker"])
            except Exception:
                live = None
            if not live:
                continue
            px = round(float(live), 3)
            lots = int(min(lt_size, lt_cash) // (px * LOT))
            if lots < 1:
                continue
            t = paper_trades.add_trade(p["ticker"], px, lots * LOT,
                                       source=f"Bursa long-term (52-week high, vol {p['vol_x']}x, 6m {p['ret_6m']:+.0f}%)",
                                       direction="LONG", stop=round(px * 0.75, 3), strategy_id=SID_LT, horizon="LT",
                                       extra={"hold_days": 170, "exit_rule": "−25% stop or 120 trading days (~6 months)"})
            if t.get("id"):
                lt_cash -= lots * LOT * px
                lt_opened.append({**p, "close": px})
    if send and (opened or lt_opened or res["picks"]):
        try:
            import telegram_bridge
            L = [f"📈 BURSA 52-WEEK HIGH — {res['date']} · market filter {'ON ✅' if res['regime_ok'] else 'OFF ⛔'}"]
            for p in opened:
                L.append(f"🟢 BUY {p['ticker']} ~RM{p['close']} · vol {p['vol_x']}x · 6m {p['ret_6m']:+.0f}% · stop −12% · sell after 20 sessions")
            for p in lt_opened:
                L.append(f"🟢 LONG-TERM {p['ticker']} ~RM{p['close']} · 52-week high on {p['vol_x']}x vol · hold ~6 months · stop −25%")
            others = [p for p in res["picks"] if p not in opened]
            if others:
                L.append("Also at a 52-week high (not bought): " + ", ".join(p["ticker"] for p in others[:12]))
            L += skipped[:4]
            L.append("Backtest 2018–2026 (1,047 stocks, survivor-biased): +17.7%/yr, worst drop −33%; since 2023 +86% vs Bursa +24%. Unproven live. Paper only, not advice.")
            telegram_bridge.send("bursa", "\n".join(L))
        except Exception as e:
            print(f"[bursa_52w] telegram: {e!r}")
    return {"date": res["date"], "regime_ok": res["regime_ok"], "picks": len(res["picks"]), "opened": [p["ticker"] for p in opened], "lt_opened": [p["ticker"] for p in lt_opened]}


def _loop():
    at = os.environ.get("BURSA_52W_TIME", "09:10")
    while True:
        try:
            now = datetime.now()
            st = _j(STATE, {})
            if now.weekday() < 5 and now.strftime("%H:%M") >= at and now.hour < 16 and st.get("last") != str(now.date()):
                r = run_once()
                print(f"[bursa_52w] {r}")
                STATE.write_text(json.dumps({"last": str(now.date()), "result": r}))
        except Exception as e:
            print(f"[bursa_52w] run failed: {e!r}")
        time.sleep(120)


def start() -> None:
    global _started
    if _started or os.environ.get("XANTHUM_MARKET", "US") != "MY" or os.environ.get("BURSA_52W", "1") == "0":
        return
    _started = True
    threading.Thread(target=_loop, daemon=True, name="bursa-52w").start()
    print("[bursa_52w] started — 52-week-high-on-volume paper lane, weekdays ~09:10 MYT")


if __name__ == "__main__":
    print(json.dumps(signals(), indent=1)[:3000])
