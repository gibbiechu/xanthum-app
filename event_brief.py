"""event_brief.py — one-page XANTHUM PDF for a calendar event (2026-10-27).
Click an event in the Terminal calendar -> /api/event-pdf?id=... -> this file: what it is, what usually happens, our read,
what to watch, and what it means for the stocks you hold. Rules-based (no LLM cost); history numbers come from the
engine's own studies (macro_calendar.expectation, earnings_watch profile, insider/Form 4 studies). Scenarios, not forecasts."""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parent

# name keyword -> (what it is, if higher/hotter, if lower/cooler, key numbers)
MACRO = [
    (r"CPI|consumer price", ("Consumer Price Index — how fast everyday prices are rising. The Fed watches it to decide on interest rates.",
        "Prices rising faster than expected -> markets fear the Fed keeps rates high or hikes: stocks (especially tech/growth) usually dip, the dollar and yields rise.",
        "Prices rising slower than expected -> rate-cut hopes grow: stocks, bonds and gold usually rise.",
        "Headline and core (ex food/energy) month-on-month; core matters more.")),
    (r"PPI|producer price", ("Producer Price Index — prices businesses pay at the factory gate. Often a preview of consumer inflation.",
        "Hotter than expected -> inflation worry, yields up, growth stocks dip.", "Cooler -> relief for rate-sensitive stocks.", "Core PPI month-on-month.")),
    (r"payroll|NFP|employment situation|jobs", ("Non-farm payrolls — how many jobs the US economy added last month, plus the unemployment rate.",
        "Strong jobs -> economy healthy but rates stay high; stocks can go either way (good news can be bad news).",
        "Weak jobs -> recession fear but also rate-cut hopes; a very weak number usually hits stocks first.", "Jobs added vs forecast, unemployment rate, wage growth.")),
    (r"PCE", ("PCE — the Fed's preferred inflation gauge (personal consumption expenditures).",
        "Hotter -> rates stay high, growth stocks pressured.", "Cooler -> supports rate cuts, stocks up.", "Core PCE year-on-year.")),
    (r"GDP", ("GDP — the size of the US economy; this release says how fast it grew last quarter.",
        "Stronger than expected -> cyclicals up, but rate-cut hopes fade.", "Weaker -> recession worry, defensive stocks outperform.", "Annualised growth vs forecast.")),
    (r"retail", ("Retail sales — how much consumers spent last month. Consumers are ~70% of the US economy.",
        "Strong -> economy resilient, retailers/consumer names up, rates stay high.", "Weak -> spending slowdown, consumer names fall.", "Headline and 'control group'.")),
    (r"JOLTS|job openings", ("JOLTS — number of open jobs. Shows how tight the labour market is.",
        "More openings -> hot labour market, wage-inflation risk.", "Fewer -> cooling labour market, supports rate cuts.", "Openings vs forecast.")),
    (r"claims", ("Weekly jobless claims — how many people filed for unemployment benefits this week.",
        "Claims jump -> layoffs rising, recession worry.", "Claims low -> labour market solid.", "4-week average trend.")),
    (r"FOMC|rate decision", ("The Fed's interest-rate decision. Sets the price of money for the whole economy.",
        "Hawkish (hike or 'rates stay high longer') -> stocks and bonds fall, dollar up.", "Dovish (cut or softer tone) -> stocks and bonds rally.",
        "The decision, the statement wording and the 2:30pm press conference.")),
    (r"minutes", ("Fed meeting minutes — detailed notes of the last Fed meeting, released three weeks later.",
        "More members worried about inflation -> hawkish read, stocks dip.", "More talk of cuts -> dovish read, stocks rise.", "Words like 'additional firming' or 'easing'.")),
    (r"auction|Treasury|note|bond|bill", ("A Treasury auction — the US government sells bonds to investors. Weak demand pushes yields up.",
        "Weak demand (low bid-to-cover) -> yields jump, stocks (esp. growth) fall.", "Strong demand -> yields ease, stocks steady or up.",
        "Bid-to-cover (>2.5 healthy) and foreign (indirect) share.")),
]


def _cur(ev: dict) -> str:
    return (ev.get("name") or "") + " " + (ev.get("what") or "")


def _stance() -> tuple[str, str]:
    try:
        c = json.loads((ROOT / "market_brain.json").read_text())
        st = c.get("stance") or {}
        return str(st.get("label") or ""), str(st.get("plan") or "")
    except Exception:
        return "", ""


def _earn(tk: str) -> dict:
    """Earnings row for tk from THIS terminal's full Moomoo calendar (earnings_calendar.json), else earnings_watch.json."""
    import os
    here = Path(os.getcwd())
    for f, key in (("earnings_calendar.json", "rows"), ("earnings_watch.json", "top")):
        for base in (here, ROOT):
            try:
                d = json.loads((base / f).read_text()).get(key) or {}
                rows = d.values() if isinstance(d, dict) else d
                for r in rows:
                    if r.get("ticker") == tk:
                        return r
            except Exception:
                pass
    return {}


def _position(tk: str) -> dict:
    try:
        import moomoo_bridge
        for p in moomoo_bridge.get_positions() or []:
            if p.get("ticker") == tk:
                return p
    except Exception:
        pass
    return {}


def _verdict(tk: str) -> dict:
    try:
        import holdings_review
        return holdings_review.get().get(tk) or {}
    except Exception:
        return {}


def _levels(tk: str) -> dict:
    """Price, moving averages, RSI, support/resistance from real daily bars (no LLM)."""
    try:
        import holding_engine
        h = holding_engine._cached_history(tk, "1y", 900)
        c, hi, lo = h["Close"].dropna(), h["High"].dropna(), h["Low"].dropna()
        if len(c) < 60:
            return {}
        px = float(c.iloc[-1])
        d = c.diff()
        up = d.clip(lower=0).rolling(14).mean(); dn = (-d.clip(upper=0)).rolling(14).mean()
        rsi = float(100 - 100 / (1 + up.iloc[-1] / dn.iloc[-1])) if dn.iloc[-1] else 50.0
        s20, s50 = float(c.tail(20).mean()), float(c.tail(50).mean())
        s200 = float(c.tail(200).mean()) if len(c) >= 200 else None
        sup = sorted({round(float(x), 2) for x in (lo.tail(15).min(), lo.tail(40).min(), s50, s200) if x and x < px * 0.995}, reverse=True)[:3]
        res = sorted({round(float(x), 2) for x in (hi.tail(20).max(), hi.tail(60).max(), hi.max()) if x and x > px * 1.005})[:3]
        return {"px": px, "rsi": rsi, "s20": s20, "s50": s50, "s200": s200, "sup": sup, "res": res,
                "hi52": float(hi.max()), "lo52": float(lo.min()), "ch5": (px / float(c.iloc[-6]) - 1) * 100,
                "ch20": (px / float(c.iloc[-21]) - 1) * 100}
    except Exception:
        return {}


def _when(date_s: str, when: str) -> str:
    """'Mon 2 Nov · after the US close (~05:00 Tue Malaysia time)'."""
    try:
        from datetime import datetime as _dt, time as _t
        from zoneinfo import ZoneInfo
        d = _dt.fromisoformat(date_s).date()
        et = ZoneInfo("America/New_York")
        w = (when or "").upper()
        if w.startswith("BEF"):
            loc = _dt.combine(d, _t(8, 0), et).astimezone(ZoneInfo("Asia/Kuala_Lumpur"))
            part = f"before the US open (~{loc.strftime('%H:%M %a')} Malaysia time); the stock reacts at the 09:30 ET open"
        elif w.startswith("AFT"):
            loc = _dt.combine(d, _t(16, 5), et).astimezone(ZoneInfo("Asia/Kuala_Lumpur"))
            part = f"after the US close (~{loc.strftime('%H:%M %a')} Malaysia time); the stock reacts after hours and at the next open"
        else:
            part = "time of day not announced yet"
        return f"{d.strftime('%a %d %b %Y')} · {part}"
    except Exception:
        return f"{date_s} {when}".strip()


def sections(ev: dict) -> list[tuple[str, list[str]]]:
    kind = ev.get("kind", "")
    S: list[tuple[str, list[str]]] = []
    label, plan = _stance()
    held = ev.get("held")
    tk = ev.get("ticker") or ""
    if kind == "earnings":
        r = _earn(tk)
        pr = r.get("profile") or {}
        avg = pr.get("avg_abs")
        up = pr.get("up_pct", pr.get("pct_up"))
        n = pr.get("n")
        px = r.get("price")
        pos = _position(tk)
        vd = _verdict(tk)
        when = _when(r.get("date") or ev.get("date") or "", r.get("when") or ev.get("time") or "")
        # --- the direct conclusion
        if up is not None and n and n >= 8:
            lean = ("history leans UP" if up >= 65 else "history leans DOWN" if up <= 35 else "direction is a coin flip")
            lean += f" (up after {up}% of {n} past reports)"
        else:
            lean = "direction unknown (too few past reports on file)"
        swing = ""
        if avg and px:
            swing = f"±{avg}% ≈ ±${px * avg / 100:,.2f} a share"
        if pos:
            qty = float(pos.get("qty") or 0)
            cur = float(pos.get("current_price") or px or 0)
            dollar = qty * cur * (avg or 8) / 100
            v = (vd.get("verdict") or "").upper()
            if any(x in v for x in ("SELL", "TRIM")):
                head = f"YOU HOLD {tk}: the engine already says {vd.get('verdict')} — don't carry the full position into the report."
            elif avg and avg >= 10:
                head = f"YOU HOLD {tk}: big-swing stock — consider trimming before the report if a ±${dollar:,.0f} overnight move would hurt."
            else:
                head = f"YOU HOLD {tk}: OK to hold through — expect about ±${dollar:,.0f} on your {qty:g} shares."
        elif held:
            head = f"YOU HOLD {tk}: decide BEFORE the report whether you can take a {('±' + str(avg) + '%') if avg else 'big'} overnight move."
        else:
            head = (f"DO NOTHING BEFORE THE REPORT. After it, BUY {tk} only if it CLOSES UP 8% OR MORE on at least 2x normal volume.")
        bl = [head]
        if not pos and not held:
            bl.append(f"If that happens: buy at the next day's open, put a stop 25% below, sell after 20 trading days.")
            bl.append("Tested on 3,033 such moves (2022 onward): +2.6% average per trade, 56% won, 75% of years positive.")
            bl.append("If it closes up less than 8% or falls: skip it. No tested edge there.")
        bl.append(f"Report: {when}.")
        if swing:
            bl.append(f"Expect a move of about {swing} either way.")
        if pos or held:
            bl.append(f"Lean: {lean}.")
        S.append(("BOTTOM LINE", bl))
        if pos:
            S.append(("Your position", [f"{pos.get('qty')} shares, cost ${pos.get('cost_price')}, now ${pos.get('current_price')} ({pos.get('pnl_pct')}%).",
                                        (f"Engine: {vd.get('verdict')} — {vd.get('why')}" if vd.get("verdict") else "")]))
        L = _levels(tk)
        if L:
            px0 = L["px"]
            trend = ("ABOVE its 200-day" if L["s200"] and px0 > L["s200"] else "BELOW its 200-day" if L["s200"] else "no 200-day yet")
            S.append((f"{tk} chart going in", [
                f"Price ${px0:,.2f} · {trend} · RSI {L['rsi']:.0f} · 5-day {L['ch5']:+.1f}% · 20-day {L['ch20']:+.1f}%.",
                f"Averages: 20-day ${L['s20']:,.2f} · 50-day ${L['s50']:,.2f}" + (f" · 200-day ${L['s200']:,.2f}." if L["s200"] else "."),
                f"Support (where it may hold if the report disappoints): " + (" · ".join(f"${x:,.2f}" for x in L["sup"]) or "none close below"),
                f"Resistance (where it may stall on good news): " + (" · ".join(f"${x:,.2f}" for x in L["res"]) or "at/near the 52-week high"),
                f"52-week range ${L['lo52']:,.2f} – ${L['hi52']:,.2f}.",
            ]))
            if avg:
                m = avg / 100
                S.append(("Price map after the report", [
                    f"Typical move ±{avg}%: roughly ${px0 * (1 - m):,.2f} to ${px0 * (1 + m):,.2f} from ${px0:,.2f}.",
                    f"Good surprise (+8% = ${px0 * 1.08:,.2f}): buy only if it CLOSES there on 2x volume; entry = next open, stop ${px0 * 1.08 * 0.75:,.2f} (25% under), exit after 20 sessions.",
                    f"Bad surprise: first support " + (f"${L['sup'][0]:,.2f}" if L["sup"] else "n/a") + " — don't catch it; XANTHUM has no tested edge buying the drop.",
                ]))
        extra = []
        if pr.get("best") is not None and pr.get("worst") is not None:
            extra.append(f"Its past reactions: best {pr.get('best'):+}% · worst {pr.get('worst'):+}%" + (f" · {n} reports on file." if n else "."))
        try:
            import analyst_view
            al = analyst_view.line(tk, px or (L or {}).get("px"))
            if al:
                extra.append("Street: " + al)
        except Exception:
            pass
        if r.get("eps_est") is not None:
            extra.append(f"Forecast EPS {r.get('eps_est')}" + (f" · revenue forecast {r.get('rev_est')}" if r.get("rev_est") else "") + ".")
        if r.get("iv_rank") is not None:
            extra.append(f"Options are pricing a {'big' if r['iv_rank'] >= 60 else 'normal'} move (IV rank {round(r['iv_rank'])}).")
        S.append(("What to watch", extra or ["Next-quarter guidance usually moves the stock more than the quarter itself."]))
    elif kind in ("insider", "activist", "footprint", "13d", "form4"):
        notes = ev.get("notes") or []
        broken = any("200-day" in n for n in notes)
        px, st, t1, t2 = ev.get("price"), ev.get("stop"), ev.get("t1"), ev.get("t2")
        who = {"activist": "An investor just took a 5%+ stake", "footprint": "Unusual volume/options before any news"}.get(kind, "A company insider bought with their own money")
        if broken:
            call = f"WATCH ONLY — DON'T BUY {tk} YET. {who}, but the stock is still falling (below its 200-day). Insiders are often early by months."
        else:
            call = f"SMALL STARTER IS OK ON {tk} — {who} and the trend is not broken. Keep it small: this signal is unproven."
        bl = [call, ev.get("what") or ""]
        if px and st:
            bl.append(f"If you buy: around ${px} · stop ${st} ({(st / px - 1) * 100:+.0f}%) · targets ${t1} / ${t2}.")
        if broken:
            bl.append("What turns it into a buy: the price closes back above its 50-day average.")
        bl.append({"activist": "Record so far: activist stakes have not shown a reliable edge in XANTHUM's tests.",
                   "footprint": "Record so far: too few graded footprints to judge."}.get(kind,
                  "Record so far: insider buys in big companies averaged only +1.3% vs the market over 60 days — not proven."))
        S.append(("BOTTOM LINE", bl))
        if notes:
            S.append(("Chart check", notes))
        if ev.get("link"):
            S.append(("The filing", [f"SEC filing: {ev['link']}"]))
        S.append(("What this is", [{"activist": "A 13D filing: an investor now owns 5%+ of the company and may push for changes (sale, buyback, board seats).",
                                    "footprint": "A 'footprint': unusual volume/options activity before any news — someone may know something."}.get(kind,
                                   "A Form 4: a company insider (director/officer) bought shares with their own money on the open market, filed with the SEC.")]))
    elif kind in ("voice", "prediction", "policy", "gov", "scenario"):
        T = {"voice": ("A Notable Voice (an investor or public figure XANTHUM follows) says they bought this stock.",
                       "People who brag after a run are late; the useful ones post before the move. XANTHUM alerts only on fresh buys, never on 'my position is up' posts.",
                       "Check the price now vs the price when they posted. If it is already up 15%+ you are chasing."),
             "prediction": ("A market prediction XANTHUM made when a macro event hit the news. It compares what the S&P, Nasdaq, small caps, bonds, gold etc. did in the 20 sessions after the same type of event in the past against a normal period.",
                            "These are history-based odds, graded by XANTHUM after 20 sessions. 'NO EDGE' means the past shows nothing reliable.",
                            "Treat it as context for your hold/sell decisions, not as a trade signal."),
             "policy": ("A government or political headline (tariff, executive order, stake, loan, deal) and the stocks XANTHUM thinks could benefit.",
                        "Stocks 'not moved yet' are the interesting ones; stocks that already jumped are usually too late. XANTHUM grades every call at 1 and 5 days against the S&P.",
                        "Verify the headline and the company before acting; tickers are verified against live quotes."),
             "gov": ("A government contract award (Department of War daily announcements / USAspending) mapped to a listed company.",
                     "Big awards matter most when the amount is large relative to the company's size. XANTHUM's data so far shows no proven edge from contract awards alone.",
                     "Compare the award with the company's yearly revenue before caring."),
             "scenario": ("A scenario that is live right now (e.g. a recent Fed move or inflation print) with a history of what markets usually did after the same event since 2000.",
                          "The Voices / Prediction / Scenarios page shows the full study: median move, how often up, and your stocks' reaction.",
                          "History, not a forecast.")}[kind]
        BL = {"voice": "CHECK THE PRICE FIRST — if it is already up 15%+ since the post, you are late; skip it.",
              "prediction": "CONTEXT ONLY — use it to decide whether to add risk, not as a buy/sell signal.",
              "policy": "ONLY THE 'NOT MOVED YET' NAMES ARE INTERESTING — already-jumped names are usually too late.",
              "gov": "MATTERS ONLY IF THE AWARD IS BIG VS THE COMPANY'S YEARLY REVENUE — no proven edge from awards alone.",
              "scenario": "What happened after the same event before."}[kind]
        S.append(("BOTTOM LINE", [BL, ev.get("name") or ""]))
        S.append(("What this is", [T[0]]))
        S.append(("The item", [ev.get("what") or ""]))
        S.append(("What usually happens", [T[1]]))
        S.append(("How to use it", [T[2]]))
        if label:
            S.append(("Market now", [f"Market Brain stance: {label}. {plan}".strip()]))
    else:
        info = next((v for pat, v in MACRO if re.search(pat, _cur(ev), re.I)), None)
        big = bool(re.search(r"CPI|consumer price|payroll|NFP|employment situation|PCE|FOMC|rate decision", _cur(ev), re.I))
        when_l = ""
        if ev.get("local"):
            try:
                when_l = datetime.fromisoformat(ev["local"]).strftime("%a %d %b · %H:%M Malaysia time")
            except Exception:
                when_l = ev["local"]
        hist = ""
        try:
            import macro_calendar
            hist = macro_calendar.expectation(ev) or ""
        except Exception:
            pass
        bl = [("BIG MARKET MOVER — don't open new swing trades in the hour before it; expect bigger swings in tech/growth that day."
               if big else "MINOR EVENT — usually a small market move; no action needed unless the number is a big surprise."),
              f"When: {when_l or ev.get('date','')}."]
        if hist and hist != ev.get("what"):
            bl.append(f"Past reaction: {hist}")
        if label:
            bl.append(f"Market now: {label}.")
        S.append(("BOTTOM LINE", bl))
        if info:
            S.append(("What this is", [info[0]]))
            S.append(("If the number is HIGHER / hotter", [info[1]]))
            S.append(("If the number is LOWER / cooler", [info[2]]))
            S.append(("What to watch", [info[3]]))
        else:
            S.append(("What this is", [ev.get("what") or ev.get("name") or "A scheduled market event."]))
    if held:
        S.append(("Your stock", [f"{tk or 'You hold a name affected by this'} — it is in your holdings, so this event matters to you more than to the average investor."]))
    return S


def build(ev: dict) -> Path:
    import tg_file
    from reportlab.lib import colors
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Paragraph, Spacer
    R, B = tg_file._font()
    st_t = ParagraphStyle("t", fontName=B, fontSize=14, leading=18, textColor=colors.HexColor("#0a0a0a"), spaceAfter=2)
    st_m = ParagraphStyle("m", fontName=R, fontSize=8, leading=11, textColor=colors.HexColor("#737373"), spaceAfter=8)
    st_h = ParagraphStyle("h", fontName=B, fontSize=9.5, leading=12, textColor=colors.HexColor("#0a0a0a"), spaceBefore=8, spaceAfter=2)
    st_p = ParagraphStyle("p", fontName=R, fontSize=9, leading=13, textColor=colors.HexColor("#262626"), spaceAfter=3)
    now = datetime.now()
    when = f"{ev.get('date','')} {ev.get('time','')}".strip()
    story = [Paragraph(tg_file._rich(ev.get("name") or "Event"), st_t),
             Paragraph(tg_file._esc(f"{ev.get('kind','event').upper()} · {when}" + (" · YOUR STOCK" if ev.get("held") else "")), st_m)]
    from reportlab.platypus import Table, TableStyle
    st_bl = ParagraphStyle("bl", fontName=B, fontSize=10.5, leading=14, textColor=colors.HexColor("#0a0a0a"), spaceAfter=3)
    for h, lines in sections(ev):
        lines = [l for l in lines if l]
        if not lines:
            continue
        if h == "BOTTOM LINE":
            cells = [[Paragraph("BOTTOM LINE", st_h)], [Paragraph(tg_file._rich(lines[0]), st_bl)]] + \
                    [[Paragraph(tg_file._rich(l), st_p)] for l in lines[1:]]
            t = Table(cells, colWidths=["100%"])
            t.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 1.2, colors.HexColor("#0a0a0a")),
                                   ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f4f4f2")),
                                   ("LEFTPADDING", (0, 0), (-1, -1), 8), ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                                   ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]))
            story.append(t)
            continue
        story.append(Paragraph(tg_file._esc(h), st_h))
        for l in lines:
            story.append(Paragraph(tg_file._rich(l), st_p))
    story.append(Spacer(1, 6))
    story.append(Paragraph("History and scenarios, not a forecast. Verify numbers at the source before acting.", st_m))
    fname = "Event_" + re.sub(r"[^A-Za-z0-9]+", "", (ev.get("name") or "event"))[:24]
    return tg_file._render(story, "EVENT BRIEF", fname, ev.get("kind", "event"), now.strftime("%d %b %Y · %H:%M"), now)
