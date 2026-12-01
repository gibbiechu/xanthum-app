"""catalyst_chain.py — every insight XANTHUM has on one stock, joined into ONE dated chain + ONE conclusion.  2026-10-13

Owner: "you can't fix hard rules — that's why we add prediction insights (insider, congress, everything). Combine them
into one chain and come out with a conclusion." Triggered by the MRNA study: the stock didn't fly on chart luck — it flew
on a CHAIN (Aug 19 Phase 3 win, +177% on 19× volume, shorts trapped → Sep 21 ESMO abstracts + FDA COVID clearance →
Oct 7 Nasdaq-100 → Oct 9 FDA flu approval → ESMO Oct 23–27 still ahead) while the Street targets and the "insider
selling" (tax withholding) pointed the wrong way. Each lens alone said something different; only the chain told the story.

analyze(tk, card=None) gathers, fail-soft, everything already in XANTHUM:
  • company events (catalysts.get — recent with impact/size, scheduled with days away)
  • market-confirmed shocks (daily bars: days ≥ ±8% on ≥2× volume in the last 120 sessions, matched to an event)
  • short interest (Moomoo → Yahoo), Street consensus vs price + latest rating change (analyst_view)
  • insiders 90d (SEC Form 4 via holding_engine.insider_detail; planned 10b5-1 sales flagged as noise)
  • Congress trades (openbb_bridge.congressional_trades, ≤45 days late by law)
  • from the card if given: Voices, options flow, insider cluster
→ a chronological chain [{date, kind, dir, text}] → ONE LLM call reads the whole chain and returns the conclusion
  {verdict, direction, horizon_days, why, next_catalyst, what_breaks_it, confidence}; fact_guard checks its numbers.
  If the LLM is down, a plain scored fallback conclusion is used (labelled as such).

verdicts: STORY UNFOLDING (fundamental re-rating with more dated catalysts ahead) · ONE-OFF (event priced, nothing next)
          · FADING (story turning) · MIXED · NO STORY (nothing material).
It is EVIDENCE + a conclusion, never a gate: it is shown on cards / Telegram / the debate, and it does not move
conviction. Every conclusion is logged with the price (catalyst_chain_log.json) and graded at 5/20 sessions vs SPY
(record()) — so we will learn whether the chain is right before anyone leans on it. CATALYST_CHAIN=0 turns it off.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).parent
CACHE = ROOT / "catalyst_chain_cache.json"
LOG = ROOT / "catalyst_chain_log.json"
TTL = int(os.environ.get("CATALYST_CHAIN_TTL_H", "6")) * 3600
_lock = threading.Lock()

VERDICTS = ("STORY UNFOLDING", "ONE-OFF", "FADING", "MIXED", "NO STORY")

_PROMPT = """You are the senior analyst at XANTHUM. Below is ONE dated chain of everything our data feeds know about {tk}
({name}), oldest first, plus the current price. Each line is a fact from a feed (news events, price shocks with volume,
short interest, Street consensus, SEC insider filings, Congress filings, social voices, options flow).

Join the dots like an investor: is there a real STORY (a fundamental change the market is still re-pricing, with more
dated catalysts ahead), was it a ONE-OFF already priced, is it FADING (story turning), MIXED, or is there NO STORY?
Weigh facts by quality: a trial result / approval / contract / index inclusion with a big volume reaction outweighs
analyst opinions; planned (10b5-1) or tax-withholding insider sales are noise; open-market insider buys matter; heavy
short interest after good news = squeeze fuel; Street targets far BELOW price during a re-rating often lag.
Use ONLY the facts given. Do not invent dates, prices or events. If facts are thin, say so and use NO STORY or MIXED.

Return JSON only:
{{"verdict": one of {verdicts}, "direction": "UP"|"DOWN"|"FLAT", "horizon_days": int (5-60),
 "why": "2-3 sentences that connect the chain", "next_catalyst": "next dated event or 'none known'",
 "what_breaks_it": "the fact that would prove this wrong", "confidence": int 1-10}}"""



def congress_material(amount, min_usd=None):
    """True if a Congress trade's disclosed range reaches the materiality floor
    (CONGRESS_MIN_USD, default $100,000 upper bound). Ranges like '$1,001 - $15,000' are noise."""
    import os, re as _re
    floor = float(min_usd if min_usd is not None else os.environ.get("CONGRESS_MIN_USD", "100000"))
    nums = [float(x.replace(",", "")) for x in _re.findall(r"\$?([\d,]{4,})", str(amount or ""))]
    return bool(nums) and max(nums) >= floor

def _j(p: Path, d):
    try:
        return json.loads(p.read_text())
    except Exception:
        return d


def _f(x):
    try:
        v = float(x)
        return v if v == v else None
    except Exception:
        return None


# ---------------------------------------------------------------- gather
def _bars(tk: str):
    try:
        import yfinance as yf
        d = yf.download(tk, period="1y", interval="1d", progress=False, auto_adjust=True)
        if d is None or d.empty:
            return None
        if hasattr(d.columns, "levels"):
            d.columns = [c[0] for c in d.columns]
        return d.dropna(subset=["Close"])
    except Exception:
        return None


def _shocks(d) -> list[dict]:
    """Days the market itself confirmed something: |move| ≥ 8% on ≥ 2× the prior 20-day volume (last 120 sessions)."""
    out = []
    try:
        chg = d["Close"].pct_change() * 100
        vx = d["Volume"] / d["Volume"].rolling(20).mean().shift(1)
        tail = d.index[-120:]
        for ix in tail:
            c, v = _f(chg.loc[ix]), _f(vx.loc[ix])
            if c is not None and v is not None and abs(c) >= 8 and v >= 2:
                out.append({"date": str(ix.date()), "kind": "price_shock", "dir": 1 if c > 0 else -1,
                            "text": f"Price {c:+.1f}% on {v:.1f}× normal volume (close {float(d['Close'].loc[ix]):,.2f})"})
    except Exception:
        pass
    return out[-6:]


def _shock_news(tk: str, name: str, day: str) -> str | None:
    """The headline that explains a price shock: Google News RSS for that exact day (±1). Only a headline that
    names the company is accepted — no LLM, so nothing can be invented."""
    try:
        import requests
        import xml.etree.ElementTree as ET
        from urllib.parse import quote
        base = re.sub(r",?\s+(Inc\.?|Corp(oration)?\.?|Ltd\.?|plc|Holdings|Group|Co\.?)$", "", name or tk, flags=re.I).strip() or tk
        d0 = datetime.strptime(day, "%Y-%m-%d").date()
        q = f'"{base}" after:{d0 - timedelta(days=1)} before:{d0 + timedelta(days=1)}'
        r = requests.get("https://news.google.com/rss/search?q=" + quote(q) + "&hl=en-US&gl=US&ceid=US:en",
                         timeout=8, headers={"User-Agent": "Mozilla/5.0"})
        key = base.split()[0].lower()
        for it in ET.fromstring(r.content).iter("item"):
            t = (it.findtext("title") or "").strip()
            if key in t.lower() or tk.lower() in t.lower():
                return re.sub(r"\s+-\s+[^-]{2,40}$", "", t)[:180]
    except Exception:
        pass
    return None


def _short(tk: str) -> dict | None:
    try:
        import moomoo_data
        rows = moomoo_data.short_interest(tk, 2)
        if rows:
            r = rows[0]
            pct = next((_f(v) for k, v in r.items() if "float" in k.lower() and ("ratio" in k.lower() or "pct" in k.lower() or "percent" in k.lower())), None)
            dtc = next((_f(v) for k, v in r.items() if "day" in k.lower() and "cover" in k.lower()), None)
            if pct is not None:
                pct = pct * 100 if pct < 1 else pct
                return {"pct_float": round(pct, 1), "days_to_cover": dtc, "src": "Moomoo"}
    except Exception:
        pass
    try:
        import yfinance as yf
        i = yf.Ticker(tk).info or {}
        p = _f(i.get("shortPercentOfFloat"))
        if p is not None:
            return {"pct_float": round(p * 100, 1), "days_to_cover": _f(i.get("shortRatio")), "src": "Yahoo"}
    except Exception:
        pass
    return None


def gather(tk: str, card: dict | None = None) -> dict:
    tk = tk.upper()
    card = card or {}
    chain, notes = [], []
    today = datetime.now().date()
    d = _bars(tk)
    price = _f(card.get("price")) or (float(d["Close"].iloc[-1]) if d is not None and len(d) else None)
    name = card.get("name") or tk

    # 1) company events
    try:
        import catalysts
        cd = catalysts.get(tk)
        name = cd.get("name") or name
        for r in cd.get("recent") or []:
            s = {"bullish": 1, "bearish": -1}.get(r.get("impact"), 0)
            chain.append({"date": r.get("date") or "", "kind": "event", "dir": s,
                          "text": f"{r.get('event')} — {r.get('impact')}, size {r.get('magnitude')}/3"
                                  + (f" ({r.get('why')})" if r.get("why") else "")})
        for u in cd.get("upcoming") or []:
            when = u.get("date") or (f"in {u['days_away']}d" if u.get("days_away") is not None else "date n/a")
            chain.append({"date": u.get("date") or (str(today + timedelta(days=u["days_away"])) if u.get("days_away") is not None else "9999"),
                          "kind": "scheduled", "dir": 0, "text": f"SCHEDULED ({when}): {u.get('event')}"
})
        eh = cd.get("earnings_history")
        if eh:
            notes.append(f"Past earnings next-day moves avg ±{eh.get('avg_abs')}%, up {eh.get('up_pct')}% of {eh.get('n')}")
    except Exception:
        pass

    # 2) market-confirmed shocks, each explained by that day's own headline (largest 4)
    if d is not None:
        sh = _shocks(d)
        used = set()
        top4 = sorted(sh, key=lambda x: -abs(float(re.search(r"([+-][\d.]+)%", x["text"]).group(1))))[:4]
        for x in sorted(top4, key=lambda x: x["date"]):      # oldest first, so a repeat headline stays on the first day
            hd = _shock_news(tk, name, x["date"])
            if hd and hd in used:
                hd = None          # same story as an earlier shock (e.g. next-day profit-taking) — don't reuse it
            if hd:
                used.add(hd)
                x["text"] += f" — news that day: \"{hd}\""
        chain += sh
        try:
            c = d["Close"]
            r20 = (c.iloc[-1] / c.iloc[-21] - 1) * 100 if len(c) > 21 else None
            r120 = (c.iloc[-1] / c.iloc[-121] - 1) * 100 if len(c) > 121 else None
            notes.append("Price now {:,.2f}; 1 month {}, 6 months {}".format(
                c.iloc[-1], f"{r20:+.0f}%" if r20 is not None else "n/a", f"{r120:+.0f}%" if r120 is not None else "n/a"))
        except Exception:
            pass

    # 2b) tested base rates (research/us_strategy_search.py, 976 US stocks 2015→2026, OOS 2022→) — evidence, not a rule
    if d is not None and not tk.endswith((".KL", ".HK")):
        try:
            c, v = d["Close"], d["Volume"]
            r1 = c.pct_change(fill_method=None)
            vx = v / v.rolling(20).mean().shift(1)
            recent = [i for i in range(max(1, len(c) - 20), len(c)) if r1.iloc[i] >= 0.08 and vx.iloc[i] >= 2]
            if recent:
                notes.append("Base rate: after a +8% day on 2× volume, US stocks beat the market by ~+1.2% over the next "
                             "20 sessions (56% up, 3,033 tested cases 2022→2026) — last such day "
                             f"{c.index[recent[-1]].date()}, {len(c) - 1 - recent[-1]} session(s) ago")
            dd = c.diff()
            g2 = dd.clip(lower=0).ewm(alpha=0.5, adjust=False).mean()
            l2 = (-dd.clip(upper=0)).ewm(alpha=0.5, adjust=False).mean()
            rsi2 = float((100 - 100 / (1 + g2 / l2.replace(0, float("nan")))).iloc[-1])
            s50, s200 = float(c.rolling(50).mean().iloc[-1]), float(c.rolling(200).mean().iloc[-1])
            if rsi2 < 10 and c.iloc[-1] > s200 and s50 > s200:
                notes.append(f"Base rate: RSI(2) {rsi2:.0f} dip inside an uptrend — such dips beat the market by ~+0.55% "
                             "over 10 sessions (53% up, positive in 11 of 11 years)")
        except Exception:
            pass

    # 3) short interest
    si = _short(tk)
    if si:
        notes.append(f"Short interest {si['pct_float']}% of float"
                     + (f", {si['days_to_cover']:.1f} days to cover" if si.get("days_to_cover") else "") + f" ({si['src']})")

    # 4) Street
    try:
        import analyst_view
        ln = analyst_view.line(tk, price)
        if ln:
            notes.append("Street: " + ln)
    except Exception:
        pass

    # 5) insiders (SEC Form 4)
    try:
        import holding_engine
        ins = holding_engine.insider_detail(tk, 90)
        if ins:
            for b in [x for x in (ins.get("buys") or []) if (x.get("value") or 0) >= float(__import__("os").environ.get("INSIDER_CHAIN_MIN_USD","50000"))][:4]:
                chain.append({"date": b.get("date", ""), "kind": "insider", "dir": 1,
                              "text": f"Insider OPEN-MARKET BUY: {b.get('who')} {b.get('role') or ''} ${b.get('value', 0):,.0f}"})
            sv, planned = ins.get("sell_value") or 0, ins.get("planned_value") or ins.get("planned_sell_value") or 0
            if sv:
                notes.append(f"Insider sales 90d ${sv:,.0f} by {len(ins.get('sellers') or [])} people"
                             + (f" (${planned:,.0f} of it pre-planned 10b5-1 = noise)" if planned else ""))
    except Exception:
        pass

    # 6) Congress
    try:
        import openbb_bridge
        ct = openbb_bridge.congressional_trades(tk)
        for t in [x for x in (ct.get("trades") or []) if congress_material(x.get("amount"))][:4] if ct and ct.get("available") else []:
            typ = str(t.get("transaction_type") or "")
            chain.append({"date": str(t.get("transaction_date") or "")[:10], "kind": "congress",
                          "dir": 1 if "purchase" in typ.lower() or "buy" in typ.lower() else (-1 if "sale" in typ.lower() else 0),
                          "text": f"Congress: {t.get('representative')} {typ} {t.get('amount')} (filed up to 45 days late)"})
    except Exception:
        pass

    # 7) from the card
    if card.get("insider_cluster"):
        notes.append("Insider CLUSTER buying: " + str(card["insider_cluster"].get("why", ""))[:160])
    v = card.get("voices_read")
    if v:
        notes.append(f"Voices: {v.get('mentions')} mention(s), {v.get('bullish')} bullish / {v.get('bearish')} bearish"
                     + (f", BUY call by {', '.join(v.get('buy_calls_by') or [])}" if v.get("buy_calls_by") else ""))
    o = card.get("options_read")
    if isinstance(o, dict) and (o.get("why") or o.get("summary")):
        notes.append("Options: " + str(o.get("why") or o.get("summary"))[:160])

    chain = [x for x in chain if x.get("text")]
    chain.sort(key=lambda x: x.get("date") or "")
    return {"ticker": tk, "name": name, "price": price, "chain": chain[-20:], "context": notes}


# ---------------------------------------------------------------- conclude
def _fallback(g: dict) -> dict:
    """No LLM: plain scoring of the chain (labelled)."""
    today = datetime.now().date()
    s, big, ahead = 0.0, 0, 0
    for x in g["chain"]:
        try:
            age = (today - datetime.strptime(x["date"][:10], "%Y-%m-%d").date()).days
        except Exception:
            age = 30
        if x["kind"] == "scheduled":
            ahead += 1
            continue
        w = 2.0 if x["kind"] in ("price_shock", "insider") else 1.0
        s += x["dir"] * w * (1.0 if age <= 30 else 0.5)
        big += x["kind"] == "price_shock" and x["dir"] > 0
    if not g["chain"]:
        v, dr = "NO STORY", "FLAT"
    elif s >= 2 and ahead:
        v, dr = "STORY UNFOLDING", "UP"
    elif s >= 2:
        v, dr = "ONE-OFF", "FLAT"
    elif s <= -2:
        v, dr = "FADING", "DOWN"
    else:
        v, dr = "MIXED", "FLAT"
    nxt = next((x["text"] for x in g["chain"] if x["kind"] == "scheduled"), "none known")
    return {"verdict": v, "direction": dr, "horizon_days": 20, "confidence": 3,
            "why": f"Scored without the AI (it was unavailable): net signal {s:+.1f}, {big} market-confirmed up-shock(s), "
                   f"{ahead} scheduled event(s) ahead.", "next_catalyst": nxt, "what_breaks_it": "n/a", "fallback": True}


def _conclude(g: dict) -> dict:
    if not g["chain"] and not g["context"]:
        return {"verdict": "NO STORY", "direction": "FLAT", "horizon_days": 20, "confidence": 2,
                "why": "No material events, filings or price shocks found in the feeds.", "next_catalyst": "none known",
                "what_breaks_it": "n/a"}
    try:
        import llm_util
        lines = [f"{x['date'] or '?'} [{x['kind']}] {x['text']}" for x in g["chain"]]
        bundle = "CHAIN (oldest first):\n" + "\n".join(lines) + "\n\nCONTEXT NOW:\n" + "\n".join(g["context"])
        text, _ = llm_util.complete(_PROMPT.format(tk=g["ticker"], name=g["name"], verdicts=list(VERDICTS)),
                                    f"Conclude the chain for {g['ticker']}.", bundle, lang="en",
                                    max_tokens=600, timeout=60, data_label="FEED FACTS")
        m = re.search(r"\{.*\}", text or "", re.S)
        j = json.loads(m.group(0)) if m else None
        if j and j.get("verdict") in VERDICTS:
            try:
                import fact_guard
                facts = {g["ticker"]: {"price": g["price"]}}
                j["why"], bad = fact_guard.annotate(str(j.get("why") or ""), facts)
                if bad:
                    j["fact_flags"] = bad
            except Exception:
                pass
            j["confidence"] = int(j.get("confidence") or 5)
            return j
    except Exception as e:
        print(f"[catalyst_chain] LLM conclusion failed for {g['ticker']}: {e!r}")
    return _fallback(g)


def analyze(tk: str, card: dict | None = None, use_cache: bool = True) -> dict | None:
    if os.environ.get("CATALYST_CHAIN", "1") == "0":
        return None
    tk = tk.upper()
    with _lock:
        c = _j(CACHE, {})
        hit = c.get(tk)
    if use_cache and hit and time.time() - hit.get("_ts", 0) < TTL:
        return hit["data"]
    g = gather(tk, card)
    out = {**g, "conclusion": _conclude(g), "asof": datetime.now().isoformat(timespec="minutes")}
    with _lock:
        c = _j(CACHE, {})
        c[tk] = {"_ts": time.time(), "data": out}
        if len(c) > 600:
            c = dict(sorted(c.items(), key=lambda kv: kv[1].get("_ts", 0))[-400:])
        CACHE.write_text(json.dumps(c, default=str))
        log = _j(LOG, [])
        day = datetime.now().strftime("%Y-%m-%d")
        if not any(r["ticker"] == tk and r["at"][:10] == day for r in log):
            cc = out["conclusion"]
            log.append({"ticker": tk, "at": out["asof"], "price": g["price"], "verdict": cc.get("verdict"),
                        "direction": cc.get("direction"), "confidence": cc.get("confidence"),
                        "fallback": bool(cc.get("fallback"))})
            LOG.write_text(json.dumps(log[-3000:], indent=1, default=str))
    return out


# ---------------------------------------------------------------- show
def short_line(res: dict | None) -> str | None:
    if not res:
        return None
    c = res.get("conclusion") or {}
    arrow = {"UP": "▲", "DOWN": "▼"}.get(c.get("direction"), "·")
    s = f"🔗 Chain: {c.get('verdict')} {arrow} ({c.get('confidence')}/10) — {str(c.get('why') or '')[:220]}"
    if c.get("next_catalyst") and c["next_catalyst"] != "none known":
        s += f" · next: {str(c['next_catalyst'])[:80]}"
    return s


def block(res: dict | None) -> str | None:
    """Full text for the debate / Telegram 'chain X'."""
    if not res:
        return None
    c = res.get("conclusion") or {}
    L = [f"CATALYST CHAIN for {res['ticker']} — every XANTHUM feed joined, oldest first:"]
    L += [f"- {x['date'] or '?'} [{x['kind']}] {x['text']}" for x in res.get("chain") or []]
    if res.get("context"):
        L.append("Now: " + " | ".join(res["context"]))
    L.append(f"CONCLUSION: {c.get('verdict')} · {c.get('direction')} over ~{c.get('horizon_days')} days · confidence "
             f"{c.get('confidence')}/10{' (no-AI fallback)' if c.get('fallback') else ''}")
    L.append(f"Why: {c.get('why')}")
    L.append(f"Next catalyst: {c.get('next_catalyst')} · Would be wrong if: {c.get('what_breaks_it')}")
    return "\n".join(L)


# ---------------------------------------------------------------- grade
def record() -> dict:
    """Grade logged conclusions at 5 / 20 sessions vs SPY (or ^KLSE / ^HSI). EDGE needs ≥30 graded."""
    log = _j(LOG, [])
    if not log:
        return {"n": 0}
    try:
        import yfinance as yf
        import pandas as pd
    except Exception:
        return {"n": len(log)}
    tks = sorted({r["ticker"] for r in log} | {"SPY", "^KLSE", "^HSI"})
    start = min(r["at"][:10] for r in log)
    try:
        px = yf.download(tks, start=start, progress=False, auto_adjust=True, threads=8)["Close"]
    except Exception:
        return {"n": len(log)}
    out = {}
    for r in log:
        bm = "^KLSE" if r["ticker"].endswith(".KL") else "^HSI" if r["ticker"].endswith(".HK") else "SPY"
        try:
            s, b = px[r["ticker"]].dropna(), px[bm].dropna()
            i = s.index.searchsorted(pd.Timestamp(r["at"][:10]) + pd.Timedelta(days=1))
            for h in (5, 20):
                if i + h < len(s):
                    e0, e1 = s.iloc[i], s.iloc[i + h]
                    j = b.index.searchsorted(s.index[i])
                    b0, b1 = b.iloc[j], b.iloc[min(j + h, len(b) - 1)]
                    ex = (e1 / e0 - b1 / b0) * 100
                    k = (r["verdict"], r["direction"], h)
                    out.setdefault(k, []).append(ex)
        except Exception:
            continue
    rows = []
    for (v, dr, h), xs in sorted(out.items()):
        import statistics as st
        rows.append({"verdict": v, "direction": dr, "horizon": h, "n": len(xs), "avg_vs_index": round(st.mean(xs), 2),
                     "hit": round(100 * sum((x > 0) == (dr == "UP") for x in xs if dr in ("UP", "DOWN")) / len(xs), 0)
                     if dr in ("UP", "DOWN") else None})
    return {"n": len(log), "rows": rows}


if __name__ == "__main__":
    import sys
    r = analyze(sys.argv[1] if len(sys.argv) > 1 else "MRNA", use_cache=False)
    print(block(r))
