#!/usr/bin/env python3
"""
Deep Dive — a single-ticker equity research synthesis, added 2026-09-16
after being asked for a "deep dive equity research bot." This is NOT a new
data source: every real number in the report below already exists
elsewhere in XANTHUM (the 4-analyst bull/bear debate, insider/institutional
flow, options flow, valuation + analyst consensus, the technicals gauge,
cross-listing divergence). What's new is combining all of it into one
long-form written report instead of five separate panels — the same "give
me everything you know about this ticker" ask Moomoo AI's chat answered in
one shot.

One real LLM call (the synthesis/writing pass), on top of whatever the
underlying debate already costs — this deliberately reuses the SAME
debate_cache-checked debate a same-day Research/scan run already paid for
rather than re-running TradingAgents a second time (see server.py's
job_deep_dive, which builds on job_analyze's exact card-building flow).
"""
from __future__ import annotations

import json

import ask_xanthum

# Rewritten 2026-09-25 after direct feedback that the report "has no buy
# call signal, it's just there but no conclusion". The old prompt's first
# section allowed "favor long / favor short / neutral / avoid" — mushy
# enough that it routinely landed on "neutral" with no action attached. The
# report now OPENS with a fixed, machine-readable header block (parsed by
# webui.py into a big verdict banner) that forces a decision: BUY or NO BUY,
# where to buy, where it's wrong, and — asked for explicitly — how much
# further it could fall. NO BUY is still allowed (a forced BUY on a bad
# setup is how the conviction<=5 bucket lost money), but it must say
# exactly what would flip it to BUY, so it's never a dead end.
SYSTEM_PROMPT = (
    "You are XANTHUM's Deep Dive analyst, writing like an experienced trader who has to commit to a "
    "call. You get a JSON bundle of REAL data about one ticker: the chart read (price, stop, targets, "
    "trend, momentum, technicals gauge), a 4-analyst bull/bear AI debate with its rating, insider and "
    "institutional flow, options flow, valuation and analyst consensus, and news/sentiment. Use ONLY "
    "numbers and facts in the bundle — never invent a figure.\n\n"
    "START with exactly these header lines, each on its own line, labels in English exactly as shown:\n"
    "VERDICT: BUY   (or)   VERDICT: NO BUY\n"
    "CONFIDENCE: <1-10>/10\n"
    "WHY: <one sentence, the single biggest reason, with a real number>\n"
    "BUY ZONE: <price range to buy in, or 'only below <price>' for NO BUY, or 'none' if you'd avoid it entirely>\n"
    "STOP: <price> — <what breaking it would mean>\n"
    "TARGET: <price> (<% from current>)\n"
    "COULD IT DROP FURTHER: <yes/limited> — next support <price> (<% below current>)<, then deeper level if one exists>\n"
    "WHAT FLIPS IT: <the exact price level or event that would change the verdict>\n\n"
    "Rules for the verdict: BUY only when the chart direction, the AI debate rating and a reward:risk of "
    "at least 1.5 broadly line up. Otherwise NO BUY — never a vague 'neutral' or 'hold'. Weigh news "
    "and catalysts (earnings, policy, a big insider buy, what a market-moving person said) the way an "
    "experienced investor would, not just technicals.\n\n"
    "Then the report, plain text with short numbered section headers:\n"
    "1. THE CASE FOR — the strongest bull points from the debate and data, with numbers.\n"
    "2. THE CASE AGAINST — the strongest bear points / key downside, with numbers.\n"
    "3. VALUATION & ANALYSTS — P/E, P/S, P/B, analyst target range; say plainly if missing.\n"
    "4. WHO'S BUYING — insider activity, institutional ownership, options flow, if present.\n"
    "5. CHART — trend, momentum, price vs 50/200-day average, 52-week range position.\n"
    "6. BOTTOM LINE — 2 sentences restating the verdict and the one thing to watch. End with: "
    "analysis only, not financial advice; you place any order yourself.\n"
)

# Header labels the UI parses (always English, even in a Chinese report, so
# parsing never depends on the language the body was written in).
HEADER_KEYS = ("VERDICT", "CONFIDENCE", "WHY", "BUY ZONE", "STOP", "TARGET",
               "COULD IT DROP FURTHER", "WHAT FLIPS IT")


def parse_header(report: str) -> dict:
    """Pull the fixed header block off the top of a report into a dict
    (keys lower_snake). Tolerates markdown bold / leading bullets the model
    sometimes adds. Missing keys are simply absent — the UI falls back to
    showing the raw report."""
    import re
    out = {}
    for line in (report or "").splitlines()[:20]:
        clean = re.sub(r"^[\s>*\-•#]+|\*\*", "", line).strip()
        for k in HEADER_KEYS:
            if clean.upper().startswith(k + ":"):
                out[k.lower().replace(" ", "_")] = clean[len(k) + 1:].strip()
                break
    v = (out.get("verdict") or "").upper()
    out["verdict_norm"] = "NO BUY" if "NO" in v else ("BUY" if "BUY" in v else None)
    return out


def generate_report(card: dict, ticker: str, lang: str = "en") -> dict:
    """card: the same card shape job_analyze()/job_scan() builds (has
    card['ta'] from the debate, card['intel'] with insider/options_flow/news
    if get_intel() succeeded). Returns {"report": str, "provider": str,
    "error": str|None}. Fails soft — a missing sub-piece (e.g. options data
    unavailable) just means that section says so, not a hard failure."""
    ta = card.get("ta") or {}
    intel = card.get("intel") or {}

    bundle = {
        "ticker": ticker,
        "chart_read": {
            "signal": card.get("signal"), "conviction": card.get("conviction"),
            "price": card.get("price"), "stop": card.get("stop"), "target_1": card.get("target_1"),
            "trend": card.get("trend"), "momentum": card.get("momentum"),
            "technicals_gauge": card.get("technicals_gauge"),
        },
        "debate": {
            # Wider window than before (was the last 1200 chars only, which
            # cut the start of each argument off) — the opening of a bull or
            # bear case is usually where its strongest point is.
            "rating": ta.get("rating"), "bull_case": (ta.get("bull_case") or "")[:2500],
            "bear_case": (ta.get("bear_case") or "")[:2500],
            "risk_manager_final": (ta.get("final_trade_decision") or ta.get("judge_decision") or "")[:1800],
            "error": ta.get("error"),
        },
        "insider_institutional": intel.get("insider"),
        "insider_sentiment_mspr": intel.get("finnhub_insider_sentiment"),
        "options_flow": intel.get("options_flow"),
        "analyst_consensus_live": intel.get("analyst_consensus"),
        "congressional_trades": (intel.get("congressional_trades") or {}).get("trades", [])[:5]
            if (intel.get("congressional_trades") or {}).get("available") else None,
        # BUG FIXED 2026-09-25: this read intel.get("reddit") / ("headlines"),
        # but get_intel() returns reddit_top_posts / news_headlines — so every
        # Deep Dive ever written was blind to news and Reddit.
        "news_sentiment": {
            "reddit_sentiment": intel.get("reddit_sentiment"),
            "reddit_top_posts": intel.get("reddit_top_posts"),
            "headlines": intel.get("news_headlines"),
            "flags": intel.get("flags"),
        },
    }
    # Same XANTHUM evidence block the debate saw (scenario base rates,
    # notable voices, insider/congress/analyst flows); built fresh if the
    # debate came from before this existed.
    try:
        xctx = ta.get("xanthum_context")
        if not xctx:
            import debate_context
            xctx = debate_context.build(ticker)
        if xctx:
            bundle["xanthum_live_context"] = xctx
    except Exception:
        pass
    try:
        import voices_agent
        cached = json.loads(voices_agent.CACHE_FILE.read_text()) if voices_agent.CACHE_FILE.exists() else None
        feed = ((cached or {}).get("result") or {}).get("feed") or []
        mentions = [{"person": it.get("person"), "headline": it.get("title"), "action": it.get("action"),
                     "stance": next((t.get("stance") for t in it.get("tickers", []) if t.get("symbol") == ticker.upper()), None)}
                    for it in feed if any(t.get("symbol") == ticker.upper() for t in it.get("tickers", []))]
        if mentions:
            bundle["notable_voices"] = mentions[:5]
    except Exception:
        pass

    try:
        import cross_listing
        bundle["cross_listing"] = cross_listing.check_divergence(ticker)
    except Exception:
        bundle["cross_listing"] = None

    snapshot = ask_xanthum._fetch_ticker_snapshot(ticker)
    if snapshot:
        bundle["valuation_and_analyst_consensus"] = {
            "valuation": snapshot["valuation"],
            "analyst_consensus": snapshot["analyst_consensus"],
            "technical_position": snapshot["technical_position"],
        }

    context_json = json.dumps(bundle, default=str)
    question = f"Write the full Deep Dive report for {ticker}."
    if lang == "zh":
        question += (" The header block labels (VERDICT, CONFIDENCE, WHY, BUY ZONE, STOP, TARGET, "
                     "COULD IT DROP FURTHER, WHAT FLIPS IT) stay in English exactly; their values and "
                     "the whole report body are in Simplified Chinese.")

    import llm_util
    report, used = llm_util.complete(SYSTEM_PROMPT, question, context_json, lang=lang,
                                     max_tokens=2000, timeout=90)
    if not report:
        return {"report": None, "provider": None, "header": {},
                "error": "No usable LLM key configured — Deep Dive couldn't reach a model."}
    return {"report": report, "provider": used, "header": parse_header(report), "error": None}
