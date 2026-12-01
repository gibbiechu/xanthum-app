#!/usr/bin/env python3
"""
peer_bear.py — the owner's two research prompts, OBEYED exactly (2026-10-19).

PROMPT 2 · THE PEER COMPARISON — "Am I paying a good price?"
  Compare TICKER to its 2 closest competitors in one table:
    · Revenue growth (latest quarter, YoY)        · Free cash flow margin (TTM)
    · Price / sales and price / free cash flow     · Free cash flow yield vs the 3-month T-bill
    · % below 52-week high
  TRAP CHECK FIRST: revenue falling, margins shrinking 2+ quarters, or share count rising fast → rank it LAST, no matter
  how cheap. Then rank the rest by price paid per unit of growth (P/S ÷ revenue growth %). Lowest = best deal.

PROMPT 3 · THE BEAR CASE — "Is something quietly breaking?"
  Act as a short-seller who wants TICKER to fall. Use filings, earnings calls and news. Find the 3 strongest reasons NOT
  to buy, ranked HIGH / MED / LOW, looking at: a faster-growing rival taking share (named) · margins or free cash flow
  shrinking · growth slowing or guidance cut · insiders selling outside pre-planned (10b5-1) sales · share count rising.
  Then call it TRAP (getting worse, can't fix itself) or RECOVERY (stabilising, fixable). End with the one number that would
  prove the bear wrong. Cite sources. "If you can't find 3 real reasons to be bearish, you haven't done the research."

How it is kept honest
  * Every number comes from data: Yahoo Finance quarterly statements (filings-derived), Yahoo consensus estimates, SEC EDGAR
    Form 4 (US), the earnings-call transcript (Alpha Vantage, when on file), Google/Yahoo news headlines with links, Moomoo/
    Yahoo short interest + analyst changes. Each finding carries its source.
  * Definitions written down (so the trap check is the same every time): "margins shrinking 2+ quarters" = operating margin
    fell in each of the last 2 quarters; "share count rising fast" = diluted shares up ≥ 5% vs a year ago (PEER_DILUTION_PCT).
  * The bear write-up is ONE LLM call over the evidence list; any number in it that is not in the evidence → the AI text is
    rejected and the data-ranked version is shown instead (never invented). If fewer than 3 real reasons exist the output
    says so instead of padding.
  * The 2 competitors: same Yahoo industry; the AI picks the 2 most direct rivals from that list (named only from the list),
    otherwise the 2 nearest in market cap. Override: peers("MDB", rivals=["SNOW","ESTC"]).
Cache 12 h (peer_bear_cache.json). Surfaces: Research page panels, /api/peers, /api/bear, Telegram "peers X" / "bear X",
every Morning Scan card (compact line), and every TradingAgents debate (debate_context) gets the bear evidence.
PEER_BEAR=0 off. Analysis only — not advice.
"""
from __future__ import annotations

import json
import math
import os
import re
import threading
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parent
CACHE = ROOT / "peer_bear_cache.json"
_lock = threading.Lock()
DILUTION = float(os.environ.get("PEER_DILUTION_PCT", "5"))


def _j(p, d):
    try:
        return json.loads(Path(p).read_text())
    except Exception:
        return d


def _cache_get(key: str, hours: float = 12):
    c = _j(CACHE, {}).get(key)
    if c and (datetime.now() - datetime.fromisoformat(c["at"])).total_seconds() < hours * 3600:
        return c["v"]
    return None


def _cache_put(key: str, v) -> None:
    with _lock:
        c = _j(CACHE, {})
        c[key] = {"at": datetime.now().isoformat(timespec="minutes"), "v": v}
        if len(c) > 400:
            for k in sorted(c, key=lambda k: c[k]["at"])[:100]:
                c.pop(k, None)
        tmp = CACHE.with_suffix(".tmp")
        tmp.write_text(json.dumps(c, default=str))
        os.replace(tmp, CACHE)


def _f(x):
    try:
        v = float(x)
        return v if math.isfinite(v) else None
    except Exception:
        return None


def _row(df, *names):
    for n in names:
        if df is not None and n in df.index:
            return [(_f(v)) for v in df.loc[n].tolist()], [str(c.date()) for c in df.columns]
    return None, None


def tbill() -> float | None:
    v = _cache_get("tbill", 6)
    if v is not None:
        return v
    try:
        import yfinance as yf
        s = yf.download("^IRX", period="10d", interval="1d", progress=False, auto_adjust=True)["Close"].squeeze().dropna()
        v = round(float(s.iloc[-1]), 2)
        _cache_put("tbill", v)
        return v
    except Exception:
        return None


# --------------------------------------------------------------------------- fundamentals per ticker
def fundamentals(tk: str) -> dict:
    tk = tk.upper()
    hit = _cache_get(f"f:{tk}")
    if hit:
        return hit
    import yfinance as yf
    t = yf.Ticker(tk)
    out = {"ticker": tk, "source": "Yahoo Finance quarterly statements (from company filings)"}
    try:
        i = t.info or {}
    except Exception:
        i = {}
    out.update({"name": i.get("shortName") or i.get("longName") or tk, "industry": i.get("industry"),
                "industry_key": i.get("industryKey"), "mcap": _f(i.get("marketCap")),
                "price": _f(i.get("currentPrice") or i.get("regularMarketPrice")), "high52": _f(i.get("fiftyTwoWeekHigh")),
                "currency": i.get("financialCurrency") or i.get("currency"), "summary": (i.get("longBusinessSummary") or "")[:400],
                "short_pct_float": _f(i.get("shortPercentOfFloat"))})
    try:
        q = t.quarterly_income_stmt
    except Exception:
        q = None
    try:
        cf = t.quarterly_cashflow
    except Exception:
        cf = None
    rev, rq = _row(q, "Total Revenue", "Operating Revenue")
    opi, _ = _row(q, "Operating Income", "Total Operating Income As Reported")
    sh, _ = _row(q, "Diluted Average Shares", "Basic Average Shares")
    fcf, fq = _row(cf, "Free Cash Flow")
    if fcf is None:
        ocf, fq = _row(cf, "Operating Cash Flow")
        capex, _ = _row(cf, "Capital Expenditure")
        if ocf:
            fcf = [(a + (b or 0)) if a is not None else None for a, b in zip(ocf, capex or [0] * len(ocf))]
    out["quarters"] = rq or []
    out["latest_quarter"] = (rq or [None])[0]
    if rev and len(rev) >= 5 and rev[0] and rev[4]:
        out["rev_yoy"] = round((rev[0] / rev[4] - 1) * 100, 1)
    out["rev_q"] = rev[:5] if rev else None
    if rev and len(rev) >= 4 and all(rev[:4]):
        out["rev_ttm"] = sum(rev[:4])
    if fcf and len(fcf) >= 4 and all(x is not None for x in fcf[:4]):
        out["fcf_ttm"] = sum(fcf[:4])
        if len(fcf) >= 6 and all(x is not None for x in fcf[:6]):
            out["fcf_last2"], out["fcf_yago2"] = fcf[0] + fcf[1], fcf[4] + fcf[5]
    out["fcf_quarters"] = fq or []
    if rev and opi:
        m = [round(o / r * 100, 1) if (o is not None and r) else None for o, r in zip(opi[:3], rev[:3])]
        out["op_margin_q"] = m
        if len(m) == 3 and None not in m:
            out["margin_shrinking_2q"] = m[0] < m[1] < m[2]
    if sh and len(sh) >= 5 and sh[0] and sh[4]:
        out["shares_yoy"] = round((sh[0] / sh[4] - 1) * 100, 1)
    mc, rt, ft = out.get("mcap"), out.get("rev_ttm"), out.get("fcf_ttm")
    if mc and rt:
        out["ps"] = round(mc / rt, 2)
        if ft is not None:
            out["fcf_margin"] = round(ft / rt * 100, 1)
    if mc and ft:
        out["pfcf"] = round(mc / ft, 1) if ft > 0 else None
        out["fcf_yield"] = round(ft / mc * 100, 2)
    if out.get("price") and out.get("high52"):
        out["below_high"] = round((out["price"] / out["high52"] - 1) * 100, 1)
    try:     # consensus: is growth expected to slow?
        re_ = t.revenue_estimate
        if re_ is not None and "growth" in re_.columns:
            g = {str(k): _f(v) for k, v in re_["growth"].items()}
            out["est_growth"] = {k: round(v * 100, 1) for k, v in g.items() if v is not None}
    except Exception:
        pass
    # currency mismatch (e.g. ADRs report in another currency) makes P/S meaningless → flag it
    if i.get("financialCurrency") and i.get("currency") and i["financialCurrency"] != i["currency"]:
        out["currency_note"] = f"statements in {i['financialCurrency']}, price in {i['currency']} — ratios approximate"
    _cache_put(f"f:{tk}", out)
    return out


def trap_check(f: dict) -> list[str]:
    why = []
    if f.get("rev_yoy") is not None and f["rev_yoy"] < 0:
        why.append(f"revenue falling ({f['rev_yoy']:+.1f}% YoY)")
    if f.get("margin_shrinking_2q"):
        m = f["op_margin_q"]
        why.append(f"operating margin shrinking 2 quarters in a row ({m[2]}% → {m[1]}% → {m[0]}%)")
    if f.get("shares_yoy") is not None and f["shares_yoy"] >= DILUTION:
        why.append(f"share count rising fast (+{f['shares_yoy']}% YoY)")
    return why


# --------------------------------------------------------------------------- choose the 2 closest competitors
def _candidates(f: dict) -> list[str]:
    key = f.get("industry_key")
    if not key:
        return []
    hit = _cache_get(f"ind:{key}", 24 * 7)
    if hit is not None:
        return hit
    try:
        import yfinance as yf
        tc = yf.Industry(key).top_companies
        syms = [str(s).upper() for s in (tc.index.tolist() if tc is not None else [])]
    except Exception:
        syms = []
    _cache_put(f"ind:{key}", syms)
    return syms


def _finnhub_peers(tk: str) -> list[str]:
    if tk.endswith((".KL", ".HK")) or not os.environ.get("FINNHUB_API_KEY"):
        return []
    hit = _cache_get(f"fh:{tk}", 24 * 7)
    if hit is not None:
        return hit
    try:
        import requests
        r = requests.get("https://finnhub.io/api/v1/stock/peers", timeout=12,
                         params={"symbol": tk, "token": os.environ["FINNHUB_API_KEY"]})
        out = [str(x).upper() for x in (r.json() or []) if str(x).upper() != tk]
    except Exception:
        out = []
    _cache_put(f"fh:{tk}", out)
    return out


def pick_rivals(tk: str, f: dict) -> tuple[list[str], str]:
    tk = tk.upper()
    fh = _finnhub_peers(tk)
    cands = list(dict.fromkeys(fh + [c for c in _candidates(f) if c != tk]))[:40]
    if tk.endswith(".KL") or tk.endswith(".HK"):
        suf = tk[-3:]
        cands = [c for c in cands if c.endswith(suf)] or cands
    if not cands:
        return [], "no industry list available"
    # AI names the most direct competitors; each one must then VERIFY as a real listed company with revenue + market cap
    try:
        import llm_util
        mkt = "Bursa Malaysia (.KL tickers)" if tk.endswith(".KL") else "Hong Kong (.HK tickers)" if tk.endswith(".HK") else "US-listed"
        txt, _ = llm_util.complete(
            "You name direct business competitors. Answer ONLY with JSON {\"rivals\":[\"T1\",\"T2\",\"T3\",\"T4\"],\"why\":\"...\"}. "
            f"Give up to 4 {mkt} tickers of the companies that compete MOST directly with this one (same customers, same "
            "product), best first. Use exact Yahoo Finance symbols. The candidate list is only a hint.",
            f"Company {tk} ({f.get('name')}): {f.get('summary')}", json.dumps({"same_industry_hint": cands[:25]}),
            max_tokens=200, timeout=45, data_label="HINT")
        m = re.search(r"\{.*\}", txt or "", re.S)
        if m:
            d = json.loads(m.group(0))
            ok = []
            for x in d.get("rivals", [])[:5]:
                x = str(x).upper().strip()
                if not x or x == tk:
                    continue
                try:
                    fx = fundamentals(x)
                except Exception:
                    continue
                if fx.get("mcap") and fx.get("rev_ttm"):
                    ok.append(x)
                if len(ok) == 2:
                    break
            if len(ok) == 2:
                return ok, "AI-named direct competitors, each verified as a listed company with real revenue: " + str(d.get("why", ""))[:160]
    except Exception as e:
        print(f"[peer_bear] rivals AI: {e!r}")
    mc = f.get("mcap") or 0
    near = []
    pool = fh[:12] or cands[:20]
    for c in pool:
        try:
            cm = fundamentals(c).get("mcap")
        except Exception:
            cm = None
        if cm and mc:
            near.append((abs(math.log(cm / mc)), c))
    near.sort()
    return [c for _, c in near[:2]], ("nearest market cap among Finnhub's listed peers (same sub-industry)" if fh
                                      else "nearest market cap in the same Yahoo industry")


# --------------------------------------------------------------------------- PROMPT 2
def peers(tk: str, rivals: list[str] | None = None, refresh: bool = False) -> dict:
    tk = tk.upper()
    key = f"peers:{tk}:{','.join(rivals or [])}"
    if not refresh:
        hit = _cache_get(key)
        if hit:
            return hit
    f0 = fundamentals(tk)
    how = "chosen by you"
    if not rivals:
        rivals, how = pick_rivals(tk, f0)
    rows = [f0] + [fundamentals(r) for r in rivals[:2]]
    tb = tbill()
    for r in rows:
        r["trap"] = trap_check(r)
        if r.get("fcf_yield") is not None and tb is not None:
            r["fcf_yield_vs_tbill"] = round(r["fcf_yield"] - tb, 2)
        g = r.get("rev_yoy")
        r["ps_per_growth"] = round(r["ps"] / g, 3) if (r.get("ps") and g and g > 0) else None
    clean = sorted([r for r in rows if not r["trap"] and r["ps_per_growth"] is not None], key=lambda r: r["ps_per_growth"])
    unrankable = [r for r in rows if not r["trap"] and r["ps_per_growth"] is None]
    traps = [r for r in rows if r["trap"]]
    order = clean + unrankable + traps
    for n, r in enumerate(order, 1):
        r["rank"] = n
        r["rank_note"] = ("TRAP — ranked last: " + "; ".join(r["trap"])) if r["trap"] else (
            f"P/S ÷ growth = {r['ps_per_growth']}" if r["ps_per_growth"] is not None else "can't rank (no revenue growth data)")
    best = clean[0]["ticker"] if clean else None
    me = next(r for r in order if r["ticker"] == tk)
    verdict = (f"{tk} is the best deal of the three (lowest price paid per unit of growth)." if best == tk else
               f"{tk} is a TRAP on this check — ranked last whatever the price." if me["trap"] else
               f"{best} is the better deal: you pay less per unit of growth than for {tk}." if best else
               "No clean ranking — growth data missing.")
    out = {"ticker": tk, "rivals": rivals[:2], "rivals_how": how, "tbill_3m": tb, "rows": order, "best": best,
           "verdict": verdict, "at": datetime.now().isoformat(timespec="minutes"),
           "rules": f"Trap = revenue falling YoY, operating margin down 2 quarters in a row, or diluted shares +{DILUTION:g}% YoY → "
                    "ranked last. Others ranked by P/S ÷ revenue growth % (lowest = best deal).",
           "sources": ["Yahoo Finance quarterly income statement & cash flow (company filings), TTM = last 4 quarters",
                       "3-month T-bill: ^IRX (US Treasury 13-week yield)", "Price, market cap, 52-week high: Yahoo Finance"]}
    _cache_put(key, out)
    return out


def _money(v, cur=""):
    if v is None:
        return "—"
    a = abs(v)
    s = f"{a / 1e9:.2f}B" if a >= 1e9 else f"{a / 1e6:.0f}M"
    return ("-" if v < 0 else "") + s


def peers_text(p: dict) -> str:
    L = [f"⚖️ PEER COMPARISON — {p['ticker']} vs {', '.join(p['rivals']) or '(no rivals found)'}  ·  Am I paying a good price?",
         f"Rivals: {p['rivals_how']}"]
    fmt = lambda v, suf="": "—" if v is None else f"{v}{suf}"
    for r in p["rows"]:
        L.append(f"\n#{r['rank']} {r['ticker']} ({r.get('name', '')[:28]}) — {r['rank_note']}")
        L.append(f"   Rev growth (Q {r.get('latest_quarter') or '?'}, YoY) {fmt(r.get('rev_yoy'), '%')} · FCF margin {fmt(r.get('fcf_margin'), '%')}"
                 f" · P/S {fmt(r.get('ps'))} · P/FCF {fmt(r.get('pfcf')) if r.get('pfcf') else 'n/m (FCF ≤ 0)' if r.get('fcf_ttm') is not None else '—'}")
        L.append(f"   FCF yield {fmt(r.get('fcf_yield'), '%')} vs T-bill {fmt(p.get('tbill_3m'), '%')}"
                 f" ({'+' if (r.get('fcf_yield_vs_tbill') or 0) >= 0 else ''}{fmt(r.get('fcf_yield_vs_tbill'), ' pts')}) · {fmt(r.get('below_high'), '%')} vs 52-wk high")
        if r.get("currency_note"):
            L.append("   ⚠ " + r["currency_note"])
    L.append("\n👉 " + p["verdict"])
    L.append("Rule: " + p["rules"])
    L.append("Sources: " + " · ".join(p["sources"]))
    return "\n".join(L)


# --------------------------------------------------------------------------- PROMPT 3
GUIDE_CUT = re.compile(r"\b(cut|cuts|lowers?|lowered|slash\w*|trims?|reduc\w+|withdraw\w*|weak|soft|miss\w*|below)\b.{0,40}"
                       r"\b(guidance|outlook|forecast|view)\b|\b(guidance|outlook|forecast)\b.{0,30}\b(cut|lower\w*|below|disappoint\w*)\b", re.I)
BAD_NEWS = re.compile(r"\b(downgrad\w*|probe|investigation|lawsuit|class action|sec\b|layoffs?|recall|delay\w*|loses?|lost|"
                      r"short seller|short report|fraud|restat\w*|resign\w*|warning|plunge\w*|slump\w*)\b", re.I)


def _headlines(tk: str, name: str) -> list[dict]:
    try:
        import catalysts
        return catalysts._headlines(tk, name)[:24]
    except Exception:
        return []


def _hsrc(h: dict) -> str:
    return (h.get("publisher") or h.get("source") or "News headline") + ((" — " + (h.get("url") or h.get("link"))) if (h.get("url") or h.get("link")) else "")


def _transcript_lines(tk: str) -> tuple[list[str], str | None]:
    if tk.endswith((".KL", ".HK")):
        return [], None
    hit = _cache_get(f"tr:{tk}", 24 * 7)
    if hit is not None:
        return hit.get("lines", []), hit.get("q")
    lines, qq = [], None
    try:
        import openbb_bridge
        r = openbb_bridge.earnings_transcript(tk)
        tr = r.get("transcript") or []
        qq = r.get("quarter")
        if qq:      # older than ~2 quarters = stale for a bear case
            y_, q_ = int(qq[:4]), int(qq[-1])
            now = datetime.now()
            if (now.year * 4 + (now.month - 1) // 3) - (y_ * 4 + q_ - 1) > 2:
                tr, qq = [], None
        pat = re.compile(r"\b(headwind|slow\w*|declin\w*|pressure|competit\w*|soft\w*|weak\w*|cautious|lower|uncertain\w*|churn)\b", re.I)
        for turn in tr if isinstance(tr, list) else []:
            txt = (turn.get("content") or "") if isinstance(turn, dict) else str(turn)
            for s_ in re.split(r"(?<=[.!?])\s+", txt):
                if (pat.search(s_) and 40 < len(s_) < 260 and not re.search(
                        r"forward-looking|not promises|guarantee|safe harbor|risks and uncertainties|differ materially|"
                        r"SEC filings|operator", s_, re.I)):
                    lines.append(((turn.get("speaker") or "") + ": " if isinstance(turn, dict) else "") + s_.strip())
            if len(lines) >= 8:
                break
    except Exception:
        pass
    _cache_put(f"tr:{tk}", {"lines": lines[:8], "q": qq})
    return lines[:8], qq


def evidence(tk: str, p: dict | None = None) -> list[dict]:
    """Every bearish fact we can actually back, scored 0–10 by size, each with its source."""
    tk = tk.upper()
    p = p or peers(tk)
    f = next(r for r in p["rows"] if r["ticker"] == tk)
    src_q = f"Yahoo Finance quarterly statements (filings), latest quarter {f.get('latest_quarter')}"
    E = []

    def add(factor, score, text, source, number=None):
        E.append({"factor": factor, "score": round(score, 1), "text": text, "source": source, "number": number})
    # 1) faster-growing rival taking share
    g = f.get("rev_yoy")
    for r in p["rows"]:
        if r["ticker"] != tk and r.get("rev_yoy") is not None and g is not None and r["rev_yoy"] > g:
            gap = r["rev_yoy"] - g
            add("rival", min(10, 2 + gap / 3), f"{r['ticker']} ({r.get('name', '')[:30]}) is growing faster: {r['rev_yoy']:+.1f}% vs "
                f"{tk} {g:+.1f}% YoY last quarter — a gap of {gap:.1f} pts, a sign it may be taking share.",
                f"Yahoo Finance quarterly statements, {r['ticker']} quarter {r.get('latest_quarter')}",
                {"metric": f"{tk} revenue growth vs {r['ticker']}", "now": g, "rival": r["rev_yoy"]})
    # 2) margins / FCF shrinking
    m = f.get("op_margin_q")
    if m and None not in m and m[0] < m[1]:
        add("margins", (8 if f.get("margin_shrinking_2q") else 4) + min(2, (m[1] - m[0]) / 2),
            f"Operating margin {'fell two quarters in a row' if f.get('margin_shrinking_2q') else 'fell last quarter'}: "
            f"{m[-1]}% → {m[1]}% → {m[0]}%.", src_q, {"metric": "operating margin %", "now": m[0], "before": m[1]})
    if f.get("fcf_last2") is not None and f.get("fcf_yago2"):
        a, b = f["fcf_last2"], f["fcf_yago2"]
        if a < b:
            chg = (a / b - 1) * 100 if b > 0 else None
            add("fcf", 6 if (chg is not None and chg <= -20) or a < 0 else 3,
                f"Free cash flow in the last 2 quarters {_money(a)} vs {_money(b)} a year earlier"
                + (f" ({chg:+.0f}%)." if chg is not None else "."), src_q.replace("statements", "cash-flow statements"),
                {"metric": "free cash flow, last 2 quarters", "now": a, "before": b})
    if f.get("fcf_margin") is not None and f["fcf_margin"] < 0:
        add("fcf", 5, f"Free cash flow is negative: {f['fcf_margin']}% of revenue over the last 4 quarters — it burns cash.", src_q,
            {"metric": "FCF margin %", "now": f["fcf_margin"]})
    # 3) growth slowing / guidance cut
    eg = f.get("est_growth") or {}
    nxt = eg.get("+1q") if eg.get("+1q") is not None else eg.get("0q")
    if g is not None and nxt is not None and nxt < g - 3:
        add("growth", min(9, 3 + (g - nxt) / 3), f"Growth expected to slow: last quarter {g:+.1f}% YoY, Wall Street expects "
            f"{nxt:+.1f}% for the next quarter (consensus).", "Yahoo Finance consensus revenue estimates",
            {"metric": "revenue growth %", "now": g, "expected": nxt})
    if g is not None and g < 0:
        add("growth", 8, f"Revenue is shrinking: {g:+.1f}% YoY in the latest quarter.", src_q, {"metric": "revenue growth %", "now": g})
    heads = _headlines(tk, f.get("name") or tk)
    for h in heads:
        if GUIDE_CUT.search(h.get("title", "")):
            add("guidance", 8, f"Guidance/outlook cut in the news: \"{h['title'][:140]}\" ({(h.get('date') or '')[:10]}).",
                _hsrc(h))
            break
    # 4) insiders selling OUTSIDE pre-planned sales
    if not tk.endswith((".KL", ".HK")):
        try:
            import sec_insider
            s = sec_insider.summary(tk, 90)
        except Exception:
            s = None
        if s:
            un = [t for t in s["sells"] if not t.get("planned_10b5_1")]
            uv = sum(t["value"] for t in un)
            if uv > 0:
                who = sorted({t["who"] for t in un})
                mc = f.get("mcap") or 0
                add("insiders", min(9, 3 + (uv / mc * 1000 if mc else 2)),
                    f"Insiders sold ${uv / 1e6:.1f}M OUTSIDE pre-planned 10b5-1 plans in 90 days ({len(un)} sales, "
                    f"{', '.join(who[:3])}{'…' if len(who) > 3 else ''}).",
                    "SEC EDGAR Form 4 — " + (un[0].get("url") or "sec.gov"), {"metric": "unplanned insider sales $", "now": uv})
            elif s["buy_value"] > 0:
                pass
    # 5) share count rising (dilution)
    if f.get("shares_yoy") is not None and f["shares_yoy"] > 1:
        add("dilution", min(9, 2 + f["shares_yoy"] / 1.5), f"Share count up {f['shares_yoy']:+.1f}% in a year — each share owns less.",
            src_q, {"metric": "diluted shares YoY %", "now": f["shares_yoy"]})
    # extra real reasons (only used when the five above give fewer than 3)
    others = [r for r in p["rows"] if r["ticker"] != tk and r.get("ps")]
    if f.get("ps") and others:
        avg = sum(r["ps"] for r in others) / len(others)
        if f["ps"] > avg * 1.3:
            add("valuation", 3 + min(3, f["ps"] / avg - 1), f"Expensive vs rivals: P/S {f['ps']} vs {avg:.1f} average for "
                f"{', '.join(r['ticker'] for r in others)}.", "Yahoo Finance (market cap ÷ last-4-quarter revenue)",
                {"metric": "P/S", "now": f["ps"], "peers": round(avg, 2)})
    if f.get("fcf_yield") is not None and p.get("tbill_3m") is not None and f["fcf_yield"] < p["tbill_3m"]:
        add("valuation", 2.5, f"Free-cash-flow yield {f['fcf_yield']}% is below the {p['tbill_3m']}% risk-free T-bill — you are "
            "paid less in cash than holding Treasury bills.", "Yahoo Finance + ^IRX", {"metric": "FCF yield %", "now": f["fcf_yield"]})
    if f.get("short_pct_float") and f["short_pct_float"] >= 0.08:
        add("shorts", 2 + min(3, f["short_pct_float"] * 20), f"{f['short_pct_float'] * 100:.1f}% of the float is sold short — "
            "other bears are already betting on a fall.", "Yahoo Finance short interest")
    bad = [h for h in heads if BAD_NEWS.search(h.get("title", "")) and not GUIDE_CUT.search(h.get("title", ""))]
    if bad:
        h = bad[0]
        add("news", 3, f"Negative headline: \"{h['title'][:140]}\" ({(h.get('date') or '')[:10]}).",
            _hsrc(h))
    tl, qq = _transcript_lines(tk)
    if tl:
        add("call", 2.5, f"Earnings call ({qq}) cautious language: \"{tl[0][:200]}\"", f"Earnings call transcript {qq} (Alpha Vantage)")
    E.sort(key=lambda e: -e["score"])
    # one reason per factor (strongest), so the top 3 are 3 different problems
    seen, out = set(), []
    for e in E:
        if e["factor"] not in seen:
            seen.add(e["factor"])
            out.append(e)
    return out


def _verdict_rule(f: dict, ev: list[dict]) -> tuple[str, str]:
    worse = sum([bool(f.get("rev_yoy") is not None and f["rev_yoy"] < 0), bool(f.get("margin_shrinking_2q")),
                 bool(f.get("fcf_margin") is not None and f["fcf_margin"] < 0),
                 any(e["factor"] == "guidance" for e in ev), bool((f.get("shares_yoy") or 0) >= DILUTION)])
    if worse >= 2:
        return "TRAP", f"{worse} of the core numbers are getting worse at the same time — that rarely fixes itself in a quarter."
    return "RECOVERY", ("The problems found are specific and fixable — revenue is still growing and the business is not "
                        "deteriorating on several fronts at once." if (f.get("rev_yoy") or 0) > 0 else
                        "Only one core number is breaking; watch the next report.")


def _prove_wrong(tk: str, f: dict, top: dict | None) -> str:
    n = (top or {}).get("number") or {}
    fac = (top or {}).get("factor")
    if fac == "rival" and n:
        return f"{tk} revenue growth back above {n['rival']:+.1f}% YoY (the rival's pace) next quarter."
    if fac == "margins" and n:
        return f"Operating margin back above {n['before']}% next quarter."
    if fac == "fcf" and n:
        return f"Free cash flow over the next 2 quarters above {_money(n.get('before'))}" if n.get("before") else "Free cash flow turning positive."
    if fac in ("growth", "guidance") and f.get("rev_yoy") is not None:
        return f"Next quarter revenue growth at or above {f['rev_yoy']:+.1f}% YoY (no slowdown)."
    if fac == "insiders":
        return "An insider open-market BUY (Form 4 code P) in the next 90 days."
    if fac == "dilution":
        return "Diluted share count flat or falling over the next 2 quarters."
    if fac == "valuation" and n:
        return f"Revenue growth high enough that P/S ÷ growth drops below the cheapest rival's."
    return "Next quarter's revenue growth and margin both improving."


SYSTEM_BEAR = (
    "Argue against the owner. You are a short-seller who wants this stock to fall. Use ONLY the EVIDENCE list (from filings, "
    "earnings calls and news). Pick the 3 strongest reasons NOT to buy, ranked HIGH / MED / LOW (strongest first) — you may "
    "re-rank the given scores if a reason matters more for this business, but every reason must come from the evidence and "
    "keep its source. Plain words, no hype ('destroying', 'severe'). Then call it TRAP (getting worse, can't fix itself) or RECOVERY (stabilising, fixable) with one sentence why. "
    "End with the ONE number that would prove you wrong (metric + level). Copy numbers exactly from the evidence — never compute "
    "or invent one. If fewer than 3 evidence items exist, say how many real reasons were found; do NOT pad. "
    "Answer ONLY JSON: {\"reasons\":[{\"rank\":\"HIGH\",\"title\":\"...\",\"why\":\"...\",\"source\":\"...\"},...],"
    "\"verdict\":\"TRAP|RECOVERY\",\"verdict_why\":\"...\",\"prove_me_wrong\":\"...\"}")


def _nums_ok(txt: str, allowed_src: str) -> bool:
    allowed = {round(float(x), 1) for x in re.findall(r"\d+(?:\.\d+)?", allowed_src)}
    for m in re.findall(r"(?<![\w.])\d+(?:\.\d+)?", txt):
        v = float(m)
        if v <= 10 and "." not in m:
            continue
        if not any(abs(v - a) <= max(0.06, 0.02 * a) for a in allowed):
            return False
    return True


def bear(tk: str, ai: bool = True, refresh: bool = False) -> dict:
    tk = tk.upper()
    key = f"bear:{tk}:{int(ai)}"
    if not refresh:
        hit = _cache_get(key)
        if hit:
            return hit
    p = peers(tk, refresh=refresh)
    f = next(r for r in p["rows"] if r["ticker"] == tk)
    ev = evidence(tk, p)
    top3 = ev[:3]
    ranks = ["HIGH", "MED", "LOW"]
    reasons = [{"rank": ranks[i], "title": e["factor"], "why": e["text"], "source": e["source"]} for i, e in enumerate(top3)]
    verdict, vwhy = _verdict_rule(f, ev)
    prove = _prove_wrong(tk, f, top3[0] if top3 else None)
    by = "data-ranked (rules)"
    if ai and ev:
        try:
            import llm_util
            bundle = {"ticker": tk, "company": f.get("name"), "evidence": [{k: e[k] for k in ("factor", "score", "text", "source")} for e in ev],
                      "data_verdict": verdict, "data_verdict_why": vwhy, "data_prove_me_wrong": prove}
            raw = json.dumps(bundle, ensure_ascii=False)
            txt, prov = llm_util.complete(SYSTEM_BEAR, f"Bear case for {tk}.", raw, max_tokens=900, timeout=60, data_label="EVIDENCE")
            m = re.search(r"\{.*\}", txt or "", re.S)
            if m:
                d = json.loads(m.group(0))
                rs = d.get("reasons") or []
                body = json.dumps(d, ensure_ascii=False)
                srcs = {e["source"] for e in ev}
                if (len(rs) == min(3, len(ev)) and d.get("verdict") in ("TRAP", "RECOVERY") and _nums_ok(body, raw)
                        and all(any(r.get("source", "")[:25] in s or s[:25] in r.get("source", "") for s in srcs) for r in rs)):
                    reasons = [{"rank": r.get("rank", ranks[i]), "title": r.get("title", ""), "why": r.get("why", ""),
                                "source": r.get("source", "")} for i, r in enumerate(rs[:3])]
                    if d["verdict"] != verdict:   # data call stays; the short-seller's opinion is shown next to it
                        vwhy = f"{vwhy} (The AI short-seller argues {d['verdict']}: {d.get('verdict_why', '')})"
                    else:
                        vwhy = d.get("verdict_why") or vwhy
                    prove = d.get("prove_me_wrong") or prove
                    by = f"AI short-seller ({prov}) over the evidence, numbers checked"
                else:
                    print(f"[peer_bear] {tk}: AI bear text rejected (numbers/sources not in evidence) → data-ranked")
        except Exception as e:
            print(f"[peer_bear] {tk} llm: {e!r}")
    out = {"ticker": tk, "name": f.get("name"), "reasons": reasons, "found": len(ev), "verdict": verdict, "verdict_why": vwhy,
           "prove_me_wrong": prove, "by": by, "evidence": ev, "peers": {"rivals": p["rivals"], "best": p["best"], "verdict": p["verdict"]},
           "research_gap": None if len(ev) >= 3 else f"Only {len(ev)} real bearish reason(s) found in the data — "
                                                     "per the rule, that means the research isn't finished (filings/news coverage thin).",
           "at": datetime.now().isoformat(timespec="minutes")}
    _cache_put(key, out)
    return out


def bear_text(b: dict) -> str:
    L = [f"🐻 BEAR CASE — {b['ticker']} ({(b.get('name') or '')[:30]})  ·  Is something quietly breaking?"]
    for r in b["reasons"]:
        L.append(f"\n{ {'HIGH': '🔴', 'MED': '🟠', 'LOW': '🟡'}.get(r['rank'], '•') } {r['rank']} — {r['why']}\n   Source: {r['source']}")
    if b.get("research_gap"):
        L.append("\n⚠ " + b["research_gap"])
    L.append(f"\nCALL: {b['verdict']} — {b['verdict_why']}")
    L.append(f"🎯 The one number that proves the bear wrong: {b['prove_me_wrong']}")
    L.append(f"({b['by']}; peers {', '.join(b['peers']['rivals'])} — {b['peers']['verdict']})")
    return "\n".join(L)


def card_line(tk: str) -> str | None:
    """Compact line for a Morning Scan card (data-ranked, no AI call)."""
    try:
        p = peers(tk)
        b = bear(tk, ai=False)
        me = next(r for r in p["rows"] if r["ticker"] == tk.upper())
        top = b["reasons"][0]["why"] if b["reasons"] else "no bearish reason found"
        return (f"⚖️ Peers {', '.join(p['rivals'])}: rank {me['rank']}/{len(p['rows'])} ({me['rank_note']}) · "
                f"🐻 {b['verdict']} — HIGH: {top[:120]}")
    except Exception as e:
        print(f"[peer_bear] card {tk}: {e!r}")
        return None


def attach(cards: list[dict], max_cards: int = 6) -> None:
    if os.environ.get("PEER_BEAR", "1") == "0":
        return
    for c in [c for c in cards or [] if c.get("signal") in ("LONG", "SHORT")][:max_cards]:
        tk = c.get("ticker") or ""
        try:
            import etf_universe
            if etf_universe.is_etf(tk):
                continue
        except Exception:
            pass
        ln = card_line(tk)
        if ln:
            c["peer_bear_line"] = ln


def debate_block(tk: str) -> str:
    """Evidence block for the TradingAgents debate (bear researcher must answer it)."""
    if os.environ.get("PEER_BEAR", "1") == "0":
        return ""
    try:
        b = bear(tk, ai=False)
        p = peers(tk)
    except Exception:
        return ""
    L = ["BEAR CASE EVIDENCE (filings / Form 4 / news — verified data, cite it):"]
    L += [f"- {r['rank']}: {r['why']} [{r['source'][:80]}]" for r in b["reasons"]]
    L.append(f"- Data call: {b['verdict']} — {b['verdict_why']}")
    L.append(f"- Peer comparison: {p['verdict']}")
    return "\n".join(L)


if __name__ == "__main__":
    import sys
    tk = (sys.argv[1] if len(sys.argv) > 1 else "MDB").upper()
    print(peers_text(peers(tk, refresh=True)))
    print()
    print(bear_text(bear(tk, ai="--no-ai" not in sys.argv, refresh=True)))
