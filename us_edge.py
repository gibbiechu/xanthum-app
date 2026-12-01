"""us_edge.py — the two US rules that PASSED the 2026-10-13 strategy search, paper-traded live (US terminal only).

research/us_strategy_search.py (976 largest US stocks, 2015-06→2026-10, next-open fills, 0.2% cost, edge vs "buy anything"
the same month, month-clustered bands, rules fixed before the run; IS 2016-21, OOS 2022→):
  SHOCK : close ≥ +8% on ≥ 2× 20-day volume → buy next open, hold 20 sessions.
          OOS 3,033 trades: net +2.64%/trade, 56% win, edge +1.16% (±0.99), 75% of years positive.
          (= the "market-confirmed shock" link of catalyst_chain — MRNA's Aug 19 / Sep 21 days.)
  DIP   : RSI(2) < 10 while price > 200-day and 50-day > 200-day → buy next open, hold 10 sessions.
          OOS 21,431 trades: net +0.68%, 53% win, edge +0.55% (±0.32), 11/11 years positive.
For comparison the Morning Scan's own chart rules had NO edge there: trend rule −0.21, 20-day breakout −0.12 (OOS edge).
Survivor-biased data (today's stocks) → treat as the best paper candidates, not proof.

Live: weekdays at US_EDGE_TIME (07:25 local) on yesterday's complete bar. Liquid = price ≥ $5 and median $ volume ≥ $20M.
SHOCK ranked by volume ratio, DIP by lowest RSI(2); max US_EDGE_PER_DAY (3) new each, max US_EDGE_MAX_OPEN (8) open each.
$US_EDGE_USD (1,000) per trade, entry via paper_trades.add_trade (live price; queued until the US session opens),
disaster stop −25% (the tested rule has none), sell_by = entry + 28 / 14 calendar days. strategy_id "edge:shock" /
"edge:dip" → Paper Trade category "US edge". Telegram top5 once a day. US_EDGE=0 off. Paper only — never an order.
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
STATE = ROOT / "us_edge_state.json"
LOG = ROOT / "us_edge_log.json"
_started = False


def _j(p, d):
    try:
        return json.loads(Path(p).read_text())
    except Exception:
        return d


def universe(limit=None) -> list[str]:
    """Same universe as the backtest: the ~1,000 largest US stocks (SEC size order)."""
    ct = _j(ROOT / "sec_cache" / "company_tickers.json", {}) or _j(Path(__file__).resolve().parent / "sec_cache" / "company_tickers.json", {})
    rows = list(ct.values()) if isinstance(ct, dict) else ct
    out = []
    for r in rows:
        t = str(r.get("ticker", "")).upper()
        if not t or "-" in t or "." in t or (len(t) == 5 and t[-1] in "WRUFY") or t in out:
            continue
        out.append(t)
        if len(out) >= int(limit or os.environ.get("US_EDGE_UNIVERSE", "1000")):
            break
    return out


def signals() -> dict:
    import yfinance as yf
    # 2026-11-04 WHOLE MARKET (owner: "any stock that can earn money I don't mind"): scan up to US_EDGE_WIDE (3000) names.
    # The 1,000 largest stay the TESTED universe; names ranked beyond it are traded only by the separate untested
    # "wide:" lanes (and by DIP, which passed the 10-20 mid-cap test). US_EDGE_WIDE=0 = old behaviour.
    core = set(universe())
    wide_n = int(os.environ.get("US_EDGE_WIDE", "3000"))
    tks = universe(wide_n) if wide_n > len(core) else list(core)
    if os.environ.get("US_EDGE_ETFS", "1") != "0":
        import etf_universe
        tks = tks + [e for e in etf_universe.ETFS if e not in tks]
    frames = {}
    for i in range(0, len(tks), 150):
        ch = tks[i:i + 150]
        try:
            df = yf.download(ch, period="2y", interval="1d", auto_adjust=True, group_by="ticker", progress=False, threads=8)
        except Exception as e:
            print(f"[us_edge] download: {e!r}")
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
        et_now = datetime.now(ZoneInfo("America/New_York"))
        if C.index[-1].date() >= et_now.date() and et_now.hour < 16:
            C, V = C.iloc[:-1], V.iloc[:-1]           # today's bar still forming
    except Exception:
        pass
    last = C.index[-1]
    dv = (C * V).rolling(20).median().shift(1).loc[last]
    liq = (C.loc[last] >= 5) & (dv >= 20e6)
    r1 = C.pct_change(fill_method=None).loc[last]
    vx = (V / V.rolling(20).mean().shift(1)).loc[last]
    d = C.diff()
    g2 = d.clip(lower=0).ewm(alpha=0.5, adjust=False).mean()
    l2 = (-d.clip(upper=0)).ewm(alpha=0.5, adjust=False).mean()
    rsi2 = (100 - 100 / (1 + g2 / l2.replace(0, np.nan))).loc[last]
    s50, s200 = C.rolling(50).mean().loc[last], C.rolling(200).mean().loc[last]
    px = C.loc[last]
    import etf_universe
    power = []
    if os.environ.get("US_EDGE_POWER", "0") != "0":   # 2026-11-10 re-test on fresh data: POWER no longer passes (OOS edge +1.86 ±2.20) → off; =1 restores
        try:
            import power_setup
            pf = power_setup.flags(C, V).loc[last]
            for t in C.columns:
                if pf.get(t) and liq.get(t) and not etf_universe.is_etf(t):
                    power.append({"ticker": t, "close": round(float(px[t]), 2), "kind": pf[t],
                                  "chg": round(float(r1[t]) * 100, 1), "vol_x": round(float(vx[t]), 1)})
        except Exception as e:
            print(f"[us_edge] power: {e!r}")
    _pw = {p["ticker"] for p in power}
    # 2026-10-20 ROUND 3 (research/us_setups_round3_20261020.py, hold 60 sessions, OOS 2022→, survivor-biased list):
    #   V-REVERSAL  ≥25% below its 60d high yesterday, today +8% on 2x vol → +14.7%/trade, 67% win, edge +7.4 (±5.5), 92% yrs
    #   SMALL SHOCK +8% on 2x vol in a $20–60M/day name                    → +9.7%/trade, 64% win, edge +5.2 (±3.0), 75% yrs
    #   RS LEADER   6-month return top 5% of liquid stocks, new 52w high, SPY > 50d → +8.1%/trade, 58% win, edge +3.7 (±2.7)
    # All robust to nearby parameter changes (_sens_round3.py). V-REVERSAL is the most exposed to survivor bias.
    vrev, small, rsl = [], [], []
    if os.environ.get("US_EDGE_ROUND3", "1") != "0":
        try:
            dd60 = (C / C.rolling(60).max() - 1).shift(1).loc[last]
            r126 = C.pct_change(126, fill_method=None).loc[last]
            hi252 = C.rolling(252).max().shift(1).loc[last]
            spy_ok50 = False
            try:
                _sp = yf.download("SPY", period="6mo", interval="1d", auto_adjust=True, progress=False)["Close"].squeeze().dropna()
                _sp = _sp[_sp.index <= last]
                spy_ok50 = bool(_sp.iloc[-1] > _sp.iloc[-50:].mean())
            except Exception:
                pass
            liq_st = [t for t in C.columns if liq.get(t) and not etf_universe.is_etf(t)]
            rk = r126[liq_st].rank(pct=True)
            for t in liq_st:
                if t in _pw:
                    continue
                is_shock = r1.get(t, 0) >= 0.08 and vx.get(t, 0) >= 2
                row = {"ticker": t, "close": round(float(px[t]), 2), "chg": round(float(r1[t]) * 100, 1), "vol_x": round(float(vx[t]), 1)}
                if is_shock and float(dd60.get(t, 0)) <= -0.25:
                    vrev.append({**row, "dd60": round(float(dd60[t]) * 100, 1)})
                elif is_shock and float(dv.get(t, 0)) <= 60e6:
                    small.append(row)
                elif spy_ok50 and float(rk.get(t, 0)) >= 0.95 and np.isfinite(hi252.get(t, np.nan)) and px[t] >= hi252[t]:
                    rsl.append({**row, "r126": round(float(r126[t]) * 100, 1)})
        except Exception as e:
            print(f"[us_edge] round3: {e!r}")
    vrev.sort(key=lambda r: r["dd60"]); small.sort(key=lambda r: -r["vol_x"]); rsl.sort(key=lambda r: -r["r126"])
    _pw |= {p["ticker"] for p in vrev + small}
    shock = [{"ticker": t, "close": round(float(px[t]), 2), "chg": round(float(r1[t]) * 100, 1), "vol_x": round(float(vx[t]), 1)}
             for t in C.columns if liq.get(t) and r1.get(t, 0) >= 0.08 and vx.get(t, 0) >= 2 and not etf_universe.is_etf(t)
             and t not in _pw]
    # 2026-10-18 refinement (research/us_swing_refine_20261018.py): plain DIP OOS edge +0.55%; LEADER DIP — also beat SPY by
    # >=10% over 60 days AND the market itself pulled back (SPY 5d < -1%) — OOS edge +1.47% (±0.78), 11/11 years positive.
    # US_EDGE_DIP_MODE=plain restores the old rule.
    spy = None
    try:
        sp = yf.download("SPY", period="1y", interval="1d", auto_adjust=True, progress=False)["Close"].squeeze().dropna()
        sp = sp[sp.index <= last]
        spy = {"r5": float(sp.iloc[-1] / sp.iloc[-6] - 1), "r60": float(sp.iloc[-1] / sp.iloc[-61] - 1)}
    except Exception as e:
        print(f"[us_edge] SPY: {e!r}")
    r60 = C.pct_change(60, fill_method=None).loc[last]
    leader = os.environ.get("US_EDGE_DIP_MODE", "leader") != "plain"

    def _dip_ok(t):
        if not (liq.get(t) and rsi2.get(t, 99) < 10 and px[t] > s200[t] and s50[t] > s200[t]):
            return False
        if not leader:
            return True
        return bool(spy and spy["r5"] < -0.01 and (float(r60.get(t, 0)) - spy["r60"]) >= 0.10)
    dip = [{"ticker": t, "close": round(float(px[t]), 2), "rsi2": round(float(rsi2[t]), 1),
            "rs60": round((float(r60.get(t, 0)) - (spy or {}).get("r60", 0)) * 100, 1)}
           for t in C.columns if _dip_ok(t) and not etf_universe.is_etf(t)]
    # 2026-10-18 ETF test (research/etf_setup_test_20261018.py, 77 unleveraged ETFs): ETF DIP — RSI(2) < 10, ETF > 200-day,
    # 50-day > 200-day, and SPY itself fell > 1% in 5 days → hold 10. OOS 1,138 trades, edge +0.66% (±0.58), 73% of years;
    # with RS60 ≥ +5% vs SPY ("leader") OOS edge +1.13% (±0.93). ETF shock / breakout / momentum / rotation-IN had NO edge.
    etf = []
    if spy and spy["r5"] < -0.01:
        for t in C.columns:
            if etf_universe.is_etf(t) and float(dv.get(t) or 0) >= 20e6 and rsi2.get(t, 99) < 10 and px[t] > s200[t] and s50[t] > s200[t]:
                rs = round((float(r60.get(t, 0)) - spy["r60"]) * 100, 1)
                etf.append({"ticker": t, "close": round(float(px[t]), 2), "rsi2": round(float(rsi2[t]), 1), "rs60": rs,
                            "leader": rs >= 5})
    etf.sort(key=lambda r: -r["rs60"])
    # 2026-11-10 ROUND 5 (research/us_round5_20261110.py, data to 2026-11-09, hold 20 sessions, OOS 2022→, survivor-biased):
    #   WASHOUT   stock −8% or worse in 5 days WHILE the median stock is −3% or worse, still above its 200-day
    #             → OOS 1,580 trades +4.5%/trade, 64% win, edge +3.57 (±2.39), IS +3.55, 90% of years
    #   OVERSOLD LEADER  RSI(14) < 35, 6-month strength top 30%, S&P down > 1% in 5 days
    #             → OOS 1,798 trades +3.4%/trade, 58% win, edge +3.09 (±1.55), IS +2.03, 100% of years
    # Both are "market-wide selling hits a good stock" setups (same family as LEADER DIP). US_EDGE_ROUND5=0 off.
    washout, oversold = [], []
    if os.environ.get("US_EDGE_ROUND5", "1") != "0":
        try:
            r5s = C.pct_change(5, fill_method=None).loc[last]
            liq_core = [t for t in C.columns if liq.get(t) and t in core and not etf_universe.is_etf(t)]
            med5 = float(r5s[liq_core].median())
            g14 = d.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean(); l14 = (-d.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
            rsi14 = (100 - 100 / (1 + g14 / l14.replace(0, np.nan))).loc[last]
            rk6 = C.pct_change(126, fill_method=None).loc[last][liq_core].rank(pct=True)
            for t in liq_core:
                row = {"ticker": t, "close": round(float(px[t]), 2), "r5": round(float(r5s[t]) * 100, 1)}
                if med5 <= -0.03 and float(r5s[t]) <= -0.08 and px[t] > s200[t]:
                    washout.append({**row, "med5": round(med5 * 100, 1)})
                elif spy and spy["r5"] < -0.01 and float(rsi14.get(t, 99)) < 35 and float(rk6.get(t, 0)) >= 0.7:
                    oversold.append({**row, "rsi14": round(float(rsi14[t]), 0), "rank": round(float(rk6[t]) * 100)})
            washout.sort(key=lambda r: r["r5"]); oversold.sort(key=lambda r: -r["rank"])
            _r5 = {p["ticker"] for p in washout + oversold}
            dip = [p for p in dip if p["ticker"] not in _r5]
        except Exception as e:
            print(f"[us_edge] round5: {e!r}")
    # 2026-11-15 ROUND 8 (research/us_round8_20261115.py + all_lanes_20261115.py, sealed 2016-24 + ONE unseal 2025-26):
    #   DIP AFTER A REPORT = a tested dip (washout / oversold leader / leader dip) within ~5 sessions after the company's
    #   earnings 8-K (item 2.02). OOS 2022-24 edge +5.40 (±2.02), IS +3.15, 2025 +2.1 / 2026 +2.8; live exits TP +5% →
    #   80% win, +2.2% per trade. Owner rule: only new setups averaging > 2% per trade go live. US_EDGE_POSTEARN=0 off.
    postearn = []
    if os.environ.get("US_EDGE_POSTEARN", "1") != "0":
        try:
            import signals as _sg
            seen = set()
            for src, rows in (("washout", washout), ("oversold", oversold), ("leader dip", dip)):
                for r in rows:
                    t = r["ticker"]
                    if t in seen or t not in core or etf_universe.is_etf(t):
                        continue
                    seen.add(t)
                    f = _sg.recent_8k(t, days=8) or []
                    er = [x for x in f if "2.02" in (x.get("items") or "")]
                    if er:
                        postearn.append({**r, "from": src, "report": er[0].get("date", "")})
            _pe = {p["ticker"] for p in postearn}
            washout = [p for p in washout if p["ticker"] not in _pe]
            oversold = [p for p in oversold if p["ticker"] not in _pe]
            dip = [p for p in dip if p["ticker"] not in _pe]
        except Exception as e:
            print(f"[us_edge] postearn: {e!r}")
    shock.sort(key=lambda r: -r["vol_x"])
    power.sort(key=lambda r: ({"chain": 0, "flag": 1, "htf": 2}[r["kind"]], -r["vol_x"]))
    dip.sort(key=lambda r: -r["rs60"] if leader else r["rsi2"])
    # tested lanes keep only core names; the rest go to the untested wide lane (rsl needs the core rank -> core only)
    wide = []
    def _split(rows, kind):
        keep = []
        for r in rows:
            if r["ticker"] in core or etf_universe.is_etf(r["ticker"]):
                keep.append(r)
            elif kind != "rsl":
                wide.append({**r, "kind": kind})
        return keep
    power = _split(power, "power"); vrev = _split(vrev, "vrev"); small = _split(small, "small"); shock = _split(shock, "shock")
    rsl = _split(rsl, "rsl")
    wide.sort(key=lambda r: -float(r.get("vol_x", 0)))
    return {"date": str(last.date()), "wide": wide, "power": power, "vrev": vrev, "small": small, "rsl": rsl, "shock": shock, "dip": dip, "etf": etf, "washout": washout, "oversold": oversold, "postearn": postearn, "scanned": len(C.columns),
            "spy_r5": round(spy["r5"] * 100, 2) if spy else None}


def _card(p, lane, why, tp, stopf):
    """Show the pick as a card under 'Also flagged today' (engine_log) with entry / stop / take-profit (2026-11-05)."""
    try:
        import engine_log
        c = float(p["close"])
        lv = {"entry": c, "stop": round(c * stopf, 2), "t1": (round(c * (1 + tp), 2) if tp else None), "t2": None}
        engine_log.log(p["ticker"], f"US edge ({lane})", "BUY", why, levels=lv)
    except Exception as e:
        print(f"[us_edge] card: {e!r}")


def run_once(send: bool = True) -> dict:
    import paper_trades
    res = signals()
    if res.get("error"):
        return res
    log = _j(LOG, [])
    log.append({"at": datetime.now().isoformat(timespec="minutes"), "date": res["date"],
                "power": res.get("power", [])[:20], "vrev": res.get("vrev", [])[:20], "small": res.get("small", [])[:20],
                "rsl": res.get("rsl", [])[:20], "shock": res["shock"][:20], "dip": res["dip"][:30], "etf": res.get("etf", [])[:20],
                "washout": res.get("washout", [])[:20], "oversold": res.get("oversold", [])[:20],
                "postearn": res.get("postearn", [])[:20]})
    LOG.write_text(json.dumps(log[-300:], indent=1))
    usd = float(os.environ.get("US_EDGE_USD", "1000"))
    # 2026-11-10 take-profit per lane (research/us_tp_winrate_20261110.py, OOS 2022→, TP hit on the day's high):
    #   washout +5% → 80% win, +1.9%/trade · oversold +4% → 78%, +1.1% · V-reversal +6% → 90%, +3.1% · small shock +5% → 86%, +2.1%
    #   RS leader +6% → 81%, +1.4%. (A random stock with +3% TP already wins 75%: the high win rate comes from the exit;
    #   the edge is the average per trade. Losses are larger than wins — worst 5% of trades ≈ −12…−26%.)  US_EDGE_TP=0 = no TP.
    TPS = {"postearn": 0.05, "washout": 0.05, "oversold": 0.04, "vrev": 0.06, "small": 0.05, "rsl": 0.06, "power": 0.08}
    if os.environ.get("US_EDGE_TP", "1") in ("0", "0.0"):
        TPS = {}
    TP_LANES = tuple(TPS)
    per_day = int(os.environ.get("US_EDGE_PER_DAY", "5"))
    max_open = int(os.environ.get("US_EDGE_MAX_OPEN", "20"))
    book = paper_trades._load()
    held = {t["ticker"] for t in book if t.get("status") == "open"}
    opened = {"postearn": [], "power": [], "vrev": [], "small": [], "rsl": [], "shock": [], "dip": [], "etf": [], "washout": [], "oversold": []}
    SESS = {"postearn": 20, "power": 40, "vrev": 60, "small": 60, "rsl": 60, "shock": 20, "dip": 10, "etf": 10, "washout": 20, "oversold": 20}
    STOP = {"vrev": 0.65, "small": 0.65, "rsl": 0.65}      # 60-session lanes: −35% disaster stop (tested with none)
    for lane, hold_days, key in (("postearn", 28, "r5"), ("washout", 28, "r5"), ("oversold", 28, "r5"), ("power", 56, "chg"), ("vrev", 84, "chg"), ("small", 84, "chg"), ("rsl", 84, "r126"),
                                 ("shock", 28, "chg"), ("dip", 14, "rsi2"), ("etf", 14, "rsi2")):
        if lane == "shock" and os.environ.get("US_EDGE_SHOCK", "0") == "0":
            continue          # 2026-11-10: plain SHOCK failed the re-test (58% of years positive) → no new trades; =1 restores
        mine = [t for t in book if t.get("strategy_id") == f"edge:{lane}" and t.get("status") == "open"]
        room = max(0, min(per_day, max_open - len(mine)))
        for p in res.get(lane, []):
            if room <= 0:
                break
            if p["ticker"] in held:
                continue
            qty = round(usd / p["close"], 4)
            if lane == "postearn":
                why = f"US edge · DIP AFTER A REPORT ({p.get('from')}, earnings 8-K {p.get('report')}) — tested 80% win with +5% take profit, hold 20 sessions"
            elif lane == "washout":
                why = f"US edge · WASHOUT {p['r5']}% in 5 days while the median stock fell {p['med5']}%, still above its 200-day — hold 20 sessions"
            elif lane == "oversold":
                why = f"US edge · OVERSOLD LEADER RSI(14) {p['rsi14']:.0f}, 6-month strength top {100 - p['rank']}%, market pulled back — hold 20 sessions"
            elif lane == "vrev":
                why = f"US edge · V-REVERSAL {p['dd60']}% off its 60d high, then +{p['chg']}% on {p['vol_x']}x vol — hold 60 sessions"
            elif lane == "small":
                why = f"US edge · SMALL SHOCK +{p['chg']}% on {p['vol_x']}x vol in a smaller name — hold 60 sessions"
            elif lane == "rsl":
                why = f"US edge · RS LEADER top 5% 6-month strength (+{p['r126']}%), new 52-week high — hold 60 sessions"
            elif lane == "power":
                import power_setup
                why = f"US edge · POWER {power_setup.LABEL[p['kind']]} (+{p['chg']}% on {p['vol_x']}x vol) — hold 40 sessions"
            else:
              why = (f"US edge · SHOCK +{p['chg']}% on {p['vol_x']}x volume — hold 20 sessions" if lane == "shock"
                   else f"US edge · ETF DIP RSI(2) {p['rsi2']}, {p.get('rs60'):+}% vs S&P over 60d, market pulled back — hold 10 sessions"
                   if lane == "etf"
                   else f"US edge · LEADER DIP RSI(2) {p['rsi2']}, beat S&P by {p.get('rs60')}% over 60d, market pulled back — hold 10 sessions")
            t = paper_trades.add_trade(p["ticker"], p["close"], qty, source=why, direction="LONG",
                                       stop=round(p["close"] * STOP.get(lane, 0.75), 2), strategy_id=f"edge:{lane}",
                                       target_1=(round(p["close"] * (1 + TPS[lane]), 2) if lane in TP_LANES else None),
                                       extra={"hold_days": hold_days, "full_tp": lane in TP_LANES,
                                              "exit_rule": (f"take profit +{int(TPS[lane]*100)}% · " if lane in TP_LANES else "") + f"time exit ({SESS[lane]} sessions) · −{round((1 - STOP.get(lane, 0.75)) * 100)}% disaster stop"})
            if t.get("id"):
                opened[lane].append(p)
                held.add(p["ticker"])
                room -= 1
                _card(p, lane, why, TPS.get(lane, 0), STOP.get(lane, 0.75))
    # untested whole-market lane: setups firing in names outside the top 1,000 (listed by SEC size)
    if os.environ.get("US_EDGE_WIDE_TRADE", "1") != "0":
        wusd = float(os.environ.get("US_EDGE_WIDE_USD", "500"))
        wmine = [t for t in book if str(t.get("strategy_id", "")).startswith("wide:") and t.get("status") == "open"]
        wroom = max(0, min(per_day, int(os.environ.get("US_EDGE_WIDE_MAX_OPEN", "20")) - len(wmine)))
        opened["wide"] = []
        for p in res.get("wide", []):
            if wroom <= 0:
                break
            if p["ticker"] in held:
                continue
            why = (f"Whole market (outside top 1,000) · {p['kind'].upper()} +{p.get('chg', 0)}% on {p.get('vol_x', 0)}x vol "
                   "— UNTESTED, hold 20 sessions")
            t = paper_trades.add_trade(p["ticker"], p["close"], round(wusd / p["close"], 4), source=why, direction="LONG",
                                       stop=round(p["close"] * 0.75, 2), strategy_id=f"wide:{p['kind']}",
                                       extra={"hold_days": 28, "exit_rule": "time exit (20 sessions) · −25% disaster stop"})
            if t.get("id"):
                opened["wide"].append(p); held.add(p["ticker"]); wroom -= 1
                _card(p, "wide", why, 0, 0.75)
    # 2026-11-10 owner: crisp signals only — "XANTHUM detected … / Recommends … / Reasons …" (signals.py), no lists, no files.
    if send:
        try:
            import telegram_bridge
            import signals as _sig          # NOT "signals": that name is this module's scan function (11-13 crash)
            for lane in _sig.LANES:
                for p in (res.get(lane) or [])[:3]:
                    telegram_bridge.send("top5", f"📐 SIGNAL — ${p['ticker']} ({_sig.LANES[lane]['name']})\n" + _sig.text(_sig.make(lane, p, res["date"])))
        except Exception as e:
            print(f"[us_edge] telegram: {e!r}")
    return {"date": res["date"], "power": len(res.get("power", [])), "vrev": len(res.get("vrev", [])),
            "wide": len(res.get("wide", [])), "small": len(res.get("small", [])), "rsl": len(res.get("rsl", [])), "shock": len(res["shock"]), "dip": len(res["dip"]), "etf": len(res.get("etf", [])),
            "washout": len(res.get("washout", [])), "oversold": len(res.get("oversold", [])),
            "opened": {k: [p["ticker"] for p in v] for k, v in opened.items()}}


def record() -> dict:
    import paper_trades
    out = {}
    for lane in ("postearn", "washout", "oversold", "power", "vrev", "small", "rsl", "shock", "dip", "etf"):
        cl = [t for t in paper_trades._load() if t.get("strategy_id") == f"edge:{lane}" and t.get("status") == "closed"
              and t.get("exit_price") and t.get("entry_price")]
        r = [(t["exit_price"] / t["entry_price"] - 1) * 100 for t in cl]
        out[lane] = {"n": len(r), "win": round(100 * sum(x > 0 for x in r) / len(r)) if r else None,
                     "avg": round(sum(r) / len(r), 2) if r else None}
    return out


def expected_bar() -> str:
    """date of the last COMPLETED US session (weekends skipped; holidays unknown)."""
    from zoneinfo import ZoneInfo
    from datetime import timedelta
    et = datetime.now(ZoneInfo("America/New_York"))
    d = et.date()
    if not (et.weekday() < 5 and (et.hour, et.minute) >= (16, 20)):
        d -= timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return str(d)


def _session_open() -> bool:
    from zoneinfo import ZoneInfo
    et = datetime.now(ZoneInfo("America/New_York"))
    return et.weekday() < 5 and (9, 25) <= (et.hour, et.minute) < (16, 20)


def _loop():
    # 2026-11-12: CATCH-UP. The old loop only ran 07:25–12:00 local; when XANTHUM was off that morning there was NO run
    # that day (11 and 12 Nov: nothing, and the Signals page kept showing the 9 Nov signal). Now: whenever the last
    # completed US session has not been scanned yet and the US market is closed, run — at any hour, also after a restart.
    time.sleep(45)
    while True:
        try:
            st = _j(STATE, {})
            bar = expected_bar()
            log = _j(LOG, [])
            have = log[-1].get("date") if log else ""
            if st.get("bar") != bar and not _session_open():
                if have and have >= bar:
                    STATE.write_text(json.dumps({**st, "bar": bar}))
                else:
                    r = run_once()
                    print(f"[us_edge] {r}")
                    if not r.get("error"):
                        STATE.write_text(json.dumps({"last": str(datetime.now().date()), "bar": bar, "result": r}))
        except Exception as e:
            print(f"[us_edge] run failed: {e!r}")
        time.sleep(300)


def start() -> None:
    global _started
    if _started or os.environ.get("XANTHUM_MARKET", "US") != "US" or os.environ.get("US_EDGE", "1") == "0":
        return
    _started = True
    threading.Thread(target=_loop, daemon=True, name="us-edge").start()
    print("[us_edge] started — tested setups after every US close (catches up after a restart)")


if __name__ == "__main__":
    r = signals()
    print(json.dumps({k: (v[:10] if isinstance(v, list) else v) for k, v in r.items()}, indent=1))
