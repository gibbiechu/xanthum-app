"""
scan_telegram.py — Morning Scan ↔ Telegram, one scan, zero double charge
(2026-09-29).

  push(result, source)   Sends today's scan summary to the top5 bot ONCE per
                         day — whether the scan came from you clicking "Run
                         Morning Scan" or from the 09:35 auto scan. The auto
                         scan reuses the day's cached result (scan_dedup), so
                         clicking first means the auto run costs nothing and
                         doesn't re-send.

  details(text)          "details MU" / "debate MU" / "details all" /
                         "why MU" → the FULL debate for that card straight
                         from today's cached scan: signal, levels, size,
                         conviction breakdown, every confluence lens, bull
                         case, bear case, risk team, risk manager's final
                         call, and what XANTHUM fed in. No new LLM call.
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime
from pathlib import Path

SENT = Path(__file__).parent / "scan_telegram_sent.json"
DETAILS_RE = re.compile(r"^\s*(?:show\s+(?:me\s+)?)?(?:full\s+)?(details?|debate|why|explain|breakdown)"
                        r"(?:\s+(?:for|on|of))?\s*\$?([A-Za-z0-9.\-]{1,12}|all|top\s*\d?|everything)?\s*[?!.]*\s*$", re.I)


import market_cfg
CUR = "RM " if market_cfg.MARKET == "MY" else "$"
MKT = market_cfg.MARKET or "US"


def _today() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def _cards_today() -> list[dict]:
    import scan_dedup
    for m in ("both", "buy", "short"):
        c = scan_dedup.get_cached(m, MKT)
        if c and c.get("cards"):
            return c["cards"]
    return []


def _rotnote(tk):
    try:
        import rotation_radar
        return rotation_radar.card_note(tk)
    except Exception:
        return None


def _line(c: dict) -> str:
    rp = c.get("risk_plan") or {}
    size = f" · size {rp['shares']} sh (risk {CUR}{rp['risk_dollars']:,.0f})" if rp.get("shares") else ""
    tag = ' 🏷NV+PM' if c.get('origin') == 'NV+PM' else ''
    return (f"{'🟢' if c.get('signal') == 'LONG' else '🔴'} {c.get('ticker')}{tag} · {c.get('signal')} · "
            f"conviction {c.get('conviction')}/10{' (below bar)' if c.get('below_bar') else ''}\n"
            f"   entry {CUR}{c.get('price')} · stop {CUR}{c.get('stop')} · T1 {CUR}{c.get('target_1')} · R:R {c.get('rr_t1')}{size}"
            + (f"\n   {c['chain_line']}" if c.get("chain_line") else "")
            + (f"\n   {c['regime_note']}" if c.get("regime_note") else "")
            + (f"\n   {c['peer_bear_line']}" if c.get("peer_bear_line") else ""))


def sent_today() -> bool:
    try:
        return json.loads(SENT.read_text()).get("date") == _today()
    except Exception:
        return False


def push(result: dict, source: str = "manual", force: bool = False) -> bool:
    """Send the day's scan to Telegram once. Returns True if it sent."""
    try:
        import telegram_bridge
        if not telegram_bridge.configured("top5") or not isinstance(result, dict):
            return False
        try:
            sent = json.loads(SENT.read_text())
        except Exception:
            sent = {}
        if sent.get("date") == _today() and not force:
            return False
        # Owner rule 2026-10-02: nothing below conviction 6 reaches Telegram (still shown in the dashboard).
        _min = int(os.environ.get("TELEGRAM_MIN_CONVICTION", "5"))
        cards = [c for c in (result.get("cards") or []) if (c.get("conviction") or 0) >= _min]
        lines = [f"📊 Morning Scan ({'you ran it' if source == 'manual' else 'auto ' + datetime.now().strftime('%H:%M')}) — "
                 f"{len(cards)} card(s)"]
        try:   # 2026-10-18: economist + pro-trader read of the whole market, first thing in the scan
            import market_brain
            if result.get("brain"):
                lines += market_brain.lines(result["brain"], short=True)
                lines.append("")
        except Exception:
            pass
        for c in cards[:6]:
            lines.append(_line(c))
        gaps = result.get("data_gaps") or []
        if gaps:
            lines.append(f"🚨 DATA GAPS — {len(gaps)} stock(s) could NOT be analysed today (no price data): "
                         + ", ".join(g['ticker'] for g in gaps[:15]) + ". Not 'no signal' — unknown. Text 'research TICKER' to check one.")
        forming = result.get("forming") or []
        if forming:
            lines.append("👀 Setting up (not yet): " + ", ".join(f['ticker'] for f in forming[:6]))
        try:
            import catalyst_plays
            lines += catalyst_plays.scan_lines()
        except Exception:
            pass
        ib = result.get("insider_buys") or []
        if ib:
            lines.append("\n🕵 INSIDER BUYING (2+ insiders, open market, 30d):")
            for x in ib[:5]:
                lines.append(f"🟢 {x['ticker']} — {x['why']}")
        cgb = result.get("congress_buys") or []
        if cgb:
            lines.append("\n🏛 CONGRESS BUYING (last 60d, disclosed up to 45d late):")
            for x in cgb[:5]:
                lines.append(f"• {x['ticker']} — {x['why']}")
        vo = result.get("voices") or {}
        if vo.get("buy_calls"):
            lines.append("\n📣 BUY CALLS from people you follow:")
            for cl in vo["buy_calls"][:6]:
                lines.append(f"• {cl['person']}: {', '.join('$' + t for t in cl['tickers'])} [{cl['source']}] — {cl['why'][:110]}")
        if vo.get("buy_list"):
            lines.append("🧭 Voices + Prediction buy list: " + ", ".join(
                f"{b['symbol']} (zone {b.get('buy_zone')}, stop {CUR}{b.get('stop')})" for b in vo["buy_list"][:5]))
        dr = result.get("earnings_drift") or []
        if dr:
            lines.append("📈 Earnings beats holding their gap: " + ", ".join(x["ticker"] for x in dr[:5]))
        lc = result.get("long_cards") or []
        if lc:
            lines.append("\n🌳 LONG-TERM IDEAS (3–6 months — separate rules, trailing exit under the 50-day):")
            for c in lc[:5]:
                lines.append(f"• {c['ticker']} {c['conviction']}/10 — entry ~{CUR}{c['price']}, stop {CUR}{c['stop']}, T2 {CUR}{c['target_2']} — "
                             + "; ".join((c.get('catalysts') or [])[:2])[:150])
        if not cards:
            lines.append("No setup cleared the bar today — a skipped day is a valid call.")
        lines.append("⚠ Analysis only — not financial advice.")
        pdf = cap = None
        try:   # 2026-10-20: the scan goes out as ONE clean XANTHUM file (mind-map market brain, coloured price tiles)
            import tg_file
            if tg_file.enabled():
                live = None
                try:
                    import market_brain
                    live = market_brain.live()
                except Exception:
                    pass
                try:
                    import market_cfg
                    lab = market_cfg.LABEL or ""
                except Exception:
                    lab = ""
                pdf = tg_file.build_scan(result, source, CUR, lab, _min, live)
                cap = tg_file.scan_caption(result, _min)
        except Exception as e:
            print(f"[scan_telegram] scan file failed ({e!r}) — sending text")
        if not telegram_bridge.send("top5", "\n".join(lines), pdf=pdf, caption=cap):
            # 2026-10-12: a failed send is NOT marked as sent — auto_scan keeps retrying until it goes through today.
            print("[scan_telegram] Telegram send failed — will retry")
            return False
        try:   # 2026-10-20: second file, same moment — insider buying + buy calls you follow, with entry/stop/T1/T2
            import tg_file
            if tg_file.enabled() and (result.get("insider_buys") or (result.get("voices") or {}).get("buy_calls")
                                      or (result.get("voices") or {}).get("buy_list")):
                try:
                    import market_cfg
                    lab2 = market_cfg.LABEL or ""
                except Exception:
                    lab2 = ""
                p2 = tg_file.build_follow(result, source, CUR, lab2)
                if p2:
                    telegram_bridge.send("top5", "Insider & followed buys", pdf=p2, caption=tg_file.follow_caption(result))
        except Exception as e:
            print(f"[scan_telegram] followed-buys file failed (non-fatal): {e!r}")
        try:
            import follow_lane          # paper-trade the 3 best insider/followed names (no Telegram for paper trades)
            print(f"[follow_lane] {follow_lane.run(result)}")
        except Exception as e:
            print(f"[scan_telegram] follow lane failed (non-fatal): {e!r}")
        SENT.write_text(json.dumps({"date": _today(), "source": source,
                                    **({"extras_date": _today()} if "insider_buys" in result else {})}))
        return True
    except Exception as e:
        print(f"[scan_telegram] push failed (non-fatal): {e!r}")
        return False


def _card_page(c: dict, ta: dict) -> str:
    """The same sections the XANTHUM signal card shows, as one message."""
    L = []
    rp, sz = c.get("risk_plan") or {}, c.get("sizing") or {}
    syn, g = c.get("synthesis") or {}, c.get("technicals_gauge") or {}
    L.append(f"📋 {c.get('ticker')} — {c.get('name') or ''}".strip())
    L.append(f"{c.get('signal')} · conviction {c.get('conviction')}/10 · debate {ta.get('rating', 'n/a')}"
             + (f" · verdict {syn.get('call')} ({syn.get('agreement')})" if syn else ""))
    L.append("(prices may be delayed ~15 min)")
    L.append(f"\n🎯 Entry {CUR}{c.get('price')} · Stop {CUR}{c.get('stop')} · T1 {CUR}{c.get('target_1')} · "
             f"T2 {CUR}{c.get('target_2')} · R:R {c.get('rr_t1')}")
    if rp:
        L.append(f"💰 Real size: {rp.get('shares')} sh ≈ {CUR}{rp.get('notional', 0):,.0f} ({rp.get('pct_of_account')}% of "
                 f"account) · lose ≈ {CUR}{rp.get('risk_dollars', 0):,.0f} ({rp.get('risk_pct')}%) if stopped")
        L.append(f"   market {str(rp.get('regime', '')).replace('_', '-')}: " + " · ".join(rp.get("regime_notes", [])))
    if sz.get("qty"):
        L.append(f"📝 Paper size: {sz['qty']} sh ≈ {CUR}{sz.get('notional', 0):,.0f}")
    cf = c.get("confirm") or {}
    if cf:
        L.append(f"🔁 Seen {cf.get('times_seen')}/{cf.get('needed')} scans — "
                 f"{'confirmed' if cf.get('confirmed') else 'not yet confirmed'}")
    tr = c.get("track_record") or {}
    if tr.get("trades"):
        L.append(f"📊 Past {tr['bucket']} calls: {tr['win_rate']}% won over {tr['trades']} paper trades"
                 + ("" if tr.get("reliable") else " (small sample)"))
    au = c.get("audit") or {}
    if au.get("passed"):
        L.append("✅ Signal audit passed")
    elif au:
        L.append(("⛔ BLOCKED by signal audit: " if au.get("blocked") else "🛠 Auto-corrected: ")
                 + "; ".join((au.get("fixes") or []) + (au.get("issues") or [])))
    if c.get("below_bar"):
        L.append(f"⚠ Below today's bar: {c.get('below_bar_reason', '')}")
    for f in c.get("risk_flags") or []:
        L.append(f"⚠ {f}")
    t, m = c.get("trend") or {}, c.get("momentum") or {}
    L.append("\n📈 TECHNICALS")
    if t:
        L.append(f"Trend: {t.get('label')} — {t.get('detail', '')}")
    if m:
        L.append(f"Momentum: {m.get('label')} — {m.get('detail', '')}")
    if g:
        L.append(f"Gauge: {g.get('verdict')} ({g.get('score')}/{g.get('max')})")
    lv = c.get("levels") or {}
    if lv:
        sup = ", ".join(f"{CUR}{x['price']} ({x['dist_pct']:+.1f}%)" for x in (lv.get("support") or [])[:3])
        res = ", ".join(f"{CUR}{x['price']} ({x['dist_pct']:+.1f}%)" for x in (lv.get("resistance") or [])[:3])
        L.append(f"Support: {sup or '—'}\nResistance: {res or '—'}")
    ir = c.get("insider_read")
    intel = c.get("intel") or {}
    L.append("\n🕵 WHO'S BUYING / SELLING")
    if c.get("insider_cluster"):
        L.append(f"🟢 INSIDER BUYING: {c['insider_cluster']['why']}")
    vr = c.get("voices_read")
    if vr:
        L.append(f"📣 Voices: {vr.get('mentions')} mention(s) ({vr.get('bullish')} bullish / {vr.get('bearish')} bearish) by "
                 f"{', '.join(vr.get('people', [])[:4])}"
                 + (f" · BUY call by {', '.join(vr['buy_calls_by'])}" if vr.get("buy_calls_by") else ""))
    if ir:
        L.append(f"Insiders: {ir.get('why')}" + (f" — sellers {', '.join(ir['sellers'][:4])}" if ir.get("sellers") else ""))
    elif intel.get("insider"):
        i = intel["insider"]
        L.append(f"Insiders: {i.get('insider_buys')} buys / {i.get('insider_sells')} sells (recent), "
                 f"institutions hold {i.get('pct_institutions_held')}%")
    of = c.get("options_read") or intel.get("options_flow")
    if of:
        L.append(f"Options ({of.get('expiry')}): put/call {of.get('put_call_ratio')} · {of.get('call_volume', 0):,} calls / "
                 f"{of.get('put_volume', 0):,} puts" + (f" · unusual: {len(of['unusual_activity'])}" if of.get("unusual_activity") else ""))
    ac = intel.get("analyst_consensus")
    if ac and ac.get("target_mean"):
        L.append(f"Analysts: mean target {CUR}{ac['target_mean']} ({ac.get('upside_pct')}% upside), {ac.get('number_of_analysts')} analysts")
    ct = (intel.get("congressional_trades") or {}).get("trades") or []
    if ct:
        L.append(f"Congress: {len(ct)} recent trade(s)")
    ev = c.get("catalysts") or {}
    if ev.get("recent") or ev.get("upcoming"):
        L.append("\n📰 COMPANY EVENTS")
        for x in ev.get("recent", [])[:3]:
            L.append(f"{'🔴' if x.get('impact') == 'bearish' else '🟢' if x.get('impact') == 'bullish' else '🟡'} "
                     f"{x.get('event')} (size {x.get('magnitude')}/3)")
        for u in ev.get("upcoming", [])[:2]:
            L.append(f"📅 {u.get('event')}" + (" — imminent" if u.get("imminent") else
                                                f" — in {u['days_away']}d" if u.get("days_away") is not None else ""))
    heads = intel.get("news_headlines") or []
    if heads:
        L.append("\n🗞 HEADLINES")
        for h in heads[:4]:
            L.append(f"- {h.get('title') if isinstance(h, dict) else h}")
    L.append(f"Reddit: {intel.get('reddit_sentiment', 'n/a')}"
             + (f" — “{intel['reddit_top_posts'][0][:120]}”" if intel.get("reddit_top_posts") else ""))
    if c.get("reason"):
        L.append(f"\n💡 WHY: {c['reason'][:700]}")
    conf = c.get("confluence") or {}
    if conf.get("lenses"):
        L.append(f"\n🔍 CROSS-CHECK {conf.get('agree')}/{conf.get('total')} agree")
        for k, v in conf["lenses"].items():
            if isinstance(v, dict):
                mark = "✅" if v.get("agrees") else "❌" if v.get("agrees") is False else "–"
                L.append(f" {mark} {k}: {v.get('vote') or v.get('reason', '') or 'n/a'}"[:150])
    ck = c.get("checklist") or []
    if ck:
        L.append("\n☑ CHECKLIST")
        for x in ck:
            L.append(f" {'✅' if x.get('ok') else '❌'} {x.get('label')} — {x.get('note', '')}")
    lin = c.get("lineage") or []
    if lin:
        L.append("\n🧬 HOW THE SCORE WAS BUILT")
        for step in lin:
            L.append(f" · {step.get('stage')} → {step.get('conviction')}: {str(step.get('detail', ''))[:200]}")
    return "\n".join(L)[:4000]


def _full(c: dict, brief: bool = False) -> list[str]:
    ta = c.get("ta") or {}
    if not ta.get("bull_case"):
        try:
            import debate_cache
            ta = debate_cache.get(c["ticker"], _today()) or ta
        except Exception:
            pass
    msgs = [_card_page(c, ta)]
    if brief:
        if ta.get("final_trade_decision"):
            msgs.append(f"⚖️ {c.get('ticker')} — RISK MANAGER FINAL\n\n{ta['final_trade_decision'][:2500]}")
        return msgs
    for key, title in (("market_report", "📊 TECHNICAL ANALYST"), ("fundamentals_report", "🏦 FUNDAMENTALS ANALYST"),
                       ("news_report", "🗞 NEWS ANALYST"), ("sentiment_report", "💬 SENTIMENT ANALYST"),
                       ("bull_case", "🐂 BULL CASE"), ("bear_case", "🐻 BEAR CASE"),
                       ("judge_decision", "🧑‍⚖️ RESEARCH MANAGER"), ("trader_investment_plan", "💼 TRADER"),
                       ("risk_debate_history", "🛡 RISK TEAM DEBATE"),
                       ("final_trade_decision", "⚖️ RISK MANAGER — FINAL")):
        if ta.get(key):
            msgs.append(f"{title} — {c.get('ticker')}\n\n{ta[key][:3800]}")
    if ta.get("xanthum_context"):
        msgs.append("🧩 WHAT XANTHUM FED INTO THE DEBATE\n\n" + ta["xanthum_context"][:3800])
    return msgs


def details(text: str) -> list[str] | None:
    """Returns messages for a 'details …' request, or None if not one."""
    m = DETAILS_RE.match(text or "")
    if not m:
        return None
    want = (m.group(2) or "all").upper()
    cards = _cards_today()
    if not cards:
        return ["No Morning Scan has run today yet — click Run Morning Scan (or wait for 09:35) and ask again."]
    if want in ("ALL", "EVERYTHING") or want.startswith("TOP"):
        pick = cards[:5]
    else:
        pick = [c for c in cards if (c.get("ticker") or "").upper() == want]
        if not pick:
            return [f"{want} isn't in today's scan. Today's cards: " + ", ".join(c['ticker'] for c in cards)
                    + f". For a fresh debate on {want}, text 'research {want}'."]
    try:
        import exports
        import pdf_report
        html = exports.full_report_html(pick, f"{want} — details")
        name = f"{'_'.join(c['ticker'] for c in pick[:3])}_details_{_today()}"
        if pdf_report.send_html_as_pdf(html, name, "📄 " + ", ".join(c['ticker'] for c in pick) + " — full details PDF."):
            return []
    except Exception as e:
        print(f"[scan_telegram] details pdf failed: {e!r}")
    out = []
    many = len(pick) > 1
    for c in pick:
        out += _full(c, brief=many)
    out.append("⚠ Analysis only — not financial advice. You place any order yourself in MooMoo.")
    return out


PDF_SENT = Path(__file__).parent / "scan_pdf_sent.json"


def send_scan_pdf(force: bool = False) -> bool:
    """Full-detail Morning Scan PDF (every card: technicals, bull, bear, risk
    team, risk manager, sizing) to Telegram. Auto once/day; on demand any time."""
    import exports
    import pdf_report
    try:
        if not force and json.loads(PDF_SENT.read_text()).get("date") == _today():
            return True
    except Exception:
        pass
    html = exports.scan_report_html(auto_print=False)
    if "No Morning Scan yet today" in html:
        return False
    ok = pdf_report.send_html_as_pdf(html, f"XANTHUM_Morning_Scan_{_today()}",
                                     "📄 Morning Scan — full details: every card's technicals, bull, bear, risk team and final call.")
    if ok:
        PDF_SENT.write_text(json.dumps({"date": _today()}))
    return ok


def push_extras(result: dict) -> bool:
    """Insider buying + Voices update for a scan whose summary was already
    sent before these sections existed. Once per day."""
    try:
        import telegram_bridge
        if not telegram_bridge.configured("top5"):
            return False
        try:
            sent = json.loads(SENT.read_text())
        except Exception:
            sent = {}
        if sent.get("extras_date") == _today():
            return False
        ib, vo, dr = result.get("insider_buys") or [], result.get("voices") or {}, result.get("earnings_drift") or []
        lines = ["🔔 Morning Scan update — who's buying today"]
        if ib:
            lines.append("🕵 INSIDER BUYING (2+ insiders, open market, 30d):")
            lines += [f"🟢 {x['ticker']} — {x['why']}" for x in ib[:5]]
        else:
            lines.append("🕵 No insider cluster buying across today's scan universe.")
        if vo.get("buy_calls"):
            lines.append("📣 BUY CALLS from people you follow:")
            lines += [f"• {cl['person']}: {', '.join('$' + t for t in cl['tickers'])} — {cl['why'][:110]}"
                      for cl in vo["buy_calls"][:6]]
        if vo.get("buy_list"):
            lines.append("🧭 Voices + Prediction buy list: " + ", ".join(
                f"{b['symbol']} (zone {b.get('buy_zone')}, stop {CUR}{b.get('stop')})" for b in vo["buy_list"][:5]))
        if dr:
            lines.append("📈 Earnings beats holding their gap: " + ", ".join(x["ticker"] for x in dr[:5]))
        lines.append("Candidates, not buy signals — text 'research TICKER' for the full debate.")
        telegram_bridge.send("top5", "\n".join(lines))
        sent["extras_date"] = _today()
        SENT.write_text(json.dumps(sent))
        return True
    except Exception as e:
        print(f"[scan_telegram] push_extras failed: {e!r}")
        return False
