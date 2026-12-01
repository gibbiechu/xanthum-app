"""cockpit.py — the SIMPLE mode "Investor Cockpit" (2026-10-28).

Owner: "the simple version is horrible, too simple, useless — think like an investor who uses Moomoo".
Simple ≠ empty. Simple = every line is something the investor can DO in the Moomoo app today, with the reason and the
money at stake. Built only from data XANTHUM already has (no new LLM cost):

  account   value · today · open P&L · cash % (Moomoo read-only + manual holdings)
  todo      ranked action list for YOUR holdings: sell / trim / take profit / earnings tonight / near the exit line /
            add in steps — each with the reason and a "In Moomoo:" how-to (order type, shares, price, price alerts)
  fine      holdings that need nothing today (one line each)
  xray      where your money is exposed: biggest sector, biggest stock, "if Nasdaq −15%" $, look-alike pairs
            (portfolio_risk.analyze, cached 3h in the background)
  week      what can move YOUR stocks in the next 10 days: their earnings (usual ±move → $ swing) + Fed/CPI/jobs
  ideas     today's buy ideas sized for THIS account (1% of the account at risk to the stop, max 20% in one name)
  changes   what changed since yesterday: verdict flips on your stocks + new alerts mentioning them
  record    honest scoreboard: XANTHUM's paper trades vs the index over the same dates

Read-only. Never places an order (the how-to text is for the investor to do by hand in Moomoo).
"""
from __future__ import annotations

import json
import math
import os
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(os.getcwd())
RISK_CACHE = ROOT / "cockpit_risk.json"
MACRO_CACHE = ROOT / "cockpit_macro.json"
_bg = {"risk": False}


def _j(p: Path, d):
    try:
        return json.loads(p.read_text())
    except Exception:
        return d


def _f(x, d=None):
    try:
        v = float(x)
        return v if math.isfinite(v) else d
    except Exception:
        return d


def _money(x) -> str:
    x = _f(x, 0) or 0
    return ("−" if x < 0 else "") + "$" + f"{abs(x):,.0f}"


# ---------------------------------------------------------------- account
def account(pf: dict) -> dict:
    s = pf.get("summary") or {}
    pos = pf.get("positions") or []
    total = _f(s.get("total_assets")) or sum(_f(p.get("market_val"), 0) for p in pos)
    cash = _f(s.get("cash"), 0)
    open_pl = sum(_f(p.get("pnl_dollar"), 0) or 0 for p in pos)
    day = 0.0
    for p in pos:
        mv, dp = _f(p.get("market_val"), 0), _f(p.get("day_pct"))
        if dp is not None and mv:
            day += mv - mv / (1 + dp / 100)
    return {"total": round(total or 0, 2), "cash": round(cash or 0, 2),
            "cash_pct": round(100 * (cash or 0) / total, 1) if total else None,
            "open_pl": round(open_pl, 2), "day_pl": round(day, 2) if any(p.get("day_pct") is not None for p in pos) else None,
            "n": len(pos), "source": "Moomoo" if pf.get("moomoo") else ("manual" if pf.get("manual_only") else "")}


# ---------------------------------------------------------------- earnings lookup
def _earn() -> dict:
    return (_j(ROOT / "earnings_calendar.json", {}) or {}).get("rows") or {}


def _et_today():
    try:
        from zoneinfo import ZoneInfo
        n = datetime.now(ZoneInfo("America/New_York"))
    except Exception:
        n = datetime.utcnow() - timedelta(hours=4)
    d = n.date() + (timedelta(days=1) if n.hour >= 16 else timedelta(0))
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def _tdays(ds: str) -> int | None:
    try:
        ed = datetime.fromisoformat(str(ds)[:10]).date()
    except Exception:
        return None
    base = _et_today()
    if ed < base:
        return None
    return sum(1 for k in range((ed - base).days) if (base + timedelta(days=k)).weekday() < 5)


def _when_txt(row: dict) -> str:
    n = _tdays(row.get("date"))
    w = str(row.get("when") or "").upper()
    tm = " after the US close (≈04:00–05:00 MYT next morning)" if "AFTER" in w else \
         " before the US open (≈18:30–21:30 MYT)" if "BEFORE" in w else ""
    day = "today" if n == 0 else "tomorrow" if n == 1 else f"in {n} trading days ({row.get('date')})"
    return day + tm


# ---------------------------------------------------------------- todo
_ORDER = {"SELL": 0, "TRIM": 1, "PROFIT": 1, "EARN": 1, "EXIT": 2, "ADD": 3}


def todo(pf: dict, hr: dict) -> tuple[list, list]:
    earn = _earn()
    items, fine = [], []
    for p in pf.get("positions") or []:
        tk = str(p.get("ticker") or "").upper()
        r = hr.get(tk) or {}
        qty = _f(p.get("qty"), 0) or 0
        px = _f(p.get("current_price")) or _f(r.get("price"))
        val = _f(p.get("market_val")) or (qty * px if px else 0)
        act = str(r.get("action") or r.get("verdict") or "HOLD").upper()
        steps = [s for s in (r.get("steps") or []) if s]
        against = (r.get("top_against") or [""])[0]
        forr = (r.get("top_for") or [""])[0]
        base = {"ticker": tk, "price": px, "qty": qty, "value": round(val or 0, 2), "pnl_pct": _f(p.get("pnl_pct")),
                "pnl": _f(p.get("pnl_dollar")), "verdict": r.get("verdict") or "HOLD"}
        did = False
        trail = _f(r.get("trail")) or (_f(r.get("sma50")) * 0.97 if _f(r.get("sma50")) else None)
        if act.startswith("SELL"):
            items.append({**base, "kind": "SELL", "title": f"Sell {tk}",
                          "why": (r.get("why") or "") + (f" Biggest reason: {against}." if against else ""),
                          "moomoo": ([f"Trade → Sell → Limit order near ${px:,.2f}: {s}" for s in steps[:1]] if steps else
                                     [f"Trade → Sell {int(qty) if qty == int(qty) else qty} sh {tk} → Limit order near ${px:,.2f}" if px else f"Trade → Sell {tk}"])
                          + ["Not sure? Sell half now and set a Stop order on the rest at " + (f"${trail:,.2f}" if trail else "the 50-day line")]})
            did = True
        elif act.startswith("TRIM") or "PROFIT" in act:
            k = "PROFIT" if "PROFIT" in act else "TRIM"
            items.append({**base, "kind": k, "title": ("Take some profit on " if k == "PROFIT" else "Trim ") + tk,
                          "why": (r.get("why") or "") + (f" Main worry: {against}." if against and k == "TRIM" else ""),
                          "moomoo": [f"Trade → Sell → Limit: {s}" if s.lower().startswith("sell") else s for s in steps[:2]]
                          + ([f"Then set a Stop order (Stop Limit, GTC) at ${trail:,.2f} for the shares you keep"] if trail else [])})
            did = True
        e = earn.get(tk)
        n = _tdays(e.get("date")) if e else None
        if e and n is not None and n <= 2:
            mv = _f((e.get("profile") or {}).get("avg_abs")) or 5.0
            items.append({**base, "kind": "EARN", "title": f"{tk} reports earnings {_when_txt(e)}",
                          "why": f"It usually moves ±{mv:.0f}% on results → your {_money(val)} position can swing about "
                                 f"±{_money((val or 0) * mv / 100)} overnight. Direction can't be predicted; only the size can.",
                          "moomoo": ["Decide BEFORE the report: keep all · sell part (cuts the swing) · or set a Stop order under "
                                     + (f"${trail:,.2f}" if trail else "your exit line") + " for after the report",
                                     "Earnings gap alert will ping you when the result lands"]})
            did = True
        if not did and trail and px and px > 0 and (px - trail) / px <= 0.03:
            items.append({**base, "kind": "EXIT", "title": f"{tk} is close to its exit line ${trail:,.2f}",
                          "why": f"Price ${px:,.2f} is within {100 * (px - trail) / px:.1f}% of the line where the idea is wrong.",
                          "moomoo": [f"Set a Stop order (Stop Limit, GTC) at ${trail:,.2f}",
                                     f"Or a price alert: Stock page → Alert → price falls below ${trail:,.2f}"]})
            did = True
        if not did and (act.startswith("DCA") or act.startswith("ADD")):
            buys = [s for s in steps if s.lower().startswith("buy")]
            items.append({**base, "kind": "ADD", "title": f"Add to {tk} in steps (only at these prices)",
                          "why": (r.get("why") or "") + (f" Best reason: {forr}." if forr else ""),
                          "moomoo": [f"Trade → Buy → Limit (GTC): {s}" for s in buys[:3]] + [s for s in steps if not s.lower().startswith("buy")][:1]})
            did = True
        if not did:
            note = (r.get("why") or forr or "No change needed.")
            alert = f" Price alert below ${trail:,.2f}." if trail else ""
            fine.append({**base, "line": (note[:140] + alert).strip()})
    try:   # 2026-10-29 "last time this happened" (track_memory.py, own records, no cost)
        import track_memory as tm
        for it in items:
            if it["kind"] != "EARN":
                it["memory"] = tm.verdict_line(it["ticker"], it.get("verdict") or it["kind"], it.get("price"))
    except Exception as e:
        print(f"[cockpit] memory: {e!r}")
    items.sort(key=lambda x: (_ORDER.get(x["kind"], 9), -(x.get("value") or 0)))
    return items, fine


# ---------------------------------------------------------------- xray (background, cached)
def _risk_refresh():
    try:
        import portfolio_risk
        r = portfolio_risk.analyze()
        r["_ts"] = time.time()
        RISK_CACHE.write_text(json.dumps(r, default=str))
    except Exception as e:
        print(f"[cockpit] risk: {e!r}")
    finally:
        _bg["risk"] = False


def xray() -> dict:
    r = _j(RISK_CACHE, {})
    if (not r or time.time() - (r.get("_ts") or 0) > 3 * 3600) and not _bg["risk"]:
        _bg["risk"] = True
        threading.Thread(target=_risk_refresh, daemon=True).start()
    if not r or r.get("error"):
        return {"pending": True}
    pos = sorted(r.get("positions") or [], key=lambda x: -(x.get("weight") or 0))
    secs = r.get("sectors") or {}
    top_sec = max(secs, key=secs.get) if secs else None
    stress = {s.get("name", ""): s for s in r.get("stress") or []}
    nd = next((v for k, v in stress.items() if k.startswith("Nasdaq")), None)
    sp = next((v for k, v in stress.items() if k.startswith("S&P")), None)
    pairs = r.get("correlated_pairs") or []
    lines = []
    if top_sec:
        lines.append(f"{secs[top_sec]:.0f}% of your money is in {top_sec}" +
                     (" — one bad week for that sector hits almost everything you own." if secs[top_sec] >= 50 else "."))
    if pos:
        lines.append(f"Biggest single stock: {pos[0]['ticker']} = {pos[0].get('weight')}% of the portfolio.")
    if nd:
        lines.append(f"If the Nasdaq falls 15%, your stocks would likely lose about {_money(-nd.get('loss', 0))} ({abs(nd.get('pct', 0)):.0f}%).")
    if pairs:
        lines.append(f"{len(pairs)} pair(s) move almost together (e.g. {pairs[0]['a']} & {pairs[0]['b']}) — less diversified than it looks.")
    fix = None
    if top_sec and secs[top_sec] >= 50:
        fix = f"Your next buy should be OUTSIDE {top_sec} — that lowers risk more than any single stock pick."
    elif pos and (pos[0].get("weight") or 0) > 25:
        fix = f"{pos[0]['ticker']} is over a quarter of the account — consider not adding more to it."
    return {"lines": lines, "fix": fix, "sectors": dict(list(secs.items())[:5]), "vol": r.get("volatility_pct"),
            "var95": r.get("var95_1d"), "stress_nasdaq": nd, "stress_spx": sp, "at": r.get("generated")}


# ---------------------------------------------------------------- week
def week(pf: dict) -> list:
    held = {str(p.get("ticker") or "").upper() for p in pf.get("positions") or []}
    vals = {str(p.get("ticker") or "").upper(): _f(p.get("market_val"), 0) for p in pf.get("positions") or []}
    out = []
    for tk, e in _earn().items():
        if tk not in held:
            continue
        n = _tdays(e.get("date"))
        if n is None or n > 10:
            continue
        mv = _f((e.get("profile") or {}).get("avg_abs")) or 5.0
        out.append({"n": n, "date": str(e.get("date"))[:10], "kind": "earnings", "ticker": tk,
                    "title": f"{tk} earnings {_when_txt(e)}",
                    "impact": f"usual ±{mv:.0f}% → about ±{_money(vals.get(tk, 0) * mv / 100)} on your position"})
    mc = _j(MACRO_CACHE, {})
    if not mc or time.time() - (mc.get("_ts") or 0) > 6 * 3600:
        def _m():
            try:
                import macro_calendar
                MACRO_CACHE.write_text(json.dumps({"_ts": time.time(), "ev": macro_calendar.upcoming(10)}, default=str))
            except Exception as e:
                print(f"[cockpit] macro: {e!r}")
        threading.Thread(target=_m, daemon=True).start()
    keep = ("fomc", "cpi", "nfp", "jobs", "pce", "gdp", "minutes")
    for ev in (mc.get("ev") or []):
        k = str(ev.get("kind", "")).lower()
        nm = str(ev.get("name", ""))
        if not any(x in k or x in nm.lower() for x in keep):
            continue
        out.append({"n": _tdays(ev.get("date")) if ev.get("date") else 99, "date": ev.get("date"), "kind": "macro",
                    "title": nm, "impact": ev.get("what") or "moves the whole market", "local": ev.get("local")})
    out.sort(key=lambda x: (x["n"] if x["n"] is not None else 99, x["kind"] != "earnings"))
    return out[:10]


# ---------------------------------------------------------------- ideas
def ideas(cards: list, acct: dict, held: set) -> list:
    total = acct.get("total") or 0
    out = []
    for c in cards or []:
        if c.get("signal") != "LONG":
            continue
        conv = int(_f(c.get("conviction"), 0) or 0)
        if conv < 5:
            continue
        e, s = _f(c.get("price")), _f(c.get("stop"))
        t1, t2 = _f(c.get("target_1")), _f(c.get("target_2"))
        if not (e and s and e > s):
            continue
        risk_ps = e - s
        sh = int((total * 0.01) / risk_ps) if total else 0
        if total:
            sh = min(sh, int(total * 0.20 / e))
        ts = c.get("tested_setup") or {}
        why = (c.get("reason") or "").split(". ")[0][:170]
        base_rate = ts.get("base_rate") if isinstance(ts, dict) else None
        out.append({"ticker": c.get("ticker"), "name": c.get("name"), "conviction": conv, "entry": e, "stop": s,
                    "t1": t1, "t2": t2, "setup": c.get("setup"), "why": why, "base_rate": base_rate,
                    "held": c.get("ticker") in held, "shares": sh, "cost": round(sh * e, 2) if sh else None,
                    "risk_money": round(sh * risk_ps, 2) if sh else None,
                    "flags": [f for f in (c.get("risk_flags") or [])][:2],
                    "moomoo": ([f"Trade → Buy → Limit {sh} sh @ ${e:,.2f} (Day or GTC)"] if sh else [f"Trade → Buy → Limit @ ${e:,.2f}"])
                    + [f"Attach a Stop order (Stop Limit) at ${s:,.2f}" + (f" and a Take-profit Limit sell at ${t1:,.2f}" if t1 else "")]})
    out.sort(key=lambda x: -x["conviction"])
    out = out[:3]
    try:
        import track_memory as tm
        bymk = {c.get("ticker"): c for c in cards or []}
        for o in out:
            o["memory"] = tm.idea_line(bymk.get(o["ticker"]) or o)
    except Exception as e:
        print(f"[cockpit] memory: {e!r}")
    return out


# ---------------------------------------------------------------- changes
def changes(held: set) -> list:
    log = _j(ROOT / "holding_verdict_log.json", [])
    by: dict = {}
    for r in log:
        by.setdefault(r.get("ticker"), []).append(r)
    out = []
    for tk, rows in by.items():
        if tk not in held or len(rows) < 2:
            continue
        rows.sort(key=lambda r: r.get("date", ""))
        a, b = rows[-2], rows[-1]
        if a.get("verdict") != b.get("verdict"):
            out.append({"ticker": tk, "text": f"{tk}: XANTHUM changed its view {a.get('verdict')} → {b.get('verdict')} "
                                              f"({a.get('date')} → {b.get('date')})"})
    try:
        import notify_hub
        cut = (datetime.now() - timedelta(hours=24)).isoformat()
        for x in notify_hub.items(limit=200).get("items", []):
            if x.get("at", "") < cut:
                continue
            tks = [t.replace("$", "").upper() for t in x.get("tickers") or []]
            hit = [t for t in tks if t in held]
            if hit or x.get("kind") == "urgent":
                out.append({"ticker": (hit or [""])[0], "id": x.get("id"), "at": x.get("at"),
                            "text": x.get("title", "")[:140], "urgent": x.get("kind") == "urgent"})
    except Exception:
        pass
    return out[:8]


# ---------------------------------------------------------------- record
def record() -> dict | None:
    try:
        import benchmark_score
        b = benchmark_score.compute()
        t = b.get("closed") or {}
        if not t or not t.get("n"):
            return None
        return {"n": t.get("n"), "pnl": t.get("pnl"), "bench": t.get("bench_pnl"), "beat_pct": t.get("beat_pct"),
                "ret_pct": t.get("ret_pct"), "bench_pct": t.get("bench_pct"), "label": b.get("benchmark") or "the index"}
    except Exception:
        return None
