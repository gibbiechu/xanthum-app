"""
report_pdf.py — the XANTHUM PDF reports, redesigned (2026-09-30).

One clean page per stock: verdict + price levels, a TradingView-style candlestick
chart (dark theme, MAs, volume, entry / stop / targets, support / resistance),
trend + momentum, insider & smart money summary, news summary, and the debate in
brief (bull / bear / risk manager). Full analyst text goes in an appendix at the
end so the front pages stay short. Rendered to PDF by headless Chrome
(pdf_report.py). Facts are pulled straight from the card data; only the debate
summary uses an LLM, and it falls back to plain extraction if the LLM is down.
"""
from __future__ import annotations

import hashlib
import html
import json
import re
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parent
SUMMARY_CACHE = ROOT / "report_summaries.json"
e = lambda x: html.escape("" if x is None else str(x))  # noqa: E731

CSS = """
@page { size: A4; margin: 9mm 9mm 11mm 9mm; }
* { box-sizing: border-box; }
body { font-family: -apple-system,'Helvetica Neue',Arial,sans-serif; color:#0f172a; font-size:9.6pt; line-height:1.38; margin:0; }
.page { page-break-after: always; }
.page:last-child { page-break-after: auto; }
.hdr { display:flex; justify-content:space-between; align-items:center; margin-bottom:6px; }
.tk { font-size:23pt; font-weight:800; letter-spacing:-.5px; } .nm { color:#64748b; font-size:10.5pt; margin-left:8px; }
.px { font-size:19pt; font-weight:700; text-align:right; } .sub { color:#64748b; font-size:8pt; }
.pill { display:inline-block; padding:3px 11px; border-radius:20px; color:#fff; font-weight:700; font-size:10pt; }
.tag { display:inline-block; padding:2px 8px; border-radius:4px; background:#e0e7ff; color:#3730a3; font-size:8pt; font-weight:700; margin-left:6px; }
.grid6 { display:grid; grid-template-columns:repeat(6,1fr); gap:6px; margin:6px 0 8px; }
.k { border:1px solid #e2e8f0; border-radius:7px; padding:5px 8px; background:#f8fafc; }
.k .l { font-size:7pt; color:#64748b; text-transform:uppercase; letter-spacing:.06em; } .k .v { font-size:12.5pt; font-weight:700; }
.chart { border-radius:8px; overflow:hidden; margin-bottom:8px; }
.cols { display:grid; grid-template-columns:1fr 1fr; gap:8px; margin-bottom:8px; }
.card { border:1px solid #e2e8f0; border-radius:8px; padding:7px 10px; }
.card h3 { margin:0 0 4px; font-size:8.3pt; text-transform:uppercase; letter-spacing:.08em; color:#475569; }
.card ul { margin:0; padding-left:14px; } .card li { margin:1.5px 0; }
.g { color:#059669; } .r { color:#dc2626; } .a { color:#d97706; } .m { color:#64748b; }
.chip { display:inline-block; border-radius:4px; padding:1px 6px; font-size:8pt; margin:1px 2px 1px 0; border:1px solid #e2e8f0; background:#fff; }
.chip.ok { background:#ecfdf5; border-color:#a7f3d0; color:#047857; } .chip.no { background:#fef2f2; border-color:#fecaca; color:#b91c1c; }
.three { display:grid; grid-template-columns:1fr 1fr 1fr; gap:8px; margin-bottom:8px; }
.bull { border-left:4px solid #10b981; } .bear { border-left:4px solid #ef4444; } .risk { border-left:4px solid #6366f1; }
.foot { color:#94a3b8; font-size:7.3pt; margin-top:6px; border-top:1px solid #e2e8f0; padding-top:4px; }
h1 { font-size:19pt; margin:0 0 2px; } h2 { font-size:11pt; margin:12px 0 4px; color:#334155; border-bottom:1px solid #e2e8f0; padding-bottom:2px; }
table { border-collapse:collapse; width:100%; font-size:8.6pt; } td,th { padding:3px 5px; border-bottom:1px solid #eef2f7; text-align:left; }
th { color:#64748b; font-weight:600; font-size:7.6pt; text-transform:uppercase; }
.appx { font-size:7.6pt; line-height:1.32; white-space:pre-wrap; color:#334155; }
.appx h4 { margin:8px 0 2px; font-size:8.3pt; color:#0f172a; }
"""


# ───────────────────────── helpers ─────────────────────────
def _clean(t: str) -> str:
    t = re.sub(r"[*#>`_]+", "", t or "")
    return re.sub(r"\s+", " ", t).strip()


def _sentences(t: str, n: int = 3, maxlen: int = 190) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+", _clean(t))
    out = [p[:maxlen] for p in parts if len(p) > 25][:n]
    return out


def _money(x, cur="") -> str:
    try:
        v = float(x)
        return f"{cur}{v:,.2f}" if abs(v) >= 1 else f"{cur}{v:,.3f}"
    except Exception:
        return "—"


def _cur(tk: str) -> str:
    return "RM " if (tk or "").upper().endswith(".KL") else "$"


# ───────────────────────── TradingView-style chart ─────────────────────────
def chart_svg(card: dict, w: int = 760, h: int = 318) -> str:
    tk = (card.get("ticker") or "").upper()
    try:
        import openbb_bridge
        bars = openbb_bridge.get_price_history(tk, "1d", 400) or []
    except Exception:
        bars = []
    bars = [b for b in bars if all(b.get(k) is not None and b.get(k) == b.get(k) for k in ("open", "high", "low", "close"))]
    if len(bars) < 30:
        return ""
    closes = [float(b["close"]) for b in bars]

    def sma(n):
        return [None if i + 1 < n else sum(closes[i + 1 - n:i + 1]) / n for i in range(len(closes))]
    s20, s50, s200 = sma(20), sma(50), sma(200)
    N = min(130, len(bars))
    B = bars[-N:]
    s20, s50, s200 = s20[-N:], s50[-N:], s200[-N:]
    cur = _cur(tk)
    px = float(card.get("price") or closes[-1])
    levels = []
    for key, col, lab in (("stop", "#ef5350", "STOP"), ("target_1", "#26a69a", "TP1"), ("target_2", "#26a69a", "TP2")):
        v = card.get(key)
        if v:
            levels.append((float(v), col, lab, True))
    if card.get("price") and card.get("signal") in ("LONG", "SHORT"):
        levels.append((px, "#2962ff", "ENTRY", True))
    lv = card.get("levels") or {}
    for s in (lv.get("support") or [])[:2]:
        levels.append((float(s["price"]), "#4b5563", "S", False))
    for s in (lv.get("resistance") or [])[:2]:
        levels.append((float(s["price"]), "#4b5563", "R", False))
    lo, hi = min(b["low"] for b in B), max(b["high"] for b in B)
    span = hi - lo or 1
    for v, _, lab, imp in levels:  # widen for levels within 35% of the range, ignore far-away ones
        if lo - .35 * span <= v <= hi + .35 * span:
            lo, hi = min(lo, v), max(hi, v)
    pad = (hi - lo) * .05
    lo, hi = lo - pad, hi + pad
    L, R, T, Bt = 8, 62, 26, 24
    ph = h - T - Bt - 58        # price panel height
    vy0 = T + ph + 8            # volume panel top
    vh = 44
    cw = (w - L - R) / N

    def y(v):
        return T + (hi - v) / (hi - lo) * ph
    vmax = max((b.get("volume") or 0) for b in B) or 1
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="100%" style="display:block;background:#131722;font-family:-apple-system,Helvetica,Arial,sans-serif">']
    # grid + right axis
    steps = 6
    for i in range(steps + 1):
        v = lo + (hi - lo) * i / steps
        yy = y(v)
        o.append(f'<line x1="{L}" x2="{w - R}" y1="{yy:.1f}" y2="{yy:.1f}" stroke="#1e222d" stroke-width="1"/>')
        o.append(f'<text x="{w - R + 5}" y="{yy + 3:.1f}" fill="#787b86" font-size="9">{v:,.2f}</text>')
    step_x = max(1, N // 6)
    for i in range(0, N, step_x):
        d = str(B[i].get("date") or "")[:10]
        xx = L + (i + .5) * cw
        o.append(f'<line x1="{xx:.1f}" x2="{xx:.1f}" y1="{T}" y2="{vy0 + vh}" stroke="#1e222d"/>')
        try:
            lab = datetime.strptime(d, "%Y-%m-%d").strftime("%d %b")
        except Exception:
            lab = d[5:]
        o.append(f'<text x="{xx:.1f}" y="{h - 8}" fill="#787b86" font-size="9" text-anchor="middle">{lab}</text>')
    # volume
    for i, b in enumerate(B):
        up = b["close"] >= b["open"]
        vv = (b.get("volume") or 0) / vmax * vh
        o.append(f'<rect x="{L + i * cw + cw * .15:.1f}" y="{vy0 + vh - vv:.1f}" width="{cw * .7:.1f}" height="{vv:.1f}" fill="{"#26a69a" if up else "#ef5350"}" opacity=".45"/>')
    # candles
    for i, b in enumerate(B):
        up = b["close"] >= b["open"]
        col = "#26a69a" if up else "#ef5350"
        xx = L + (i + .5) * cw
        o.append(f'<line x1="{xx:.1f}" x2="{xx:.1f}" y1="{y(b["high"]):.1f}" y2="{y(b["low"]):.1f}" stroke="{col}" stroke-width="1"/>')
        top, bot = y(max(b["open"], b["close"])), y(min(b["open"], b["close"]))
        o.append(f'<rect x="{xx - cw * .33:.1f}" y="{top:.1f}" width="{cw * .66:.1f}" height="{max(1, bot - top):.1f}" fill="{col}"/>')
    # moving averages
    for series, col in ((s20, "#f7c548"), (s50, "#2962ff"), (s200, "#ab47bc")):
        pts = [f"{L + (i + .5) * cw:.1f},{y(v):.1f}" for i, v in enumerate(series) if v is not None and lo <= v <= hi]
        if len(pts) > 2:
            o.append(f'<polyline fill="none" stroke="{col}" stroke-width="1.4" points="{" ".join(pts)}"/>')
    # levels
    for v, col, lab, imp in levels:
        if not (lo <= v <= hi):
            continue
        yy = y(v)
        o.append(f'<line x1="{L}" x2="{w - R}" y1="{yy:.1f}" y2="{yy:.1f}" stroke="{col}" stroke-width="{1.2 if imp else .8}" stroke-dasharray="{"5 3" if imp else "2 4"}"/>')
        o.append(f'<rect x="{w - R}" y="{yy - 7:.1f}" width="{R - 2}" height="14" rx="2" fill="{col}"/>')
        o.append(f'<text x="{w - R + 3}" y="{yy + 3.5:.1f}" fill="#fff" font-size="8.5" font-weight="700">{lab} {v:,.2f}</text>')
    # last price tag
    last = float(B[-1]["close"])
    yy = y(last)
    up = B[-1]["close"] >= B[-1]["open"]
    o.append(f'<rect x="{w - R}" y="{yy - 8:.1f}" width="{R - 2}" height="16" rx="2" fill="{"#26a69a" if up else "#ef5350"}"/>')
    o.append(f'<text x="{w - R + 3}" y="{yy + 4:.1f}" fill="#fff" font-size="9.5" font-weight="700">{last:,.2f}</text>')
    # title line
    b = B[-1]
    chg = (b["close"] / B[-2]["close"] - 1) * 100 if len(B) > 1 else 0
    o.append(f'<text x="{L + 2}" y="15" fill="#d1d4dc" font-size="11" font-weight="700">{e(tk)} · 1D</text>')
    o.append(f'<text x="{L + 74}" y="15" fill="#787b86" font-size="9.5">O {b["open"]:,.2f}  H {b["high"]:,.2f}  L {b["low"]:,.2f}  C {b["close"]:,.2f}  '
             f'<tspan fill="{"#26a69a" if chg >= 0 else "#ef5350"}">{chg:+.2f}%</tspan></text>')
    lx = w - R - 250
    for lab, col in (("MA20", "#f7c548"), ("MA50", "#2962ff"), ("MA200", "#ab47bc")):
        o.append(f'<line x1="{lx}" x2="{lx + 12}" y1="12" y2="12" stroke="{col}" stroke-width="2"/><text x="{lx + 15}" y="15" fill="#787b86" font-size="9">{lab}</text>')
        lx += 62
    o.append("</svg>")
    return "".join(o)


# ───────────────────────── summaries ─────────────────────────
def _debate_summary(card: dict) -> dict:
    ta = card.get("ta") or {}
    tk = card.get("ticker")
    try:
        cache = json.loads(SUMMARY_CACHE.read_text())
    except Exception:
        cache = {}
    key = f"{tk}|{datetime.now():%Y-%m-%d}|" + hashlib.md5((str(ta.get("bull_case"))[:400] + str(ta.get("final_trade_decision"))[:400]).encode()).hexdigest()[:8]
    if key in cache:
        return cache[key]
    out = {"bull": _sentences(ta.get("bull_case"), 3), "bear": _sentences(ta.get("bear_case"), 3),
           "risk": _sentences(ta.get("final_trade_decision"), 3), "src": "extract"}
    if ta.get("bull_case") or ta.get("final_trade_decision"):
        try:
            import llm_util
            prompt = ("Summarise this stock debate for a busy trader. Reply ONLY with JSON: "
                      '{"bull":[3 short bullets],"bear":[3 short bullets],"risk":[2-3 short bullets: the risk manager\'s decision, sizing, what invalidates it]}. '
                      "Each bullet max 22 words, plain English, keep specific numbers/prices/events, no markdown, no filler. "
                      "Use ONLY facts present in the text.")
            data = json.dumps({"bull_case": str(ta.get("bull_case"))[:3500], "bear_case": str(ta.get("bear_case"))[:3500],
                               "risk_manager_final": str(ta.get("final_trade_decision"))[:3500]})
            text, _ = llm_util.complete(prompt, "Summarise.", data, lang="en", max_tokens=700, timeout=50, data_label="DEBATE")
            m = re.search(r"\{.*\}", text or "", re.S)
            j = json.loads(m.group(0)) if m else {}
            if all(isinstance(j.get(k), list) and j[k] for k in ("bull", "bear", "risk")):
                out = {k: [_clean(str(x))[:200] for x in j[k]][:3] for k in ("bull", "bear", "risk")}
                out["src"] = "llm"
        except Exception:
            pass
    cache[key] = out
    try:
        SUMMARY_CACHE.write_text(json.dumps(dict(list(cache.items())[-120:])))
    except Exception:
        pass
    return out


def _insider_bullets(card: dict) -> list[str]:
    tk = (card.get("ticker") or "").upper()
    intel = card.get("intel") or {}
    out = []
    ir = card.get("insider_read") or {}
    if card.get("insider_cluster"):
        out.append(f"🟢 Cluster buying: {_clean(card['insider_cluster'].get('why'))}")
    if not tk.endswith(".KL"):
        try:
            import sec_insider
            sm = sec_insider.summary(tk, days=90) or {}
            buys, sells = sm.get("buys") or [], sm.get("sells") or []
            if buys or sells:
                planned = sum(1 for s in sells if s.get("planned_10b5_1"))
                sv = sum(s.get("value") or 0 for s in sells)
                bv = sum(b.get("value") or 0 for b in buys)
                who = sorted(sells, key=lambda s: -(s.get("value") or 0))[:1]
                out.append(f"SEC Form 4, 90 days: {len(buys)} buys (${bv / 1e6:.1f}M) vs {len(sells)} sales (${sv / 1e6:.1f}M)"
                           + (f"; {planned} sales were pre-planned 10b5-1" if sells else "")
                           + (f"; biggest seller {who[0].get('who')} ({who[0].get('role') or ''})" if who else ""))
        except Exception:
            pass
    if ir.get("why") and not out:
        out.append(_clean(ir["why"]))
    of = card.get("options_read") or intel.get("options_flow") or {}
    if of.get("put_call_ratio") is not None:
        pc = of["put_call_ratio"]
        out.append(f"Options put/call {pc} — {'bearish tilt' if pc >= 1.5 else 'bullish tilt' if pc <= 0.6 else 'neutral'}"
                   + (f"; unusual activity on {len(of['unusual_activity'])} strike(s)" if of.get("unusual_activity") else ""))
    ac = intel.get("analyst_consensus") or {}
    if ac.get("target_mean"):
        out.append(f"Analysts: mean target {_money(ac['target_mean'], _cur(tk))} ({ac.get('upside_pct')}% upside, {ac.get('number_of_analysts')} analysts)")
    vr = card.get("voices_read")
    if vr:
        out.append(f"Notable Voices: {vr.get('mentions')} mention(s) ({vr.get('bullish')} bullish / {vr.get('bearish')} bearish) — "
                   f"{', '.join(vr.get('people', [])[:3])}" + (f"; BUY call by {', '.join(vr['buy_calls_by'])}" if vr.get("buy_calls_by") else ""))
    if card.get("congress_read"):
        out.append("🏛 " + _clean(card["congress_read"].get("why")))
    ct = (intel.get("congressional_trades") or {}).get("trades") or []
    if ct and not card.get("congress_read"):
        out.append(f"Congress: {len(ct)} recent trade(s) disclosed")
    return out[:5] or ["No insider, options or analyst data available for this stock."]


def _news_bullets(card: dict) -> list[str]:
    out = []
    ev = card.get("catalysts") or {}
    for u in (ev.get("upcoming") or [])[:2]:
        when = u.get("when") or (f"in {u['days_away']}d" if u.get("days_away") is not None else "soon")
        out.append(f"📅 <b>Upcoming</b> ({e(when)}): {e(_clean(u.get('event')))}")
    for r in (ev.get("recent") or [])[:3]:
        ic = {"bullish": "🟢", "bearish": "🔴"}.get(r.get("impact"), "🟡")
        out.append(f"{ic} {e(_clean(r.get('event'))[:170])}")
    if len(out) < 3:
        heads = (card.get("intel") or {}).get("news_headlines") or []
        for h in heads[: 3 - len(out)]:
            out.append("• " + e(_clean(h.get("title") if isinstance(h, dict) else h)[:170]))
    return out or ["No notable company news found."]


# ───────────────────────── one page per stock ─────────────────────────
def stock_page(card: dict) -> str:
    tk = card.get("ticker") or ""
    cur = _cur(tk)
    sig = card.get("signal") or "NO TRADE"
    col = "#059669" if sig == "LONG" else "#dc2626" if sig == "SHORT" else "#64748b"
    ta = card.get("ta") or {}
    rp = card.get("risk_plan") or {}
    au = card.get("audit") or {}
    ds = _debate_summary(card)
    hd = card.get("_deep_header") or {}
    if not hd and card.get("_deep_report"):
        try:
            import deep_dive
            hd = deep_dive.parse_header(card.get("_deep_report") or "")
        except Exception:
            hd = {}
    deb_err = str(ta.get("error") or "") if ta else "not run"
    deb_ok = bool(ta) and not ta.get("error") and bool(ta.get("bull_case") or ta.get("final_trade_decision"))
    if deb_ok:
        deb_line = f'Debate rating: <b>{e(ta.get("rating", "n/a"))}</b>'
    else:
        why = ("the AI provider was busy — rate limit" if any(w in deb_err.lower() for w in ("429", "limit")) else
               "the AI provider timed out" if "time" in deb_err.lower() else "it was not run for this report")
        deb_line = f'AI debate: <b>not available</b> — {e(why)}'
    has_plan = bool(card.get("stop") and card.get("target_1"))
    t, m, g = card.get("trend") or {}, card.get("momentum") or {}, card.get("technicals_gauge") or {}
    lv = card.get("levels") or {}
    conf = (card.get("confluence") or {}).get("lenses") or {}
    chips = "".join(f'<span class="chip {"ok" if v.get("agrees") else "no" if v.get("agrees") is False else ""}">'
                    f'{"✔" if v.get("agrees") else "✘" if v.get("agrees") is False else "–"} {e(k.replace("_", " "))} {e(v.get("vote") or "")}</span>'
                    for k, v in conf.items() if isinstance(v, dict))
    sup = " ".join(f'<span class="chip">{cur}{x["price"]} <span class="m">({x["dist_pct"]:+.1f}%)</span></span>' for x in (lv.get("support") or [])[:3])
    res = " ".join(f'<span class="chip">{cur}{x["price"]} <span class="m">({x["dist_pct"]:+.1f}%)</span></span>' for x in (lv.get("resistance") or [])[:3])
    audit = ("✔ Signal audit passed" if au.get("passed") else
             ("⛔ Blocked: " if au.get("blocked") else "🛠 Auto-corrected: ") + e("; ".join((au.get("fixes") or []) + (au.get("issues") or [])))[:160]) if au else ""
    tag = ('<span class="tag">🏷 NV+PM · Notable Voices + Prediction Model</span>' if card.get("origin") == "NV+PM" else
           '<span class="tag" style="background:#fef3c7;color:#92400e">⭐ SERENITY pick</span>' if card.get("origin") == "SERENITY" else "")
    sn = card.get("serenity") or {}
    ser = ""
    if sn:
        qs = "".join(f'<li><span class="m">{e(q["date"].replace("T", " "))}</span> — “{e(_clean(q["text"])[:320])}”</li>' for q in sn.get("posts", []))
        ser = (f'<div class="card" style="border-color:#fcd34d;background:#fffbeb;margin-bottom:6px"><h3>⭐ What Serenity said'
               f'{(" — " + e(sn.get("tier"))) if sn.get("tier") else ""} · {e(sn.get("bull"))}× bullish on {e(sn.get("n_days"))} day(s)</h3><ul>{qs}</ul>'
               f'<div class="sub">His opinion — the engine\'s own verdict is above and can disagree.</div></div>')
    bar = f'<div class="card" style="border-color:#fcd34d;background:#fffbeb;margin-bottom:6px"><b>Below the bar:</b> {e(card.get("below_bar_reason"))}</div>' if card.get("below_bar") else ""
    tr = card.get("track_record") or {}
    trk = f' · past {e(tr.get("bucket"))} calls: {e(tr.get("win_rate"))}% won of {e(tr.get("trades"))}' if tr.get("trades") else ""
    size = f'{rp.get("shares")} sh' if rp.get("shares") else "—"
    regime = e(str(rp.get("regime", "—")).replace("_", "-"))
    tiles = f"""<div class="grid6">
 <div class="k"><div class="l">Entry</div><div class="v">{_money(card.get("price"), cur)}</div></div>
 <div class="k"><div class="l">Stop loss</div><div class="v r">{_money(card.get("stop"), cur) if card.get("stop") else "—"}</div></div>
 <div class="k"><div class="l">Take profit 1</div><div class="v g">{_money(card.get("target_1"), cur) if card.get("target_1") else "—"}</div></div>
 <div class="k"><div class="l">Take profit 2</div><div class="v g">{_money(card.get("target_2"), cur) if card.get("target_2") else "—"}</div></div>
 <div class="k"><div class="l">Reward : risk</div><div class="v">{e(card.get("rr_t1") or "—")}</div></div>
 <div class="k"><div class="l">Size · 1% risk</div><div class="v">{e(size)}</div></div></div>
"""
    if not has_plan:
        def _lvl(x):
            x = str(x or "").strip()
            mm = re.findall(r"[$RMHK]*\$?\d[\d,]*\.?\d*", x)
            return (" – ".join(mm[:2]) if mm and re.match(r"^\s*[$RMHK]*\$?\d", x) else x.split(" ")[0] if x else "")[:22]
        _k = lambda lab, val, cls="": f'<div class="k"><div class="l">{lab}</div><div class="v {cls}">{e(val) if val else "—"}</div></div>'  # noqa: E731
        if hd:
            tiles = ('<div class="grid6">' + _k("Price", _money(card.get("price"), cur)) + _k("Engine call", hd.get("verdict") or sig)
                     + _k("Buy zone", _lvl(hd.get("buy_zone")) or "none") + _k("Stop if bought", _lvl(hd.get("stop")), "r")
                     + _k("Target", _lvl(hd.get("target")), "g") + _k("Confidence", hd.get("confidence")) + '</div>')
        else:
            tiles = ('<div class="card" style="margin-bottom:6px"><b>No trade</b> — no entry, stop or target is set because the '
                     'setup does not qualify. A skipped trade is a valid call.</div>')
    risk_extra = ""
    if not rp.get("shares"):
        bits = [x for x in (("Why", hd.get("why")), ("Could it drop further", hd.get("could_it_drop_further")),
                             ("What flips it", hd.get("what_flips_it"))) if x[1]]
        risk_extra = "".join(f'<div style="margin-top:3px"><b>{lab}:</b> {e(_clean(v)[:220])}</div>' for lab, v in bits) or \
            '<div class="m" style="margin-top:3px">No position plan — this is not a buy.</div>'
    li = lambda xs: "".join(f"<li>{e(x)}</li>" for x in xs) or "<li class='m'>—</li>"  # noqa: E731
    debate_block = ""
    if deb_ok:
        debate_block = f"""<div class="three">
 <div class="card bull"><h3>🐂 Bull case</h3><ul>{li(ds["bull"])}</ul></div>
 <div class="card bear"><h3>🐻 Bear case</h3><ul>{li(ds["bear"])}</ul></div>
 <div class="card risk"><h3>⚖ Risk manager</h3><ul>{li(ds["risk"])}</ul></div></div>
"""
    else:
        _w = hd.get("why")
        debate_block = ('<div class="card"><h3>Bull case · Bear case · Risk manager</h3>'
                        f'<div>The multi-agent AI debate is not in this report ({e(deb_line.split("—")[-1].strip())}). '
                        'XANTHUM retries a failed debate automatically; the deep-dive analysis in the appendix covers the reasoning.</div>'
                        + (f'<div style="margin-top:4px"><b>Deep-dive conclusion:</b> {e(_clean(_w)[:300])}</div>' if _w else '') + '</div>')
    ins = "".join(f"<li>{x if x.startswith('<') else e(x)}</li>" for x in _insider_bullets(card))
    news = "".join(f"<li>{x}</li>" for x in _news_bullets(card))
    return f"""<div class="page">
<div class="hdr"><div><span class="tk">{e(tk)}</span><span class="nm">{e(card.get("name") or "")}</span>{tag}</div>
 <div style="text-align:right"><span class="pill" style="background:{col}">{e(sig)} · {e(card.get("conviction"))}/10</span></div></div>
<div class="hdr" style="margin-top:-2px"><div class="sub">{deb_line}{(" · verdict " + e((card.get("synthesis") or {}).get("call"))) if card.get("synthesis") else ""}{trk}</div>
 <div class="px">{cur}{e(card.get("price"))}</div></div>
{ser}{bar}
{tiles}
<div class="cols">
 <div class="card"><h3>Trend &amp; momentum</h3>
  <div><b class="{'g' if 'up' in str(t.get('label', '')).lower() else 'r' if 'down' in str(t.get('label', '')).lower() else 'm'}">{e(t.get("label") or "—")}</b> — {e(_clean(t.get("detail"))[:170])}</div>
  <div style="margin-top:3px"><b class="{'g' if 'bull' in str(m.get('label', '')).lower() else 'r' if 'bear' in str(m.get('label', '')).lower() else 'm'}">{e(m.get("label") or "—")}</b> — {e(_clean(m.get("detail"))[:150])}</div>
  <div style="margin-top:3px" class="sub">Technical gauge: <b>{e(g.get("verdict") or "—")}</b> ({e(g.get("score"))}/{e(g.get("max"))})</div>
  <div style="margin-top:4px" class="sub">Support {sup or "—"}<br>Resistance {res or "—"}</div></div>
 <div class="card"><h3>Risk &amp; cross-check</h3>
  {"" if not rp else f'<div>Market regime: <b>{regime}</b>' + ((" — " + e(" · ".join(rp.get("regime_notes") or [])[:90])) if rp.get("regime_notes") else "") + '</div>'}
  <div{"" if rp.get("shares") else ' style="display:none"'}>Position: <b>{e(size)}</b>{(" ≈ " + cur + f'{rp.get("notional", 0):,.0f}' + f' ({e(rp.get("pct_of_account"))}% of account) · lose ≈ ' + f'{rp.get("risk_dollars", 0):,.0f}' + " if stopped") if rp.get("shares") else ""}</div>
  <div style="margin-top:4px">{chips or ''}</div>{risk_extra}
  <div class="sub" style="margin-top:4px">{audit}</div></div></div>
<div class="cols">
 <div class="card"><h3>🕵 Insider &amp; smart money</h3><ul>{ins}</ul></div>
 <div class="card"><h3>📰 Latest news &amp; events</h3><ul>{news}</ul></div></div>
{debate_block}
<div class="foot">Prices may be delayed ~15 min · Sources: Yahoo Finance/OpenBB, SEC EDGAR Form 4, Google News, TradingAgents debate (fact-checked) · {datetime.now():%d %b %Y %H:%M} · Analysis only — not financial advice. You place any order yourself.</div>
</div>"""


def appendix(cards: list[dict]) -> str:
    parts = ['<div class="page"><h1>Appendix — full analyst text</h1><div class="sub">The complete text behind each summary above.</div>']
    keys = (("market_report", "Technical analyst"), ("fundamentals_report", "Fundamentals analyst"), ("news_report", "News analyst"),
            ("sentiment_report", "Sentiment analyst"), ("bull_case", "Bull case"), ("bear_case", "Bear case"),
            ("judge_decision", "Research manager"), ("trader_investment_plan", "Trader"), ("risk_debate_history", "Risk team debate"),
            ("final_trade_decision", "Risk manager — final call"))
    for c in cards:
        ta = c.get("ta") or {}
        if not ta.get("bull_case"):
            try:
                import debate_cache
                ta = debate_cache.get(c.get("ticker"), datetime.now().strftime("%Y-%m-%d")) or ta
            except Exception:
                pass
        body = ""
        if c.get("_deep_report"):
            body += f'<h4>Deep dive report</h4><div class="appx">{e(_clean_md(c["_deep_report"])[:14000])}</div>'
        for k, lab in keys:
            if ta.get(k):
                body += f'<h4>{e(lab)}</h4><div class="appx">{e(_clean_md(str(ta[k]))[:8000])}</div>'
        if ta.get("xanthum_context"):
            body += f'<h4>What XANTHUM fed into the debate</h4><div class="appx">{e(str(ta["xanthum_context"])[:5000])}</div>'
        if body:
            parts.append(f'<h2>{e(c.get("ticker"))} — {e(c.get("name") or "")}</h2>{body}')
    parts.append("</div>")
    return "".join(parts)


def _clean_md(t: str) -> str:
    t = re.sub(r"\*\*|__|`", "", t or "")
    t = re.sub(r"^#{1,6}\s*", "", t, flags=re.M)
    return t.strip()


def _wrap(title: str, body: str) -> str:
    return f'<!doctype html><html><head><meta charset="utf-8"><title>{e(title)}</title><style>{CSS}</style></head><body>{body}</body></html>'


def _cover(res_by_market: list[tuple[str, dict]]) -> str:
    out = [f'<div class="page"><div class="sub">XANTHUM · {datetime.now():%A %d %B %Y, %H:%M}</div><h1>Morning Scan Report</h1>']
    for label, res in res_by_market:
        cards = res.get("cards") or []
        cur = "RM " if "Malaysia" in label else "$"
        rows = "".join(
            f'<tr><td><b>{e(c.get("ticker"))}</b> <span class="m">{e((c.get("name") or "")[:26])}</span>{" 🏷" if c.get("origin") == "NV+PM" else ""}</td>'
            f'<td style="color:{"#059669" if c.get("signal") == "LONG" else "#dc2626" if c.get("signal") == "SHORT" else "#64748b"};font-weight:700">{e(c.get("signal"))}</td>'
            f'<td>{e(c.get("conviction"))}/10{" <span class=m>(below bar)</span>" if c.get("below_bar") else ""}</td>'
            f'<td>{cur}{e(c.get("price"))}</td><td class="r">{cur}{e(c.get("stop")) if c.get("stop") else "—"}</td>'
            f'<td class="g">{cur}{e(c.get("target_1")) if c.get("target_1") else "—"}</td><td>{e(c.get("rr_t1") or "—")}</td>'
            f'<td>{e((c.get("risk_plan") or {}).get("shares", "—"))}</td></tr>' for c in cards)
        out.append(f'<h2>{e(label)} — {len(cards)} card(s) · {e(res.get("universe"))} stocks scanned</h2>'
                   '<table><tr><th>Stock</th><th>Call</th><th>Conviction</th><th>Entry</th><th>Stop</th><th>TP1</th><th>R:R</th><th>Shares</th></tr>'
                   + (rows or '<tr><td colspan="8" class="m">No setup cleared the bar — a skipped day is a valid call.</td></tr>') + "</table>")
        if res.get("data_gaps"):
            out.append(f'<div class="card" style="margin-top:6px;border-color:#fca5a5;background:#fef2f2">🚨 <b>Not analysed (no price data):</b> {e(", ".join(g["ticker"] for g in res["data_gaps"]))}</div>')
        who = ""
        ib = res.get("insider_buys") or []
        if ib:
            who += "<b>Insider cluster buying:</b> " + e("; ".join(f"{x['ticker']} — {x['why']}" for x in ib[:5])) + "<br>"
        vo = res.get("voices") or {}
        if vo.get("buy_calls"):
            who += "<b>Buy calls from people you follow:</b> " + e("; ".join(f"{cl['person']}: {', '.join(cl['tickers'])}" for cl in vo["buy_calls"][:6])) + "<br>"
        if vo.get("buy_list"):
            who += "<b>Voices + Prediction buy list:</b> " + e("; ".join(f"{b['symbol']} (zone {b.get('buy_zone')}, stop ${b.get('stop')})" for b in vo["buy_list"][:5])) + "<br>"
        if res.get("congress_buys"):
            who += "<b>Congress buying (60d, disclosed late):</b> " + e("; ".join(x["why"].split(" (")[0] and f"{x['ticker']} — {x['why']}" for x in res["congress_buys"][:5])) + "<br>"
        if res.get("earnings_drift"):
            who += "<b>Earnings beats holding their gap:</b> " + e(", ".join(x["ticker"] for x in res["earnings_drift"][:6])) + "<br>"
        if res.get("forming"):
            who += "<b>Setups forming (not buys yet):</b> " + e("; ".join(f"{f['ticker']} — {f.get('trigger')}" for f in res["forming"][:6])) + "<br>"
        if who:
            out.append(f'<div class="card" style="margin-top:6px">{who}</div>')
    out.append('<div class="foot">Every following page is one stock: levels, chart, trend, insider, news and the debate in brief. The last pages hold the full analyst text.</div></div>')
    return "".join(out)


# ───────────────────────── public API ─────────────────────────
def _sorted(cards: list[dict]) -> list[dict]:
    return sorted(cards, key=lambda c: (bool(c.get("below_bar")), c.get("signal") == "NO TRADE", -(c.get("conviction") or 0)))


def cards_html(cards: list[dict], title: str) -> str:
    cards = _sorted(cards) if len(cards) > 1 else cards
    return _wrap(title, "".join(stock_page(c) for c in cards) + appendix(cards))


def scan_html() -> str | None:
    import scan_dedup
    blocks, allc = [], []
    for market, label in (("US", "US stocks"), ("MY", "Malaysia (Bursa)")):
        try:
            res = scan_dedup.get_cached("both", market)
        except Exception:
            res = None
        if res:
            blocks.append((label, res))
            allc += res.get("cards") or []
    try:
        import voices_pick
        seen = {c.get("ticker") for c in allc}
        for p in voices_pick.today().get("picks", []):
            if p.get("card") and p["symbol"] not in seen:
                allc.append(p["card"])
                seen.add(p["symbol"])
    except Exception:
        pass
    try:
        import serenity_desk
        for c in serenity_desk.researched_cards_today():
            if c.get("ticker") not in seen:
                allc.append(c)
    except Exception:
        pass
    if not blocks:
        return None
    allc = _sorted(allc)
    return _wrap(f"XANTHUM Morning Scan {datetime.now():%Y-%m-%d}", _cover(blocks) + "".join(stock_page(c) for c in allc) + appendix(allc))
