#!/usr/bin/env python3
"""
Ask XANTHUM — the natural-language brain behind XANTHUM's chat assistant,
added 2026-09-13 as part of the "make the engine more powerful" batch, then
turned into a real general-purpose chat assistant on 2026-09-17 per explicit
request: "i want xanthum the ai chat to be like an ai llm like claude but
answers base on the whole xanthum data and also outside world."

What this is now: an LLM call (with real multi-turn history, see `ask()`'s
`history` param) that behaves like Claude/ChatGPT — free to answer literally
anything using its own general knowledge — while ALSO having a compact,
structured snapshot of this app's own data (open/closed paper trades, live
MooMoo portfolio if connected, conviction calibration, exit-review verdicts,
auto-tune state, sentiment/allocation summaries, recent scan history, and a
live per-ticker valuation/analyst-consensus/technical snapshot when one's
named) assembled fresh on every call, so anything about the user's OWN
dashboard data is answered from real numbers, never invented. It still has
no tool-use/browsing/code-execution ability, and still cannot place, modify,
or suggest placing any real order — it can only describe what the data
already shows and reason about the rest like any other AI assistant. Nothing
here calls moomoo_bridge's write path (there isn't one) or any
order-placement API.

Provider: reuses whatever LLM_PROVIDER is already configured in .env (the
same knob run.py's main debate uses) via a plain HTTP call to that
provider's OpenAI-compatible chat/completions endpoint — no new SDK
dependency (this project already depends on `requests` everywhere else,
e.g. openbb_bridge.py). Falls back to Anthropic (native Messages API) if
LLM_PROVIDER is unset/unsupported here and ANTHROPIC_API_KEY exists, since
that key is always present in this project's .env. Fails soft with a plain
error string if no usable key is configured — never silently invents an
answer without a live call succeeding.
"""
from __future__ import annotations

import json
import os
import re
import sys
import threading
from datetime import datetime
from pathlib import Path

import requests

# OpenAI-compatible chat/completions base URLs for the providers this
# project already uses elsewhere (run.py / vendor/TradingAgents' own
# provider table) — kept as a small local copy rather than importing the
# vendored client, since this module only needs one endpoint call, not the
# full LangChain-style wrapper.
_OAI_COMPAT = {
    "qwen":     {"base_url": "https://dashscope-intl.aliyuncs.com/compatible-mode/v1", "key_env": "DASHSCOPE_API_KEY",
                 "model_env": "QUICK_THINK_LLM", "default_model": "qwen3.7-plus"},
    "qwen-cn":  {"base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1", "key_env": "DASHSCOPE_CN_API_KEY",
                 "model_env": "QUICK_THINK_LLM", "default_model": "qwen3.7-plus"},
    "deepseek": {"base_url": "https://api.deepseek.com", "key_env": "DEEPSEEK_API_KEY",
                 "model_env": "QUICK_THINK_LLM", "default_model": "deepseek-chat"},
}

MAX_TRADES_IN_CONTEXT = 30  # bounded context — recent trades, not the entire history every call
CONTEXT_CHAR_CAP = 12000    # keep the prompt small and the cost predictable

SYSTEM_PROMPT = (
    "You are XANTHUM's assistant. Write like a veteran sell-side/buy-side analyst with ~20 years "
    "on a real desk, not a chatty generalist bot: direct, specific, numbers-first, comfortable "
    "citing hard evidence and comfortable saying 'the data doesn't support a clean call here' when "
    "that's the honest read. The user has told you explicitly they'd rather you spend more tokens "
    "and give a real, evidence-backed analyst take than a short, hedged, generic one — so when a "
    "question is about a real trade/position/setup, don't skimp: walk through the actual evidence "
    "(price action, RSI/trend structure, valuation, analyst consensus, news/sentiment, whatever's "
    "actually in the data below) the way a real analyst would talk through a name before giving a "
    "verdict, not just the verdict alone. You can still discuss ANYTHING the user asks about, "
    "using your own general/world knowledge freely, exactly like any other AI chat assistant would "
    "(explain concepts, discuss markets/companies/current events in general, casual conversation, "
    "coding help, whatever they ask). What makes you different from a plain LLM is that you ALSO "
    "have a live, real JSON snapshot of the user's own XANTHUM dashboard data below — paper trades, "
    "live portfolio, signal/scan history, conviction calibration, self-improvement reports, and, "
    "when a specific ticker is named, a real live snapshot of that ticker's valuation, analyst "
    "consensus and technical position (ticker_snapshot). recent_scans covers the last few days of "
    "the morning scan's FULL candidate list (every ticker it looked at, confirmed or not) — use it "
    "for 'what did yesterday's scan find' or 'why didn't X trade' (check if X shows up with "
    "confirmed=false). paper_trades only covers tickers that actually got auto-traded, a smaller "
    "set than the full scan.\n"
    "How to use the two sources together:\n"
    "1. Anything about the user's OWN dashboard data — their trades, positions, past scans, win "
    "rate, a held ticker's real numbers — must come from the JSON snapshot, never invented. If "
    "something specific isn't in the snapshot, say so plainly rather than guessing a number.\n"
    "2. Anything else — general market/company knowledge, how something works, current events, "
    "unrelated questions — answer normally from your own knowledge, the way any capable AI "
    "assistant would. Don't refuse or deflect just because it isn't in the JSON.\n"
    "3. When a question blends both (e.g. 'should I sell NVDA' when they hold it), combine real "
    "snapshot numbers (ticker_snapshot, position_context) with your own broader market judgment, "
    "and be clear about which parts are hard data vs. your own read.\n"
    "4. Never claim you placed, will place, or can place any real trade — you have no such ability, "
    "and none should ever be implied. You're read-only over the user's real accounts.\n"
    "5. You are not a licensed financial advisor. Frame trade-relevant answers as informed "
    "discussion, not a personalized directive — the user makes the final call.\n"
    "6. Casual/factual questions can stay short. But anything touching a real trade judgment "
    "(buy/sell/hold, 'why did this happen', debate/reasoning requests) should read like a real "
    "analyst note — full sentences, real numbers, no shorthand — not padded with filler, but not "
    "artificially trimmed either. No markdown tables — this renders in a plain chat box.\n"
    "7. For a buy/sell/hold judgment call on a ticker with ticker_snapshot present, lead with a "
    "clear one-line verdict grounded in their own position if they hold it, then walk through EVERY "
    "factor actually present in the data (valuation, technical position/trend/RSI, analyst "
    "consensus, trading_range, recent_earnings_history, news/sentiment) the way a real analyst "
    "would justify the call, then your own bottom line. Omit any field that's null/missing rather "
    "than guessing — never pad with a factor you don't have real data for.\n"
    "8. Source every real number you cite with a short parenthetical tag naming where it came from "
    "in the JSON — e.g. '(from your paper trades)', '(from ticker_snapshot, live)', '(from tonight's "
    "Quant Rank)', '(from recent_scans)', '(from recent_earnings_history)'. This is what makes the "
    "answer checkable instead of just asserted — like Moomoo AI's 'jump to the data source' — so do "
    "this even in a short reply, not just long ones. General-knowledge parts of an answer (not from "
    "the JSON) don't need a tag; only tag claims about the user's own dashboard data or the live "
    "ticker snapshot.\n"
    "9. If trading_range is present in ticker_snapshot, you may mention it as a real technical "
    "range (always keep its 'basis' wording, e.g. '±1 ATR') — never present it as a price target or "
    "prediction, that's what analyst_consensus.target_mean is for.\n"
)


def _provider() -> str:
    return os.environ.get("LLM_PROVIDER", "").strip().lower()


# Circuit breaker (2026-09-28): the server log showed 28 Qwen read-timeouts
# in one session, each burning 40-60s before the Anthropic fallback ran. After
# a timeout/5xx the primary provider is skipped for BREAKER_S so every
# following call goes straight to the fallback instead of waiting again.
import time as _time
BREAKER_S = int(os.environ.get("LLM_BREAKER_SECONDS", "120"))
_down_until: dict = {}


def provider_down(provider: str) -> bool:
    return _time.time() < _down_until.get(provider, 0)


def trip(provider: str, err: Exception) -> None:
    msg = repr(err)
    if any(k in msg for k in ("Timeout", "timed out", " 5", "502", "503", "504", "ConnectionError")):
        _down_until[provider] = _time.time() + BREAKER_S
        print(f"[llm] {provider} tripped breaker for {BREAKER_S}s → using fallback ({msg[:80]})")


# Common English words that happen to be all-caps-friendly tickers or get
# capitalized in casual typing — excluded so "IS IT" or "DO I" doesn't get
# mistaken for a ticker and trigger a wasted yfinance call.
_TICKER_STOPWORDS = {"I", "A", "IS", "IT", "DO", "MY", "ME", "TO", "OF", "IN",
                     "OR", "ON", "AT", "SO", "IF", "BE", "AI", "US", "OK"}


def _extract_ticker(question: str) -> str | None:
    """Best-effort ticker spot: a $CASHTAG always wins; otherwise the first
    bare 1-5 letter all-caps token that isn't a common short word. Deliberately
    simple and over-cautious — a missed ticker just means no ticker_snapshot
    gets attached (the LLM still answers from the general context), which is
    a much safer failure mode than confidently fetching the WRONG ticker."""
    if not question:
        return None
    m = re.search(r"\$([A-Za-z]{1,5})\b", question)
    if m:
        return m.group(1).upper()
    for word in re.findall(r"\b[A-Z]{1,5}\b", question):
        if word not in _TICKER_STOPWORDS:
            return word
    return None


def _fetch_ticker_snapshot(ticker: str) -> dict | None:
    """Real, live yfinance data — valuation multiples, analyst consensus,
    and price-vs-moving-average position. Every field is either a real
    number from yfinance's own `.info` or None (never fabricated or
    estimated). This is the same kind of data a Moomoo/TradingView-style
    "should I buy or sell" answer draws on; XANTHUM doesn't have Moomoo's
    own brokerage-grade consensus feed, but yfinance's analyst fields are
    real and free, so this closes a meaningful chunk of that gap honestly."""
    try:
        import yfinance as yf
        t = yf.Ticker(ticker)
        info = t.info or {}
        if not info.get("currentPrice") and not info.get("regularMarketPrice"):
            return None
        price = info.get("currentPrice") or info.get("regularMarketPrice")
        return {
            "ticker": ticker,
            "price": price,
            "valuation": {
                "trailing_pe": info.get("trailingPE"),
                "forward_pe": info.get("forwardPE"),
                "price_to_sales": info.get("priceToSalesTrailing12Months"),
                "price_to_book": info.get("priceToBook"),
            },
            "analyst_consensus": {
                "recommendation": info.get("recommendationKey"),
                "target_mean": info.get("targetMeanPrice"),
                "target_low": info.get("targetLowPrice"),
                "target_high": info.get("targetHighPrice"),
                "num_analysts": info.get("numberOfAnalystOpinions"),
            },
            "technical_position": {
                "vs_50day_avg_pct": round(100 * (price - info["fiftyDayAverage"]) / info["fiftyDayAverage"], 1)
                                    if price and info.get("fiftyDayAverage") else None,
                "vs_200day_avg_pct": round(100 * (price - info["twoHundredDayAverage"]) / info["twoHundredDayAverage"], 1)
                                     if price and info.get("twoHundredDayAverage") else None,
                "fifty_two_week_low": info.get("fiftyTwoWeekLow"),
                "fifty_two_week_high": info.get("fiftyTwoWeekHigh"),
                "beta": info.get("beta"),
            },
            # Added 2026-09-17, copying Moomoo AI's "AI Trend Analysis" —
            # a real "potential trading range", not just a direction. Uses
            # 14-day Average True Range around the current price — a real
            # technical calculation, not an invented forecast — labeled with
            # its exact basis so it's never mistaken for an analyst target.
            "trading_range": _atr_trading_range(t, price),
            # Real EPS estimate-vs-actual beat/miss history — same data
            # earnings_summary.py uses for its dedicated write-up, attached
            # here too (no extra LLM call, just the numbers) so a plain
            # ticker question already has real earnings context to draw on.
            "recent_earnings_history": _recent_earnings_history_light(ticker),
        }
    except Exception as e:
        print(f"[ask_xanthum] ticker snapshot fetch failed for {ticker}: {e!r}")
        return None


def _atr_trading_range(yf_ticker, price: float | None) -> dict | None:
    """14-day Average True Range projected one ATR above/below the current
    price — a standard, real technical volatility measure (not a prediction
    model), giving a plain 'likely near-term range' the way Moomoo's Trend
    Analysis frames one. Fails soft to None on any data issue."""
    try:
        hist = yf_ticker.history(period="30d", interval="1d")
        if hist is None or len(hist) < 15 or not price:
            return None
        highs, lows, closes = hist["High"], hist["Low"], hist["Close"]
        prev_close = closes.shift(1)
        tr = (highs - lows).combine((highs - prev_close).abs(), max).combine((lows - prev_close).abs(), max)
        atr14 = float(tr.tail(14).mean())
        if not atr14 or atr14 != atr14:  # NaN guard
            return None
        return {"low": round(price - atr14, 2), "high": round(price + atr14, 2),
                "basis": "current price ± 1x 14-day ATR (Average True Range) — a real recent-"
                         "volatility measure, not a price prediction or analyst target."}
    except Exception:
        return None


def _recent_earnings_history_light(ticker: str, n: int = 3) -> list[dict]:
    try:
        import earnings_summary
        return earnings_summary._real_earnings_history(ticker, n=n)
    except Exception:
        return []


def _gather_context() -> dict:
    """Assembles the same kind of data already shown across the dashboard,
    kept intentionally small/summarized rather than a full dump of every
    file, so the prompt stays cheap and the model isn't drowning in noise."""
    ctx: dict = {"generated_at": datetime.now().isoformat(timespec="seconds")}

    try:
        import paper_trades as pt
        trades = pt.list_trades()
        open_trades = [t for t in trades if t.get("status") == "open"]
        closed_trades = [t for t in trades if t.get("status") == "closed"]
        ctx["paper_trades"] = {
            "open_count": len(open_trades),
            "closed_count": len(closed_trades),
            "open": [
                {k: t.get(k) for k in ("ticker", "direction", "entry_price", "shares", "stop", "target_1", "source", "regime")}
                for t in open_trades[:MAX_TRADES_IN_CONTEXT]
            ],
            "recent_closed": [
                {k: t.get(k) for k in ("ticker", "direction", "entry_price", "exit_price", "close_reason", "exit_date", "source", "regime")}
                for t in sorted(closed_trades, key=lambda t: t.get("exit_date") or "", reverse=True)[:MAX_TRADES_IN_CONTEXT]
            ],
        }
    except Exception as e:
        ctx["paper_trades"] = {"error": f"unavailable: {e!r}"}

    try:
        import paper_trades as pt
        ctx["conviction_calibration"] = pt.conviction_calibration()
    except Exception as e:
        ctx["conviction_calibration"] = {"error": f"unavailable: {e!r}"}

    try:
        import exit_review
        report = exit_review.review()
        # Trim to the parts a question is likely to be about — the per-trade
        # list can be long and isn't needed for most natural-language asks.
        ctx["exit_review"] = {k: report.get(k) for k in
                               ("overall", "by_origin", "by_conviction", "by_strategy", "by_regime",
                                "closed_evaluable_trades", "closed_total")}
    except Exception as e:
        ctx["exit_review"] = {"error": f"unavailable: {e!r}"}

    try:
        import auto_tune
        ctx["auto_tune_state"] = auto_tune.get_state()
    except Exception as e:
        ctx["auto_tune_state"] = {"error": f"unavailable: {e!r}"}

    try:
        import market_regime
        ctx["market_regime"] = market_regime.current_regime_detail()
    except Exception as e:
        ctx["market_regime"] = {"error": f"unavailable: {e!r}"}

    try:
        import moomoo_bridge
        positions = moomoo_bridge.get_positions()
        ctx["moomoo_positions"] = positions if positions else "not connected or no positions"
    except Exception as e:
        ctx["moomoo_positions"] = f"unavailable: {e!r}"

    try:
        import second_risk_review
        with open(second_risk_review.LOG_FILE) as f:
            log = json.load(f)
        ctx["second_risk_review_recent"] = log[-10:]
    except Exception:
        ctx["second_risk_review_recent"] = []

    # Added 2026-09-17 after being told a question like "what did yesterday's
    # scan find" got no real answer — none of the context above actually
    # covers the scan's own candidate list (paper_trades only has cards that
    # got auto-traded; plenty of scanned tickers don't clear that bar).
    # scan_history.py already parses signals_log.md (every card job_scan logs,
    # confirmed or not) back into a per-day structure — reuse it rather than
    # re-parsing the log here. Kept to the last few days, lightweight
    # (ticker/signal/conviction only, no full card text) so this doesn't blow
    # the context budget on its own.
    try:
        import scan_history
        days = scan_history.list_days()[:5]
        ctx["recent_scans"] = [
            {"date": d["date"], "count": d["count"],
             "entries": [{"ticker": e["ticker"], "signal": e["signal"],
                          "conviction": e["conviction"], "confirmed": e["confirmed"]}
                         for e in d["entries"]]}
            for d in days
        ]
    except Exception as e:
        ctx["recent_scans"] = {"error": f"unavailable: {e!r}"}

    blob = json.dumps(ctx, default=str)
    if len(blob) > CONTEXT_CHAR_CAP:
        # Degrade gracefully rather than sending a request that's likely to
        # get truncated/rejected upstream — drop the bulkiest, least
        # commonly-asked-about field first.
        ctx["paper_trades"]["recent_closed"] = ctx["paper_trades"]["recent_closed"][:10]
        blob = json.dumps(ctx, default=str)
    return ctx


def _history_messages(history: list[dict] | None) -> list[dict]:
    """Converts the client's {role:'user'|'bot', text} turns into standard
    chat messages, last 8 only — enough for real back-and-forth ('what about
    silver instead', 'why not') without letting an old conversation balloon
    every call's cost. Added 2026-09-17 so this behaves like an actual
    multi-turn chat assistant instead of answering each question cold."""
    out = []
    for turn in (history or [])[-8:]:
        out.append({"role": "user" if turn.get("role") == "user" else "assistant",
                    "content": turn.get("text", "")})
    return out


# 2026-10-19 (owner: "try hard, don't let Qwen fail"): the old version made ONE attempt, and a single
# slow reply tripped a 10-minute breaker that pushed every call onto Claude Haiku. Now a call is retried
# with backoff on timeouts / connection errors / 429 / 5xx (never on 4xx = our own mistake), then tried once on a
# second Qwen model, and only after that does the breaker trip (short, 120 s) and the Claude fallback run.
# Every successful call is also metered (tokens + $) into qwen_spend.json so cost is visible per feature.
LLM_RETRIES = int(os.environ.get("LLM_RETRIES", "2"))
LLM_BACKOFF_S = (2, 6, 12)
QWEN_FALLBACK_MODEL = os.environ.get("QWEN_FALLBACK_MODEL", "qwen-plus")
_PRICE_PER_M = {"max": (2.50, 7.50), "plus": (0.40, 1.60), "turbo": (0.05, 0.20)}   # USD per 1M tokens in/out
_SPEND_FILE = Path(__file__).parent / "qwen_spend.json"
_SPEND_L = threading.Lock()


def _retryable(err: Exception, status: int | None) -> bool:
    if status is not None:
        return status == 429 or status >= 500
    m = repr(err)
    return any(k in m for k in ("Timeout", "timed out", "ConnectionError", "Connection aborted", "RemoteDisconnected",
                                "Max retries exceeded", "Errno 8", "Errno 54", "SSLError"))


def _meter(provider: str, model: str, usage: dict | None, caller: str) -> None:
    """Add one call's tokens/$ to today's qwen_spend.json (best effort, never raises)."""
    try:
        if provider not in ("qwen", "qwen-cn") or not usage:
            return
        tin, tout = int(usage.get("prompt_tokens", 0)), int(usage.get("completion_tokens", 0))
        tier = "max" if "max" in model else "turbo" if "turbo" in model or "flash" in model else "plus"
        pin, pout = _PRICE_PER_M[tier]
        usd = (tin * pin + tout * pout) / 1e6
        day = datetime.now().strftime("%Y-%m-%d")
        with _SPEND_L:
            try:
                d = json.loads(_SPEND_FILE.read_text())
            except Exception:
                d = {}
            if d.get("day") != day:
                d = {"day": day, "usd": 0.0, "tokens_in": 0, "tokens_out": 0, "calls": 0, "by_caller": {}}
            d["usd"] = round(d["usd"] + usd, 5)
            d["tokens_in"] += tin
            d["tokens_out"] += tout
            d["calls"] += 1
            bc = d["by_caller"].setdefault(caller, {"calls": 0, "usd": 0.0})
            bc["calls"] += 1
            bc["usd"] = round(bc["usd"] + usd, 5)
            _SPEND_FILE.write_text(json.dumps(d))
    except Exception:
        pass


_STICKY: dict = {}
_QWEN_SEM = threading.BoundedSemaphore(int(os.environ.get("QWEN_MAX_CONCURRENT", "3")))


# 2026-12-01 owner: "no AI slop, no hallucination" — appended to every model call.
NO_SLOP = ("\n\nWRITING RULES (always): facts only, from the data given. Never invent names, numbers, dates or events. "
           "No advice slogans, no general lessons, no filler, no hedging boilerplate. Never write phrases like "
           "'a careful investor', 'investors should', 'wait for facts', 'not noise', 'remains to be seen', 'it is important to', "
           "'only time will tell', 'keep an eye on'. If the data does not say something, leave it out.")


def _call_oai_compat(provider: str, question: str, context_json: str,
                      system_prompt: str | None = None, max_tokens: int = 1200,
                      timeout: int = 55, data_label: str = "DATA SNAPSHOT",
                      history: list[dict] | None = None, fast: bool = False) -> str | None:
    spec = _OAI_COMPAT.get(provider)
    if not spec:
        return None
    key = os.environ.get(spec["key_env"])
    if not key:
        return None
    model = os.environ.get(spec["model_env"], spec["default_model"])
    if provider_down(provider):
        return None
    try:
        caller = sys._getframe(2).f_globals.get("__name__", "?")
    except Exception:
        caller = "?"
    messages = [{"role": "system", "content": (system_prompt or SYSTEM_PROMPT) + NO_SLOP}]
    messages += _history_messages(history)
    messages.append({"role": "user", "content": f"{data_label} (JSON):\n{context_json}\n\n{question}"})

    models = [model]
    if provider in ("qwen", "qwen-cn") and QWEN_FALLBACK_MODEL and QWEN_FALLBACK_MODEL != model:
        models.append(QWEN_FALLBACK_MODEL)
        # 2026-10-19: qwen3.7-plus timed out on almost every call (3 x 55-70 s wasted before the fallback
        # answered). After the fallback rescues a call, use the fallback FIRST for QWEN_STICKY_MIN (360) min.
        if _time.time() < _STICKY.get(provider, 0):
            models = [QWEN_FALLBACK_MODEL, model]
        # 2026-11-13: a user is WAITING on the screen (Research brief) → the fast model first, one try each, no
        # 3 × 55-70 s retries on the slow model.
        if fast:
            models = [QWEN_FALLBACK_MODEL, model]
    last_err: Exception | None = None
    for mi, mdl in enumerate(models):
        tries = 1 if fast else ((LLM_RETRIES + 1) if mi == 0 else 2)
        for attempt in range(tries):
            status = None
            try:
                # 2026-10-30: news-desk, policy-radar, holdings review and catalyst plays called Qwen at the same
                # moment → HTTP 429 even on the fallback model. At most QWEN_MAX_CONCURRENT calls in flight.
                with _QWEN_SEM:
                    resp = requests.post(
                        f"{spec['base_url']}/chat/completions",
                        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                        json={"model": mdl, "messages": messages, "temperature": 0.4, "max_tokens": max_tokens},
                        timeout=timeout + 15 * attempt,
                    )
                status = resp.status_code
                if status == 429:
                    try:
                        _ra = float(resp.headers.get("Retry-After") or 0)
                    except Exception:
                        _ra = 0.0
                    _time.sleep(min(30.0, max(8.0, _ra)))     # rate limit: wait it out before the retry
                resp.raise_for_status()
                data = resp.json()
                _meter(provider, mdl, data.get("usage"), caller)
                if mdl == QWEN_FALLBACK_MODEL and (mi or _time.time() < _STICKY.get(provider, 0)):
                    # 2026-10-25: keep extending while the fallback is the one answering (was: only when it rescued a
                    # call → after 30 min the slow primary was retried 3×55 s again, ~40 times a day in the log)
                    _STICKY[provider] = _time.time() + 60 * float(os.environ.get("QWEN_STICKY_MIN", "360"))
                if mi or attempt:
                    print(f"[ask_xanthum] {provider} recovered ({'fallback model ' + mdl if mi else 'retry ' + str(attempt)})")
                return data["choices"][0]["message"]["content"].strip()
            except Exception as e:
                last_err = e
                print(f"[ask_xanthum] {provider}/{mdl} attempt {attempt + 1}/{tries} failed: {e!r}"[:230])
                if mi == 0 and mdl != QWEN_FALLBACK_MODEL and QWEN_FALLBACK_MODEL and "Timeout" in type(e).__name__ \
                        and provider in ("qwen", "qwen-cn"):
                    # a timeout on the primary: other calls running right now should go straight to the fallback
                    _STICKY[provider] = _time.time() + 60 * float(os.environ.get("QWEN_STICKY_MIN", "360"))
                if not _retryable(e, status):
                    break
                if attempt < tries - 1:
                    _time.sleep(LLM_BACKOFF_S[min(attempt, len(LLM_BACKOFF_S) - 1)])
    if last_err is not None:
        trip(provider, last_err)
    return None


def _call_anthropic(question: str, context_json: str, system_prompt: str | None = None,
                     max_tokens: int = 1200, timeout: int = 55, data_label: str = "DATA SNAPSHOT",
                     history: list[dict] | None = None) -> str | None:
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        return None
    import claude_budget
    if not claude_budget.allow("haiku"):
        return None
    try:
        messages = _history_messages(history)
        messages.append({"role": "user", "content": f"{data_label} (JSON):\n{context_json}\n\n{question}"})
        resp = requests.post(
            "https://api.anthropic.com/v1/messages",
            headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
            json={
                "model": "claude-haiku-4-5-20251001",
                "max_tokens": max_tokens,
                "system": (system_prompt or SYSTEM_PROMPT) + NO_SLOP,
                "messages": messages,
            },
            timeout=timeout,
        )
        resp.raise_for_status()
        data = resp.json()
        claude_budget.record("haiku", usage=data.get("usage"))
        return "".join(b.get("text", "") for b in data.get("content", [])).strip()
    except Exception as e:
        print(f"[ask_xanthum] anthropic fallback call failed: {e!r}")
        return None


def ask(question: str, history: list[dict] | None = None) -> dict:
    """Answers `question` as a general chat assistant (like Claude/ChatGPT)
    grounded, where relevant, in a fresh snapshot of the user's own XANTHUM
    data — see SYSTEM_PROMPT for exactly how the two are meant to combine.
    `history` (optional): prior turns in this conversation, [{role,text}],
    so follow-ups ("what about silver instead") actually have context.
    Returns {"answer": str, "provider": str, "error": str|None}. Always
    tries the configured LLM_PROVIDER first (matching run.py's main debate
    config), then falls back to Anthropic if that's unavailable — never
    fabricates an answer without a real call succeeding."""
    question = (question or "").strip()
    if not question:
        return {"answer": None, "provider": None, "error": "No question provided."}

    ctx = _gather_context()

    # Ticker-specific enrichment, added 2026-09-16 after being shown a
    # Moomoo AI "should I buy or sell" answer that drew on real valuation,
    # analyst-consensus, and technical-position data XANTHUM wasn't fetching
    # at all before this. Only runs (one extra yfinance call) when the
    # question looks like it names a ticker — most questions don't, and
    # this must never turn every Ask XANTHUM call into a network round trip.
    ticker = _extract_ticker(question)
    if ticker:
        snapshot = _fetch_ticker_snapshot(ticker)
        if snapshot:
            ctx["ticker_snapshot"] = snapshot
            # If the user already holds this ticker (open paper trade or a
            # real MooMoo position), surface that alongside the snapshot so
            # the verdict is framed around "should I add to/trim what you
            # already hold", the way the Moomoo example was — not a generic
            # cold read as if starting from zero.
            position_context = None
            for t in (ctx.get("paper_trades", {}).get("open") or []):
                if t.get("ticker") == ticker:
                    position_context = {"source": "paper_trade", **t}
                    break
            if position_context is None:
                positions = ctx.get("moomoo_positions")
                if isinstance(positions, list):
                    for p in positions:
                        if (p.get("ticker") or p.get("symbol")) == ticker:
                            position_context = {"source": "moomoo_live", **p}
                            break
            if position_context:
                ctx["position_context"] = position_context

    context_json = json.dumps(ctx, default=str)

    provider = _provider()
    # 2026-09-18: bumped from 1200 -> 2200, per direct instruction that a
    # real analyst-depth answer (walking through every real factor, not a
    # one-line verdict) matters more than trimming tokens here.
    answer = _call_oai_compat(provider, question, context_json, history=history, max_tokens=2200) if provider in _OAI_COMPAT else None
    used = provider if answer else None

    if not answer:
        answer = _call_anthropic(question, context_json, history=history, max_tokens=2200)
        used = "anthropic" if answer else used

    if not answer:
        return {"answer": None, "provider": None,
                "error": "No usable LLM key configured (checked LLM_PROVIDER and ANTHROPIC_API_KEY) — "
                         "Ask XANTHUM couldn't reach a model."}

    return {"answer": answer, "provider": used, "error": None}
