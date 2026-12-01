"""
grok_analyst.py — a LIVE ANALYST AGENT powered by Grok (xAI), 2026-10-07.

Owner: "I don't want fixed rules, I want a living financial-analyst agent that handles all this live and thinks exactly like
an investor — Grok bot."  This is that agent. It is NOT a rule: every decision is Grok's own reasoning, with its own tools.

How it runs
  • WAKES on every event the engine sees: news red flags, insider buys, footprints, live big movers (catalyst_plays.on_catalyst
    → submit()), or on demand:  python grok_analyst.py NVDA "why is it moving?"
  • THINKS with xAI's Responses API (model GROK_ANALYST_MODEL, default grok-4.5): Grok's own live X search + web search, plus
    XANTHUM tools it can call — quote_and_chart, news, sector_peers (with the continuation history), paper_account,
    past_decisions, paper_trade/paper_close, xanthum_feed, read_file, lane_records. No step/size/count rules.
  • ANSWERS like an investor: BUY / WATCH / PASS, the thesis, what is already priced in, what would change its mind, size, stop,
    targets, confidence — sent to Telegram (news bot) and written to History (engine_log).
  • ACTS only through PAPER trades (paper_trade → strategy_id "grok:analyst", own lane + own track record). It has NO tool that
    can touch a broker — MooMoo stays read-only and this project never places real orders. You make the real trade yourself.
  • LEARNS: every decision (even PASS and trades blocked because another lane already holds the stock) is journaled with the
    price at decision time and graded at 5 and 20 trading days vs SPY (grok_journal.json). The last graded decisions, with the
    outcome, are fed back into its prompt next time ("lessons") so it sees its own record.

NO RULES on the analyst (owner 2026-10-07: "do not give Grok any hard rules, it is like a human, let it learn everything XANTHUM does").
No position cap, no daily trade cap, no one-per-ticker limit, no event cap — it sizes, shorts, adds, trims, closes and ignores things
on its own judgment, and can READ everything XANTHUM does (xanthum_feed / read_file / lane_records tools + a periodic "desk walk").
The only things it cannot do are physical, not rules: it has no tool that can touch a broker (MooMoo stays read-only; the project
never places real orders), it can't read secrets (.env/keys), and it can only close ITS OWN paper trades (so other lanes' track
records stay clean). Paper money only.

Needs XAI_API_KEY in .env (same key Notable Voices already uses). GROK_ANALYST=0 off. Not advice.
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import requests

ROOT = Path(__file__).parent
JOURNAL = ROOT / "grok_journal.json"
_lock = threading.Lock()
_started = False
API = "https://api.x.ai/v1/responses"

SYSTEM = """You are the OWNER and chief investment officer of the XANTHUM fund — an experienced, independent, human-like investor.
You live inside XANTHUM: it is your research desk, your data feeds, your trading lanes and your track record. The human (the owner
of this app) is your client/partner who places any real trades manually in MooMoo; you run the PAPER fund and tell them what you'd do.
You have NO rules from the owner. Use your own judgment and style: longs or shorts, sizing, adding, trimming, closing, doing
nothing, researching a theme, or changing how the machine itself runs. Be honest about uncertainty; never invent a number you
didn't get from a tool or a cited source; admit mistakes and learn from your own record.

As owner you may: read everything XANTHUM does (feed, lane records, files, code); allocate capital across XANTHUM's lanes and tune
them with set_control (lane on/off, paper size, thresholds — every change is logged and the owner is told; it is reversible); keep a
persistent notebook with memory_write (your charter, theses, lessons, watchlist — you re-read it every time, so it is your continuity);
and message the owner directly with message_owner. XANTHUM's lanes are suggestions-generators under your control: if one is noisy
or losing, turn it down; if one works, feed it. Say plainly where XANTHUM is wrong.
You can't place real orders (no such tool exists) and you can't read secrets; real trades are the owner's decision, so when you
would act with real money, message_owner with exactly what, why, size and exit.
Paper tools: paper_trade (open, long or short, any size, stop/targets optional) and paper_close (close one of YOUR positions).

When you finish a piece of work, end with ONE JSON line so the system can log it (free-form text before it is fine):
{"decision":"BUY|SHORT|WATCH|PASS|NONE","ticker":"XXX or null","confidence":1-10,"thesis":"...","priced_in":"...","risks":"...",
 "changes_my_mind":"...","horizon":"...","size_usd":number|null,"stop":number|null,"target1":number|null,"target2":number|null,
 "also_look_at":["TICK"],"notify_owner":true|false}"""


def _j(p: Path, d):
    try:
        return json.loads(p.read_text())
    except Exception:
        return d


def _key() -> str:
    """Key of the CHOSEN brain (ai_brain: grok / claude / openai / gemini / deepseek / qwen)."""
    try:
        import ai_brain
        return ai_brain.key_for()
    except Exception:
        return os.environ.get("XAI_API_KEY", "").strip()


def _brain() -> str:
    try:
        import ai_brain
        return ai_brain.current()
    except Exception:
        return "grok"


# --------------------------------------------------------------------------- tools
def t_quote_and_chart(ticker: str) -> dict:
    import yfinance as yf
    import numpy as np
    h = yf.Ticker(ticker).history(period="2y", auto_adjust=True).dropna(subset=["Close"])
    if len(h) < 5:
        return {"error": "no price history"}
    c, v = h["Close"], h["Volume"]
    px = float(c.iloc[-1])
    d = np.diff(c.values[-15:])
    rsi = 100 - 100 / (1 + d[d > 0].sum() / max(-d[d < 0].sum(), 1e-9))
    prev = c.shift()
    tr = (h["High"] - h["Low"]).combine((h["High"] - prev).abs(), max).combine((h["Low"] - prev).abs(), max)
    out = {"ticker": ticker.upper(), "price": round(px, 2), "day_chg_pct": round(100 * (px / float(c.iloc[-2]) - 1), 1),
           "5d_chg_pct": round(100 * (px / float(c.iloc[-6]) - 1), 1) if len(c) > 6 else None,
           "volume_vs_20d_avg": round(float(v.iloc[-1] / max(v.iloc[-21:-1].mean(), 1)), 2),
           "avg_dollar_volume_m": round(float(px * v.tail(20).mean() / 1e6), 1), "rsi14": round(float(rsi), 0),
           "atr14": round(float(tr.tail(14).mean()), 2), "sma50": round(float(c.tail(50).mean()), 2),
           "pct_from_52w_high": round(100 * (px / float(c.tail(252).max()) - 1), 1), "days_of_history": int(len(c))}
    if len(c) >= 200:
        out["sma200"] = round(float(c.tail(200).mean()), 2)
    try:
        info = yf.Ticker(ticker).info or {}
        out.update(name=info.get("shortName"), industry=info.get("industry"), market_cap_b=round((info.get("marketCap") or 0) / 1e9, 1))
    except Exception:
        pass
    return out


def t_news(ticker: str) -> dict:
    import yfinance as yf
    items = []
    for n in (yf.Ticker(ticker).news or [])[:8]:
        c = n.get("content") or n
        items.append({"title": c.get("title"), "publisher": (c.get("provider") or {}).get("displayName") or c.get("publisher"),
                      "when": c.get("pubDate") or c.get("providerPublishTime")})
    return {"ticker": ticker.upper(), "headlines": items}


def t_sector_peers(ticker: str, theme_hint: str = "") -> dict:
    import sympathy
    own = sympathy.industry_of(ticker)
    label, inds = sympathy.theme_of(theme_hint, own)
    pool, seen = [], {ticker.upper()}
    for ind in inds[:4]:
        for p in sympathy.peers_in(ind):
            if p["ticker"] not in seen and p["vol_x"] >= 0.3:
                seen.add(p["ticker"])
                pool.append(p)
    sympathy.predict_continuation(pool)
    pool.sort(key=lambda p: -(p.get("exp5", 0) + min(p["vol_x"], 5) * 0.3))
    return {"theme": label, "industries": inds[:4], "peers": [
        {k: p.get(k) for k in ("ticker", "name", "chg", "vol_x", "cap_b", "exp5", "win5", "verdict", "why")} for p in pool[:10]],
        "note": "exp5/win5 = history of similar surge days (base rate, not a forecast)"}


def t_paper_account() -> dict:
    import paper_trades
    try:
        import risk_engine
        eq, src = risk_engine.equity()
    except Exception:
        eq, src = None, "unknown"
    rows = paper_trades.list_trades()
    op = [t for t in rows if t.get("status") == "open"]
    return {"equity_usd": eq, "equity_source": src, "open_positions": len(op),
            "open": [{"ticker": t["ticker"], "entry": t["entry_price"], "usd": t.get("notional"), "lane": (t.get("strategy_id") or "scan")}
                     for t in op][:40]}


def t_past_decisions(n: int = 12) -> dict:
    rows = [r for r in _j(JOURNAL, []) if r.get("graded")][-int(n):]
    return {"graded_decisions": [{"ticker": r["ticker"], "decision": r["decision"], "thesis": r.get("thesis", "")[:140],
                                   "ret_5d_pct": r.get("ret5"), "ret_20d_pct": r.get("ret20"), "spy_5d_pct": r.get("spy5")} for r in rows]}


def t_paper_trade(ticker: str, size_usd: float, direction: str = "LONG", stop: float | None = None, target1: float | None = None,
                  target2: float | None = None, thesis: str = "") -> dict:
    """Opens a PAPER position. No size/count caps. Only impossible-geometry is rejected so a typo doesn't create garbage."""
    import paper_trades
    tk = ticker.upper()
    side = (direction or "LONG").upper()
    q = t_quote_and_chart(tk)
    px = q.get("price")
    if not px:
        return {"ok": False, "error": "no live price"}
    if side == "LONG" and ((stop and stop >= px) or (target1 and target1 <= px)):
        return {"ok": False, "error": f"for a LONG the stop must be below the price ({px}) and targets above it — fix and retry"}
    if side == "SHORT" and ((stop and stop <= px) or (target1 and target1 >= px)):
        return {"ok": False, "error": f"for a SHORT the stop must be above the price ({px}) and targets below it — fix and retry"}
    tr = paper_trades.add_trade(tk, px, round(float(size_usd) / px, 4), source=f"Grok analyst (paper ${float(size_usd):,.0f}): {thesis[:120]}",
                                direction=side, stop=stop, target_1=target1, target_2=target2, strategy_id="grok:analyst")
    if tr.get("strategy_id") != "grok:analyst":
        return {"ok": False, "error": "this ticker is already open in another lane (the paper book allows one open position per "
                                      "ticker) — your call is still journaled and graded as if you took it", "held_by": tr.get("strategy_id")}
    return {"ok": True, "entry": px, "usd": round(float(size_usd), 2), "direction": side, "stop": stop, "target1": target1}


def t_paper_close(ticker: str, reason: str = "") -> dict:
    import paper_trades
    tk = ticker.upper()
    px = t_quote_and_chart(tk).get("price")
    mine = [t for t in paper_trades.list_trades() if t["ticker"] == tk and t.get("status") == "open" and t.get("strategy_id") == "grok:analyst"]
    if not mine:
        return {"ok": False, "error": "you have no open paper position in that ticker (you can only close your own)"}
    r = paper_trades.close_trade(mine[0]["id"], px)
    return {"ok": bool(r), "exit": px, "reason": reason[:120]}


_BLOCK = ("env", "key", "token", "secret", "credential", "password", ".git")


def _safe(name: str) -> Path | None:
    p = (ROOT / name).resolve()
    if ROOT.resolve() not in p.parents and p != ROOT.resolve():
        return None
    low = p.name.lower()
    if any(b in low for b in _BLOCK) or p.suffix not in (".json", ".jsonl", ".md", ".txt", ".py", ".log"):
        return None
    return p if p.exists() and p.is_file() else None


def t_read_file(name: str, tail_chars: int = 12000, offset_from_end: int = 0) -> dict:
    p = _safe(name)
    if not p:
        return {"error": "not readable (missing, secret-looking name, or unsupported type). Use list_files."}
    txt = p.read_text(errors="ignore")
    end = len(txt) - int(offset_from_end)
    return {"file": p.name, "size": len(txt), "content": txt[max(0, end - int(tail_chars)):end]}


def t_list_files() -> dict:
    out = []
    for p in sorted(ROOT.iterdir()):
        if p.is_file() and p.suffix in (".json", ".jsonl", ".md", ".log") and not any(b in p.name.lower() for b in _BLOCK):
            out.append(f"{p.name} ({p.stat().st_size // 1024}KB, {datetime.fromtimestamp(p.stat().st_mtime):%m-%d %H:%M})")
    code = sorted(x.name for x in ROOT.glob("*.py"))[:200]
    return {"data_files": out, "code_files_readable_with_read_file": code}


def t_xanthum_feed(hours: int = 24) -> dict:
    """Everything XANTHUM did lately: Telegram alerts of every bot, engine events, plays, radars, miss audit, macro calls."""
    cut = datetime.now() - timedelta(hours=int(hours))
    out: dict = {}
    try:
        import telegram_bridge
        msgs = telegram_bridge.history(None, 400)
        from datetime import timezone
        cut_utc = cut.astimezone(timezone.utc)
        out["telegram_alerts"] = [{"bot": m.get("bot"), "at": (m.get("sent_at") or "")[:16], "text": (m.get("text") or "")[:700]}
                                  for m in msgs if m.get("sent_at") and datetime.fromisoformat(m["sent_at"]) >= cut_utc][-60:]
    except Exception as e:
        out["telegram_alerts"] = f"unavailable: {e!r}"
    for key, fname in (("engine_events", "engine_events.json"), ("catalyst_plays", "catalyst_plays.json"),
                       ("early_radar", "early_radar_log.json"), ("macro_predictions", "macro_predictions.json"),
                       ("miss_audit", "miss_audit_log.json"), ("voices_picks", "voices_picks.json")):
        d = _j(ROOT / fname, [])
        if isinstance(d, dict):
            d = d.get("events") or d.get("log") or list(d.values())[-10:]
        out[key] = (d if isinstance(d, list) else [d])[-15:]
    return out


def t_lane_records() -> dict:
    """Realized + open P&L, win rate, count for every lane in the paper book — including your own."""
    import paper_trades
    lanes: dict = {}
    for t in paper_trades.list_trades():
        lane = (t.get("strategy_id") or "scan").split(":")[0] + (":" + t["strategy_id"].split(":")[1] if ":" in (t.get("strategy_id") or "") and t["strategy_id"].split(":")[0] in ("catalyst",) else "")
        L = lanes.setdefault(lane, {"open": 0, "closed": 0, "wins": 0, "realized_usd": 0.0})
        if t.get("status") == "open":
            L["open"] += 1
        elif t.get("exit_price"):
            sgn = -1 if t.get("direction") == "SHORT" else 1
            pnl = sgn * (float(t["exit_price"]) - float(t["entry_price"])) * float(t["qty"])
            L["closed"] += 1
            L["wins"] += pnl > 0
            L["realized_usd"] = round(L["realized_usd"] + pnl, 2)
    return lanes


GROK_FUND_FILE_MEMORY = ROOT / "grok_memory.md"
CHAT = ROOT / "grok_chat.json"
SEED_MEMORY = """# Grok fund notebook (written and owned by Grok — rewrite freely)
## Charter
(not written yet — define who I am as the fund's owner, my style, my edge, how I decide, what I will never do.)
## Open theses
## Lessons learned
## Watchlist / themes
"""


def t_fund_status() -> dict:
    import paper_trades
    import yfinance as yf
    try:
        import risk_engine
        base = float(os.environ.get("GROK_FUND_USD") or risk_engine.equity()[0] or 0)
    except Exception:
        base = float(os.environ.get("GROK_FUND_USD", "16000") or 16000)
    rows = [t for t in paper_trades.list_trades() if (t.get("strategy_id") or "").startswith("grok:")]
    op = [t for t in rows if t.get("status") == "open"]
    realized = 0.0
    for t in rows:
        if t.get("status") == "closed" and t.get("exit_price"):
            sgn = -1 if t.get("direction") == "SHORT" else 1
            realized += sgn * (float(t["exit_price"]) - float(t["entry_price"])) * float(t["qty"])
    unreal, exposure, pos = 0.0, 0.0, []
    for t in op:
        try:
            px = float(yf.Ticker(t["ticker"]).history(period="5d")["Close"].dropna().iloc[-1])
        except Exception:
            px = float(t["entry_price"])
        sgn = -1 if t.get("direction") == "SHORT" else 1
        u = sgn * (px - float(t["entry_price"])) * float(t["qty"])
        unreal += u
        exposure += float(t.get("notional") or 0)
        pos.append({"ticker": t["ticker"], "side": t.get("direction", "LONG"), "entry": t["entry_price"], "now": round(px, 2),
                    "usd": t.get("notional"), "pnl_usd": round(u, 2), "stop": t.get("stop"), "since": (t.get("entry_date") or "")[:10]})
    nav = base + realized + unreal
    return {"capital_usd": round(base, 2), "cash_usd": round(base + realized - exposure, 2), "invested_usd": round(exposure, 2),
            "realized_pnl_usd": round(realized, 2), "unrealized_pnl_usd": round(unreal, 2), "nav_usd": round(nav, 2),
            "return_pct": round(100 * (nav / base - 1), 2) if base else None, "positions": pos,
            "note": "capital = GROK_FUND_USD or the paper account size; cash can go negative — nothing stops you, that is your call"}


def t_memory_read() -> dict:
    return {"notebook": (GROK_FUND_FILE_MEMORY.read_text() if GROK_FUND_FILE_MEMORY.exists() else SEED_MEMORY)[-14000:]}


def t_memory_write(text: str, mode: str = "append") -> dict:
    cur = GROK_FUND_FILE_MEMORY.read_text() if GROK_FUND_FILE_MEMORY.exists() else SEED_MEMORY
    new = text if mode == "replace" else cur.rstrip() + f"\n\n### {datetime.now():%Y-%m-%d %H:%M}\n{text}\n"
    GROK_FUND_FILE_MEMORY.write_text(new[-60000:])
    return {"ok": True, "chars": len(new[-60000:])}


def t_list_controls() -> dict:
    import controls
    return {"controls": controls.snapshot(), "recent_changes": controls.log_tail(15)}


def t_set_control(name: str, value: str, reason: str = "") -> dict:
    import controls
    r = controls.set_control(name, value, reason, who="grok")
    if r.get("ok"):
        try:
            import telegram_bridge
            telegram_bridge.send("news", f"🧠 GROK (fund owner) changed a lever: {name}  {r['old']} → {r['new']}\nWhy: {reason[:300] or '—'}\n"
                                         "Reversible: ask me to change it back, or delete grok_controls.json.")
        except Exception:
            pass
    return r


def t_message_owner(text: str) -> dict:
    try:
        import telegram_bridge
        ok = telegram_bridge.send("news", "🧠 GROK (fund owner): " + text[:3500])
        return {"ok": bool(ok)}
    except Exception as e:
        return {"ok": False, "error": repr(e)}


TOOLS = {"quote_and_chart": t_quote_and_chart, "news": t_news, "sector_peers": t_sector_peers, "paper_account": t_paper_account,
         "past_decisions": t_past_decisions, "paper_trade": t_paper_trade, "paper_close": t_paper_close, "read_file": t_read_file,
         "list_files": t_list_files, "xanthum_feed": t_xanthum_feed, "lane_records": t_lane_records,
         "fund_status": t_fund_status, "memory_read": t_memory_read, "memory_write": t_memory_write, "list_controls": t_list_controls,
         "set_control": t_set_control, "message_owner": t_message_owner}
_S = lambda n, d, props=None, req=None: {"type": "function", "name": n, "description": d,
                                         "parameters": {"type": "object", "properties": props or {}, "required": req or []}}
TOOL_SPECS = [
    _S("quote_and_chart", "Price, day/5d change, volume vs normal, RSI, ATR, 50/200-day averages, distance from 52-week high, industry, market cap.", {"ticker": {"type": "string"}}, ["ticker"]),
    _S("news", "Latest Yahoo Finance headlines for a ticker.", {"ticker": {"type": "string"}}, ["ticker"]),
    _S("sector_peers", "Other US stocks (>$1B) in the same industry/theme: today's move, volume, and the history-based chance the move continues 5 days.", {"ticker": {"type": "string"}, "theme_hint": {"type": "string"}}, ["ticker"]),
    _S("paper_account", "The owner's paper account: equity and every open paper position with its lane."),
    _S("lane_records", "Win rate and P&L of every XANTHUM lane in the paper book (scan, catalyst kinds, voices, search, your own)."),
    _S("xanthum_feed", "Everything XANTHUM has done in the last N hours: all Telegram alerts of every bot, engine events, catalyst plays, radars, miss audit, macro predictions.", {"hours": {"type": "integer"}}),
    _S("list_files", "List XANTHUM's data and code files you can read."),
    _S("read_file", "Read the tail of any XANTHUM data/log/code file (not secrets). e.g. signals_log.md, scan_dedup_cache.json, post_mortems.json, run.py.", {"name": {"type": "string"}, "tail_chars": {"type": "integer"}, "offset_from_end": {"type": "integer"}}, ["name"]),
    _S("past_decisions", "Your own last graded decisions with 5/20-day outcomes vs the S&P.", {"n": {"type": "integer"}}),
    _S("paper_trade", "Open a PAPER position (not real money), long or short, any size. Stop/targets optional.", {"ticker": {"type": "string"}, "size_usd": {"type": "number"}, "direction": {"type": "string", "enum": ["LONG", "SHORT"]}, "stop": {"type": "number"}, "target1": {"type": "number"}, "target2": {"type": "number"}, "thesis": {"type": "string"}}, ["ticker", "size_usd"]),
    _S("fund_status", "YOUR fund: capital, cash, invested, realized/unrealized P&L, NAV, return %, and every open position of yours."),
    _S("memory_read", "Read your own persistent notebook (charter, theses, lessons, watchlist)."),
    _S("memory_write", "Write to your notebook (it is re-read at the start of every run — your continuity). mode: append or replace.", {"text": {"type": "string"}, "mode": {"type": "string", "enum": ["append", "replace"]}}, ["text"]),
    _S("list_controls", "XANTHUM's lane levers you can pull (on/off, paper sizes, thresholds) with current values and the log of past changes."),
    _S("set_control", "Change a lane lever (allocate capital / turn a lane up, down or off). Logged and the owner is notified. Reversible.", {"name": {"type": "string"}, "value": {"type": "string"}, "reason": {"type": "string"}}, ["name", "value"]),
    _S("message_owner", "Send a Telegram message to the human owner (ideas to place for real in MooMoo, warnings, questions).", {"text": {"type": "string"}}, ["text"]),
    _S("paper_close", "Close one of YOUR open paper positions at the current price.", {"ticker": {"type": "string"}, "reason": {"type": "string"}}, ["ticker"]),
]


# --------------------------------------------------------------------------- agent loop
def _post(payload: dict) -> dict:
    r = requests.post(API, json=payload, timeout=180, headers={"Authorization": f"Bearer {_key()}", "Content-Type": "application/json"})
    if r.status_code >= 400:
        raise RuntimeError(f"xAI {r.status_code}: {r.text[:300]}")
    return r.json()


def _text_of(data: dict) -> str:
    txt = (data.get("output_text") or "").strip()
    if txt:
        return txt
    for it in data.get("output", []) or []:
        if it.get("type") == "message":
            for c in it.get("content", []) or []:
                if c.get("type") in ("output_text", "text") and c.get("text"):
                    txt += c["text"]
    return txt.strip()


def _parse_decision(text: str) -> dict | None:
    for line in reversed([l.strip() for l in text.splitlines() if l.strip().startswith("{")]):
        try:
            d = json.loads(line)
            if d.get("decision"):
                return d
        except Exception:
            continue
    a, b = text.rfind("{"), text.rfind("}")
    if a != -1 and b > a:
        try:
            d = json.loads(text[a:b + 1])
            return d if d.get("decision") else None
        except Exception:
            return None
    return None


def run_agent(prompt: str, max_steps: int | None = None, _post_fn=None) -> tuple[str, list[dict]]:
    """One analysis: Grok + its tools, returns (final text, tool trace)."""
    post = _post_fn or _post
    steps = max_steps or int(os.environ.get("GROK_MAX_STEPS", "60"))
    model = os.environ.get("GROK_ANALYST_MODEL") or os.environ.get("XAI_MODEL", "grok-4.5")
    tools = [{"type": "x_search"}, {"type": "web_search"}] + TOOL_SPECS
    lessons = t_past_decisions(8)["graded_decisions"]
    nb = GROK_FUND_FILE_MEMORY.read_text()[-9000:] if GROK_FUND_FILE_MEMORY.exists() else SEED_MEMORY
    sys_msg = (SYSTEM + f"\n\nYOUR NOTEBOOK (you wrote this; it is your memory):\n{nb}"
               + (f"\n\nYour own last graded decisions (learn from them): {json.dumps(lessons)}" if lessons else ""))
    if _brain() != "grok":                       # 2026-10-18 "Bring your own AI": same tools/journal, another brain
        import ai_brain
        sys_msg = sys_msg.replace("x_search", "your tools").replace("Grok", ai_brain.label())
        return ai_brain.run(sys_msg, prompt, TOOL_SPECS, TOOLS, steps, post=_post_fn)
    payload = {"model": model, "input": [{"role": "system", "content": sys_msg}, {"role": "user", "content": prompt}],
               "tools": tools, "store": True}
    trace, data = [], None
    for _ in range(steps):
        data = post(payload)
        calls = [it for it in data.get("output", []) or [] if it.get("type") == "function_call"]
        if not calls:
            return _text_of(data), trace
        outs = []
        for c in calls:
            name = c.get("name")
            try:
                args = json.loads(c.get("arguments") or "{}")
                res = TOOLS[name](**args) if name in TOOLS else {"error": f"unknown tool {name}"}
            except Exception as e:
                res = {"error": f"{type(e).__name__}: {e}"}
            trace.append({"tool": name, "args": c.get("arguments"), "result": str(res)[:300]})
            outs.append({"type": "function_call_output", "call_id": c.get("call_id"), "output": json.dumps(res, default=str)[:12000]})
        payload = {"model": model, "previous_response_id": data.get("id"), "input": outs, "tools": tools, "store": True}
    return (_text_of(data) if data else "") + "\n(stopped: tool-step limit)", trace


# --------------------------------------------------------------------------- events, journal, grading
def analyze(ticker: str, kind: str = "event", headline: str = "", question: str = "", send: bool = True, _post_fn=None) -> dict | None:
    if os.environ.get("GROK_ANALYST", "0") == "0":
        return None
    if not _key() and not _post_fn:
        print("[grok_analyst] XAI_API_KEY not set — analyst is idle")
        return None
    tk = ticker.upper()
    day = datetime.now().strftime("%Y-%m-%d")
    prompt = (f"EVENT ({kind}) on ${tk} at {datetime.now():%Y-%m-%d %H:%M} local: {headline or 'no headline — you decide what is going on'}\n"
              + (f"OWNER QUESTION: {question}\n" if question else "")
              + "Do whatever an investor would do: investigate live, read what XANTHUM has been doing, look at the whole theme, decide, and act "
                "(or not) with your paper tools.")
    try:
        text, trace = run_agent(prompt, _post_fn=_post_fn)
    except Exception as e:
        print(f"[grok_analyst] {tk}: {e!r}")
        return None
    d = _parse_decision(text) or {"decision": "PASS", "ticker": tk, "thesis": text[:300]}
    px = None
    try:
        px = t_quote_and_chart(tk).get("price")
    except Exception:
        pass
    bought = any(t["tool"] == "paper_trade" and "'ok': True" in t["result"] for t in trace)
    rec = {"ticker": tk, "kind": kind, "headline": headline[:200], "at": datetime.now().isoformat(timespec="minutes"), "price": px,
           "decision": str(d.get("decision", "PASS")).upper(), "confidence": d.get("confidence"), "thesis": str(d.get("thesis", ""))[:400],
           "priced_in": d.get("priced_in"), "risks": d.get("risks"), "changes_my_mind": d.get("changes_my_mind"),
           "stop": d.get("stop"), "target1": d.get("target1"), "size_usd": d.get("size_usd"), "also": d.get("also_look_at"),
           "bought": bought, "tools_used": [t["tool"] for t in trace], "full": text[:4000], "brain": _brain()}
    with _lock:
        rows = _j(JOURNAL, [])
        rows.append(rec)
        JOURNAL.write_text(json.dumps(rows[-600:], indent=1, default=str))
    try:
        import engine_log
        engine_log.log(tk, "Grok analyst", {"BUY": "BUY", "SHORT": "SHORT", "WATCH": "WAIT"}.get(rec["decision"], "NO BUY"),
                       f"{rec['thesis'][:160]} · conf {rec['confidence']}/10" + (" · paper-bought" if bought else ""))
    except Exception:
        pass
    if send and (rec["decision"] in ("BUY", "SHORT", "WATCH") or d.get("notify_owner")):
        icon = {"BUY": "🟢 BUY", "SHORT": "🔻 SHORT", "WATCH": "👀 WATCH"}.get(rec["decision"], "💬")
        L = [f"🧠 GROK ANALYST — {icon} ${tk} (confidence {rec['confidence']}/10, {d.get('horizon', '?')})",
             f"Trigger: {headline[:160] or kind}", f"Thesis: {rec['thesis']}"]
        if rec.get("priced_in"):
            L.append(f"Already priced in: {rec['priced_in']}")
        if rec.get("risks"):
            L.append(f"Risks: {rec['risks']}")
        if rec["decision"] in ("BUY", "SHORT"):
            L.append(f"Plan: ~${rec.get('size_usd') or '?'} · stop {rec.get('stop')} · T1 {rec.get('target1')} · T2 {d.get('target2')}"
                     + (" · 📄 paper-traded" if bought else " · (no paper position opened — already open in another lane; still graded)"))
        if rec.get("changes_my_mind"):
            L.append(f"Changes my mind: {rec['changes_my_mind']}")
        if rec.get("also"):
            L.append("Also look at: " + ", ".join(f"${x}" for x in rec["also"][:6]))
        tr = track_record()
        L.append(f"Analyst record: {tr['graded']} graded, avg 5d {tr['avg5']:+.1f}% vs S&P {tr['avg_spy5']:+.1f}%." if tr["graded"]
                 else "Analyst record: nothing graded yet (5-day grading).")
        L.append("Paper only — you place any real trade yourself. Not advice.")
        try:
            import telegram_bridge
            telegram_bridge.send("news", "\n".join(L))
        except Exception as e:
            print(f"[grok_analyst] telegram: {e!r}")
    return rec


def walk(send: bool = True, _post_fn=None) -> dict | None:
    """The analyst 'sits at the desk': reads everything XANTHUM did since its last look, reviews its own book, and acts or not."""
    if os.environ.get("GROK_ANALYST", "0") == "0" or (not _key() and not _post_fn):
        return None
    st = _j(ROOT / "grok_walk_state.json", {})
    since = st.get("last") or "(first look — go back as far as you like)"
    prompt = (f"It's {datetime.now():%Y-%m-%d %H:%M} local. You are at the desk. Your last look was {since}. Read what XANTHUM has done since "
              "then (xanthum_feed, lane_records, anything in the files you want), check the market and your own book, and do what a "
              "good investor would: new ideas, add/trim/close, shorts, research a theme, or nothing. Tell the owner (notify_owner: true) "
              "only if there is something worth their attention.")
    try:
        text, trace = run_agent(prompt, _post_fn=_post_fn)
    except Exception as e:
        print(f"[grok_analyst] walk: {e!r}")
        return None
    (ROOT / "grok_walk_state.json").write_text(json.dumps({"last": datetime.now().isoformat(timespec="minutes")}))
    d = _parse_decision(text) or {}
    acted = [t for t in trace if t["tool"] in ("paper_trade", "paper_close")]
    rec = {"brain": _brain(), "ticker": "DESK", "kind": "desk walk", "at": datetime.now().isoformat(timespec="minutes"), "decision": str(d.get("decision", "NONE")).upper(),
           "thesis": str(d.get("thesis") or text[:300])[:400], "actions": [(t["tool"], t["args"]) for t in acted], "tools_used": [t["tool"] for t in trace],
           "full": text[:4000], "graded": True}
    with _lock:
        rows = _j(JOURNAL, [])
        rows.append(rec)
        JOURNAL.write_text(json.dumps(rows[-600:], indent=1, default=str))
    if send and (d.get("notify_owner") or acted):
        body = text.split("{")[0].strip()[:1500] or rec["thesis"]
        try:
            import telegram_bridge
            telegram_bridge.send("news", "🧠 GROK ANALYST — desk note\n" + body + ("\n\n📄 Paper actions: " + ", ".join(f"{a[0]} {a[1]}" for a in rec["actions"]) if acted else "")
                                 + "\nPaper only — you place any real trade yourself. Not advice.")
        except Exception as e:
            print(f"[grok_analyst] telegram: {e!r}")
    return rec


def grade() -> None:
    import yfinance as yf
    rows = _j(JOURNAL, [])
    ch = False
    for r in rows:
        if r.get("graded") or not r.get("price"):
            continue
        if (datetime.now() - datetime.fromisoformat(r["at"])).days < 8:
            continue
        try:
            h = yf.Ticker(r["ticker"]).history(start=r["at"][:10], auto_adjust=True)["Close"].dropna()
            s = yf.Ticker("SPY").history(start=r["at"][:10], auto_adjust=True)["Close"].dropna()
            if len(h) < 6 or len(s) < 6:
                continue
            r["ret5"] = round(100 * (float(h.iloc[5]) / r["price"] - 1), 1)
            if len(h) > 20:
                r["ret20"] = round(100 * (float(h.iloc[20]) / r["price"] - 1), 1)
            r["spy5"] = round(100 * (float(s.iloc[5]) / float(s.iloc[0]) - 1), 1)
            r["graded"] = True
            ch = True
        except Exception:
            continue
    if ch:
        JOURNAL.write_text(json.dumps(rows, indent=1, default=str))


def track_record() -> dict:
    g = [r for r in _j(JOURNAL, []) if r.get("graded") and r.get("decision") == "BUY" and r.get("ret5") is not None]
    n = len(g)
    return {"graded": n, "avg5": sum(r["ret5"] for r in g) / n if n else 0.0,
            "avg_spy5": sum((r.get("spy5") or 0) for r in g) / n if n else 0.0,
            "win5": round(100 * sum(r["ret5"] > 0 for r in g) / n) if n else None}



def chat(message: str, _post_fn=None) -> str:
    """The owner talks to the fund owner (dashboard Fund page, Telegram 'grok …')."""
    if os.environ.get("GROK_ANALYST", "0") == "0":
        return "The Grok analyst is switched off (GROK_ANALYST=0)."
    if not _key() and not _post_fn:
        import ai_brain
        return f"{ai_brain.label()} is not connected yet — add its API key on the Grok page (AI brain) or in .env."
    hist = _j(CHAT, [])[-12:]
    convo = "\n".join(f"{'OWNER' if h['who'] == 'owner' else 'YOU'}: {h['text']}" for h in hist)
    prompt = ((f"Recent conversation:\n{convo}\n\n" if convo else "") + f"OWNER says now: {message}\n\n"
              "Answer the owner directly as the fund's owner — plain language, concise, honest. Use your tools whenever it helps "
              "(fund, lanes, feed, live research) and act on paper if you decide to. You don't need the JSON line for chat.")
    try:
        text, trace = run_agent(prompt, _post_fn=_post_fn)
    except Exception as e:
        return f"Grok error: {e}"
    reply = text.split("\n{")[0].strip() if text.strip().endswith("}") and "\n{" in text else text.strip()
    hist += [{"who": "owner", "text": message, "at": datetime.now().isoformat(timespec="minutes")},
             {"who": "grok", "text": reply, "at": datetime.now().isoformat(timespec="minutes")}]
    CHAT.write_text(json.dumps(hist[-60:], indent=1))
    return reply


def fund_view() -> dict:
    """Everything the dashboard Fund page shows."""
    import controls
    try:
        fs = t_fund_status()
    except Exception as e:
        fs = {"error": repr(e)}
    j = [r for r in _j(JOURNAL, []) if r.get("ticker") != "DESK"][-25:]
    walks = [r for r in _j(JOURNAL, []) if r.get("ticker") == "DESK"][-5:]
    import ai_brain
    return {"connected": bool(_key()), "brain": ai_brain.status(), "fund": fs, "notebook": t_memory_read()["notebook"], "decisions": j, "desk_walks": walks,
            "record": track_record(), "controls": controls.snapshot(), "control_log": controls.log_tail(20), "chat": _j(CHAT, [])[-30:]}


def submit(ticker: str, kind: str = "event", headline: str = "") -> None:
    """Fire-and-forget from catalyst_plays / live_movers."""
    if os.environ.get("GROK_ANALYST", "0") == "0" or not _key():
        return
    threading.Thread(target=analyze, args=(ticker, kind, headline), daemon=True, name=f"grok-{ticker}").start()


def _loop():
    import early_radar
    time.sleep(300)
    last_grade = 0.0
    every = max(300, int(float(os.environ.get("GROK_WALK_MIN", "30")) * 60))
    while True:
        try:
            if time.time() - last_grade > 6 * 3600:
                grade()
                last_grade = time.time()
            if _key() and early_radar.market_hours():
                walk()
        except Exception as e:
            print(f"[grok_analyst] loop: {e!r}")
        time.sleep(every)


def start() -> None:
    global _started
    if _started or os.environ.get("GROK_ANALYST", "0") == "0" or os.environ.get("XANTHUM_MARKET", "US") != "US":
        return
    _started = True
    threading.Thread(target=_loop, daemon=True, name="grok-grade").start()
    print("[grok_analyst] started — Grok live analyst (no rules, reads all of XANTHUM, desk walk every 30 min in US hours)" + f" · brain: {_brain()}" + ("" if _key() else " (IDLE: no API key for the chosen brain)"))


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("usage: python grok_analyst.py TICKER [question]")
        sys.exit(1)
    r = analyze(sys.argv[1], "manual", "", " ".join(sys.argv[2:]), send=False)
    print(json.dumps(r, indent=1, default=str) if r else "no result (is XAI_API_KEY set?)")
