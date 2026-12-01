#!/usr/bin/env python3
"""
scenario_engine.py — "if the Fed hikes, what usually happens to my stocks?"

Added 2026-09-25 per direct request for a news-driven prediction tab ("if
got fed rise I want a new tab to see what's gonna happen to the stocks").

WHAT THIS IS (and isn't) — read before quoting it to anyone:
Nobody can know what a stock will do after one specific Fed decision. What
CAN be measured honestly is what actually happened after every past
instance of the same kind of event. This is a classic *event study*:

  1. Find every real past occurrence of an event, from real data only —
     never from a hand-typed list of dates:
       - Fed hikes / cuts ....... FRED target-rate series (DFEDTAR pre-Dec-2008,
                                   DFEDTARU after) — every change detected
       - High / low CPI prints .. FRED CPIAUCSL + FRED's own CPI release dates
       - VIX fear spikes ........ ^VIX crossing 30 after a calm month
       - Oil shocks ............. crude (CL=F) up 15%+ in 5 trading days
  2. For each occurrence, measure the real forward return of SPY, Nasdaq,
     every sector ETF, KLCI (Bursa), USD/MYR, gold, bonds, bitcoin, and the
     user's own holdings over the next 1 / 5 / 20 trading days.
  3. Report the median move, how often it went up, and — critically — how
     that compares with a NORMAL window for the same asset. "SPY rose 62%
     of the time after a hike" means nothing if SPY rises 62% of all
     20-day windows anyway; the "vs normal" column is the actual signal.

Then one LLM call writes it up in plain words using ONLY those numbers.

Known, stated limits (also surfaced in the UI):
  - Samples are small (Fed hikes since 2000 ≈ a few dozen) and consecutive
    hikes have overlapping 20-day windows, so they aren't independent.
  - CPI uses today's revised FRED values, not the first print, and we have
    no consensus-forecast data — "high print" is not the same as "a
    surprise vs. expectations", which is what actually moves markets.
  - Past base rates describe history, not a forecast of this time.
"""
from __future__ import annotations

import json
import math
import os
import pickle
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import requests

ROOT = Path(__file__).parent
CACHE_DIR = ROOT / ".scenario_cache"
FRED = "https://api.stlouisfed.org/fred"
START = "2000-01-01"
HORIZONS = (1, 5, 20)

# .env loader — same simple parser the other bridges use, so this module
# works whether it's imported by server.py or run standalone.
_env = ROOT / ".env"
if _env.exists():
    for _line in _env.read_text().splitlines():
        _line = _line.strip()
        if _line and not _line.startswith("#") and "=" in _line:
            _k, _, _v = _line.partition("=")
            os.environ.setdefault(_k.strip(), _v.strip())

# (ticker, label, group). Asia-timezone instruments are timed differently —
# see _base_index().
UNIVERSE = [
    ("SPY", "S&P 500", "Market"),
    ("QQQ", "Nasdaq 100", "Market"),
    ("IWM", "Small caps (Russell 2000)", "Market"),
    ("^KLSE", "Bursa KLCI", "Malaysia"),
    ("EWM", "Malaysia ETF (USD)", "Malaysia"),
    ("MYR=X", "USD/MYR (up = ringgit weaker)", "Malaysia"),
    ("XLK", "Tech", "Sector"),
    ("XLF", "Financials / banks", "Sector"),
    ("XLE", "Energy", "Sector"),
    ("XLV", "Healthcare", "Sector"),
    ("XLY", "Consumer discretionary", "Sector"),
    ("XLP", "Consumer staples", "Sector"),
    ("XLU", "Utilities", "Sector"),
    ("XLI", "Industrials", "Sector"),
    ("XLB", "Materials", "Sector"),
    ("XLRE", "Real estate", "Sector"),
    ("XLC", "Communication", "Sector"),
    ("TLT", "Long-term US bonds", "Safe haven / macro"),
    ("GLD", "Gold", "Safe haven / macro"),
    ("BTC-USD", "Bitcoin", "Safe haven / macro"),
]
_HELPERS = ["^VIX", "CL=F"]  # needed to DETECT events, not shown as rows

EVENTS = {
    "fed_hike": {
        "label": "Fed raises rates", "emoji": "📈",
        "definition": "Every change up in the Fed funds target since 2000 (FRED DFEDTAR/DFEDTARU).",
        "timing": "pre",
    },
    "fed_cut": {
        "label": "Fed cuts rates", "emoji": "📉",
        "definition": "Every change down in the Fed funds target since 2000, including emergency cuts.",
        "timing": "pre",
    },
    "cpi_high": {
        "label": "High inflation print (CPI ≥ +0.4% m/m)", "emoji": "🔥",
        "definition": "CPI release days where headline CPI rose 0.4% or more month-on-month "
                      "(revised FRED data; not vs. consensus).",
        "timing": "pre",
    },
    "cpi_low": {
        "label": "Soft inflation print (CPI ≤ +0.1% m/m)", "emoji": "🧊",
        "definition": "CPI release days where headline CPI rose 0.1% or less month-on-month.",
        "timing": "pre",
    },
    "vix_spike": {
        "label": "Fear spike (VIX jumps above 30)", "emoji": "😱",
        "definition": "VIX closes above 30 for the first time after a month below 28 — a sudden "
                      "panic, counted once per episode.",
        "timing": "close",
    },
    "oil_spike": {
        "label": "Oil shock (crude +15% in a week)", "emoji": "🛢️",
        "definition": "WTI crude futures up 15%+ over 5 trading days (first trigger per 30 sessions).",
        "timing": "close",
    },
    "fed_repo": {
        "label": "Fed injects cash (overnight repo ≥ $10B)", "emoji": "💉",
        "definition": "Days the NY Fed lent banks $10B+ overnight via repo (FRED RPONTSYD), first in each "
                      "20-session episode — 2019 repo crisis, 2020 Covid, late-2025 reserve squeeze, quarter/year-ends.",
        "timing": "close",
    },
    "fed_balance_up": {
        "label": "Fed balance sheet jumps (+$50B in a week)", "emoji": "🖨️",
        "definition": "Weeks the Fed's total assets (FRED WALCL, Wednesday level, published Thursday 4:30pm ET) "
                      "rose $50B+ — QE / emergency lending; first in each 8-week episode. Measured from Thursday's close.",
        "timing": "close",
    },
}

# Free-text "what if" → closest data-backed event. English + Chinese.
KEYWORDS = {
    "fed_hike": ["hike", "raise rate", "raises rate", "rate rise", "rates up", "rate increase",
                 "hawkish", "加息", "升息", "上调利率"],
    "fed_cut": ["cut", "lower rate", "rate cut", "rates down", "dovish", "降息", "减息", "下调利率"],
    "cpi_high": ["hot cpi", "high cpi", "inflation high", "inflation hot", "inflation rise",
                 "inflation spike", "cpi up", "通胀上升", "通胀高", "通胀升温"],
    "cpi_low": ["low cpi", "soft cpi", "cool cpi", "inflation cool", "inflation low", "disinflation",
                "通胀降温", "通胀回落"],
    "vix_spike": ["crash", "panic", "sell-off", "selloff", "vix", "fear", "black swan", "暴跌", "恐慌"],
    "fed_repo": ["inject", "injection", "repo", "liquidity", "pump", "cash into", "money into", "注资", "流动性", "回购"],
    "fed_balance_up": ["qe", "quantitative easing", "print money", "printing", "balance sheet", "money printer",
                       "stimulus", "量化宽松", "印钞", "扩表"],
    "oil_spike": ["oil", "crude", "opec", "middle east", "strait of hormuz", "石油", "原油", "油价"],
}


# ---------------------------------------------------------------------------
# Caching helpers
# ---------------------------------------------------------------------------

def _cache_path(name: str) -> Path:
    CACHE_DIR.mkdir(exist_ok=True)
    return CACHE_DIR / name


def _cached_json(name: str, max_age_h: float, fn):
    p = _cache_path(name)
    if p.exists() and (time.time() - p.stat().st_mtime) < max_age_h * 3600:
        try:
            return json.loads(p.read_text())
        except Exception:
            pass
    data = fn()
    try:
        p.write_text(json.dumps(data))
    except Exception:
        pass
    return data


# ---------------------------------------------------------------------------
# FRED
# ---------------------------------------------------------------------------

def _fred_key() -> str:
    key = os.environ.get("FRED_API_KEY", "").strip()
    if not key:
        raise RuntimeError("FRED_API_KEY is not set in .env — the Fed and CPI scenarios need it "
                           "(free key: fred.stlouisfed.org/docs/api/api_key.html).")
    return key


def _fred_series(series_id: str, start: str) -> list[list]:
    def fetch():
        r = requests.get(f"{FRED}/series/observations", params={
            "series_id": series_id, "api_key": _fred_key(), "file_type": "json",
            "observation_start": start}, timeout=25)
        r.raise_for_status()
        out = []
        for o in r.json().get("observations", []):
            try:
                out.append([o["date"], float(o["value"])])
            except (KeyError, ValueError, TypeError):
                continue  # FRED uses "." for missing values
        return out
    return _cached_json(f"fred_{series_id}_{start}.json", 12, fetch)


def _fred_release_dates(release_id: int) -> list[str]:
    def fetch():
        r = requests.get(f"{FRED}/release/dates", params={
            "release_id": release_id, "api_key": _fred_key(), "file_type": "json",
            "realtime_start": START, "sort_order": "asc", "limit": 10000,
            "include_release_dates_with_no_data": "false"}, timeout=25)
        r.raise_for_status()
        return [d["date"] for d in r.json().get("release_dates", [])]
    return _cached_json(f"fred_release_{release_id}.json", 12, fetch)


# ---------------------------------------------------------------------------
# Event detection — every instance comes from real data
# ---------------------------------------------------------------------------

def _fed_events() -> list[dict]:
    old = _fred_series("DFEDTAR", "1999-06-01")     # single target, ends 2008-12-15
    new = _fred_series("DFEDTARU", "2008-12-16")    # upper bound of the range, after
    events = []

    def scan(series, lag_days):
        # DFEDTARU records the NEW value on the effective date, which since
        # 2008 has been the day after the announcement (verified live:
        # 2025-09-17 decision -> value changes 2025-09-18). DFEDTAR moves
        # were effective the same day they were announced.
        prev = None
        for d, v in series:
            if prev is not None and abs(v - prev) > 1e-9:
                ann = datetime.strptime(d, "%Y-%m-%d").date() - timedelta(days=lag_days)
                events.append({"date": ann.isoformat(), "change_bp": round((v - prev) * 100),
                               "detail": f"{prev:.2f}% → {v:.2f}%"})
            prev = v

    scan([s for s in old if s[0] >= START], 0)
    # The Dec 16 2008 move (1.00% → 0–0.25%) falls exactly on the series
    # boundary, so neither series sees it as a change — add it explicitly.
    if old and new and abs(old[-1][1] - new[0][1]) > 1e-9:
        events.append({"date": new[0][0], "change_bp": round((new[0][1] - old[-1][1]) * 100),
                       "detail": f"{old[-1][1]:.2f}% → {new[0][1]:.2f}%"})
    scan(new, 1)
    return sorted(events, key=lambda e: e["date"])


def _cpi_events() -> list[dict]:
    cpi = {d[:7]: v for d, v in _fred_series("CPIAUCSL", "1999-01-01")}
    seen_months = set()
    out = []
    for rd in _fred_release_dates(10):  # release_id 10 = Consumer Price Index
        D = datetime.strptime(rd, "%Y-%m-%d").date()
        if D.isoformat() < START:
            continue
        # A CPI release in month M reports month M-1.
        ref = (D.replace(day=1) - timedelta(days=1))
        prev = (ref.replace(day=1) - timedelta(days=1))
        key, pkey = ref.strftime("%Y-%m"), prev.strftime("%Y-%m")
        if key in seen_months or key not in cpi or pkey not in cpi:
            continue
        seen_months.add(key)
        mom = cpi[key] / cpi[pkey] - 1
        # Classify on the unrounded value (a +0.395% print is not "≥ 0.4%"),
        # display the rounded one.
        out.append({"date": D.isoformat(), "mom": round(mom, 4), "_mom_raw": mom,
                    "detail": f"{ref.strftime('%b %Y')} CPI {mom * 100:+.3f}% m/m"})
    return out


def _repo_events() -> list[dict]:
    out, last = [], None
    for d, v in _fred_series("RPONTSYD", "2003-01-01"):
        if v >= 10:
            dt = datetime.strptime(d, "%Y-%m-%d").date()
            if last is None or (dt - last).days > 28:
                out.append({"date": d, "detail": f"${v:,.1f}B overnight repo"})
            last = dt
    return out


def _balance_events() -> list[dict]:
    w = _fred_series("WALCL", "2002-12-01")
    out, last = [], None
    for (d0, v0), (d1, v1) in zip(w, w[1:]):
        chg = (v1 - v0) / 1000.0                     # $M → $B
        if chg >= 50:
            dt = datetime.strptime(d1, "%Y-%m-%d").date()
            if last is None or (dt - last).days > 56:
                out.append({"date": (dt + timedelta(days=1)).isoformat(),
                            "detail": f"+${chg:,.0f}B in a week (total ${v1 / 1e6:,.2f}T)"})
            last = dt
    return out


def _vix_events(panel) -> list[dict]:
    s = panel["^VIX"].dropna() if "^VIX" in panel else None
    if s is None or len(s) < 30:
        return []
    out = []
    vals, idx = s.values, s.index
    for i in range(20, len(s)):
        # First close above 30 after a full month below 28 — catches every
        # sudden panic (9/11, 2008, 2011, 2015, 2018, Covid, 2024, the 2025
        # tariff shock) once each, without re-triggering on every wobble
        # around 30 inside the same episode.
        if vals[i] > 30 and max(vals[i - 20:i]) < 28:
            out.append({"date": idx[i].strftime("%Y-%m-%d"),
                        "detail": f"VIX {vals[i - 1]:.1f} → {vals[i]:.1f}"})
    return out


def _oil_events(panel) -> list[dict]:
    s = panel["CL=F"].dropna() if "CL=F" in panel else None
    if s is None or len(s) < 10:
        return []
    out = []
    last_i = -10**9
    vals, idx = s.values, s.index
    for i in range(5, len(s)):
        if vals[i - 5] <= 0:
            continue  # April 2020 negative crude prices make % moves meaningless
        chg = vals[i] / vals[i - 5] - 1
        if chg >= 0.15 and i - last_i >= 30:
            out.append({"date": idx[i].strftime("%Y-%m-%d"),
                        "detail": f"WTI {vals[i - 5]:.1f} → {vals[i]:.1f} ({chg * 100:+.0f}% in 5d)"})
            last_i = i
    return out


def event_instances(event: str, panel=None) -> list[dict]:
    if event == "fed_hike":
        return [e for e in _fed_events() if e["change_bp"] > 0]
    if event == "fed_cut":
        return [e for e in _fed_events() if e["change_bp"] < 0]
    if event == "cpi_high":
        return [e for e in _cpi_events() if e["_mom_raw"] >= 0.004]
    if event == "cpi_low":
        return [e for e in _cpi_events() if e["_mom_raw"] <= 0.001]
    if event == "fed_repo":
        return _repo_events()
    if event == "fed_balance_up":
        return _balance_events()
    if panel is None:
        panel = price_panel([])
    if event == "vix_spike":
        return _vix_events(panel)
    if event == "oil_spike":
        return _oil_events(panel)
    raise ValueError(f"Unknown event '{event}'")


# ---------------------------------------------------------------------------
# Prices
# ---------------------------------------------------------------------------

def _download(tickers: list[str]):
    import pandas as pd
    import yfinance as yf
    if not tickers:
        return pd.DataFrame()
    df = yf.download(tickers, start=START, auto_adjust=True, progress=False, threads=8)
    if df is None or df.empty:
        return pd.DataFrame()
    close = df["Close"] if "Close" in df else df
    if isinstance(close, pd.Series):
        close = close.to_frame(name=tickers[0])
    idx = pd.to_datetime(close.index)
    if getattr(idx, "tz", None) is not None:
        idx = idx.tz_localize(None)
    close.index = idx
    return close


def price_panel(extra: list[str]):
    """Daily closes since 2000 for the whole universe + extra tickers.
    Cached to disk once per day; extra tickers are fetched on top and merged
    into the cache so the next run doesn't re-download them."""
    import pandas as pd
    want = [t for t, _, _ in UNIVERSE] + _HELPERS + list(extra)
    # pandas version in the filename: a pickle written by one pandas major
    # version isn't guaranteed to load cleanly in another.
    p = _cache_path(f"prices_{date.today().isoformat()}_pd{pd.__version__}.pkl")
    panel = None
    if p.exists():
        try:
            with open(p, "rb") as f:
                panel = pickle.load(f)
        except Exception:
            panel = None
    missing = [t for t in dict.fromkeys(want) if panel is None or t not in panel.columns]
    if missing:
        fresh = _download(missing)
        panel = fresh if panel is None else panel.join(fresh, how="outer")
        try:
            with open(p, "wb") as f:
                pickle.dump(panel, f)
            for old in CACHE_DIR.glob("prices_*.pkl"):  # keep only today's
                if old != p:
                    old.unlink(missing_ok=True)
        except Exception:
            pass
    return panel if panel is not None else pd.DataFrame()


# ---------------------------------------------------------------------------
# Event study
# ---------------------------------------------------------------------------

def _is_asia(ticker: str) -> bool:
    return ticker.startswith("^KLSE") or ticker.upper().endswith(".KL")


def _base_index(s, event_date, timing: str, ticker: str) -> int:
    """Index of the 'before' price for this event.

    US-listed tickers:
      timing 'pre'   (Fed 2pm ET / CPI 8:30am ET): last close strictly BEFORE
                     the announcement day, so the day-of reaction is counted.
      timing 'close' (VIX/oil, only known at the US close): that day's close.
    Asia-listed tickers (KLCI, .KL): Bursa's session on the announcement day
    closes before any US announcement, so the base is always that day's (or
    the last prior) Bursa close — the reaction shows up the next session.
    """
    import pandas as pd
    ts = pd.Timestamp(event_date)
    side = "right" if (_is_asia(ticker) or timing == "close") else "left"
    return int(s.index.searchsorted(ts, side=side)) - 1


def _summ(vals: list[float]) -> dict | None:
    vals = [v for v in vals if v is not None and math.isfinite(v)]
    if not vals:
        return None
    vals.sort()
    n = len(vals)
    med = vals[n // 2] if n % 2 else (vals[n // 2 - 1] + vals[n // 2]) / 2
    return {"n": n, "median": round(med, 4), "mean": round(sum(vals) / n, 4),
            "up_pct": round(sum(1 for v in vals if v > 0) / n, 3),
            "best": round(vals[-1], 4), "worst": round(vals[0], 4)}


def _baseline(s, h: int) -> dict | None:
    """What a NORMAL h-day window looks like for this asset over the same
    history — the comparison that makes the event numbers meaningful."""
    r = (s.shift(-h) / s - 1).dropna()
    r = r[r.apply(lambda v: math.isfinite(v))]
    if len(r) < 50:
        return None
    return {"median": round(float(r.median()), 4), "up_pct": round(float((r > 0).mean()), 3)}


def study(event: str, extra: list[str] | None = None, progress=None) -> dict:
    extra = [t.strip().upper() for t in (extra or []) if t and t.strip()]
    extra = [t for t in dict.fromkeys(extra) if t not in {u[0] for u in UNIVERSE}]
    spec = EVENTS[event]

    if progress:
        progress("Loading price history since 2000…", 20)
    panel = price_panel(extra)
    if progress:
        progress("Finding every past instance of this event…", 45)
    instances = event_instances(event, panel)
    if not instances:
        return {"event": event, "error": "No past instances found for this event."}

    rows_spec = list(UNIVERSE) + [(t, t, "Your stocks") for t in extra]
    rows = []
    if progress:
        progress("Measuring what happened after each one…", 65)
    latest = instances[-1]
    for ticker, label, group in rows_spec:
        if ticker not in panel.columns:
            continue
        s = panel[ticker].dropna()
        s = s[s > 0]
        if len(s) < 60:
            continue
        per_h = {}
        for h in HORIZONS:
            vals = []
            for ev in instances:
                b = _base_index(s, ev["date"], spec["timing"], ticker)
                if b < 0 or b + h >= len(s):
                    continue  # before this asset existed, or window not finished yet
                vals.append(float(s.iloc[b + h] / s.iloc[b] - 1))
            st = _summ(vals)
            base = _baseline(s, h)
            if st and base:
                st["vs_normal_up_pp"] = round((st["up_pct"] - base["up_pct"]) * 100, 1)
                st["vs_normal_median"] = round(st["median"] - base["median"], 4)
            per_h[str(h)] = {"event": st, "normal": base}
        # How it has actually played out since the most recent instance.
        since = None
        b = _base_index(s, latest["date"], spec["timing"], ticker)
        if 0 <= b < len(s) - 1:
            days = len(s) - 1 - b
            if days <= 60:
                since = {"return": round(float(s.iloc[-1] / s.iloc[b] - 1), 4), "trading_days": days}
        if any(v["event"] for v in per_h.values()):
            rows.append({"ticker": ticker, "label": label, "group": group, "h": per_h, "since_latest": since})

    days_ago = (date.today() - datetime.strptime(latest["date"], "%Y-%m-%d").date()).days
    return {
        "event": event,
        "label": spec["label"], "emoji": spec["emoji"], "definition": spec["definition"],
        "n_instances": len(instances),
        "first": instances[0]["date"], "latest": latest, "latest_days_ago": days_ago,
        "recent_instances": list(reversed(instances[-12:])),
        "horizons": list(HORIZONS),
        "rows": rows,
        "caveats": [
            f"{len(instances)} past instances since {instances[0]['date'][:4]} — small samples swing a lot.",
            "Back-to-back events have overlapping windows, so they aren't fully independent.",
            "History describes what tended to happen, not what will happen this time.",
        ] + (["CPI uses today's revised data and has no consensus forecast — 'high' isn't the same "
              "as 'a surprise'."] if event.startswith("cpi") else []),
    }


# ---------------------------------------------------------------------------
# "What's happening now" — data-driven, no guessing
# ---------------------------------------------------------------------------

def current_context() -> dict:
    """Which scenarios are live RIGHT NOW, from the same real data: the most
    recent Fed move / CPI print and how long ago, current VIX, and crude's
    last-5-day move. Used to pre-select the tab and flag 'this just
    happened'. Fails soft per piece."""
    ctx = {"recent": [], "readings": {}}
    try:
        fed = _fed_events()
        if fed:
            f = fed[-1]
            ago = (date.today() - datetime.strptime(f["date"], "%Y-%m-%d").date()).days
            key = "fed_hike" if f["change_bp"] > 0 else "fed_cut"
            ctx["readings"]["fed_last"] = {"date": f["date"], "detail": f["detail"],
                                           "change_bp": f["change_bp"], "days_ago": ago}
            if ago <= 45:
                ctx["recent"].append({"event": key, "date": f["date"], "days_ago": ago,
                                      "detail": f"Fed {'raised' if f['change_bp'] > 0 else 'cut'} "
                                                f"{abs(f['change_bp'])}bp ({f['detail']})"})
    except Exception as e:
        ctx["readings"]["fed_error"] = str(e)
    try:
        cpi = _cpi_events()
        if cpi:
            c = cpi[-1]
            ago = (date.today() - datetime.strptime(c["date"], "%Y-%m-%d").date()).days
            ctx["readings"]["cpi_last"] = {"date": c["date"], "detail": c["detail"], "days_ago": ago}
            if ago <= 35 and (c["_mom_raw"] >= 0.004 or c["_mom_raw"] <= 0.001):
                ctx["recent"].append({"event": "cpi_high" if c["_mom_raw"] >= 0.004 else "cpi_low",
                                      "date": c["date"], "days_ago": ago, "detail": c["detail"]})
    except Exception as e:
        ctx["readings"]["cpi_error"] = str(e)
    try:
        r = _fred_series("RPONTSYD", "2003-01-01")[-30:]
        w = _fred_series("WALCL", "2002-12-01")[-5:]
        big = max(r, key=lambda x: x[1]) if r else None
        ctx["readings"]["fed_liquidity"] = {
            "repo_max_30d": {"date": big[0], "usd_b": big[1]} if big else None,
            "balance_sheet_t": round(w[-1][1] / 1e6, 3) if w else None,
            "balance_sheet_4w_change_b": round((w[-1][1] - w[0][1]) / 1000, 1) if len(w) > 1 else None,
            "as_of": w[-1][0] if w else None}
        for ev in (_repo_events()[-1:] + _balance_events()[-1:]):
            ago = (date.today() - datetime.strptime(ev["date"], "%Y-%m-%d").date()).days
            if ago <= 30:
                ctx["recent"].append({"event": "fed_repo" if "repo" in ev["detail"] else "fed_balance_up",
                                      "date": ev["date"], "days_ago": ago, "detail": ev["detail"]})
    except Exception as e:
        ctx["readings"]["liquidity_error"] = str(e)
    try:
        import yfinance as yf
        v = yf.Ticker("^VIX").history(period="1mo")["Close"].dropna()
        if len(v):
            ctx["readings"]["vix"] = round(float(v.iloc[-1]), 1)
        o = yf.Ticker("CL=F").history(period="1mo")["Close"].dropna()
        if len(o) >= 6 and o.iloc[-6] > 0:
            ctx["readings"]["oil_5d_pct"] = round(float(o.iloc[-1] / o.iloc[-6] - 1) * 100, 1)
            ctx["readings"]["oil"] = round(float(o.iloc[-1]), 2)
    except Exception:
        pass
    return ctx


def default_holdings() -> list[str]:
    """Real MooMoo positions + open paper trades — so 'your stocks' shows up
    without typing anything. Fails soft to []."""
    out = []
    try:
        import moomoo_bridge
        out += [p.get("ticker") for p in (moomoo_bridge.get_positions() or []) if p.get("ticker")]
    except Exception:
        pass
    try:
        import paper_trades as pt
        out += [t.get("ticker") for t in pt.list_trades() if t.get("status") == "open" and t.get("ticker")]
    except Exception:
        pass
    # MooMoo tickers can come back as "US.AAPL" — strip the market prefix.
    clean = []
    for t in out:
        t = str(t).upper()
        if "." in t and t.split(".", 1)[0] in ("US", "HK", "SH", "SZ", "SG", "MY", "JP"):
            t = t.split(".", 1)[1]
        clean.append(t)
    return list(dict.fromkeys(clean))[:12]


# ---------------------------------------------------------------------------
# Write-up
# ---------------------------------------------------------------------------

NARRATIVE_PROMPT = (
    "You are XANTHUM's Scenario analyst. You receive a JSON bundle of REAL event-study statistics: "
    "for every past instance of a macro event, how each asset actually moved over the next 1, 5 and "
    "20 trading days (median move, % of times up, best/worst, sample size n), plus a 'normal' "
    "baseline for the same asset over any window of that length. Returns are fractions (0.012 = "
    "+1.2%). 'vs_normal_up_pp' is percentage points above/below the asset's normal up-rate.\n"
    "Write for a retail investor who doesn't trade professionally. Use ONLY numbers in the bundle; "
    "never invent a figure. Structure, plain text with short headed sections:\n"
    "1. THE SHORT ANSWER — 2 sentences: what the overall market (SPY) usually did over 20 days, "
    "and whether that's better or worse than a normal 20-day stretch.\n"
    "2. WINNERS & LOSERS — the 2-3 best and 2-3 worst sectors/assets over 20 days, with numbers.\n"
    "3. MALAYSIA — what the KLCI (^KLSE) and USD/MYR usually did (USD/MYR up = ringgit weaker).\n"
    "4. YOUR STOCKS — each 'Your stocks' row if any; say plainly when n is small (<8).\n"
    "5. PLAYING OUT NOW — if the latest instance is recent, compare 'since_latest' moves with the "
    "historical pattern: is this time tracking history or breaking from it?\n"
    "6. WHAT TO WATCH — 2 concrete things that would make this time different, then one line: "
    "history, not a forecast; analysis only, not financial advice.\n"
    "Be direct. No hedging filler. Round percentages to one decimal."
)

ASK_PROMPT = (
    "You are XANTHUM's Scenario analyst answering a user's 'what if' question for a retail "
    "investor. Lead with the direct answer in 2 sentences, then the few numbers that matter — "
    "never dump every horizon for every asset.\n"
    "If the bundle has 'study' data, it is REAL historical event-study statistics for the closest "
    "matching event. Returns are FRACTIONS — always present them as percentages with one decimal "
    "(0.0029 → +0.3%, up_pct 0.525 → 52.5% of the time). Say which historical event you're using "
    "as the stand-in and one line on where it might not fit. Focus on the 20-day horizon unless "
    "the question is about the next day or week.\n"
    "If the bundle has no 'study', there is NO historical dataset for this exact scenario: say so "
    "in the first line, then give clearly-labelled reasoning (which sectors are exposed and why) "
    "using the live readings in the bundle, with no made-up statistics.\n"
    "End with one line: analysis only, not financial advice."
)


def narrative(result: dict, lang: str = "en") -> tuple[str | None, str | None]:
    import llm_util
    slim = {k: result[k] for k in ("label", "definition", "n_instances", "first", "latest",
                                   "latest_days_ago", "caveats") if k in result}
    slim["rows"] = result.get("rows", [])
    return llm_util.complete(NARRATIVE_PROMPT, f"Explain what history says about: {result.get('label')}.",
                             json.dumps(slim, default=str), lang=lang, max_tokens=1500)


def match_event(question: str) -> str | None:
    q = question.lower()
    best, score = None, 0
    for ev, words in KEYWORDS.items():
        s = sum(1 for w in words if w in q)
        if s > score:
            best, score = ev, s
    return best


def run(event: str, extra: list[str] | None = None, lang: str = "en", progress=None,
        with_narrative: bool = True) -> dict:
    if event not in EVENTS:
        return {"error": f"Unknown scenario '{event}'."}
    extra = list(extra or []) or default_holdings()
    try:
        res = study(event, extra, progress=progress)
    except RuntimeError as e:
        return {"event": event, "error": str(e)}
    if res.get("error") or not with_narrative:
        return res
    if progress:
        progress("Writing it up in plain words…", 85)
    text, provider = narrative(res, lang)
    res["narrative"] = text
    res["narrative_provider"] = provider
    res["lang"] = lang
    return res


def ask(question: str, extra: list[str] | None = None, lang: str = "en", progress=None) -> dict:
    import llm_util
    ev = match_event(question)
    bundle = {"question": question, "live_readings": {}}
    try:
        bundle["live_readings"] = current_context().get("readings", {})
    except Exception:
        pass
    study_res = None
    if ev:
        study_res = run(ev, extra, lang=lang, progress=progress, with_narrative=False)
        if not study_res.get("error"):
            bundle["study"] = {k: study_res.get(k) for k in ("label", "n_instances", "first", "latest",
                                                            "rows", "caveats")}
    if progress:
        progress("Writing the answer…", 85)
    text, provider = llm_util.complete(ASK_PROMPT, question, json.dumps(bundle, default=str),
                                       lang=lang, max_tokens=1300)
    return {"question": question, "matched_event": ev, "has_data": bool(bundle.get("study")),
            "answer": text, "provider": provider, "study": study_res if bundle.get("study") else None}


def catalog() -> dict:
    return {"events": [{"key": k, "label": v["label"], "emoji": v["emoji"], "definition": v["definition"]}
                       for k, v in EVENTS.items()]}


if __name__ == "__main__":
    import sys
    ev = sys.argv[1] if len(sys.argv) > 1 else "fed_hike"
    r = run(ev, sys.argv[2].split(",") if len(sys.argv) > 2 else [], with_narrative=False)
    print(json.dumps({k: r.get(k) for k in ("label", "n_instances", "first", "latest", "error")}, indent=2))
    for row in r.get("rows", [])[:6]:
        e = row["h"].get("20", {}).get("event") or {}
        print(f"{row['ticker']:8s} 20d median {e.get('median')}  up {e.get('up_pct')}  n={e.get('n')}  "
              f"vs normal {e.get('vs_normal_up_pp')}pp")
