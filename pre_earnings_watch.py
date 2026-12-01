"""
pre_earnings_watch.py — per-ticker daily monitoring agent for the "uncle"
pre-earnings volume-anomaly strategy, rebuilt 2026-09-19.

Straight context on why this file looks the way it does: two backtests this
week (10 blue chips over 6 years -> no real edge; 25 real mid-caps, loose
entry timing -> net NEGATIVE vs buy&hold) showed the original "fire on any
2x volume day anywhere in the 60-day pre-earnings window" rule doesn't work.
A follow-up test tightening entry to (a) only the last 30 days before the
report and (b) requiring the spike day to also close UP got win rate from
15% to 50% and return from -2.97% to +0.03% avg — better, but still no
proven edge over just holding the stock, on a small (n=10) sample. There is
NO backtest evidence anywhere in this project for an 80-90% win rate on
this or any single-signal setup, and this file does not pretend otherwise.

What this actually is: a standing per-ticker watcher, one logical "agent"
per stock in scanner.MY_MIDCAP_UNIVERSE, that:
  1. Tracks each ticker's earnings date (bursa_earnings.get_earnings_date())
     and re-checks it daily — dates can and do shift as i3investor's
     estimate rolls forward.
  2. Applies the TIGHTENED entry rule (near-report window + confirmed
     up-close), the only version that's shown any real signal so far.
  3. Logs every fire, exactly like lens_track_record.py logs every lens
     vote — at signal time, not after the fact, so there's no
     cherry-picking of which calls "count."
  4. Resolves each logged fire later (at +10% profit target, or the
     3-day-before-earnings deadline, whichever comes first) against REAL
     price data, and keeps a running win rate / avg return per ticker and
     in aggregate — the same real-number discipline as lens_track_record.py.

UPDATE 2026-09-19: two more inputs feed each ticker's check now, both
additive, neither one silently overriding the volume+earnings core rule
above:
  - moomoo_quotes.live_volume_ratio() — if OpenD is running and your
    account has live MY quote permission, the volume ratio is sourced from
    MooMoo's own kline feed instead of yfinance's often-delayed daily bars.
    Falls back to yfinance automatically if moomoo quotes aren't available
    — this never blocks the watcher, it only upgrades the data when it can.
  - human_psychology.psychology_score() — the "is the crowd's reaction to
    this ticker intensifying" lens requested a day earlier and never built.
    This is logged and shown on every fire, but is NOT a gate: it doesn't
    need to agree for a fire to count as a fire. That's deliberate — mixing
    it into the fire condition itself would make it impossible to later
    measure whether psychology actually predicts anything, since every
    fire would already be psychology-filtered. Instead it's tracked as its
    own column so a later analysis can ask "do fires where psychology also
    confirmed actually win more?" with real resolved data, the same
    intellectual honesty as everything else in this file.

This is watch-only. It is NOT wired into job_scan()'s auto-paper-trade
pipeline. It should not be traded off of until win_rate() has enough
resolved samples (suggest treating anything under ~30 resolved trades as
not statistically meaningful) to show whether the tightened rule holds up
prospectively, not just on the small backtest sample that motivated it.

Run directly for a one-off scan of every ticker's current state:
    python3 pre_earnings_watch.py
Run the resolve sweep (usually piggybacked on a scheduled job):
    python3 pre_earnings_watch.py resolve
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

import scanner
from bursa_earnings import get_earnings_date

WATCH_DAYS = 60
NEAR_WINDOW_DAYS = 30       # tightened: only the back half of the window counts
VOL_THRESHOLD = 2.0
LOOKBACK = 20
PROFIT_TARGET_PCT = 0.10
EXIT_DEADLINE_DAYS = 3
FEE = (0.05 + 0.02) / 100.0

LOG_PATH = Path(__file__).parent / "pre_earnings_watch_log.json"       # legacy: raw flags
TRACK_PATH = Path(__file__).parent / "pre_earnings_track_record.json"  # per-fire outcomes


def _load(path: Path) -> list[dict]:
    try:
        return json.loads(path.read_text())
    except Exception:
        return []


def _save(path: Path, data: list[dict]) -> None:
    try:
        path.write_text(json.dumps(data, indent=2))
    except Exception as e:
        print(f"[pre_earnings_watch] could not persist {path.name} (non-fatal): {e}")


def _history(ticker: str, period: str = "4mo"):
    # Prefer MooMoo/OpenD daily bars (fresher volume) for Bursa; fall back to yfinance.
    if ticker.upper().endswith(".KL"):
        try:
            import moomoo_quotes
            days = {"4mo": 150, "6mo": 200}.get(period, 200)
            h = moomoo_quotes.history_df(ticker, days)
            if h is not None and len(h) >= 30:
                return h
        except Exception:
            pass
    import yfinance as yf
    hist = yf.Ticker(ticker).history(period=period, interval="1d")
    if hist is None or hist.empty:
        return None
    hist = hist.reset_index()
    hist["Date"] = hist["Date"].dt.tz_localize(None)
    return hist


_name_cache: dict[str, str] = {}


def _company_name(ticker: str) -> str:
    """Best-effort real company name for display — never lets a lookup
    failure block the scan; falls back to the bare ticker code."""
    if ticker in _name_cache:
        return _name_cache[ticker]
    name = ticker
    try:
        import openbb_bridge
        n = openbb_bridge.company_name(ticker)
        if n:
            name = n
    except Exception:
        pass
    _name_cache[ticker] = name
    return name


def _chart_url(ticker: str) -> str | None:
    """TradingView chart link for a Bursa ticker — lets you actually SEE the
    stock instead of reading a bare code. Returns None for non-.KL tickers
    (this module currently only watches Bursa mid-caps anyway)."""
    if ticker.upper().endswith(".KL"):
        code = ticker.upper()[:-3]
        return f"https://www.tradingview.com/symbols/MYX-{code}/"
    return None


def _category(days_out: int | None) -> str:
    """Buckets every ticker by how close it is to reporting, so the UI can
    group "upcoming, worth watching" separately from "months away, ignore
    for now" instead of dumping all 25 in one flat list."""
    if days_out is None:
        return "no_date"
    if days_out < 0 or days_out > WATCH_DAYS:
        return "outside_window"
    if days_out > NEAR_WINDOW_DAYS:
        return "watching"
    return "near_report"  # 0-30 days out — the ones actually worth a look


def check_ticker(ticker: str) -> dict:
    """One agent-tick for one ticker: refresh its earnings date, check if
    today is inside the tightened near-report window, and check whether
    today's bar is a confirmed volume spike. Always returns an inspectable
    dict, flagged or not — always carries ticker, company_name, chart_url
    and category so the UI never has to show a bare, unexplained code."""
    name = _company_name(ticker)
    chart = _chart_url(ticker)
    base = {"ticker": ticker, "company_name": name, "chart_url": chart}

    date_str, source = get_earnings_date(ticker)
    if not date_str:
        # No published date: apply Bursa's own rule (report within 2 months of quarter end) to the
        # last quarter this company actually reported. Owner: "as long as they fall into Q3 I must know".
        try:
            import bursa_fundamentals
            est = bursa_fundamentals.next_report_estimate(ticker)
        except Exception:
            est = None
        if est:
            date_str = est["est_date"]
            source = f"estimated — {est['label']}, Bursa deadline {est['deadline']} (no published date)"
            base["report_deadline"] = est["deadline"]
            base["quarter_label"] = est["label"]
        else:
            return {**base, "flagged": False, "category": "no_date",
                    "reason": "no earnings date known (yfinance/i3investor/manual all empty) and no reported quarter to estimate from"}

    try:
        earnings_date = datetime.fromisoformat(str(date_str)[:10]).date()
    except Exception:
        return {**base, "flagged": False, "category": "no_date", "reason": f"unparseable earnings date: {date_str}"}

    days_out = (earnings_date - datetime.now().date()).days
    # i3investor/yfinance often return the LAST report date. A date well in the past means the next quarterly
    # report is ~91 days later (Bursa rule: within 2 months of quarter end) — roll forward and say it's an estimate.
    while days_out < -7:
        earnings_date += timedelta(days=91)
        days_out = (earnings_date - datetime.now().date()).days
        date_str = earnings_date.isoformat()
        source = f"{source} (estimated next quarter)"
    category = _category(days_out)
    if category == "outside_window":
        return {**base, "flagged": False, "category": category,
                "reason": f"earnings {date_str} is {days_out} days out — outside the {WATCH_DAYS}-day watch window",
                "earnings_date": date_str, "earnings_source": source, "days_to_earnings": days_out}
    if category == "watching":
        return {**base, "flagged": False, "category": category,
                "reason": f"{days_out} days to earnings — inside the 60-day watch window but not yet in the "
                          f"{NEAR_WINDOW_DAYS}-day near-report zone the tightened rule requires",
                "earnings_date": date_str, "earnings_source": source, "days_to_earnings": days_out}

    # Prefer MooMoo's own live quote feed for the volume ratio (fresher than
    # yfinance's often-delayed daily bars) — falls back to yfinance if OpenD
    # isn't running or the account has no live MY quote permission. Either
    # way, "closed up" and "last price" still come from the same yfinance
    # daily bar below, since moomoo_quotes doesn't (yet) expose an intraday
    # open/close comparison — this is a volume-source upgrade, not a full
    # data-source swap.
    volume_source = "yfinance"
    ratio = None
    try:
        import moomoo_quotes
        m_ratio, m_detail = moomoo_quotes.live_volume_ratio(ticker, lookback=LOOKBACK)
        if m_ratio is not None:
            ratio = m_ratio
            volume_source = "moomoo_live"
    except Exception:
        pass

    hist = _history(ticker)
    if hist is None or len(hist) < LOOKBACK + 2:
        if ratio is None:
            return {**base, "flagged": False, "category": category, "reason": "not enough price history",
                    "earnings_date": date_str, "earnings_source": source, "days_to_earnings": days_out}
        # Have a moomoo ratio but no yfinance bar to confirm the close —
        # can't safely apply the "AND closed up" rule, so don't fire blind.
        return {**base, "flagged": False, "category": category,
                "reason": f"moomoo volume ratio {ratio:.2f}x available, but no yfinance bar to confirm a green close",
                "earnings_date": date_str, "earnings_source": source, "days_to_earnings": days_out,
                "volume_ratio": round(ratio, 2), "volume_source": volume_source}

    today_row = hist.iloc[-1]
    trailing_avg_val = None
    if ratio is None:
        trailing_avg_val = float(hist["Volume"].iloc[-(LOOKBACK + 1):-1].mean())
        if trailing_avg_val <= 0:
            return {**base, "flagged": False, "category": category, "reason": "zero trailing volume",
                    "earnings_date": date_str, "earnings_source": source, "days_to_earnings": days_out}
        ratio = float(today_row["Volume"]) / trailing_avg_val

    closed_up = float(today_row["Close"]) > float(today_row["Open"])
    flagged = ratio >= VOL_THRESHOLD and closed_up

    # Human-psychology lens (added 2026-09-19) — logged on every check, but
    # NOT part of the fire condition itself. See the module docstring update
    # above for why: mixing it into the gate would make it impossible to
    # later measure whether it actually predicts anything.
    psych = None
    try:
        import human_psychology
        psych = human_psychology.psychology_score(ticker)
    except Exception as e:
        psych = {"error": str(e)}

    result = {
        **base, "flagged": flagged, "category": category,
        "earnings_date": date_str, "earnings_source": source, "days_to_earnings": days_out,
        "volume_ratio": round(ratio, 2), "volume_source": volume_source,
        "trailing_avg_volume": round(trailing_avg_val, 0) if trailing_avg_val else None,
        "today_volume": round(float(today_row["Volume"]), 0),
        "threshold": VOL_THRESHOLD, "closed_up": closed_up,
        "last_price": round(float(today_row["Close"]), 4),
        "psychology": psych,
        "reason": (f"CONFIRMED spike: {ratio:.2f}x trailing {LOOKBACK}-day volume ({volume_source}), closed up, "
                   f"{days_out} days before earnings"
                   if flagged else
                   f"volume {ratio:.2f}x trailing avg ({volume_source}) — need >= {VOL_THRESHOLD}x AND a green close — no fire"),
    }
    return result


MIN_TURNOVER_RM = float(os.environ.get("BURSA_MIN_TURNOVER_RM", "150000"))   # avg daily value traded
BUY_MIN_CONVICTION = int(os.environ.get("BURSA_BUY_MIN_CONVICTION", "6"))
MAX_MCAP_RM = float(os.environ.get("BURSA_MAX_MCAP_RM", "3e9"))   # above this = fund-managed, skip
BUY_MIN_DAYS = 4          # too close to the report = no time to be wrong; don't chase


def evaluate_buy(r: dict) -> dict:
    """Volume-led panel (owner's rule, 2026-10-01: "volume is the main thing — a big volume
    increase before the report means the report is good / insiders are buying").
      1. Volume analyst (MAIN TRIGGER): surge = today >=2x its 20-day avg with a green close,
         OR the last-5-day average >=1.5x the prior 20 days (sustained build-up). Accumulation =
         volume on up-days clearly exceeds volume on down-days over the last 10 sessions.
      2. Financial analyst (CONFIRMATION): profit/revenue vs last quarter and last year. WEAK = veto.
      3. Technical analyst: not broken (>=95% of 50-day) and not overheated (RSI<75).
      4. Window analyst: inside the 60-day window with >=4 days left.  5. Liquidity: RM150k+/day.
    BUY = volume surge + no blockers + conviction >=6. Financials STRONG with no volume yet = WAIT.
    NOTE: volume is a PROXY for informed/insider buying — Bursa director dealings aren't in any free feed.
    Never invents numbers."""
    import bursa_fundamentals
    d = r.get("days_to_earnings")
    out = {"verdict": "SKIP", "conviction": 0, "why": [], "blockers": []}
    if d is None or r.get("category") not in ("near_report", "watching"):
        out["blockers"].append("not inside the 60-day pre-report window")
        return out
    fin = bursa_fundamentals.analyze(r["ticker"])
    out["financials"] = fin
    hist = _history(r["ticker"], "6mo")
    if hist is None or len(hist) < 55:
        out["blockers"].append("not enough price history")
        return out
    close = hist["Close"].astype(float); vol = hist["Volume"].astype(float); opn = hist["Open"].astype(float)
    last = float(close.iloc[-1])
    # --- volume analyst ---
    avg20 = float(vol.iloc[-21:-1].mean()) or 1.0
    today_ratio = float(vol.iloc[-1]) / avg20
    ratio5 = float(vol.iloc[-5:].mean()) / (float(vol.iloc[-25:-5].mean()) or 1.0)
    green = last > float(opn.iloc[-1])
    up_v = float(vol.iloc[-10:][(close.iloc[-10:] > opn.iloc[-10:]).values].sum())
    dn_v = float(vol.iloc[-10:][(close.iloc[-10:] <= opn.iloc[-10:]).values].sum()) or 1.0
    ud = up_v / dn_v
    spike = today_ratio >= VOL_THRESHOLD and green
    build = ratio5 >= 1.5
    surge = spike or build
    accumulating = ud >= 1.3
    out["volume"] = {"today_x": round(today_ratio, 2), "last5_vs_prior20_x": round(ratio5, 2),
                     "up_vs_down_volume": round(ud, 2), "surge": surge, "accumulation": accumulating}
    conv = 4
    if surge:
        conv += 2
        out["why"].append(f"VOLUME surge: today {today_ratio:.1f}x, last-5-day avg {ratio5:.1f}x the prior 20 days"
                          + (" — closed up" if green else ""))
        if today_ratio >= 3 or ratio5 >= 2.5:
            conv += 1
        if accumulating:
            conv += 1
            out["why"].append(f"accumulation: up-day volume is {ud:.1f}x down-day volume (last 10 sessions)")
    # --- ownership: small closely-held (family) = informed volume; big fund-held = skip ---
    try:
        own = bursa_fundamentals.ownership(r["ticker"])
    except Exception:
        own = {}
    out["ownership"] = own
    try:
        import moomoo_quotes
        snap = moomoo_quotes.snapshot(r["ticker"])
        if snap:
            out["moomoo"] = snap
            if snap.get("market_cap") and not own.get("market_cap"):
                own["market_cap"] = snap["market_cap"]
            if snap.get("net_profit_ttm") is not None:
                out["why"].append(f"MooMoo TTM net profit RM{snap['net_profit_ttm']/1e6:,.1f}M"
                                  + (f", EPS {snap['eps']}" if snap.get("eps") is not None else "")
                                  + (f", P/E {snap['pe_ttm']:.1f}" if snap.get("pe_ttm") else ""))
    except Exception:
        pass
    mcap, ins, inst = own.get("market_cap"), own.get("insiders_pct"), own.get("institutions_pct")
    if mcap and mcap > MAX_MCAP_RM:
        out["blockers"].append(f"big company (market cap ~RM{mcap/1e9:.1f}B) — funds already move it, volume says little")
    elif inst is not None and inst >= 0.25 and (ins or 0) < 0.25:
        out["blockers"].append(f"fund-held (institutions {inst*100:.0f}%, insiders {(ins or 0)*100:.0f}%) — not a family-controlled name")
    elif ins is not None and ins >= 0.30:
        conv += 1
        out["why"].append(f"closely held: insiders own {ins*100:.0f}%" + (f" (market cap ~RM{mcap/1e6:,.0f}M)" if mcap else "")
                          + " — a volume surge is more likely to be informed")
    # --- financial analyst ---
    g = fin.get("grade")
    if g == "STRONG":
        conv += 2; out["why"].append("financials STRONG: " + "; ".join(fin.get("points", [])[:3]))
    elif g == "OK":
        conv += 1; out["why"].append("financials OK: " + "; ".join(fin.get("points", [])[:2]))
    elif g == "WEAK":
        out["blockers"].append("financials WEAK — " + "; ".join(fin.get("points", [])[:2]))
    else:
        out["why"].append("no financial data to confirm (" + str(fin.get("note", "")) + ")")
    # --- technical analyst ---
    sma50 = float(close.iloc[-50:].mean())
    delta = close.diff()
    up = delta.clip(lower=0).iloc[-14:].mean(); dn = (-delta.clip(upper=0)).iloc[-14:].mean()
    rsi = 100.0 if dn == 0 else 100 - 100 / (1 + up / dn)
    low20 = float(hist["Low"].astype(float).iloc[-20:].min())
    turnover = float((close * vol).iloc[-20:].mean())
    out["technicals"] = {"price": round(last, 4), "sma50": round(sma50, 4), "rsi": round(rsi, 1),
                         "avg_turnover_rm": round(turnover)}
    if last < sma50 * 0.95:
        out["blockers"].append(f"price {last:.3f} is >5% under its 50-day {sma50:.3f} (downtrend)")
    elif rsi >= 75:
        out["blockers"].append(f"RSI {rsi:.0f} — already overheated")
    else:
        conv += 1; out["why"].append(f"technicals OK (price {last:.3f} vs 50-day {sma50:.3f}, RSI {rsi:.0f})")
    # --- window + liquidity ---
    if d < BUY_MIN_DAYS:
        out["blockers"].append(f"only {d} day(s) to the report — too late to enter")
    if turnover < MIN_TURNOVER_RM:
        out["warnings"] = [f"thinly traded — only ~RM{turnover:,.0f}/day, so size small and expect wide spreads / slow exits"]
    if not surge:
        out["blockers"].append(f"no volume surge yet (today {today_ratio:.1f}x, 5-day {ratio5:.1f}x) — waiting for volume to confirm")
    conv = min(conv, 8)
    out["conviction"] = conv
    stop = max(low20, last * 0.90)
    if stop > last * 0.96:
        stop = last * 0.96
    out["levels"] = {"entry": round(last, 3), "stop": round(stop, 3),
                     "target": round(last * (1 + PROFIT_TARGET_PCT), 3),
                     "exit_by": (datetime.fromisoformat(str(r["earnings_date"])[:10]).date()
                                 - timedelta(days=EXIT_DEADLINE_DAYS)).isoformat()}
    # Owner rule 2026-10-01: "don't block anything, I'll check manually". The ONLY trigger is the
    # volume surge; every other concern (weak financials, downtrend, fund-held/big cap, illiquid,
    # little time left) is shown as a WARNING on the alert, never a block.
    try:
        import bursa_runup            # context only: run-up history / breakout / peers — never blocks, never moves conviction
        _pos, _warn = bursa_runup.lines(r["ticker"])
        out["why"] = (out.get("why") or []) + _pos
        out["warnings"] = out.get("warnings", []) + _warn
    except Exception as _e:
        print(f"[pre_earnings_watch] runup context failed (non-fatal): {_e!r}")
    warns = [b for b in out["blockers"] if not b.startswith("no volume surge")]
    out["warnings"] = out.get("warnings", []) + warns
    out["blockers"] = [b for b in out["blockers"] if b.startswith("no volume surge")]
    if surge and conv >= BUY_MIN_CONVICTION:
        out["verdict"] = "BUY"
    elif not surge and g in ("STRONG", "OK"):
        out["verdict"] = "WAIT"   # good business, volume hasn't confirmed yet
    else:
        out["verdict"] = "SKIP"
    return out


def _format_buy(r: dict, stats: dict) -> str:
    b, f, lv = r["buy"], (r["buy"].get("financials") or {}), r["buy"]["levels"]
    n = stats.get("n") or 0
    lines = [f"🟢 BURSA BUY — {r['ticker']} ({r.get('company_name')})  conviction {b['conviction']}/10",
             f"Reports {r['earnings_date']} ({r['days_to_earnings']} days) — {r.get('earnings_source')}",
             "Volume: " + (b["why"][0] if b["why"] else "—"),
             f"Financials ({f.get('period')}): " + "; ".join(f.get("points", [])[:4]),
             f"Entry ~{lv['entry']} · Stop {lv['stop']} · Target {lv['target']} (+{PROFIT_TARGET_PCT*100:.0f}%) · SELL by {lv['exit_by']} (before the report)"]
    lines += ["• " + w for w in b["why"][1:4] if not w.startswith("financials")]
    lines += ["⚠ " + w for w in b.get("warnings", [])]
    lines.append("Volume is a proxy for informed/insider buying — Bursa director dealings aren't in any free feed.")
    lines.append(f.get("expectation", ""))
    lines.append(f"Track record of this Bursa Watch so far: {n} resolved trade(s)"
                 + (f", {stats['win_rate']*100:.0f}% wins." if stats.get("win_rate") is not None else ".")
                 + (" Too few to prove anything — size small." if n < 30 else ""))
    lines.append("⚠ Analysis only — not financial advice. Financial trend ≠ guarantee; reports can miss.")
    return "\n".join(x for x in lines if x)


_CATEGORY_ORDER = {"near_report": 0, "watching": 1, "outside_window": 2, "no_date": 3}
_CATEGORY_LABELS = {
    "near_report": f"Reporting soon (within {NEAR_WINDOW_DAYS} days) — worth watching now",
    "watching": f"Upcoming, but not near yet ({NEAR_WINDOW_DAYS}-{WATCH_DAYS} days out)",
    "outside_window": "Just reported or months away — not relevant right now",
    "no_date": "No earnings date found yet",
}


def _recently_tracked(track: list[dict]) -> set[str]:
    """2026-10-07 repeat-alert fix: the old key was (ticker, earnings_date), but the estimated report date keeps changing
    (7133.KL: 'estimated 11-08' then 'i3investor 11-25' → BUY alert twice), and a resolved entry let the same stock
    re-fire minutes later (0078.KL stopped out 10:10, BUY again 10:28). Now: one alert per TICKER while it is open,
    and no re-entry for BURSA_REENTRY_DAYS (14) after it exits."""
    cool = int(os.environ.get("BURSA_REENTRY_DAYS", "14"))
    cut = (datetime.now().date() - timedelta(days=cool)).isoformat()
    return {t["ticker"] for t in track if t.get("pending") or (t.get("exit_date") or "") >= cut}


def _open_fundamental_buys(buys: list[dict]) -> None:
    """Track each BUY (once per ticker while open + cool-down after exit) and alert on the bursa bot."""
    if not buys:
        return
    # 2026-10-11 (owner: "why a lot of Bursa BUYs on a Sunday?"): on a weekend / before Monday's open the check only
    # sees Friday's bars, so every BUY it finds is stale and can't be traded until the open. New BUYs are only
    # tracked / alerted / paper-traded on a trading day from 09:00 MYT (after the open, today's data). BURSA_WEEKEND_BUYS=1 restores.
    try:
        from zoneinfo import ZoneInfo
        _n = datetime.now(ZoneInfo("Asia/Kuala_Lumpur"))
        if os.environ.get("BURSA_WEEKEND_BUYS", "0") != "1" and (_n.weekday() >= 5 or _n.hour < 9):
            print(f"[pre_earnings_watch] {len(buys)} BUY(s) held back — Bursa is closed ({_n:%a %H:%M} MYT); re-checked on the next trading day")
            return
    except Exception:
        pass
    track = _load(TRACK_PATH)
    today = datetime.now().date().isoformat()
    have = _recently_tracked(track)
    buys = [r for r in buys if r["ticker"] not in have]
    new = []
    for r in buys:
        if r["ticker"] in have:
            continue
        lv = r["buy"]["levels"]
        # 2026-10-11 study: 5108 / 7113 were tracked AFTER their sell-by date → their window never opens, so they sat
        # "pending" forever. A BUY whose sell-by date is today or earlier is not a trade — alert only, never tracked.
        if str(lv.get("exit_by") or "9999")[:10] <= today:
            continue
        have.add(r["ticker"])
        track.append({"ticker": r["ticker"], "earnings_date": r["earnings_date"], "entry_date": today,
                      "entry_price": lv["entry"], "stop": lv["stop"], "kind": "fundamental_buy", "fin_period": (r["buy"].get("financials") or {}).get("period"),
                      "conviction": r["buy"]["conviction"],
                      "days_to_earnings_at_entry": r["days_to_earnings"], "volume_source": r.get("volume_source"),
                      "profit_target_pct": PROFIT_TARGET_PCT, "exit_deadline_days": EXIT_DEADLINE_DAYS,
                      "pending": True, "exit_date": None, "exit_price": None,
                      "exit_reason": None, "return_pct": None, "win": None})
        new.append(r)
    if new:
        _save(TRACK_PATH, track)
    # 2026-10-03 fix: paper-trade EVERY current BUY, not only ones tracked for the first time — before, a BUY that
    # was skipped once (cap full) was never retried. open_for() itself dedupes per ticker + earnings cycle.
    try:
        import bursa_paper
        for r in buys:
            bursa_paper.open_for(r)          # Malaysia terminal only: auto paper trade in whole lots
    except Exception as e:
        print(f"[pre_earnings_watch] paper trade failed (non-fatal): {e!r}")
    if new:
        try:
            import telegram_bridge
            if telegram_bridge.configured("bursa"):
                stats = win_rate()
                for r in new:
                    telegram_bridge.send("bursa", _format_buy(r, stats))
        except Exception as e:
            print(f"[pre_earnings_watch] buy alert failed (non-fatal): {e}")


def scan_watchlist() -> list[dict]:
    """One tick of every ticker's own agent. Logs every fire to both the
    legacy flag log (for the dashboard's existing UI) and opens a pending
    entry in the track record (for resolve_all_pending() to grade later).
    Results come back sorted (near-report first, then by days-to-earnings
    ascending within each group) so the caller can just render top-to-
    bottom instead of re-sorting a flat list of 25 mixed tickers."""
    watch = list(scanner.MY_MIDCAP_UNIVERSE)
    if os.environ.get("BURSA_WIDE_UNIVERSE", "1") == "1":
        try:
            import bursa_universe
            extra = [t for t in bursa_universe.candidates() if t not in watch]
            watch += extra     # every Bursa stock with a stage-1 volume trigger gets the full check
        except Exception as e:
            print(f"[pre_earnings_watch] wide universe failed (non-fatal): {e!r}")
    results = [check_ticker(tk) for tk in watch]
    results.sort(key=lambda r: (
        _CATEGORY_ORDER.get(r.get("category"), 9),
        r.get("days_to_earnings") if r.get("days_to_earnings") is not None else 9999,
    ))
    for r in results:
        if r.get("category") in ("near_report", "watching"):
            try:
                r["buy"] = evaluate_buy(r)
            except Exception as e:
                r["buy"] = {"verdict": "SKIP", "conviction": 0, "why": [], "blockers": [f"analyst error: {e!r}"]}
    results.sort(key=lambda r: (_CATEGORY_ORDER.get(r.get("category"), 9),
                                0 if (r.get("buy") or {}).get("verdict") == "BUY" else 1 if (r.get("buy") or {}).get("verdict") == "WAIT" else 2,
                                r.get("days_to_earnings") if r.get("days_to_earnings") is not None else 9999))
    _open_fundamental_buys([r for r in results if (r.get("buy") or {}).get("verdict") == "BUY"])
    flagged = [r for r in results if r.get("flagged")]

    if flagged:
        log = _load(LOG_PATH)
        today = datetime.now().date().isoformat()
        for r in flagged:
            log.append({**r, "scanned_at": today})
        _save(LOG_PATH, log)

        track = _load(TRACK_PATH)
        existing_open = _recently_tracked(track)
        new_fires = []
        # 2026-10-11 (owner: "why a Bursa entry at 10pm Sunday?"): same rule as the BUY path — the weekend / pre-open
        # check only sees Friday's bars, so no new entries (or ENTRY alerts) until a trading day after 09:00 MYT.
        try:
            from zoneinfo import ZoneInfo
            _n = datetime.now(ZoneInfo("Asia/Kuala_Lumpur"))
            if os.environ.get("BURSA_WEEKEND_BUYS", "0") != "1" and (_n.weekday() >= 5 or _n.hour < 9):
                flagged = []
        except Exception:
            pass
        for r in flagged:
            if r["ticker"] in existing_open:
                continue  # already tracking this ticker (or it exited < BURSA_REENTRY_DAYS ago)
            existing_open.add(r["ticker"])
            new_fires.append(r)
            psych = r.get("psychology") or {}
            track.append({
                "ticker": r["ticker"], "earnings_date": r["earnings_date"],
                "entry_date": today, "entry_price": r["last_price"],
                "days_to_earnings_at_entry": r["days_to_earnings"],
                "volume_source": r.get("volume_source"),
                # Logged for later analysis only — NOT used to decide the
                # fire itself (see check_ticker's docstring note). Once
                # enough of these resolve, win_rate() can be filtered by
                # this flag to honestly answer "does psychology confirmation
                # actually predict a better outcome," instead of assuming it
                # does just because it sounds intuitive.
                "psychology_confirming": psych.get("confirming"),
                "psychology_note": psych.get("note"),
                "profit_target_pct": PROFIT_TARGET_PCT, "exit_deadline_days": EXIT_DEADLINE_DAYS,
                "pending": True, "exit_date": None, "exit_price": None,
                "exit_reason": None, "return_pct": None, "win": None,
            })
        _save(TRACK_PATH, track)

        # Automated ENTRY alert, added 2026-09-21 per direct request — "I
        # don't wanna do it manually, I just need to know when I should
        # enter." Only fires for a genuinely NEW entry (new_fires above,
        # never an already-tracked earnings cycle), on the "levels" bot
        # (same channel as other per-ticker real-money nudges). No-op if
        # that bot isn't configured in .env.
        if new_fires:
            try:
                import telegram_bridge
                if telegram_bridge.configured("bursa"):
                    stats = win_rate()
                    for r in new_fires:
                        telegram_bridge.send("bursa", telegram_bridge.format_bursa_entry(r, stats))
            except Exception as e:
                print(f"[pre_earnings_watch] entry alert failed (non-fatal): {e}")

    return results


def resolve_all_pending() -> dict:
    """Checks every open tracked fire against real price data: exits at the
    +10% profit target if hit, or at the earnings-minus-3-day deadline,
    whichever comes first. Fails soft per-ticker."""
    track = _load(TRACK_PATH)
    pending = [t for t in track if t.get("pending")]
    if not pending:
        return {"resolved": 0, "still_pending": 0}

    resolved_count = 0
    just_resolved: list[dict] = []
    today = datetime.now().date()
    for t in track:
        if not t.get("pending"):
            continue
        earnings_date = datetime.fromisoformat(t["earnings_date"]).date()
        deadline = earnings_date - timedelta(days=EXIT_DEADLINE_DAYS)
        entry_date = datetime.fromisoformat(t["entry_date"]).date()

        hist = _history(t["ticker"], period="6mo")
        if hist is None:
            continue
        # Reports can land EARLIER than the estimate (Bursa allows any day inside the 2-month window).
        # If the company's latest reported quarter is now newer than at entry, it has reported — exit now.
        early = False
        if t.get("fin_period"):
            try:
                import bursa_fundamentals
                fresh = bursa_fundamentals.analyze(t["ticker"], use_cache=False)
                early = bool(fresh.get("period")) and fresh["period"] > t["fin_period"]
            except Exception:
                early = False
        if early:
            deadline = min(deadline, today)
        if entry_date >= deadline and not early:
            # entered on/after its own sell-by date (5108, 7113): no valid holding window — void, excluded from stats
            t.update({"pending": False, "exit_reason": "void — entered after sell-by", "return_pct": None, "win": None,
                      "exit_date": entry_date.isoformat(), "exit_price": t["entry_price"]})
            continue
        window = hist[(hist["Date"].dt.date > entry_date) & (hist["Date"].dt.date <= min(deadline, today))]
        if window.empty:
            if today >= deadline:
                # deadline passed but no bars fetched — leave pending for next sweep
                continue
            continue  # still waiting for the deadline

        entry_price = t["entry_price"] * (1 + FEE)
        exit_price = exit_reason = exit_date = None
        for _, row in window.iterrows():
            if t.get("stop") and float(row["Close"]) <= float(t["stop"]):
                exit_price = float(row["Close"]) * (1 - FEE)
                exit_reason = "stop"
                exit_date = row["Date"].date().isoformat()
                break
            if float(row["Close"]) >= entry_price * (1 + PROFIT_TARGET_PCT):
                exit_price = float(row["Close"]) * (1 - FEE)
                exit_reason = "profit_target"
                exit_date = row["Date"].date().isoformat()
                break
        if exit_price is None and today >= deadline:
            last_row = window.iloc[-1]
            exit_price = float(last_row["Close"]) * (1 - FEE)
            exit_reason = "reported early — exit" if early else "deadline"
            exit_date = last_row["Date"].date().isoformat()
        if exit_price is None:
            continue  # neither hit target nor reached deadline yet

        ret = (exit_price - entry_price) / entry_price
        t["exit_date"], t["exit_price"], t["exit_reason"] = exit_date, round(exit_price, 4), exit_reason
        t["return_pct"] = round(ret * 100, 2)
        t["win"] = ret > 0
        t["pending"] = False
        resolved_count += 1
        just_resolved.append(dict(t))

    _save(TRACK_PATH, track)
    still_pending = sum(1 for t in track if t.get("pending"))

    # Automated EXIT alert, added 2026-09-21 per direct request — "once
    # enter, when come out it should let me know." Fires the moment a fire
    # actually resolves (profit target or deadline), not just when someone
    # happens to open the dashboard.
    # 2026-10-07: keep the Paper Trade page in step with these exits — close the matching open Bursa Watch paper trade
    # at the same price (before, the model "exited" on Telegram while the dashboard still showed the position open).
    for t in just_resolved:
        t["paper_closed"] = None
        try:
            import paper_trades
            for p in paper_trades.list_trades():
                if p["status"] == "open" and p["ticker"] == t["ticker"] and str(p.get("source", "")).startswith("Bursa Watch"):
                    paper_trades.close_trade(p["id"], float(t["exit_price"]))
                    t["paper_closed"] = p.get("qty")
                    break
        except Exception as e:
            print(f"[pre_earnings_watch] paper close {t['ticker']} failed (non-fatal): {e!r}")
    if just_resolved:
        try:
            import telegram_bridge
            if telegram_bridge.configured("bursa"):
                for t in just_resolved:
                    # 2026-10-18: model-only exits (never paper-traded) were most of the bursa-bot junk (89 in 2 weeks)
                    # → only exits of a real paper trade are sent; the rest stay in the track record.
                    if t.get("paper_closed") or os.environ.get("BURSA_MODEL_EXIT_ALERTS", "0") == "1":
                        telegram_bridge.send("bursa", telegram_bridge.format_bursa_exit(t))
        except Exception as e:
            print(f"[pre_earnings_watch] exit alert failed (non-fatal): {e}")

    return {"resolved": resolved_count, "still_pending": still_pending}


def win_rate() -> dict:
    """Real, measured win rate from resolved fires only — never
    extrapolated, never assumed. Returns an honest 'not enough data' note
    below a reasonable sample-size floor rather than a misleadingly
    precise-looking percentage on 2 or 3 trades."""
    track = _load(TRACK_PATH)
    resolved = [t for t in track if t.get("pending") is False and t.get("return_pct") is not None]   # void entries excluded
    n = len(resolved)
    if n == 0:
        return {"n": 0, "win_rate": None, "avg_return_pct": None,
                "note": "No fires have resolved yet — nothing to measure."}
    wins = sum(1 for t in resolved if t.get("win"))
    avg_ret = sum(t.get("return_pct") or 0 for t in resolved) / n

    # Breaks the overall number out by whether the psychology lens also
    # confirmed at entry — real answer to "does psychology add anything,"
    # built from resolved data, not assumed. Both subsets need their own
    # sample-size floor before either is trustworthy on its own.
    psych_yes = [t for t in resolved if t.get("psychology_confirming") is True]
    psych_no = [t for t in resolved if t.get("psychology_confirming") is False]

    def _bucket(rows: list[dict]) -> dict | None:
        if not rows:
            return None
        w = sum(1 for t in rows if t.get("win"))
        return {"n": len(rows), "win_rate": round(w / len(rows), 3),
                "avg_return_pct": round(sum(t.get("return_pct") or 0 for t in rows) / len(rows), 2)}

    return {
        "n": n, "win_rate": round(wins / n, 3), "avg_return_pct": round(avg_ret, 2),
        "reliable": n >= 30,
        "psychology_confirmed": _bucket(psych_yes),
        "psychology_not_confirmed": _bucket(psych_no),
        "note": (None if n >= 30 else
                 f"Only {n} resolved trade(s) — too few to trust as a real win rate yet. "
                 f"Treat as watch-and-learn until this reaches ~30+."),
    }


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "resolve":
        print(json.dumps(resolve_all_pending(), indent=2))
        print(json.dumps(win_rate(), indent=2))
    else:
        results = scan_watchlist()
        flagged = [r for r in results if r.get("flagged")]
        print(json.dumps(results, indent=2))
        print(f"\n{len(flagged)}/{len(results)} tickers flagged this scan (tightened rule: near-report window + confirmed up-close).")
        for r in flagged:
            print(f"  {r['ticker']}: {r['reason']}")
        print("\nCurrent real track record:")
        print(json.dumps(win_rate(), indent=2))
