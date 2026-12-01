"""
exports.py — professional outputs (2026-09-29).

  signals_csv()   every locked signal from the tamper-proof ledger, with its
                  grade (fill, exit, R, %, vs S&P) and the ledger hash
  trades_csv()    every paper trade + its post-mortem verdict
  memo_html(tk)   a one-page research memo for a stock — verdict, levels,
                  size, thesis, risks, insider/options/events, cross-check,
                  sources, audit status — laid out for print. Opens in the
                  browser with the print dialog; "Save as PDF" gives the PDF
                  (works on any Mac, no extra install).

Memos are built only from data XANTHUM already has (today's scan card or
your last Research run on that stock) — no new AI call, nothing invented.
"""
from __future__ import annotations

import csv
import html
import io
import json
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parent
RESEARCH_CACHE = ROOT / "research_cache.json"


def remember_research(card_payload: dict) -> None:
    """Keep the latest Research result per ticker so a memo can be printed later."""
    try:
        c = json.loads(RESEARCH_CACHE.read_text()) if RESEARCH_CACHE.exists() else {}
    except Exception:
        c = {}
    tk = (card_payload.get("ticker") or "").upper()
    if tk:
        slim = {k: v for k, v in card_payload.items() if k not in ("series",)}
        slim["_at"] = datetime.now().isoformat(timespec="minutes")
        c[tk] = slim
        c = dict(list(c.items())[-60:])
        RESEARCH_CACHE.write_text(json.dumps(c, default=str))


def _csv(rows: list[dict], cols: list[str]) -> bytes:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    w.writeheader()
    for r in rows:
        w.writerow(r)
    return buf.getvalue().encode()


def signals_csv() -> bytes:
    import signal_ledger
    perf = signal_ledger.performance()
    grades = {g["seq"]: g.get("grade") or {} for g in perf.get("recent", [])}
    rows = []
    for r in signal_ledger._read():
        if "_corrupt" in r:
            continue
        g = grades.get(r.get("seq")) or {}
        rows.append({**{k: r.get(k) for k in ("seq", "ts", "kind", "source", "ticker", "signal", "conviction",
                                                "entry", "stop", "target_1", "target_2", "below_bar",
                                                "audit_blocked", "hash")},
                     **{f"result_{k}": g.get(k) for k in ("status", "reason", "fill", "exit", "r", "ret_pct",
                                                           "days", "spx_pct")}})
    cols = ["seq", "ts", "kind", "source", "ticker", "signal", "conviction", "entry", "stop", "target_1",
            "target_2", "below_bar", "audit_blocked", "result_status", "result_reason", "result_fill",
            "result_exit", "result_r", "result_ret_pct", "result_days", "result_spx_pct", "hash"]
    return _csv(rows, cols)


def trades_csv() -> bytes:
    import paper_trades as pt
    try:
        pms = {p["id"]: p for p in json.loads((ROOT / "post_mortems.json").read_text())}
    except Exception:
        pms = {}
    rows = []
    for t in pt.list_trades():
        p = pms.get(t.get("id")) or {}
        rows.append({**t, "pm_return_pct": (p.get("outcome") or {}).get("return_pct"),
                     "pm_verdict": p.get("verdict"), "pm_why": p.get("why"),
                     "pm_checks_right": " ".join(p.get("checks_right") or []),
                     "pm_checks_wrong": " ".join(p.get("checks_wrong") or [])})
    cols = ["id", "ticker", "name", "direction", "status", "entry_date", "entry_price", "qty", "notional",
            "stop", "target_1", "target_2", "exit_date", "exit_price", "close_reason", "source",
            "pm_return_pct", "pm_verdict", "pm_why", "pm_checks_right", "pm_checks_wrong"]
    return _csv(rows, cols)


_HEAD = """<!doctype html><html><head><meta charset="utf-8"><title>{title}</title>
<style>
@page {{ size: A4; margin: 14mm; }}
body {{ font-family: -apple-system, 'Helvetica Neue', Arial, sans-serif; color:#111; font-size:10.5pt; line-height:1.38; max-width:780px; margin:24px auto; }}
h1 {{ font-size:20pt; margin:0; }} h2 {{ font-size:11pt; text-transform:uppercase; letter-spacing:.06em; color:#555; border-bottom:1px solid #ddd; padding-bottom:3px; margin:14px 0 6px; }}
.v {{ display:inline-block; color:#fff; padding:4px 12px; border-radius:4px; font-weight:700; font-size:13pt; }}
.grid {{ display:grid; grid-template-columns:repeat(4,1fr); gap:8px; margin-top:10px; }}
.k {{ border:1px solid #ddd; border-radius:6px; padding:6px 8px; }} .k b {{ display:block; font-size:12.5pt; }} .k span {{ color:#666; font-size:8.5pt; text-transform:uppercase; }}
table {{ border-collapse:collapse; width:100%; font-size:9.5pt; }} td {{ border-bottom:1px solid #eee; padding:3px 4px; vertical-align:top; }}
.m {{ color:#666; font-size:8.5pt; }} ul {{ margin:4px 0 0 16px; padding:0; }}
.no-print {{ margin-bottom:12px; }} @media print {{ .no-print {{ display:none; }} }}
</style></head><body>
<div class="no-print"><button onclick="window.print()">Save as PDF / Print</button></div>
"""


def _find_card(tk: str) -> tuple[dict | None, str]:
    """Any card we hold for this ticker — every market's scan today (US and Bursa),
    the Voices picks, the last Research — else build one live so the button never
    dead-ends (2026-09-30: 0310.KL memo said 'No data')."""
    tk = tk.upper()
    try:
        import scan_dedup
        for k, v in (scan_dedup._load() or {}).items():
            if not k.startswith(scan_dedup._today() + "|"):
                continue
            for c in (v.get("result") or {}).get("cards", []) or []:
                if (c.get("ticker") or "").upper() == tk:
                    return c, "today's Morning Scan"
    except Exception:
        pass
    try:
        import voices_pick
        for p in voices_pick.today().get("picks", []):
            if (p.get("symbol") or "").upper() == tk and p.get("card"):
                return p["card"], "Voices + Prediction pick"
    except Exception:
        pass
    try:
        c = json.loads(RESEARCH_CACHE.read_text()).get(tk)
        if c:
            return c, f"Research run {c.get('_at', '')}"
    except Exception:
        pass
    try:
        import run as runner
        import debate_cache
        from atlas_bridge import get_stock_data
        chart = get_stock_data(tk)
        if chart.get("price") is None:
            return None, ""
        card = runner.build_signal_card(tk, chart, False)
        card["ticker"] = tk
        card["ta"] = debate_cache.get(tk, datetime.now().strftime("%Y-%m-%d")) or {}
        try:
            import signal_audit
            signal_audit.audit_card(card)
        except Exception:
            pass
        return card, "live chart read (no AI debate run yet — use Research for the full debate)"
    except Exception:
        return None, ""


def _e(x) -> str:
    return html.escape(str(x if x is not None else ""))


def _section(c: dict, tk: str, src: str) -> str:
    """One stock's memo body (used alone, or repeated in the scan report)."""
    e = _e
    ta = c.get("ta") or {}
    rp, au, ir = c.get("risk_plan") or {}, c.get("audit") or {}, c.get("insider_read") or {}
    intel = c.get("intel") or {}
    of = c.get("options_read") or intel.get("options_flow") or {}
    ev = c.get("catalysts") or {}
    conf = (c.get("confluence") or {}).get("lenses") or {}
    lv = c.get("levels") or {}
    sig = c.get("signal") or "NO TRADE"
    col = "#0a7f55" if sig == "LONG" else "#b3261e" if sig == "SHORT" else "#555"
    thesis = e((ta.get("final_trade_decision") or c.get("reason") or "")[:1400])
    bear = e((ta.get("bear_case") or "")[:700])
    rows_conf = "".join(f"<tr><td>{e(k)}</td><td>{'✔ agrees' if v.get('agrees') else '✘ disagrees' if v.get('agrees') is False else '–'}</td>"
                        f"<td>{e(v.get('vote') or v.get('reason') or '')}</td></tr>"
                        for k, v in conf.items() if isinstance(v, dict))
    evs = "".join(f"<li>{e(x.get('event'))} <i>({e(x.get('impact'))})</i></li>" for x in ev.get("recent", [])[:3])
    evs += "".join(f"<li>📅 {e(u.get('event'))}</li>" for u in ev.get("upcoming", [])[:2])
    heads = "".join(f"<li>{e(h.get('title') if isinstance(h, dict) else h)}</li>" for h in (intel.get("news_headlines") or [])[:4])
    sup = ", ".join(f"${x['price']}" for x in (lv.get("support") or [])[:3])
    res = ", ".join(f"${x['price']}" for x in (lv.get("resistance") or [])[:3])
    audit_line = ("Signal audit passed" if au.get("passed") else
                  ("BLOCKED: " if au.get("blocked") else "Auto-corrected: ") + "; ".join((au.get("fixes") or []) + (au.get("issues") or []))) if au else "—"
    tr = c.get("track_record") or {}
    return f"""<div style="display:flex;justify-content:space-between;align-items:flex-end">
 <div><div class="m">XANTHUM RESEARCH MEMO · {e(datetime.now().strftime('%d %b %Y %H:%M'))} · source: {e(src)}</div>
 <h1>{e(c.get('name') or tk)} <span style="color:#666;font-weight:400">({e(tk)})</span></h1></div>
 <div class="v" style="background:{col}">{e(sig)} · {e(c.get('conviction'))}/10</div></div>
<div class="grid">
 <div class="k"><span>Entry</span><b>${e(c.get('price'))}</b></div>
 <div class="k"><span>Stop</span><b>${e(c.get('stop'))}</b></div>
 <div class="k"><span>Targets</span><b>${e(c.get('target_1'))} / ${e(c.get('target_2'))}</b></div>
 <div class="k"><span>Reward : risk</span><b>{e(c.get('rr_t1'))}</b></div>
 <div class="k"><span>Size (1% risk)</span><b>{e(rp.get('shares', '—'))} sh</b></div>
 <div class="k"><span>$ at risk</span><b>${e(rp.get('risk_dollars', '—'))}</b></div>
 <div class="k"><span>Market</span><b>{e(str(rp.get('regime', '—')).replace('_', '-'))}</b></div>
 <div class="k"><span>Debate rating</span><b>{e(ta.get('rating', '—'))}</b></div>
</div>
<h2>Thesis (risk manager's final call)</h2><div>{thesis}</div>
<h2>Bear case</h2><div>{bear or '—'}</div>
<h2>Technicals</h2><div>{e((c.get('trend') or {}).get('detail'))} {e((c.get('momentum') or {}).get('detail'))}
<br>Support: {e(sup or '—')} · Resistance: {e(res or '—')}</div>
<h2>Who's buying / selling</h2><div>Insiders: {e(ir.get('why') or '—')}<br>
Options: put/call {e(of.get('put_call_ratio', '—'))} ({e(of.get('call_volume', '—'))} calls / {e(of.get('put_volume', '—'))} puts)</div>
<h2>Company events & headlines</h2><ul>{evs}{heads}</ul>
<h2>Independent cross-check</h2><table>{rows_conf}</table>
<h2>Quality control</h2><div>{e(audit_line)}<br>
Fact-check: {e((c.get('fact_check') or {}).get('checked', 0))} numbers checked, {e(len((c.get('fact_check') or {}).get('wrong') or []))} wrong.
{('<br>Track record at this conviction: ' + e(tr.get('win_rate')) + '% won over ' + e(tr.get('trades')) + ' paper trades') if tr.get('trades') else ''}</div>
<p class="m" style="margin-top:16px">Prices may be delayed ~15 minutes. Sources: Yahoo Finance / OpenBB market data, SEC EDGAR Form 4 filings, Google News headlines,
TradingAgents multi-agent debate (fact-checked against market data). Analysis only — not financial advice. Equities and options carry substantial risk of loss.</p>
"""


_DEBATE_PARTS = (("market_report", "Technical analyst"), ("fundamentals_report", "Fundamentals analyst"),
                 ("news_report", "News analyst"), ("sentiment_report", "Sentiment analyst"),
                 ("bull_case", "Bull case"), ("bear_case", "Bear case"), ("judge_decision", "Research manager"),
                 ("trader_investment_plan", "Trader"), ("risk_debate_history", "Risk team debate"),
                 ("final_trade_decision", "Risk manager — final call"))


def debate_html(c: dict) -> str:
    """Every debate section in full (the ones the dashboard shows)."""
    ta = c.get("ta") or {}
    if not ta.get("bull_case"):
        try:
            import debate_cache
            ta = debate_cache.get(c.get("ticker"), datetime.now().strftime("%Y-%m-%d")) or ta
        except Exception:
            pass
    out = ""
    if c.get("_deep_report"):
        out += f"<h2>Deep dive report</h2><div style='white-space:pre-wrap'>{_e(str(c['_deep_report'])[:14000])}</div>"
    for k, lab in _DEBATE_PARTS:
        if ta.get(k):
            out += f"<h2>{_e(lab)}</h2><div style='white-space:pre-wrap'>{_e(str(ta[k])[:9000])}</div>"
    if ta.get("xanthum_context"):
        out += f"<h2>What XANTHUM fed into the debate</h2><div style='white-space:pre-wrap' class='m'>{_e(str(ta['xanthum_context'])[:5000])}</div>"
    return out or "<p class='m'>No debate stored for this stock.</p>"


def full_report_html(cards: list[dict], title: str, intro: str = "", src: str = "XANTHUM", auto_print: bool = False) -> str:
    """Complete report: per stock the memo section + full debate. Used for the
    Telegram PDFs (Morning Scan, voices picks, Research)."""
    try:
        import report_pdf
        return report_pdf.cards_html(cards, title)
    except Exception as ex:
        print(f"[exports] new report failed, using legacy: {ex!r}")
    body = f"<div class='m'>{_e(datetime.now().strftime('%d %b %Y %H:%M'))}</div><h1>{_e(title)}</h1>{intro}"
    for c in cards:
        body += _card_pages(c, src)
    foot = _FOOT if auto_print else _FOOT.replace("<script>setTimeout(()=>window.print(),700)</script>", "")
    return _HEAD.format(title=title).replace('<div class="no-print"><button onclick="window.print()">Save as PDF / Print</button></div>', "") + body + foot


def memo_html(tk: str) -> str:
    c, src = _find_card(tk)
    if not c:
        return (f"<html><body style='font-family:-apple-system,Helvetica;padding:40px'><h2>No data for {_e(tk)} yet</h2>"
                f"<p>Run <b>Research</b> on {_e(tk)} in XANTHUM first (or wait for it to appear in a Morning Scan), "
                f"then click the memo button again.</p></body></html>")
    try:
        import report_pdf
        h = report_pdf.cards_html([c], f"{tk} — XANTHUM research")
        return h.replace("</body>", "<script>setTimeout(()=>window.print(),900)</script></body>")
    except Exception as ex:
        print(f"[exports] new memo failed, using legacy: {ex!r}")
    return (_HEAD.format(title=f"{tk} — XANTHUM research memo") + executive_html(c) + _section(c, tk, src)
            + insider_html(c) + f"<h1 style='margin-top:18px'>{_e(tk)} — full debate</h1>" + debate_html(c) + _FOOT)


def insider_html(c: dict) -> str:
    """Everything known about who is buying / selling this stock, in full."""
    e = _e
    intel = c.get("intel") or {}
    out = ""
    ir = c.get("insider_read") or {}
    if ir:
        out += (f"<p><b>Insider read:</b> {e(ir.get('why'))} (vote {e(ir.get('vote'))})"
                f"{(' — sellers: ' + e(', '.join(ir['sellers'])) ) if ir.get('sellers') else ''}"
                f"{(' — buyers: ' + e(', '.join(ir['buyers'])) ) if ir.get('buyers') else ''}</p>")
    if c.get("insider_cluster"):
        out += f"<p><b>Insider cluster buying:</b> {e(c['insider_cluster'].get('why'))}</p>"
    ins = intel.get("insider") or {}
    if ins:
        out += (f"<p><b>Summary:</b> {e(ins.get('insider_buys'))} buys / {e(ins.get('insider_sells'))} sells recently; "
                f"institutions hold {e(ins.get('pct_institutions_held'))}%; insiders hold {e(ins.get('pct_insiders_held'))}%.</p>")
    try:
        import sec_insider
        sm = sec_insider.summary((c.get("ticker") or "").upper(), days=90) if not (c.get("ticker") or "").endswith(".KL") else None
        rows = (sm or {}).get("buys", []) + (sm or {}).get("sells", [])
        if rows:
            rows.sort(key=lambda r: r.get("date") or "", reverse=True)
            out += ("<p><b>SEC Form 4 filings, last 90 days</b></p><table><tr><td><b>Date</b></td><td><b>Who</b></td><td><b>Role</b></td>"
                    "<td><b>Buy/Sell</b></td><td><b>Shares</b></td><td><b>Price</b></td><td><b>Value</b></td><td><b>10b5-1 plan</b></td></tr>"
                    + "".join(f"<tr><td>{e(r.get('date'))}</td><td>{e(r.get('who'))}</td><td>{e(r.get('role'))}</td>"
                              f"<td>{'BUY' if r.get('code') == 'P' else 'SELL'}</td><td>{e(r.get('shares'))}</td>"
                              f"<td>${e(r.get('price'))}</td><td>${e(round(r.get('value') or 0))}</td>"
                              f"<td>{'planned' if r.get('planned_10b5_1') else '—'}</td></tr>" for r in rows[:40]) + "</table>")
    except Exception:
        pass
    of = c.get("options_read") or intel.get("options_flow") or {}
    if of:
        out += (f"<p><b>Options:</b> put/call {e(of.get('put_call_ratio'))}, {e(of.get('call_volume'))} calls / {e(of.get('put_volume'))} puts"
                f"{(', unusual strikes: ' + e(json.dumps(of['unusual_activity'])[:600])) if of.get('unusual_activity') else ''}</p>")
    ct = (intel.get("congressional_trades") or {}).get("trades") or []
    if ct:
        out += "<p><b>Congress trades</b></p><ul>" + "".join(f"<li>{e(json.dumps(t)[:200])}</li>" for t in ct[:8]) + "</ul>"
    ac = intel.get("analyst_consensus") or {}
    if ac.get("target_mean"):
        out += f"<p><b>Analysts:</b> mean target ${e(ac['target_mean'])} ({e(ac.get('upside_pct'))}% upside), {e(ac.get('number_of_analysts'))} analysts</p>"
    vr = c.get("voices_read")
    if vr:
        out += (f"<p><b>Notable Voices:</b> {e(vr.get('mentions'))} mention(s) ({e(vr.get('bullish'))} bullish / {e(vr.get('bearish'))} bearish) by "
                f"{e(', '.join(vr.get('people', [])))}{(' — BUY call by ' + e(', '.join(vr['buy_calls_by']))) if vr.get('buy_calls_by') else ''}</p>")
    return f"<h2>Who's buying / selling — full detail</h2>{out}" if out else ""


def executive_html(c: dict) -> str:
    """The one-glance call at the top of each stock's pages."""
    e = _e
    ta = c.get("ta") or {}
    syn = c.get("synthesis") or {}
    sig = c.get("signal") or "NO TRADE"
    col = "#0a7f55" if sig == "LONG" else "#b3261e" if sig == "SHORT" else "#555"
    tag = " · 🏷 NV+PM (Notable Voices + Prediction Model)" if c.get("origin") == "NV+PM" else ""
    fv = c.get("final_verdict") or {}
    head = ""
    if fv.get("label"):                                  # 2026-10-07: the ONE final call, same words as the Telegram caption
        fc = "#0a7f55" if fv["label"] == "BUY" else "#b3261e" if fv["label"] == "NO BUY" else "#b26a00"
        head = (f"<div style='background:{fc};color:#fff;border-radius:8px;padding:10px 14px;margin:10px 0;font-size:15pt'>"
                f"<b>FINAL VERDICT: {e(fv['label'])}</b><br><span style='font-size:10.5pt'>{e(fv.get('text'))}</span></div>")
    return head + (f"<div style='border:2px solid {col};border-radius:8px;padding:10px 14px;margin:10px 0'>"
            f"<b style='color:{col};font-size:14pt'>EXECUTIVE CALL — {e(sig)} · conviction {e(c.get('conviction'))}/10</b>{e(tag)}<br>"
            f"Debate rating: <b>{e(ta.get('rating', 'n/a'))}</b>"
            f"{(' · verdict ' + e(syn.get('call')) + ' (' + e(syn.get('agreement')) + ')') if syn else ''}"
            f"{(' · deep-dive verdict ' + e(c.get('nvpm_verdict'))) if c.get('nvpm_verdict') else ''}<br>"
            f"Entry ${e(c.get('price'))} · Stop ${e(c.get('stop'))} · T1 ${e(c.get('target_1'))} · T2 ${e(c.get('target_2'))} · R:R {e(c.get('rr_t1'))}"
            f"{(' · size ' + e((c.get('risk_plan') or {}).get('shares')) + ' sh') if (c.get('risk_plan') or {}).get('shares') else ''}"
            f"{('<br><b>Below the bar:</b> ' + e(c.get('below_bar_reason'))) if c.get('below_bar') else ''}</div>")


def _card_pages(c: dict, src: str) -> str:
    return ("<div style='page-break-before:always'></div>" + executive_html(c) + _section(c, c.get("ticker"), src)
            + insider_html(c) + f"<h1 style='margin-top:18px'>{_e(c.get('ticker'))} — full debate</h1>" + debate_html(c))


def _market_block(res: dict, label: str, rows_only_regime: bool = True) -> tuple[str, str]:
    e = _e
    cards = res.get("cards") or []
    rows = "".join(
        f"<tr><td><b>{e(c.get('ticker'))}</b>{' 🏷NV+PM' if c.get('origin') == 'NV+PM' else ''} <span class='m'>{e((c.get('name') or '')[:28])}</span></td><td>{e(c.get('signal'))}</td>"
        f"<td>{e(c.get('conviction'))}/10{' <span class=m>(below bar)</span>' if c.get('below_bar') else ''}</td>"
        f"<td>{e(c.get('price'))}</td><td>{e(c.get('stop'))}</td><td>{e(c.get('target_1'))}</td><td>{e(c.get('rr_t1'))}</td>"
        f"<td>{e((c.get('risk_plan') or {}).get('shares', '—'))} sh</td>"
        f"<td>{'✔' if (c.get('audit') or {}).get('passed') else '⛔' if (c.get('audit') or {}).get('blocked') else '🛠' if c.get('audit') else '—'}</td></tr>"
        for c in cards)
    ib, vo, dr = res.get("insider_buys") or [], res.get("voices") or {}, res.get("earnings_drift") or []
    who = ""
    if ib:
        who += "<p><b>Insider buying (2+ insiders, open market, 30 days)</b></p><ul>" + "".join(
            f"<li><b>{e(x['ticker'])}</b> — {e(x['why'])}</li>" for x in ib[:8]) + "</ul>"
    if vo.get("buy_calls"):
        who += "<p><b>Buy calls from people you follow</b></p><ul>" + "".join(
            f"<li><b>{e(cl['person'])}</b>: {e(', '.join(cl['tickers']))} — {e(cl.get('why') or cl.get('title'))}</li>"
            for cl in vo["buy_calls"][:8]) + "</ul>"
    if vo.get("buy_list"):
        who += "<p><b>Voices + Prediction buy list</b></p><ul>" + "".join(
            f"<li><b>{e(b['symbol'])}</b> zone {e(b.get('buy_zone'))}, stop {e(b.get('stop'))}</li>" for b in vo["buy_list"][:6]) + "</ul>"
    if dr:
        who += "<p><b>Earnings beats holding their gap</b></p><ul>" + "".join(
            f"<li><b>{e(x['ticker'])}</b> — {e(x['why'])}</li>" for x in dr[:6]) + "</ul>"
    forming = "".join(f"<li><b>{e(f['ticker'])}</b> {e(f.get('price'))} — {e(f.get('trigger'))}</li>"
                      for f in (res.get("forming") or [])[:10])
    gaps = res.get("data_gaps") or []
    rp0 = next((c.get("risk_plan") for c in cards if c.get("risk_plan")), {}) or {}
    body = (f"<h1 style='margin-top:22px'>{e(label)} — {len(cards)} signal card(s)</h1>"
            f"<div class='m'>{e(res.get('universe'))} stocks scanned · market {e(str(rp0.get('regime', '—')).replace('_', '-'))}"
            f"{(' (' + e(' · '.join(rp0.get('regime_notes') or [])) + ')') if rp0.get('regime_notes') else ''}</div>"
            "<h2>Summary</h2><table><tr><td><b>Stock</b></td><td><b>Call</b></td><td><b>Conviction</b></td><td><b>Entry</b></td>"
            "<td><b>Stop</b></td><td><b>T1</b></td><td><b>R:R</b></td><td><b>Size</b></td><td><b>Audit</b></td></tr>"
            + (rows or "<tr><td colspan=9>No setup cleared the bar today — a skipped day is a valid call.</td></tr>") + "</table>"
            + (("<h2>Data gaps — NOT analysed</h2><p>" + e(", ".join(g['ticker'] for g in gaps)) + "</p>") if gaps else "")
            + (f"<h2>Who's buying</h2>{who}" if who else "")
            + (f"<h2>Setups forming (not buys yet)</h2><ul>{forming}</ul>" if forming else ""))
    pages = "".join(_card_pages(c, f"today's {label} scan") for c in cards)
    return body, pages


def scan_report_html(auto_print: bool = True) -> str:
    try:
        import report_pdf
        h = report_pdf.scan_html()
        if h:
            return h.replace("</body>", "<script>setTimeout(()=>window.print(),900)</script></body>") if auto_print else h
    except Exception as ex:
        print(f"[exports] new report failed, using legacy: {ex!r}")
    return _scan_report_html_legacy(auto_print)


def _scan_report_html_legacy(auto_print: bool = True) -> str:
    """ONE complete report — US and Malaysia (Bursa) Morning Scans: per market a
    summary, who's buying, setups forming; then for EVERY card an executive call,
    the full memo (levels, sizing, technicals, events, cross-check, audit), full
    insider / options / Congress / Voices detail, and the whole debate (analysts,
    bull, bear, research manager, trader, risk team, risk manager, what XANTHUM
    fed in). Voices + Prediction picks are included, flagged NV+PM."""
    e = _e
    import scan_dedup
    blocks, all_pages = "", ""
    got = False
    for market, label in (("US", "US stocks"), ("MY", "Malaysia (Bursa)")):
        try:
            res = scan_dedup.get_cached("both", market)
        except Exception:
            res = None
        if res:
            got = True
            b, p = _market_block(res, label)
            blocks += b
            all_pages += p
    if not got:
        return ("<html><body style='font-family:-apple-system,Helvetica;padding:40px'><h2>No Morning Scan yet today</h2>"
                "<p>Click <b>Run Morning Scan</b> first, then export again.</p></body></html>")
    try:
        import voices_pick
        seen = {c.get("ticker") for r in [scan_dedup.get_cached("both", m) for m in ("US", "MY")] if r for c in r.get("cards", [])}
        for p in voices_pick.today().get("picks", []):
            if p.get("card") and p["symbol"] not in seen:
                all_pages += _card_pages(p["card"], "Voices + Prediction pick")
    except Exception:
        pass
    head = (f"<div class='m'>XANTHUM MORNING SCAN REPORT · {e(datetime.now().strftime('%d %b %Y %H:%M'))}</div>"
            "<div class='m'>Contents: per stock — executive call, memo, insider detail, full debate (bull, bear, risk manager, what XANTHUM fed in).</div>")
    h = _HEAD.format(title=f"XANTHUM Morning Scan {datetime.now():%Y-%m-%d}")
    foot = _FOOT
    if not auto_print:
        h = h.replace('<div class="no-print"><button onclick="window.print()">Save as PDF / Print</button></div>', "")
        foot = _FOOT.replace("<script>setTimeout(()=>window.print(),700)</script>", "")
    return h + head + blocks + all_pages + foot


_FOOT = ("<p class=\"m\" style=\"margin-top:16px\">Prices may be delayed ~15 minutes. Sources: Yahoo Finance / OpenBB "
         "market data, SEC EDGAR Form 4 filings, Google News headlines, TradingAgents multi-agent debate (fact-checked "
         "against market data). Analysis only — not financial advice. Equities and options carry substantial risk of "
         "loss.</p><script>setTimeout(()=>window.print(),700)</script></body></html>")



def bursa_watch_html() -> str:
    """Printable Bursa Pre-Earnings Watch report (browser Save-as-PDF). Uses the cached scan_watchlist()."""
    import html as _h, datetime as _dt
    import pre_earnings_watch as pw
    e = lambda x: _h.escape(str(x if x is not None else ""))
    res = pw.scan_watchlist() or []
    labels = getattr(pw, "_CATEGORY_LABELS", {})
    try:
        tr = pw.win_rate()
    except Exception:
        tr = None
    rows = ""
    order = ["near_report", "watching", "outside_window", "no_date"]
    def rank(r):
        v = (r.get("buy") or {}).get("verdict")
        return (0 if v == "BUY" else 1 if v == "WAIT" else 2 if r.get("flagged") else 3)
    for cat in order:
        grp = sorted([r for r in res if r.get("category") == cat], key=rank)
        if not grp:
            continue
        rows += f"<h2>{e(labels.get(cat, cat))} ({len(grp)})</h2>"
        for r in grp:
            b = r.get("buy") or {}
            f = b.get("financials") or {}
            lv = b.get("levels") or {}
            v = b.get("verdict") or ("VOLUME SPIKE" if r.get("flagged") else "—")
            col = "#1a7f37" if v == "BUY" else "#b7791f" if v in ("WAIT", "VOLUME SPIKE") else "#666"
            fin = ""
            if f.get("grade") and f.get("grade") != "UNKNOWN":
                fin = (f"Financials {e(f.get('period',''))}: <b>{e(f['grade'])}</b> — profit "
                       f"{e(f.get('profit_yoy'))}% YoY, {e(f.get('profit_qoq'))}% QoQ, revenue {e(f.get('revenue_yoy'))}% YoY")
            vol = (f"Volume {e(r.get('volume_ratio'))}x 20d avg" if r.get("volume_ratio") is not None else "")
            lvl = (f"entry ~{e(lv.get('entry'))} · stop {e(lv.get('stop'))} · target {e(lv.get('target'))} · sell by {e(lv.get('exit_by'))}"
                   if lv else "")
            warn = "".join(f"<div class='m'>⚠ {e(w)}</div>" for w in (b.get("warnings") or []))
            rows += (f"<div class='k' style='margin:6px 0;break-inside:avoid'><b>{e(r.get('company_name') or r.get('ticker'))}</b> "
                     f"<span class='m'>({e(r.get('ticker'))})</span> "
                     f"<span style='color:{col};font-weight:700;float:right'>{e(v)}"
                     f"{(' — conviction '+e(b.get('conviction'))+'/10') if v=='BUY' else ''}</span>"
                     f"<div class='m'>Report: {e(r.get('earnings_date') or 'not known')}"
                     f"{(' ('+e(r.get('days_to_earnings'))+' days)') if r.get('days_to_earnings') is not None else ''}</div>"
                     f"{('<div class=m>'+fin+'</div>') if fin else ''}{('<div class=m>'+vol+'</div>') if vol else ''}"
                     f"{('<div class=m>'+lvl+'</div>') if lvl else ''}{warn}</div>")
    trk = ""
    if tr:
        trk = f"<div class='m'>Track record so far: {e(tr)}</div>"
    body = (f"<h1>XANTHUM — Bursa Pre-Earnings Watch</h1><div class='m'>Generated {_dt.datetime.now():%Y-%m-%d %H:%M} · "
            f"{len(res)} stocks checked · data may be delayed</div>{trk}{rows}"
            "<p class='m' style='margin-top:18px'>⚠ Analysis only — not financial advice. Equities carry substantial risk of loss.</p>")
    return (_HEAD.format(title="Bursa Pre-Earnings Watch") + body +
            "<script>setTimeout(()=>window.print(),900)</script></body></html>")
