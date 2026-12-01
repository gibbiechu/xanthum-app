#!/usr/bin/env python3
"""
market_brain.py — XANTHUM's "investor brain": an economist + pro-trader read of the WHOLE market (2026-10-18).

Owner: "the whole market is down now — you need to think like an economist and a pro trader too."

1. READ (data, no AI): S&P / Nasdaq / small caps / equal-weight vs their 50- and 200-day lines and 52-week highs, VIX, the
   10-year yield and the 3-month bill (curve), crude oil, the dollar, gold, copper, junk-bond credit (HYG), KLCI, Hang Seng,
   USD/MYR, plus the sector money-flow snapshot (rotation_radar) and the MacroRadar backdrop when available.
2. REGIME tags — the SAME definitions as research/regime_study_20261018.py (trend BULL/PULLBACK/BEAR, VIX CALM/NORMAL/FEAR/
   PANIC, rates up, oil spike, credit stress, breadth narrow).
3. PLAYBOOK (tested, not opinion): for today's regime, what each XANTHUM swing setup did historically — from
   research/regime_study_20261018_result.json (976 US stocks 2016→2026) and research/etf_setup_test_20261018_result.json.
   Headline finding: dip-buying and 100/200-day zone buys earned their edge almost entirely when the market was stressed
   (S&P below its 50-day or 200-day, VIX ≥ 22, narrow breadth); in a calm bull their edge was ~0. SHOCK worked in every
   regime. Breakouts had no edge in any regime. Survivor-biased data → evidence, not a guarantee.
4. ECONOMIST NOTE: one LLM call explains the chain in plain English (what is happening → why: rates/oil/dollar/credit →
   who is hurt / who benefits incl. Malaysia & HK → this week's trader playbook from step 3 → what would change the view).
   Only numbers from the data bundle; rule-based fallback text if the model is down.

Nothing here is a gate or a hard rule (owner: no hard rules) — it is context on the scan, the cards, Telegram and the
dashboard. Every daily read is logged (market_brain_log.json) and graded: S&P 20 sessions later vs the stance.
MARKET_BRAIN=0 off. Paper/analysis only.
"""
from __future__ import annotations

import json
import os
import threading
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parent
CACHE = ROOT / "market_brain.json"
LOG = ROOT / "market_brain_log.json"
RESEARCH = Path(__file__).resolve().parent / "research"
_lock = threading.Lock()

TICKERS = {"SPY": "S&P 500", "QQQ": "Nasdaq 100", "IWM": "Small caps", "RSP": "Equal-weight S&P", "^VIX": "VIX",
           "^TNX": "10-year yield", "^IRX": "3-month bill", "CL=F": "Crude oil", "DX-Y.NYB": "US dollar", "GLD": "Gold",
           "HG=F": "Copper", "HYG": "Junk bonds", "IEF": "7-10y Treasuries", "^KLSE": "KLCI", "^HSI": "Hang Seng",
           "MYR=X": "USD/MYR"}

SETUP_KEYS = {   # XANTHUM lane → name in regime_study result
    "shock": "SHOCK (+8% on 2x vol), hold 20",
    "leader_dip": "LEADER DIP (RSI2<10, uptrend, RS60≥+10%, SPY 5d<-1%), hold 10",
    "dip": "PLAIN DIP (RSI2<10, uptrend), hold 10",
    "breakout_volume": "BREAKOUT (20d high, 1.5x vol, uptrend), hold 20",
    "zone200": "ZONE TOUCH 200d (low ≤ 200d, was ≥3% above 5d ago, uptrend), hold 20",
    "zone100": "ZONE TOUCH 100d (low ≤ 100d, was ≥3% above 5d ago, uptrend), hold 20",
}
SETUP_LABEL = {"shock": "SHOCK (+8% on 2× vol)", "leader_dip": "LEADER DIP", "dip": "plain dip", "breakout_volume": "BREAKOUT",
               "zone200": "200-day buy zone", "zone100": "100-day buy zone"}


def _j(p, d):
    try:
        return json.loads(Path(p).read_text())
    except Exception:
        return d


def _w(p, v):
    tmp = Path(p).with_suffix(".tmp")
    tmp.write_text(json.dumps(v, indent=1, default=str))
    os.replace(tmp, p)


# --------------------------------------------------------------------------- 1. read
def read() -> dict:
    import numpy as np
    import yfinance as yf
    df = yf.download(list(TICKERS), period="2y", interval="1d", auto_adjust=True, progress=False, threads=8)["Close"]
    df = df.dropna(how="all")
    out = {"bar": str(df.index[-1].date()), "series": {}}
    for tk, name in TICKERS.items():
        if tk not in df.columns:
            continue
        s = df[tk].dropna()
        if len(s) < 60:
            continue
        last = float(s.iloc[-1])

        def chg(n):
            return round((last / float(s.iloc[-1 - n]) - 1) * 100, 2) if len(s) > n else None
        row = {"name": name, "last": round(last, 3), "1d": chg(1), "5d": chg(5), "20d": chg(20), "60d": chg(60)}
        if len(s) >= 200:
            s50, s200 = float(s.tail(50).mean()), float(s.tail(200).mean())
            row.update({"vs50": round((last / s50 - 1) * 100, 2), "vs200": round((last / s200 - 1) * 100, 2),
                        "off_high": round((last / float(s.tail(252).max()) - 1) * 100, 2)})
        if tk in ("^TNX", "^IRX"):
            row["chg60_pts"] = round(last - float(s.iloc[-61]), 2) if len(s) > 60 else None
            row["chg20_pts"] = round(last - float(s.iloc[-21]), 2) if len(s) > 20 else None
        out["series"][tk] = row
    S = out["series"]
    spy, vix = S.get("SPY", {}), S.get("^VIX", {}).get("last")
    tags = {}
    if spy.get("vs200") is not None:
        tags["trend"] = "BEAR" if spy["vs200"] < 0 else ("PULLBACK" if spy["vs50"] < 0 else "BULL")
    if vix is not None:
        tags["vix"] = "CALM" if vix < 16 else "NORMAL" if vix < 22 else "FEAR" if vix < 30 else "PANIC"
    if S.get("^TNX", {}).get("chg60_pts") is not None:
        tags["rates"] = "RATES UP" if S["^TNX"]["chg60_pts"] >= 0.30 else "rates flat/down"
    if S.get("CL=F", {}).get("60d") is not None:
        tags["oil"] = "OIL SPIKE" if S["CL=F"]["60d"] >= 20 else "oil normal"
    if S.get("HYG", {}).get("20d") is not None:
        tags["credit"] = "CREDIT STRESS" if S["HYG"]["20d"] <= -2 else "credit ok"
    if S.get("IWM", {}).get("20d") is not None and spy.get("20d") is not None:
        tags["breadth"] = "NARROW" if S["IWM"]["20d"] - spy["20d"] <= -3 else "broad"
    out["tags"] = tags
    if S.get("^TNX") and S.get("^IRX"):
        out["curve_pts"] = round(S["^TNX"]["last"] - S["^IRX"]["last"], 2)
    try:
        import rotation_radar
        sn = rotation_radar._j(rotation_radar.CACHE, {}) or {}
        out["rotation"] = {"at": sn.get("at"), "in": [(r["group"], round(r["rs5"], 1)) for r in sn.get("in", [])[:6]],
                           "out": [(r["group"], round(r["rs5"], 1)) for r in sn.get("out", [])[:6]],
                           "defensive_tilt_5d": sn.get("defensive_minus_cyclical_5d")}
    except Exception:
        pass
    try:
        import macroradar
        out["macroradar"] = macroradar.backdrop()
    except Exception:
        pass
    try:
        import macro_calendar
        out["events"] = [f"{e.get('local', '')[:16]} {e['name']}" for e in macro_calendar.upcoming(7)[:8]]
    except Exception:
        pass
    _ = np
    return out


# --------------------------------------------------------------------------- 2/3. playbook
def _cell(res: dict, tag: str, val: str) -> dict:
    return ((res.get(tag) or {}).get(val) or {})


def playbook(tags: dict) -> dict:
    rs = _j(RESEARCH / "regime_study_20261018_result.json", {})
    et = {r["name"]: r for r in _j(RESEARCH / "etf_setup_test_20261018_result.json", [])}
    setups = rs.get("setups") or {}
    rows = []
    for key, name in SETUP_KEYS.items():
        res = setups.get(name) or {}
        if not res:
            continue
        a = res.get("all") or {}
        cells = []
        for tag in ("trend", "vix", "breadth"):
            c = _cell(res, tag, tags.get(tag, ""))
            if c.get("edge") is not None:
                cells.append({"tag": tag, "value": tags[tag], "n": c["n"], "edge": c["edge"], "band": c.get("band"),
                              "net": c["net"]})
        if not cells:
            continue
        # verdict on the TREND cell (largest samples) + VIX cell: both must agree to call it favoured / weak
        tr = next((c for c in cells if c["tag"] == "trend"), cells[0])
        sec = max([c["edge"] for c in cells if c["tag"] in ("vix", "breadth")] or [tr["edge"]])
        sig = lambda c: c.get("band") is not None and c["edge"] - c["band"] > 0
        overall_sig = a.get("band") is not None and (a.get("edge") or 0) - a["band"] > 0
        if not overall_sig and not sig(tr):
            verdict = "NO TESTED EDGE"
        elif sig(tr) or (tr["edge"] >= 0.8 and sec >= 0.5):
            verdict = "FAVOURED NOW"
        elif tr["edge"] <= 0.1:
            verdict = "NO EDGE IN THIS REGIME"
        else:
            verdict = "WORKS, NORMAL STRENGTH"
        rows.append({"setup": key, "label": SETUP_LABEL[key], "verdict": verdict, "all_edge": a.get("edge"),
                     "all_band": a.get("band"), "cells": cells})
    etf = et.get("LEADER DIP (dip + RS60≥+5% vs SPY + SPY 5d<-1%), hold 10") or {}
    etf2 = et.get("DIP + market also dipped (SPY 5d<-1%), hold 10") or {}
    etfz = et.get("ZONE TOUCH 200d (low ≤ 200d, ≥3% above 5d ago), hold 20") or {}
    rot = et.get("ROTATION IN (5d ≥1.5 pts ahead of SPY, SPY flat), hold 20") or {}
    notes = []
    if etf2:
        notes.append(f"ETF DIP (market pulled back): OOS edge {etf2['OOS']['edge']:+.2f}% (±{etf2['OOS']['band']}), "
                     f"leader ETFs {etf.get('OOS', {}).get('edge', 0):+.2f}%; ETF 200-day zone {etfz.get('OOS', {}).get('edge', 0):+.2f}%")
    if rot:
        notes.append(f"Chasing the sectors already getting money (rotation IN) had NO edge: OOS {rot['OOS']['edge']:+.2f}%, "
                     f"positive in {int(rot['pos_years'] * 100)}% of years — rotation is context, not a buy signal")
    mk = ((rs.get("market") or {}).get("hold20") or {})
    mkt = {t: (mk.get(t) or {}).get(tags.get(t)) for t in ("trend", "vix") if tags.get(t)}
    return {"rows": rows, "notes": notes, "market_20d": mkt}


def stance(r: dict) -> dict:
    t = r.get("tags", {})
    S = r.get("series", {})
    tr, vx = t.get("trend"), t.get("vix")
    narrow = t.get("breadth") == "NARROW"
    if tr == "BEAR" and vx in ("FEAR", "PANIC"):
        label, plan = "BEAR + FEAR", "Defence first, but history says this is where the best dip/zone entries come — small size, quality leaders only, staggered."
    elif tr == "BEAR":
        label, plan = "BEAR TREND", "Index below its 200-day. Dips and 200-day zones paid best here historically; keep size small, no breakouts."
    elif tr == "PULLBACK" or vx in ("FEAR", "PANIC"):
        label, plan = "PULLBACK", "Index under its 50-day but above its 200-day. Buy-the-dip regime: leader dips, ETF dips and 100/200-day zones are favoured; skip breakouts and chases."
    elif narrow:
        label, plan = "NARROW BULL", "Index holding up but small caps lagging — money hiding in a few names. Be picky; leader dips and shocks only."
    else:
        label, plan = "CALM BULL", "Uptrend, low fear. Dips and zones had ~no edge in calm bulls — favour SHOCK setups; don't force trades."
    # pro-trader principle (not a tested rule): keep the dollar risk per trade constant — higher volatility = fewer shares
    vix = S.get("^VIX", {}).get("last")
    size = ("normal size" if vix is None or vix < 20 else "smaller share size (same $ risk, wider stops)" if vix < 30
            else "half size, staggered entries")
    return {"label": label, "plan": plan, "sizing": size}


# --------------------------------------------------------------------------- 4. economist note
SYSTEM = ("You are XANTHUM's chief economist AND head trader, writing for a busy retail investor in Malaysia who trades US and "
          "Malaysian stocks. Use ONLY numbers that appear in the DATA BUNDLE — never invent a figure, a date or a news event. "
          "Plain English, short sentences, no jargon without a 3-word explanation. Structure exactly:\n"
          "0) RIGHT NOW (1-2 lines from the LIVE lines: what futures/VIX are doing this moment and whether the headlines "
          "match the prices — if the news shouts crash but futures are up and VIX is down, say so plainly)\n"
          "1) WHAT IS HAPPENING (2 lines: the index, how deep, which part of the market is falling)\n"
          "2) WHY — THE CHAIN (3-4 lines: link rates, oil, dollar, credit, fear gauge into cause → effect → who is hit)\n"
          "3) WHO BENEFITS / WHO IS HURT (US sectors from the rotation data, plus one line for Malaysia/KLCI and Hong Kong)\n"
          "4) TRADER PLAYBOOK THIS WEEK (use the TESTED playbook lines: say which setups are favoured in this regime and which "
          "have no edge, and the sizing note; say these are historical base rates)\n"
          "5) WHAT WOULD CHANGE MY MIND (2 concrete levels or data points)\n"
          "Max 260 words. No advice to buy a specific stock. End with: 'History, not a guarantee.'")


def _fallback(r: dict, pb: dict, st: dict) -> str:
    """Short plain-English summary built from the numbers (used when the AI is unreachable)."""
    S, t = r["series"], r["tags"]
    g = lambda k, f: S.get(k, {}).get(f)
    def pct(k, f):
        v = g(k, f)
        return "n/a" if v is None else f"{v:+.1f}%"
    L = [f"Market mood: {st['label'].title()}. S&P is {pct('SPY', 'off_high')} from its high, Nasdaq {pct('QQQ', 'off_high')}, "
         f"small companies {pct('IWM', 'off_high')}."]
    bits = []
    if g("^TNX", "last") is not None:
        bits.append(f"borrowing costs are high (10-year yield {g('^TNX', 'last'):.2f}%)")
    if g("CL=F", "last") is not None:
        bits.append(f"oil is ${g('CL=F', 'last'):.0f}")
    if g("^VIX", "last") is not None:
        bits.append(f"fear gauge (VIX) is {g('^VIX', 'last'):.0f}, " + ("calm" if g("^VIX", "last") < 20 else "elevated"))
    if bits:
        L.append("Why: " + "; ".join(bits) + ".")
    rot = r.get("rotation") or {}
    if rot.get("in") or rot.get("out"):
        a = ", ".join(x for x, _ in rot.get("in", [])[:3]) or "none"
        b = ", ".join(x for x, _ in rot.get("out", [])[:3]) or "none"
        L.append(f"Money is moving into: {a}. Out of: {b}.")
    L.append("What to do: " + st["plan"] + " Size: " + st["sizing"] + ".")
    L.append("Based on past odds, not a guarantee.")
    return "\n".join(L)


def facts(r: dict, pb: dict, st: dict) -> list[str]:
    """Plain fact sentences — the ONLY numbers the AI may use (it misread raw field names on the first try)."""
    S, F = r["series"], []
    for tk in ("SPY", "QQQ", "IWM", "RSP", "^KLSE", "^HSI"):
        x = S.get(tk)
        if x and x.get("off_high") is not None:
            F.append(f"{x['name']}: {x['5d']:+.1f}% this week, {x['20d']:+.1f}% in 20 days, {x['off_high']:+.1f}% below its 52-week high, "
                     f"{x['vs50']:+.1f}% vs its 50-day average, {x['vs200']:+.1f}% vs its 200-day average")
    for tk, unit in (("^VIX", ""), ("CL=F", "$"), ("DX-Y.NYB", ""), ("GLD", "$"), ("HG=F", "$"), ("HYG", "$"), ("IEF", "$"), ("MYR=X", "")):
        x = S.get(tk)
        if x:
            F.append(f"{x['name']}: {unit}{x['last']:.2f} now, {x['5d']:+.1f}% this week, {x['20d']:+.1f}% in 20 days, {x['60d']:+.1f}% in 60 days")
    for tk in ("^TNX", "^IRX"):
        x = S.get(tk)
        if x:
            F.append(f"{x['name']}: {x['last']:.2f}% now, {x['chg20_pts']:+.2f} percentage points in 20 days, {x['chg60_pts']:+.2f} points in 60 days")
    if r.get("curve_pts") is not None:
        F.append(f"Yield curve (10-year minus 3-month): {r['curve_pts']:+.2f} points")
    rot = r.get("rotation") or {}
    if rot.get("in"):
        F.append("Sectors beating the S&P this week (money IN): " + ", ".join(f"{a} {b:+.1f} pts" for a, b in rot["in"]))
    if rot.get("out"):
        F.append("Sectors lagging the S&P this week (money OUT): " + ", ".join(f"{a} {b:+.1f} pts" for a, b in rot["out"]))
    if r.get("macroradar"):
        F.append("MacroRadar: " + str(r["macroradar"])[:300])
    if r.get("events"):
        F.append("Scheduled next 7 days: " + "; ".join(r["events"][:6]))
    F.append(f"Regime: {st['label']} — " + ", ".join(f"{k}={v}" for k, v in r["tags"].items()))
    for x in pb["rows"]:
        tr = next((c for c in x["cells"] if c["tag"] == "trend"), None)
        if tr:
            F.append(f"Tested setup {x['label']}: in a {tr['value']} market it beat the average stock by {tr['edge']:+.2f}% "
                     f"(±{tr['band']}) — verdict {x['verdict']}")
    F += ["Tested: " + n for n in pb["notes"]]
    F.append(f"Sizing principle: {st['sizing']}")
    try:
        F += live_facts()
    except Exception:
        pass
    return F


def _numbers_ok(txt: str, F: list[str]) -> tuple[bool, list[str]]:
    import re
    allowed = set()
    for f in F:
        for m in re.findall(r"\d+(?:\.\d+)?", f):
            allowed.add(round(float(m), 1))
    bad = []
    for m in re.findall(r"(?<![\w.])\d+(?:\.\d+)?", txt):
        v = float(m)
        if v <= 10 and "." not in m:          # small counts like "1)", "2 levels", "3 days"
            continue
        if not any(abs(v - a) <= max(0.06, 0.02 * a) for a in allowed):
            bad.append(m)
    return len(bad) <= 1, bad


def economist(r: dict, pb: dict, st: dict, lang: str = "en") -> tuple[str, str]:
    F = facts(r, pb, st)
    try:
        import llm_util
        txt, prov = llm_util.complete(SYSTEM, "Write today's market brain note.", json.dumps({"facts": F}, ensure_ascii=False),
                                      lang=lang, max_tokens=900, timeout=60, data_label="FACTS (the only numbers you may use)")
        if txt:
            import re
            txt = re.sub(r"\*+|__", "", txt)
            txt = "\n".join(re.sub(r"^#+\s*", "", l) for l in txt.splitlines()
                            if not re.match(r"^#?\s*(XANTHUM )?MARKET BRAIN", l.strip(), re.I)).strip()
            ok, bad = _numbers_ok(txt, F)
            if ok:
                return txt.strip(), prov or "llm"
            print(f"[market_brain] AI note rejected — numbers not in the data: {bad[:8]}")
    except Exception as e:
        print(f"[market_brain] llm: {e!r}")
    return _fallback(r, pb, st), "rules"


# --------------------------------------------------------------------------- build / cache / log / grade
def build(force: bool = False, max_age_min: int = 180, ai: bool = True) -> dict:
    with _lock:
        c = _j(CACHE, {})
        if not force and c.get("at"):
            age = (datetime.now() - datetime.fromisoformat(c["at"])).total_seconds() / 60
            if age < (15 if c.get("note_by") == "rules" else max_age_min) and (c.get("note") or not ai):
                return c
        r = read()
        pb = playbook(r["tags"])
        st = stance(r)
        note, by = economist(r, pb, st) if ai else (_fallback(r, pb, st), "rules")
        out = {"at": datetime.now().isoformat(timespec="minutes"), "bar": r["bar"], "tags": r["tags"], "stance": st,
               "playbook": pb, "note": note, "note_by": by, "series": r["series"], "rotation": r.get("rotation"),
               "curve_pts": r.get("curve_pts"), "events": r.get("events"), "macroradar": r.get("macroradar")}
        _w(CACHE, out)
        _log(out)
        return out


def _log(b: dict) -> None:
    log = _j(LOG, [])
    if any(x.get("bar") == b["bar"] for x in log):
        return
    log.append({"bar": b["bar"], "at": b["at"], "stance": b["stance"]["label"], "tags": b["tags"],
                "spy": (b["series"].get("SPY") or {}).get("last"),
                "favoured": [x["setup"] for x in b["playbook"]["rows"] if x["verdict"] == "FAVOURED NOW"]})
    _w(LOG, log[-500:])


def record() -> dict:
    """Grade each logged read: S&P return over the next 20 sessions, by stance (does 'PULLBACK = buy' hold up live?)."""
    log = _j(LOG, [])
    if not log:
        return {"n": 0}
    try:
        import yfinance as yf
        s = yf.download("SPY", period="2y", interval="1d", auto_adjust=True, progress=False)["Close"].squeeze().dropna()
        s.index = s.index.tz_localize(None) if getattr(s.index, "tz", None) is not None else s.index
    except Exception:
        return {"n": len(log), "graded": 0}
    by = {}
    for x in log:
        try:
            i = s.index.get_indexer([__import__("pandas").Timestamp(x["bar"])], method="pad")[0]
            if i < 0 or i + 20 >= len(s):
                continue
            r = (float(s.iloc[i + 20]) / float(s.iloc[i]) - 1) * 100
            by.setdefault(x["stance"], []).append(r)
        except Exception:
            continue
    return {"n": len(log), "by_stance": {k: {"n": len(v), "spy_next20_avg": round(sum(v) / len(v), 2),
                                             "up_pct": round(100 * sum(a > 0 for a in v) / len(v))} for k, v in by.items()}}


# --------------------------------------------------------------------------- surfaces
def lines(b: dict | None = None, short: bool = False) -> list[str]:
    b = b or _j(CACHE, {})
    if not b:
        return []
    st = b["stance"]
    S = b.get("series", {})
    g = lambda k, f: (S.get(k) or {}).get(f)
    L = [f"\n🧠 MARKET BRAIN — {st['label']} ({' · '.join(b.get('tags', {}).values())})"]
    try:
        L += live_lines()
    except Exception:
        pass
    try:
        L.append(f"S&P {g('SPY', '5d'):+.1f}% wk ({g('SPY', 'off_high'):+.1f}% off high) · Nasdaq {g('QQQ', 'off_high'):+.1f}% · "
                 f"small caps {g('IWM', 'off_high'):+.1f}% · VIX {g('^VIX', 'last'):.1f} · 10y {g('^TNX', 'last'):.2f}% · oil ${g('CL=F', 'last'):.0f}")
    except Exception:
        pass
    L.append("Plan: " + st["plan"] + f" Size: {st['sizing']}.")
    fav = [x["label"] for x in b["playbook"]["rows"] if x["verdict"] == "FAVOURED NOW"]
    no = [x["label"] for x in b["playbook"]["rows"] if x["verdict"].startswith("NO ")]
    if fav:
        L.append("✅ Tested setups favoured in this regime: " + ", ".join(fav))
    if no:
        L.append("⛔ No edge in this regime: " + ", ".join(no))
    if not short and b.get("note"):
        L.append("\n" + b["note"])
    return L


def text(b: dict | None = None) -> str:
    return "\n".join(lines(b or build(), short=False)).strip()


def card_note(card: dict, b: dict | None = None) -> str | None:
    """One line for a scan card: how its setup did historically in TODAY's regime."""
    b = b or _j(CACHE, {})
    if not b:
        return None
    setup = card.get("setup") or ("trend" if card.get("signal") in ("LONG", "SHORT") else None)
    if setup == "etf_dip":
        return f"🧠 {b['stance']['label']}: ETF dips while the market pulls back are a tested edge (+0.66% vs avg ETF, 10 days)."
    if setup == "trend":
        return f"🧠 {b['stance']['label']}: plain trend cards had no tested edge in any regime — needs its own catalyst."
    row = next((x for x in b["playbook"]["rows"] if x["setup"] == setup), None)
    if not row:
        return None
    tr = next((c for c in row["cells"] if c["tag"] == "trend"), None)
    if not tr:
        return None
    return (f"🧠 {b['stance']['label']}: {row['label']} in a {tr['value']} market historically {tr['edge']:+.2f}% vs the average stock "
            f"(n={tr['n']}) — {row['verdict'].lower()}.")


def attach(cards: list[dict]) -> None:
    if os.environ.get("MARKET_BRAIN", "1") == "0":
        return
    try:
        b = _j(CACHE, {}) or build(ai=False)
    except Exception:
        return
    for c in cards or []:
        n = card_note(c, b)
        if n:
            c["regime_note"] = n


def for_scan() -> dict | None:
    if os.environ.get("MARKET_BRAIN", "1") == "0":
        return None
    try:
        b = build()
        return {k: b[k] for k in ("at", "bar", "tags", "stance", "playbook", "note", "note_by")}
    except Exception as e:
        print(f"[market_brain] {e!r}")
        return None


if __name__ == "__main__":
    import sys
    b = build(force=True, ai="--no-ai" not in sys.argv)
    print(text(b))


# ---------------------------------------------------------------------------- LIVE layer (2026-10-19)
# Owner: "Black Monday calls, but futures opened green and VIX fell — the market brain must know all this."
# The regime read uses yesterday's CLOSES; this layer reads what is trading RIGHT NOW (index futures trade ~23h/day,
# so Sunday-night / Asia-morning moves show here before the US open) + what the street is talking about.
LIVE_CACHE = ROOT / "market_brain_live.json"
LIVE = {"ES=F": "S&P 500 futures", "NQ=F": "Nasdaq 100 futures", "YM=F": "Dow futures", "RTY=F": "Russell 2000 futures",
        "^VIX": "VIX", "CL=F": "Crude oil", "GC=F": "Gold", "DX-Y.NYB": "US dollar", "BTC-USD": "Bitcoin",
        "^N225": "Nikkei", "^HSI": "Hang Seng", "^KLSE": "KLCI"}
NARRATIVE_Q = ["stock market futures", "Wall Street stocks today", "Black Monday OR crash OR selloff stock market"]


def _us_session() -> str:
    try:
        from zoneinfo import ZoneInfo
        n = datetime.now(ZoneInfo("America/New_York"))
        if n.weekday() >= 5 and not (n.weekday() == 6 and n.hour >= 18):
            return "weekend (futures closed)"
        m = n.hour * 60 + n.minute
        if 570 <= m < 960 and n.weekday() < 5:
            return "US regular session"
        if 240 <= m < 570 and n.weekday() < 5:
            return "US pre-market"
        return "overnight futures session"
    except Exception:
        return "?"


def live(max_age_min: int = 10) -> dict:
    c = _j(LIVE_CACHE, {})
    if c.get("at"):
        try:
            if (datetime.now() - datetime.fromisoformat(c["at"])).total_seconds() / 60 < max_age_min:
                return c
        except Exception:
            pass
    out = {"at": datetime.now().isoformat(timespec="minutes"), "session": _us_session(), "quotes": {}, "narrative": []}
    try:
        import yfinance as yf
        tks = list(LIVE)
        d = yf.download(tks, period="5d", interval="1d", auto_adjust=False, group_by="ticker", progress=False, threads=4)
        m = yf.download(tks, period="2d", interval="15m", auto_adjust=False, group_by="ticker", progress=False, threads=4)
        for t in tks:
            try:
                dc = d[t]["Close"].dropna()
                mc = m[t]["Close"].dropna()
                last = float(mc.iloc[-1]) if len(mc) else float(dc.iloc[-1])
                last_ts = (mc.index[-1] if len(mc) else dc.index[-1])
                # reference = the last COMPLETED daily close before the newest bar's day
                day = str(last_ts)[:10]
                prev = dc[[str(i)[:10] < day for i in dc.index]]
                ref = float(prev.iloc[-1]) if len(prev) else float(dc.iloc[-2])
                try:
                    import pandas as _pd
                    ts = _pd.Timestamp(last_ts)
                    ts = ts.tz_localize("UTC") if ts.tzinfo is None else ts
                    age = (_pd.Timestamp.now(tz="UTC") - ts).total_seconds() / 60
                except Exception:
                    age = None
                out["quotes"][t] = {"name": LIVE[t], "last": round(last, 2), "ref": round(ref, 2), "age_min": age,
                                    "chg_pct": round((last / ref - 1) * 100, 2), "as_of": str(last_ts)[:16]}
            except Exception:
                continue
    except Exception as e:
        out["error"] = repr(e)
    try:
        import voices_agent
        seen = set()
        for q in NARRATIVE_Q:
            for r in voices_agent._news_for({"name": q, "news_q": q}, days=1, limit=4):
                k = (r.get("title") or "")[:70].lower()
                if k and k not in seen:
                    seen.add(k)
                    out["narrative"].append({"title": r["title"], "src": r.get("publisher"), "url": r.get("url"), "date": r.get("date")})
        out["narrative"] = out["narrative"][:8]
    except Exception:
        pass
    # cash indices (VIX, Nikkei, KLCI…) don't trade overnight: their "now" is the last session's close → mark stale
    for x in out["quotes"].values():
        x["stale"] = x.get("age_min") is None or x["age_min"] > 90     # no 15-min bar in the last 90 min = not trading now
    out["read"] = _live_read(out)
    _w(LIVE_CACHE, out)
    return out


def _live_read(L: dict) -> str:
    """Plain verdict: what is trading now vs what the headlines claim."""
    q = L.get("quotes", {})
    fut = [q[k]["chg_pct"] for k in ("ES=F", "NQ=F", "YM=F", "RTY=F") if k in q]
    if not fut:
        return "No live futures data."
    avg = sum(fut) / len(fut)
    vix = q.get("^VIX", {})
    if vix.get("stale"):
        vix = {}
    mood = ("futures sharply DOWN" if avg <= -1 else "futures lower" if avg <= -0.3 else
            "futures sharply UP" if avg >= 1 else "futures higher" if avg >= 0.3 else "futures flat")
    s = f"{L.get('session')}: {mood} (avg {avg:+.2f}%)"
    if vix:
        s += f", VIX {vix['last']:.1f} ({vix['chg_pct']:+.1f}%)"
    scary = [n for n in L.get("narrative", []) if __import__("re").search(r"crash|black monday|plunge|selloff|sell-off|panic|tumble", n["title"], __import__("re").I)]
    if scary and avg > -0.3 and (not vix or vix["chg_pct"] <= 0):
        s += " — headlines talk crash/sell-off, but prices are NOT confirming it (futures not down, fear gauge not rising)."
    elif scary and avg <= -1:
        s += " — headlines and prices AGREE: real selling."
    return s


def live_facts(L: dict | None = None) -> list[str]:
    L = L or live()
    F = []
    for t, x in (L.get("quotes") or {}).items():
        if x.get("stale"):
            F.append(f"{x['name']}: {x['last']} at its last close {x['as_of'][:10]} ({x['chg_pct']:+.2f}% that day) — not trading right now")
        else:
            F.append(f"LIVE {x['name']}: {x['last']} now ({x['chg_pct']:+.2f}% vs last close {x['ref']}, as of {x['as_of']})")
    if L.get("read"):
        F.append("LIVE read: " + L["read"])
    for n in (L.get("narrative") or [])[:6]:
        F.append(f"Headline now ({n.get('src') or 'news'}): {n['title']}")
    return F


def live_lines(L: dict | None = None) -> list[str]:
    L = L or live()
    q = L.get("quotes") or {}
    if not q:
        return []
    def f(k, lab):
        x = q.get(k)
        return (f"{lab} {x['chg_pct']:+.2f}%" + (" (last close)" if x.get("stale") else "")) if x else None
    a = [x for x in (f("ES=F", "S&P fut"), f("NQ=F", "Nasdaq fut"), f("YM=F", "Dow fut"), f("RTY=F", "Russell fut")) if x]
    v = q.get("^VIX")
    out = [f"⚡ RIGHT NOW ({L.get('session')}): " + " · ".join(a) + (f" · VIX {v['last']:.1f} ({v['chg_pct']:+.1f}%{', last close — VIX only updates in US hours' if v.get('stale') else ''})" if v else "")]
    b = [x for x in (f("CL=F", "oil"), f("GC=F", "gold"), f("BTC-USD", "BTC"), f("^N225", "Nikkei"), f("^HSI", "HSI"), f("^KLSE", "KLCI")) if x]
    if b:
        out.append("   " + " · ".join(b))
    out.append("   " + L.get("read", ""))
    if L.get("narrative"):
        out.append("   🗞 Street talk: " + " | ".join(n["title"][:80] for n in L["narrative"][:3]))
    return out
