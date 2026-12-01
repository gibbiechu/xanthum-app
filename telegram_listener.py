"""
telegram_listener.py — two-way Q&A over Telegram, not just "message = run a
scan" anymore (that was the whole bot until 2026-09-18).

Message your "top5" bot ANYTHING — "send me the debate for today's top 3",
"send me today's news links", "update me on my portfolio", "when should I
sell NVDA", or just "scan" — and it's routed through the exact same
chat_bot.route() + server.job_chat() pipeline the dashboard's chat widget
uses, so Telegram and the dashboard chatbot answer identically. This still
requires server.py to be running (nothing here works while the Mac is
asleep or the dashboard process is down), and it's still 100% read-only —
every action job_chat() can dispatch to is a lookup/analysis/scan, never an
order.

Per-chat conversation memory (last few turns) is kept in memory only, keyed
by chat_id, so a Telegram follow-up like "and what about the second one"
has the same short-term context the dashboard widget gets from its own
chat history — resets if the server restarts, same tradeoff auto_scan.py
used to have before its 2026-09-17 fix (this one doesn't need to survive
restarts the way "did I already scan today" does, so it's left as-is).

Uses Telegram's long-polling getUpdates (free, no webhook/server exposure
needed) in a background thread. Only reacts to messages from the chat_id
configured in .env (TELEGRAM_TOP5_CHAT_ID, falls back to the legacy
TELEGRAM_TOP3_CHAT_ID — see telegram_bridge.py) — ignores anyone else who
might message the bot.
"""
from __future__ import annotations

import os
import re
import threading
import time
import uuid

_started = False
_offsets: dict = {}
_ctx = threading.local()   # which bot the current message came in on


def _B() -> str:
    return getattr(_ctx, "bot", "top5")

# Per-chat short conversation memory, same shape the dashboard widget keeps
# in localStorage ({"role": "user"|"bot", "text": ...}). Capped so a long
# back-and-forth doesn't grow this forever or blow the LLM's context.
_HISTORY_MAX_TURNS = 8
_history: dict[str, list[dict]] = {}


_RESEARCH_RE = re.compile(r"^\s*(?:pls\s+|please\s+)?(?:do|run|give me|send)?\s*(?:a\s+)?(?:full\s+)?"
                          r"(?:research|deep\s*dive|report|analy[sz]e|analysis)\s*(?:report\s*)?(?:on|for)?\s+"
                          r"\$?([A-Za-z0-9.\-]{1,12})\s*[?!.]*\s*$", re.I)
_EXPORT_RE = re.compile(r"\b(export|pdf|send (?:me )?(?:the )?report|full report)\b", re.I)
_HOLD_RE = re.compile(r"\b(hold|sell|trim|dca|average down|cut loss|cut|add more|keep|exit)\b", re.I)
_STOP = {"HOLD", "OR", "SELL", "TRIM", "DCA", "ADD", "MORE", "KEEP", "EXIT", "CUT", "LOSS", "SHOULD", "I", "MY",
         "THE", "IT", "NOW", "TODAY", "PLS", "PLEASE", "WHAT", "ABOUT", "DO", "AVERAGE", "DOWN", "OF", "A", "IS",
         "WHEN", "TO", "ON", "FOR", "ME", "YOU", "THINK", "BUY", "STILL", "OK", "AND"}


def _hold_ticker(text: str) -> str | None:
    """Finds the stock in 'hold or sell NBIS' / 'should i sell nvda?'.
    Prefers a ticker you actually hold."""
    words = [w.strip("?!.,$").upper() for w in (text or "").split()]
    cands = [w for w in words if w and w not in _STOP and re.fullmatch(r"[A-Z0-9.\-]{1,12}", w)]
    if not cands:
        return None
    try:
        import moomoo_bridge
        held = {(p.get("ticker") or "").upper() for p in moomoo_bridge.get_positions() or []}
        for w in cands:
            if w in held:
                return w
    except Exception:
        pass
    return _resolve_ticker(cands[0])


def _hold_reply(tk: str) -> str:
    """Hold / sell / DCA answer from the adaptive holding engine — real data,
    no LLM prose, so nothing to hallucinate."""
    import holding_engine as he
    p = he.held_position(tk)
    eng = he.review(tk, entry=(p or {}).get("cost_price"), pnl_pct=(p or {}).get("pnl_pct"))
    if eng.get("error"):
        return (f"⚠️ I couldn't find price data for “{tk}”. Check the spelling — send the ticker "
                f"(e.g. NVDA, or 1155.KL for Bursa).\n({eng['error'][:120]})")
    lines = []
    if p and p.get("qty") and p.get("cost_price"):
        plan = he.position_plan(tk, p["qty"], p["cost_price"], eng=eng)
        lines.append(f"💼 {tk}: you hold {plan['qty']:g} sh @ ${plan['avg_cost']} ({plan['pnl_pct']:+.1f}%, "
                     f"${plan['pnl_dollar']:+,.0f})")
        lines.append(f"➡ {plan['action']} — {plan.get('why', '')}")
        lines += [f"{i}. {x}" for i, x in enumerate(plan.get("steps", []), 1)]
    else:
        lines.append(f"📊 {tk} (you don't hold it): engine says {eng['verdict']}")
    lines.append(f"\nEngine score {eng['score']:+.2f} · price ${eng['price']} · 50-day ${eng['sma50']} · trail ${eng.get('trail')}")
    try:   # 2026-10-13: Street rating next to the engine's verdict
        import analyst_view
        al = analyst_view.line(tk, eng.get("price"))
        if al:
            lines.append("🏦 " + al)
        dis = analyst_view.disagreement(tk, eng.get("verdict"))
        if dis:
            lines.append("⚖️ " + dis)
    except Exception:
        pass
    for x in eng.get("risk", []):
        lines.append(x)
    lines.append("\nEvery lens (vote −1…+1 × learned weight):")
    for k, v in (eng.get("lenses") or {}).items():
        mark = "▲" if v["vote"] > 0.15 else "▼" if v["vote"] < -0.15 else "•"
        lines.append(f"{mark} {k} {v['vote']:+.2f} — {v['why']}"[:220])
    lines.append("\n⚠ Analysis only — not financial advice. You place any order yourself in MooMoo.")
    return "\n".join(lines)


_VOICES_RE = re.compile(r"\b(serenity|aleabito|trump|musk|ackman|cathie|buffett|djtradar|notable|voices?|"
                        r"on x\b|twitter|hot|trending|what should i buy|who.*(buy|bullish)|buy calls?)\b", re.I)


def _voices_reply(text: str) -> str:
    """'what's hot on X / what did Serenity say / what should I buy' —
    answered straight from the Notable Voices feed (fresh scan if the
    cached one is >3h old)."""
    import json as _json
    import voices_agent
    import voices_watcher
    res = None
    try:
        c = _json.loads(voices_agent.CACHE_FILE.read_text()) if voices_agent.CACHE_FILE.exists() else None
        res = (c or {}).get("result")
        from datetime import datetime as _dt
        if not res or (_dt.now() - _dt.fromisoformat(res["generated"])).total_seconds() > 3 * 3600:
            res = voices_agent.scan(days=2, use_cache=False)
    except Exception:
        res = voices_agent.scan(days=2, use_cache=False)
    feed = res.get("feed", [])
    q = text.lower()
    who = [v for v in voices_agent.watchlist()
           if v["name"].split()[0].lower() in q or (v.get("handle") or "~").lower() in q]
    if who:
        names = {v["name"] for v in who}
        feed = [it for it in feed if it.get("person") in names]
    calls = [(it, voices_watcher._is_buy(it)) for it in feed]
    calls = [(it, t) for it, t in calls if t]
    lines = []
    if who:
        lines.append(f"🗣 {', '.join(v['name'] for v in who)} — last 2 days")
        if not feed:
            lines.append("Nothing market-related from them in the last 2 days.")
        for it in feed[:6]:
            tk = ", ".join(f"${t['symbol']} ({t['stance']})" for t in it.get("tickers", [])) or "no specific ticker"
            src = "𝕏" if it.get("source_type") == "x" else it.get("publisher") or "news"
            lines.append(f"\n• [{src}] “{it['title'][:260]}”\n  → {tk}" + (f"\n  {it['url']}" if it.get("source_type") == "x" else ""))
    else:
        lines.append(f"📣 Explicit BUY calls from people you watch (last 2 days): {len(calls)}")
        for it, t in calls[:8]:
            tk = ", ".join(f"${x['symbol']}" + (f" {x['chg_pct']:+.1f}%" if x.get('chg_pct') is not None else "") for x in t)
            lines.append(f"\n• {it['person']}: {tk}\n  “{it['title'][:200]}”" + (f"\n  → {it['why']}" if it.get("why") else ""))
        top = [f"{x['symbol']} ({x['mentions']}×)" for x in (res.get("top_tickers") or [])[:6]]
        if top:
            lines.append("\n🔥 Most talked-about right now: " + ", ".join(top))
    b = res.get("brief") or {}
    if b.get("buys") is not None and not who:
        lines.append("\n🧭 TODAY'S BUY LIST (voices → prediction model → chart check):")
        for r in b.get("buys", [])[:5]:
            lines.append(f"🟢 {r['symbol']} — zone {r['buy_zone']}, stop ${r['stop']}\n   " +
                         "\n   ".join(x[:160] for x in r.get("reasons", [])[:3]))
        if not b.get("buys"):
            lines.append("No clean BUY right now — nothing passed news + history + chart together.")
        if b.get("watch"):
            lines.append("👀 Watch: " + ", ".join(f"{r['symbol']} ({r['verdict_why']})" for r in b["watch"][:4]))
    lines.append("\n⚠ Opinions, not XANTHUM signals. Text 'research TICKER' for the full debate + verdict before buying.")
    return "\n".join(lines)


def _research_reply(ticker: str) -> list[str]:
    """'research AAPL' → the whole thing: verdict block, deep-dive report,
    and the full bull / bear / risk-manager debate, as Telegram messages."""
    import server
    import deep_dive
    jid = str(uuid.uuid4())
    with server.JOBS_LOCK:
        server.JOBS[jid] = {"state": "running", "status": "starting…", "pct": 5, "stage": None,
                            "result": None, "error": None, "cancel": False}
    res = server.job_deep_dive(jid, ticker)
    if res.get("error") and not res.get("report"):
        return [f"⚠️ {ticker}: {res['error']}"]
    import voices_pick
    hd0 = res.get("header") or deep_dive.parse_header(res.get("report") or "")
    verdict = hd0.get("verdict_norm") or hd0.get("verdict") or "—"
    ok = voices_pick.research_pdf(ticker, res, f"📄 {ticker} — {verdict}. Full research: chart, levels, insider, news, bull / bear / risk manager.")
    out = []
    pp = res.get("position_plan")
    if pp and not pp.get("error"):
        out.append(f"💼 YOU HOLD {ticker}: {pp['qty']:g} sh @ ${pp['avg_cost']} ({pp['pnl_pct']:+.1f}%) → {pp['action']}. {pp.get('why', '')}"[:600])
    if not ok:
        out.append("⚠️ Couldn't build/send the PDF — falling back to text.")
        out += research_messages(ticker, res)
    return out


def research_messages(ticker: str, res: dict) -> list[str]:
    import deep_dive
    hd = res.get("header") or deep_dive.parse_header(res.get("report") or "")
    card = res.get("card") or {}
    ta = card.get("ta") or {}
    head = [f"📄 {ticker} — DEEP DIVE",
            f"🧭 VERDICT: {hd.get('verdict_norm') or hd.get('verdict') or '—'}   (confidence {hd.get('confidence', '—')})"]
    for k, lab in (("why", "Why"), ("buy_zone", "Buy zone"), ("stop", "Stop"), ("target", "Target"),
                   ("could_it_drop_further", "Could it drop further"), ("what_flips_it", "What flips it")):
        if hd.get(k):
            head.append(f"• {lab}: {hd[k]}")
    if ta.get("rating"):
        head.append(f"• AI debate rating: {ta['rating']}")
    elif ta.get("error"):
        head.append(f"• AI debate: failed ({ta['error'][:120]})")
    msgs = ["\n".join(head), "📝 REPORT\n\n" + (res.get("report") or "")]
    pp = res.get("position_plan")
    if pp and not pp.get("error"):
        msgs.insert(0, "\n".join([f"💼 YOU HOLD {ticker}: {pp['qty']:g} sh @ ${pp['avg_cost']} ({pp['pnl_pct']:+.1f}%)",
                                  f"➡ {pp['action']} — {pp.get('why', '')}"]
                                 + [f"{i}. {x}" for i, x in enumerate(pp.get("steps", []), 1)]
                                 + [f"▼ {x}" for x in pp.get("against", [])[:3]]))
    for key, title in (("bull_case", "🐂 BULL CASE"), ("bear_case", "🐻 BEAR CASE"),
                       ("final_trade_decision", "⚖️ RISK MANAGER — FINAL")):
        if ta.get(key):
            msgs.append(f"{title}\n\n{ta[key][:6000]}")
    if ta.get("xanthum_context"):
        msgs.append("🧩 WHAT XANTHUM FED INTO THE DEBATE\n\n" + ta["xanthum_context"])
    msgs.append("⚠ Analysis only — not financial advice. You place any order yourself in MooMoo.")
    return msgs


def _resolve_ticker(word: str) -> str:
    """'apple' → AAPL, 'NVIDA' → NVDA (name search), 'maybank' → 1155.KL; a real ticker with price data passes through."""
    w = word.strip().upper()
    import yfinance as yf
    try:
        h = yf.Ticker(w).history(period="5d")
        if h is not None and not h.empty:
            return w
    except Exception:
        pass  # not a valid ticker — fall through to a name search
    try:
        q = (yf.Search(word, max_results=5).quotes or [])
        q = [x for x in q if x.get("symbol") and x.get("quoteType") in (None, "EQUITY", "ETF")] or q
        if q and q[0].get("symbol"):
            return q[0]["symbol"].upper()
    except Exception:
        pass
    return w


_NAMES = {"top5": "Morning Scan", "levels": "Levels", "intel": "Intel", "research": "Research", "bursa": "Bursa"}


def _owner(kind: str) -> str:
    """Which bot should handle this kind of request (falls back to the main bot while a bot isn't created yet)."""
    import telegram_bridge as tb
    if os.environ.get("XANTHUM_MARKET") == "MY":
        if kind in ("research", "intel") and tb._pair(kind)[0]:
            return kind      # Research/Intel have their own bots → redirect there
        return "bursa"
    pref = {"export": "top5", "details": "top5", "hold": "levels", "intel": "intel", "research": "research"}[kind]
    t = tb._pair(pref)[0]
    return pref if t and t != tb._pair("top5")[0] else "top5"


def _wrong_bot(kind: str) -> bool:
    """True (and tells the user where to go) if this request belongs to another bot."""
    import telegram_bridge
    o = _owner(kind)
    if o == _B():
        return False
    what = {"export": "the Morning Scan PDF", "details": "scan details", "hold": "hold/sell checks", "intel": "Serenity / Voices / intel",
            "research": "research (any stock, US or Malaysian)"}[kind]
    telegram_bridge.send(_B(), f"↪️ {what} lives in the {_NAMES.get(o, o)} bot — ask it there.")
    return True


def _intercept(text: str) -> bool:
    """Handles the two direct commands; returns True if it replied."""
    import telegram_bridge
    import scan_telegram
    _lm = re.match(r"\s*label\s+\$?([A-Za-z0-9.\-]{1,10})\s+(noise|material|yes|no|real|ignore)\b[\s:,\-]*(.*)", text or "", re.I | re.S)
    if _lm:                                  # owner teaches the materiality judge: "label NVDA noise personal life, not the business"
        try:
            import materiality
            row = materiality.label(_lm.group(1), _lm.group(2), _lm.group(3).strip())
            telegram_bridge.send(_B(), f"Learned: ${row['ticker']} — {'MATERIAL' if row['material'] == 'YES' else 'NOISE for the business'}"
                                       f" ({row['headline'][:90]}). I will judge similar news the same way from now on.")
        except Exception as e:
            telegram_bridge.send(_B(), f"⚠️ Could not save that label: {e}")
        return True
    if _EXPORT_RE.search(text or ""):
        if _wrong_bot("export"):
            return True
        telegram_bridge.send(_B(), "📄 Building the full Morning Scan PDF (debate, technicals, bull, bear, risk)…")
        try:
            ok = scan_telegram.send_scan_pdf(force=True)
            if not ok:
                telegram_bridge.send(_B(), "⚠️ No Morning Scan has run today yet — run it first, then ask again.")
        except Exception as e:
            telegram_bridge.send(_B(), f"⚠️ PDF export failed: {e}")
        return True
    import re as _re
    _g = _re.match(r"^\s*(?:/)?(?:grok|fund|pm)\b[\s:,-]*(.*)$", text or "", _re.I | _re.S)
    if _g and (_g.group(1).strip()):
        import grok_analyst
        telegram_bridge.send(_B(), "🧠 " + grok_analyst.chat(_g.group(1).strip()))
        return True
    _pb = re.match(r"^\s*(peers?|compare|peer comparison|bear|bear case|short case)\s+([A-Za-z0-9.\-]{1,12})"
                   r"(?:\s+(?:vs|versus)\s+([A-Za-z0-9.,\- ]+))?\s*$", text or "", re.I)
    if _pb:   # 2026-10-19 owner prompts: Peer Comparison + Bear Case
        import peer_bear
        tk = _pb.group(2).upper()
        kind = _pb.group(1).lower()
        telegram_bridge.send(_B(), f"{'🐻' if kind.startswith(('bear', 'short')) else '⚖️'} Working on {tk}…")
        if kind.startswith(("bear", "short")):
            telegram_bridge.send(_B(), peer_bear.bear_text(peer_bear.bear(tk))[:3900])
        else:
            rv = [x.strip().upper() for x in re.split(r"[ ,]+", _pb.group(3) or "") if x.strip()][:2] or None
            telegram_bridge.send(_B(), peer_bear.peers_text(peer_bear.peers(tk, rivals=rv))[:3900])
        return True
    if re.match(r"^\s*(?:brain|market brain|economist|market|how is the market|market view)\s*\??\s*$", text or "", re.I):
        import market_brain   # 2026-10-18: economist + pro-trader read + tested playbook for this regime
        telegram_bridge.send(_B(), market_brain.text()[:3900])
        return True
    if re.match(r"^\s*(?:rotation|money flow|where is (?:the )?money going|sector rotation)\s*\??\s*$", text or "", re.I):
        import rotation_radar   # 2026-10-13: which groups are being sold / bought vs the S&P right now
        telegram_bridge.send(_B(), rotation_radar.text()[:3900])
        return True
    _ch = re.match(r"^\s*(?:chain|story|why)\s+([A-Za-z0-9.\-]{1,12})\s*$", text or "", re.I)
    if _ch:   # 2026-10-13: every XANTHUM feed joined into one chain + one conclusion
        import catalyst_chain
        tk = _ch.group(1).upper()
        telegram_bridge.send(_B(), f"🔗 Joining every feed on {tk}…")
        r = catalyst_chain.analyze(tk, use_cache=False)
        telegram_bridge.send(_B(), (catalyst_chain.block(r) or f"{tk}: nothing found")[:3900]
                             + "\nLogged and graded vs the market at 5/20 sessions. Evidence, not advice.")
        return True
    _bk = re.match(r"^\s*(?:berkshire|buffett|ai berkshire)\s+([A-Za-z0-9.\-]{1,12})\s*$", text or "", re.I)
    if _bk:   # 2026-10-13: AI Berkshire six-gate checklist on one stock (logged + graded)
        import berkshire_lane
        tk = _bk.group(1).upper()
        telegram_bridge.send(_B(), f"🏛 Running the AI Berkshire checklist on {tk}…")
        r = berkshire_lane.analyze(tk)
        if r.get("error"):
            telegram_bridge.send(_B(), f"⚠️ {tk}: {r['error']}")
        else:
            sc = r.get("scores") or {}
            telegram_bridge.send(_B(), "\n".join([
                f"🏛 {tk} — {r['verdict']} (information grade {r.get('info_grade')})",
                "Gates: " + ", ".join(f"{k} {v}/5" for k, v in sc.items()),
                f"Buy zone: {r.get('buy_zone') or '—'}",
                f"Mirror test: {r.get('mirror_test') or '—'}",
                ("Vetoes: " + "; ".join(r['vetoes'])) if r.get("vetoes") else "",
                str(r.get("one_line") or ""),
                "Logged and graded vs the market at 20/60/120 days. Framework: xbtlin/ai-berkshire (MIT). Not advice."]).strip())
        return True
    det = scan_telegram.details(text or "")
    if det is not None:
        if _wrong_bot("details"):
            return True
        for msg in det:
            telegram_bridge.send(_B(), msg)
        return True
    if _HOLD_RE.search(text or "") and not _RESEARCH_RE.match(text or ""):
        tk = _hold_ticker(text)
        if tk:
            if _wrong_bot("hold"):
                return True
            telegram_bridge.send(_B(), f"🧭 Checking {tk} — every lens, your position, the plan…")
            telegram_bridge.send(_B(), _hold_reply(tk))
            return True
    m = _RESEARCH_RE.match(text or "")
    if m:
        if _wrong_bot("research"):
            return True
        tk = _resolve_ticker(m.group(1))
        telegram_bridge.send(_B(), f"🔎 Researching {tk} — the PDF will arrive in a few minutes.")
        try:
            msgs = _research_reply(tk)   # sends the PDF itself; returns short text only on failure / holdings
            for msg in msgs:
                telegram_bridge.send(_B(), msg)
        except Exception as e:
            telegram_bridge.send(_B(), f"⚠️ Research on {tk} failed: {e}")
        return True
    if re.match(r"\s*(daily\s+)?intel(\s+now)?\s*$", text or "", re.I):
        if _wrong_bot("intel"):
            return True
        telegram_bridge.send(_B(), "🧭 Running today's Serenity + Voices/Prediction intel now (a few minutes)…")
        import daily_intel
        threading.Thread(target=lambda: daily_intel.run(force=True), daemon=True).start()
        return True
    if re.search(r"\b(serenity|aleabito\w*)\b", text or "", re.I) and not _RESEARCH_RE.match(text or ""):
        if _wrong_bot("intel"):
            return True
        import serenity_desk
        if re.search(r"\b(refresh|poll|check now|update)\b", text or "", re.I):
            telegram_bridge.send(_B(), "⭐ Reading Serenity's newest posts now…")
            try:
                serenity_desk.poll_once()
            except Exception as e:
                telegram_bridge.send(_B(), f"⚠️ Serenity refresh failed: {e}")
        telegram_bridge.send(_B(), serenity_desk.digest())
        return True
    if _VOICES_RE.search(text or ""):
        if _wrong_bot("intel"):
            return True
        telegram_bridge.send(_B(), "📡 Checking what the people you watch are saying…")
        try:
            telegram_bridge.send(_B(), _voices_reply(text))
        except Exception as e:
            telegram_bridge.send(_B(), f"⚠️ Couldn't read Notable Voices: {e}")
        return True
    return False


def _safe_handle(chat_key: str, text: str, bot: str = "top5") -> None:
    """Every message gets an answer (2026-09-29: 'hold or sell NBIS' got no
    reply at all). Runs in its own thread so one slow request never blocks
    the next; if anything crashes you get the error instead of silence, and
    a 'still working' note if it takes more than 90s."""
    import telegram_bridge
    _ctx.bot = bot
    telegram_bridge._REPLY.on = True          # answers to the owner: never deduped / re-routed
    done = threading.Event()

    def _nudge():
        telegram_bridge._REPLY.on = True
        if not done.wait(90):
            telegram_bridge.send(bot, f"⏳ Still working on “{text[:60]}” — the full answer is coming.")
    threading.Thread(target=_nudge, daemon=True).start()
    try:
        _handle_message(chat_key, text)
    except Exception as e:
        print(f"[telegram_listener] handler crashed on {text!r}: {e!r}")
        telegram_bridge.send(_B(), f"⚠️ Sorry — that request crashed ({e}). Try again, or ask it another way "
                                     f"(e.g. 'hold or sell NBIS', 'research NBIS', 'details MU').")
    finally:
        done.set()


def _handle_message(chat_key: str, text: str) -> None:
    import server
    import telegram_bridge

    print(f"[telegram_listener] received: {text!r}")
    try:
        if _intercept(text):
            return
    except Exception as e:
        print(f"[telegram_listener] intercept failed, falling back to chat: {e}")
    if _B() == "news":
        import news_desk
        telegram_bridge.send("news", news_desk.latest())
        return
    if _B() in ("research", "levels", "intel"):
        telegram_bridge.send(_B(), {"research": "Send: research TICKER (e.g. research MU or research 1155.KL) and I'll reply with the PDF.",
                                    "levels": "This bot sends your holdings alerts. Ask: hold or sell TICKER.",
                                    "intel": "This bot sends the daily Serenity + Voices/Prediction intel. Ask: serenity, voices, or intel now."}[_B()])
        return
    hist = _history.setdefault(chat_key, [])

    # Actions that can take a while get an immediate ack so it's clear the
    # bot heard you and isn't just ignoring the message — job_chat() itself
    # runs synchronously to completion either way.
    try:
        import chat_bot
        routed = chat_bot.route(text, hist) if chat_bot.chatbot_available() else {"action": "none"}
        action = routed.get("action", "none")
        if action in ("scan", "analyze", "backtest", "screen_market"):
            ack = routed.get("say") or "Got it — working on that now, give me a moment…"
            telegram_bridge.send(_B(), ack)
    except Exception as e:
        print(f"[telegram_listener] pre-route ack failed (non-fatal): {e}")

    jid = str(uuid.uuid4())
    with server.JOBS_LOCK:
        server.JOBS[jid] = {"state": "running", "status": "starting…", "pct": 5,
                            "stage": None, "result": None, "error": None}
    try:
        outcome = server.job_chat(jid, text, hist)
        reply = outcome.get("reply") or "No reply generated."
    except Exception as e:
        print(f"[telegram_listener] job_chat failed: {e}")
        reply = f"⚠️ That hit an error: {e}"

    telegram_bridge.send(_B(), reply)

    hist.append({"role": "user", "text": text})
    hist.append({"role": "bot", "text": reply})
    del hist[:-_HISTORY_MAX_TURNS * 2]


def _loop(bot: str):
    import telegram_bridge
    my_chat_id = telegram_bridge._cfg(bot)[1]
    print(f"[telegram_listener] {bot} bot listening")
    while True:
        try:
            updates = telegram_bridge.get_updates(bot, offset=_offsets.get(bot), timeout=25)
            for u in updates:
                _offsets[bot] = u["update_id"] + 1
                msg = u.get("message") or {}
                chat_id = str((msg.get("chat") or {}).get("id") or "")
                if my_chat_id and chat_id != my_chat_id:
                    continue  # ignore anyone who isn't you
                text = msg.get("text")
                if text:
                    threading.Thread(target=_safe_handle, args=(f"{bot}:{chat_id}", text, bot), daemon=True).start()
        except Exception as e:
            print(f"[telegram_listener] {bot} loop error: {e}")
            time.sleep(5)


def start():
    """One listener thread per distinct bot token: US terminal = top5, levels, intel, research; Malaysia terminal = bursa.
    A bot that isn't created yet shares the main bot's token, so it's skipped here and the main bot answers for it."""
    global _started
    if _started:
        return
    if os.environ.get("TELEGRAM_LISTENER", "1") == "0":
        return
    import telegram_bridge
    bots = ("bursa",) if os.environ.get("XANTHUM_MARKET") == "MY" else ("top5", "levels", "intel", "research", "news")
    seen = set()
    for b in bots:
        tok = telegram_bridge._cfg(b)[0]
        if os.environ.get("XANTHUM_MARKET") == "MY":
            tok = telegram_bridge._pair("bursa")[0]     # Malaysia listens ONLY on its own Bursa bot (never a shared one)
        if not tok or tok in seen:
            continue
        seen.add(tok)
        threading.Thread(target=_loop, args=(b,), daemon=True, name=f"tg-{b}").start()
        _started = True
