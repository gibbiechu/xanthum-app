"""
portfolio_manager.py — the actual "manager" read on your holdings: a real
BUY/SELL rating per position from price structure (trend vs 50/200-day,
RSI, distance to the nearest support/resistance level pulled straight off
the same chart data TradingView-style analysis uses elsewhere in XANTHUM —
see analysis.py's position_review()/rating_from_score()), PLUS an LLM read
across today's news for context and what to watch next.

Two different jobs, clearly separated:
  * Rating (STRONG BUY / BUY / HOLD / SELL / STRONG SELL) — rule-based, off
    real price structure and support/resistance, same engine the per-
    position "Full analysis" deep-dive already uses. No LLM involved, so
    it's free and can't hallucinate a level that isn't on the chart.
  * `overall`/`take`/`watch_for` — a genuine LLM read across all the news
    together (this is where "your NVDA and AMD both showed up in the same
    tariff headline, so this isn't two independent risks" comes from) —
    news color layered on top of the rating, not a replacement for it.

Both refresh once per real trading day (see _cache below) — support/
resistance levels don't meaningfully change minute to minute, and this
keeps LLM usage to a handful of calls/day on the free Gemini tier instead
of re-spending quota on every dashboard poll.

Fails soft throughout: a missing GEMINI_API_KEY only disables the news
`overall`/`watch_for` text — ratings still show, since they don't need an
LLM at all. Any single ticker's chart/rating fetch failing is skipped for
that ticker, never blocks the rest.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import chat_bot

ROOT = Path(__file__).parent
REFRESH_S = int(os.environ.get("PM_REFRESH_MIN", "60")) * 60
_cache: dict = {"ts": 0.0, "fp": None, "result": None}
_lock = threading.Lock()


def _j(name: str, d):
    try:
        return json.loads((ROOT / name).read_text())
    except Exception:
        return d


def _recent(rows, tk: str, days: int, key_ts: str, key_tk: str = "ticker") -> list[dict]:
    cut = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
    return [r for r in (rows or []) if str(r.get(key_tk, "")).upper() == tk and str(r.get(key_ts, ""))[:10] >= cut]


def evidence(tk: str, engine: dict | None = None) -> list[str]:
    """Every XANTHUM lane's latest word on one holding, as short plain lines (fail-soft, mostly cached files)."""
    tk = tk.upper()
    out: list[str] = []
    e = engine or {}
    if e.get("verdict"):
        out.append(f"Engine verdict {e['verdict']} (score {e.get('score')})"
                   + (f"; for: {', '.join(map(str, e.get('top_for', [])[:2]))}" if e.get("top_for") else "")
                   + (f"; against: {', '.join(map(str, e.get('top_against', [])[:2]))}" if e.get("top_against") else ""))
    try:   # 2026-10-13: Street view from broker/data feeds (analyst_view), not from the LLM
        import analyst_view
        al = analyst_view.line(tk, e.get("price"))
        if al:
            out.append(al)
        dis = analyst_view.disagreement(tk, e.get("verdict"), e.get("price"))
        if dis:
            out.append("⚖️ " + dis)
    except Exception:
        pass
    try:
        import sec_insider
        si = sec_insider.summary(tk, 90)
        if si and (si["buy_value"] or si["sell_value"]):
            unplanned = si["sell_value"] - si["planned_sell_value"]
            out.append(f"Insiders 90d: bought ${si['buy_value'] / 1e6:.2f}M ({len(si['buyers'])} people), "
                       f"sold ${si['sell_value'] / 1e6:.2f}M of which ${si['planned_sell_value'] / 1e6:.2f}M planned 10b5-1"
                       + (" — mostly planned (noise)" if unplanned < 0.25 * max(si["sell_value"], 1) else ""))
    except Exception:
        pass
    for ev in _recent(_j("alt_data_log.json", []), tk, 120, "date"):
        out.append(f"{ev.get('source')}: {ev.get('detail', '')[:160]} ({ev.get('date')})")
    for ev in _recent(_j("filings_8k_log.json", []), tk, 30, "ts"):
        out.append(f"8-K items {', '.join(ev.get('items', []))} ({str(ev.get('ts'))[:10]})")
    for ev in _recent(_j("policy_radar_log.json", []), tk, 7, "at"):
        out.append(f"Policy radar {ev.get('dir')}: {ev.get('event', '')[:120]} ({str(ev.get('at'))[:10]})")
    try:
        cat = (_j("catalysts_cache.json", {}).get(tk) or {}).get("data") or {}
        for x in (cat.get("upcoming") or [])[:2]:
            out.append(f"Coming up{' ' + str(x['date']) if x.get('date') else ''}: {str(x.get('event', ''))[:110]}")
        for x in (cat.get("recent") or [])[:2]:
            out.append(f"Just happened ({x.get('impact', '')}): {str(x.get('event', ''))[:110]}")
    except Exception:
        pass
    return out[:10]


def macro_context() -> list[str]:
    lines = []
    try:
        import macro_calendar
        for ev in macro_calendar.upcoming(7)[:8]:
            w = str(ev.get('when') or ev.get('local') or ev.get('date', ''))
            try:
                w = datetime.fromisoformat(w[:16]).strftime("%a %d %b %H:%M")
            except ValueError:
                pass
            lines.append(f"{w}: {ev.get('name') or ev.get('title') or ev.get('event', '')}")
    except Exception:
        pass
    try:
        import macroradar
        b = macroradar.backdrop()
        if b:
            lines.append("Backdrop: " + b.replace("\n", " ")[:300])
    except Exception:
        pass
    return lines

SYSTEM = """You are a careful, honest portfolio manager reviewing today's news for a retail
investor's real holdings. You are given real headlines (with source) and the investor's actual
positions (ticker, quantity, unrealized P&L). Your job: read across ALL of it together — not
headline by headline — and give a short, plain-English read.

Rules:
- This is a PREDICTION under uncertainty, not a fact. Never claim certainty. Use words like
  "could," "may," "worth watching" — not "will."
- If a headline is genuinely ambiguous or you don't have enough to say anything useful, say so
  plainly instead of forcing a confident-sounding guess. "Unclear from this headline alone" is a
  valid, preferred answer over a fabricated read.
- Connect the dots across holdings when relevant (e.g. two holdings hit by the same
  sector/macro headline is one risk, not two independent ones) — that's the whole point of you
  reading everything together instead of one rule matching one headline.
- Never suggest a specific trade, price target, or position size. You are read-only research,
  not an execution recommendation.
- You are also given, per holding, XANTHUM's own evidence: the engine verdict (9-lens hold/sell engine),
  SEC Form 4 insider buying/selling (planned 10b5-1 sales are mostly noise), government contracts,
  famous-fund 13F buys, 8-K filings, policy-radar mentions and scheduled company events — plus the macro
  calendar and macro backdrop. USE them: say when insiders are buying, when a big event or macro release
  is days away, when a fund just added, when the engine and the news disagree. Never invent any of it.
- Keep it tight: a 2-3 sentence overall take, then one short line per holding that actually has
  relevant news (skip holdings with nothing notable — don't force a line for every ticker).

Respond with ONLY this JSON shape, nothing else:
{"overall": "2-3 sentence synthesis across everything below",
 "holdings": [{"ticker": "AAPL", "take": "1-2 sentence read, or 'Unclear from available news.'"}],
 "watch_for": "one short sentence: the single most important thing to watch next"}
"""


def _fingerprint(pulse: dict, positions: list[dict]) -> str:
    """Cheap content hash so we only re-call the LLM when the underlying
    news/positions actually changed, not on every 90s poll."""
    slim = {
        "market": [h.get("title") for h in (pulse.get("market_news") or [])],
        "holdings": [{"t": h.get("ticker"), "n": [x.get("title") for x in h.get("news") or []]}
                     for h in (pulse.get("holdings") or [])],
        "pos": [(p.get("ticker"), p.get("qty"), round(p.get("pnl_pct", 0) or 0, 1)) for p in positions or []],
    }
    return hashlib.sha1(json.dumps(slim, sort_keys=True, default=str).encode()).hexdigest()


def _build_prompt(pulse: dict, positions: list[dict]) -> str:
    pos_lines = [f"- {p.get('ticker')}: {p.get('qty')} shares, "
                 f"{'unrealized P&L ' + str(p.get('pnl_pct')) + '%' if p.get('pnl_pct') is not None else 'P&L unknown'}"
                 for p in (positions or [])[:15]]
    news_lines = [f"- [{n.get('publisher','')}] {n.get('title')}" for n in (pulse.get("market_news") or [])[:8]]
    hold_news_lines = []
    for h in (pulse.get("holdings") or [])[:12]:
        for n in (h.get("news") or [])[:3]:
            hold_news_lines.append(f"- {h.get('ticker')}: [{n.get('publisher','')}] {n.get('title')}")
    earn_lines = [f"- {h.get('ticker')} {h.get('earnings', {}).get('when')} "
                  f"({h.get('earnings', {}).get('date')})"
                  for h in (pulse.get("holdings") or []) if h.get("earnings")]
    macro = pulse.get("macro_flag")
    ev_lines = []
    for tk, ev in (_EVID or {}).items():
        if ev:
            ev_lines.append(f"{tk}:")
            ev_lines += [f"  - {x}" for x in ev]
    mc = macro_context()

    parts = ["YOUR CURRENT POSITIONS:", *(pos_lines or ["(none held right now)"]),
              "", "MARKET-WIDE HEADLINES:", *(news_lines or ["(none available)"]),
              "", "HEADLINES SPECIFIC TO YOUR HOLDINGS:", *(hold_news_lines or ["(none available)"])]
    if earn_lines:
        parts += ["", "UPCOMING EARNINGS:", *earn_lines]
    if macro:
        parts += ["", f"MACRO FLAG: {macro}"]
    if ev_lines:
        parts += ["", "XANTHUM EVIDENCE PER HOLDING (engine, insiders, contracts, funds, filings, policy, events):", *ev_lines]
    if mc:
        parts += ["", "MACRO CALENDAR (next 7 days) + BACKDROP:", *mc]
    return "\n".join(parts)


_EVID: dict = {}


def _technical_ratings(positions: list[dict]) -> list[dict]:
    """Real STRONG BUY/BUY/HOLD/SELL/STRONG SELL rating per held position —
    rule-based off actual price structure (trend vs 50/200-day, RSI,
    distance to the nearest support/resistance level), same engine as the
    per-position 'Full analysis' deep-dive. No LLM, can't hallucinate a
    level that isn't really on the chart. One ticker failing (bad symbol,
    data source down) is skipped, never blocks the rest."""
    import analysis
    from atlas_bridge import get_stock_data
    out = []
    for p in positions or []:
        tk = p.get("ticker")
        if not tk:
            continue
        try:
            chart = get_stock_data(tk)
            review = analysis.position_review(p, chart=chart, ta=None, intel=None)
            out.append({
                "ticker": tk,
                "rating": review.get("rating"),
                "stance": review.get("stance"),
                "headline": review.get("headline"),
                "price": review.get("price"),
                "support": (review.get("levels") or {}).get("support") or [],
                "resistance": (review.get("levels") or {}).get("resistance") or [],
                # Real supporting evidence behind the rating (trend/RSI/level
                # structure/AI debate/sentiment) — the dashboard hides these
                # behind a click-to-expand arrow rather than always showing.
                "keep": review.get("keep") or [],
                "concern": review.get("concern") or [],
            })
        except Exception as e:
            print(f"[portfolio_manager] technical rating failed for {tk}: {e!r}")
            continue
    return out


def analyze(pulse: dict, positions: list[dict]) -> dict:
    """Fails soft — always returns a dict, never raises.

    Refreshes once per real trading day: ratings are computed from
    support/resistance levels that don't meaningfully change minute to
    minute, and re-running the LLM news read on every dashboard poll would
    burn free-tier Gemini quota for no real benefit. `today` in the cache
    key means the very first load after midnight (local server time)
    naturally recomputes everything fresh."""
    fp = _fingerprint(pulse, positions)
    if _cache["result"] and time.time() - _cache["ts"] < REFRESH_S and _cache["fp"] == fp:
        cached = dict(_cache["result"])
        cached["cached"] = True
        return cached
    if not _lock.acquire(blocking=False):          # another refresh is running — serve the last one
        return dict(_cache["result"] or {"available": True, "holdings": [], "note": "Refreshing…"}, cached=True)
    try:
        return _analyze(pulse, positions, fp)
    finally:
        _lock.release()


def _analyze(pulse: dict, positions: list[dict], fp: str) -> dict:
    ratings = _technical_ratings(positions)
    try:
        import holdings_review
        holdings_review.refresh_async_if_stale(2 * 3600)
        eng_all = holdings_review.get() or {}
    except Exception:
        eng_all = {}
    _EVID.clear()
    for r in ratings:
        eng = eng_all.get(str(r["ticker"]).upper()) or {}
        r["verdict"] = eng.get("verdict")
        r["engine_score"] = eng.get("score")
        r["evidence"] = evidence(r["ticker"], eng)
        _EVID[r["ticker"]] = r["evidence"]

    llm_available = chat_bot.gemini_available()
    overall = watch_for = None
    holdings_take = {}
    if not llm_available:
        print("[portfolio_manager] no GEMINI_API_KEY/GOOGLE_API_KEY — ratings still work, "
              "news synthesis (overall/watch_for) skipped")
    elif not (pulse.get("market_news") or pulse.get("holdings")):
        print(f"[portfolio_manager] no news/holdings in pulse — pulse keys: {list(pulse.keys())}, "
              f"{len(positions)} position(s) passed in — ratings still computed from price structure")
    else:
        try:
            # Was still Gemini-format ("parts"/"model") after the switch to
            # Qwen/Anthropic — both providers rejected it with HTTP 400, so
            # this news read silently never ran. Fixed 2026-09-28.
            contents = [
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": _build_prompt(pulse, positions)
                 + '\n\nRespond ONLY with JSON: {"overall": str, "holdings": [...], "watch_for": str}'},
            ]
            text = chat_bot._ask(contents)
            parsed = chat_bot._extract_json(text)
            if not parsed:
                print(f"[portfolio_manager] couldn't extract JSON from model response — "
                      f"raw text (first 500 chars): {text[:500]!r}")
            else:
                overall = parsed.get("overall")
                watch_for = parsed.get("watch_for")
                holdings_take = {h.get("ticker"): h.get("take") for h in (parsed.get("holdings") or [])
                                  if h.get("ticker")}
        except Exception as e:
            print(f"[portfolio_manager] LLM news read failed (ratings unaffected): {e!r}")

    # Merge: every rated holding gets its technical rating; news color
    # (`take`) is layered on top only for the tickers the LLM actually had
    # something to say about.
    for r in ratings:
        r["take"] = holdings_take.get(r["ticker"])

    # 2026-10-13: every price / target the AI wrote is checked against the data feeds (fact_guard)
    try:
        import fact_guard
        facts = fact_guard.with_targets(fact_guard.facts_from({"p": positions, "r": ratings}))
        for r in ratings:
            if r.get("take"):
                r["take"], bad = fact_guard.annotate(r["take"], facts)
                if bad:
                    r["fact_issues"] = bad
        if overall:
            overall, _ = fact_guard.annotate(overall, facts)
        if watch_for:
            watch_for, _ = fact_guard.annotate(watch_for, facts)
    except Exception as e:
        print(f"[portfolio_manager] fact check skipped: {e!r}")

    result = {
        "available": True,
        "overall": overall,
        "holdings": ratings,
        "watch_for": watch_for,
        "llm_available": llm_available,
        "cached": False,
        "time": time.strftime("%H:%M:%S"),
        "macro": macro_context(),
        "note": None if ratings else "No positions to rate right now.",
    }
    _cache.update(ts=time.time(), fp=fp, result=result)
    return result


def warm_loop() -> None:
    """Keep the Portfolio Manager read fresh in the background (every PM_REFRESH_MIN, default 60)."""
    def _run():
        time.sleep(240)
        while True:
            try:
                import market_pulse
                import moomoo_bridge
                pos = moomoo_bridge.get_positions() or []
                if pos:
                    _cache["ts"] = 0
                    analyze(market_pulse.build([p.get("ticker") for p in pos if p.get("ticker")]), pos)
            except Exception as e:
                print(f"[portfolio_manager] background refresh failed: {e!r}")
            time.sleep(REFRESH_S)
    threading.Thread(target=_run, daemon=True, name="pm-warm").start()
