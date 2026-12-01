#!/usr/bin/env python3
"""
XANTHUM chat assistant — talk to the dashboard in plain English instead of
clicking through every tab.

2026-09-17: switched off Google Gemini entirely (per explicit request: "dont
use gemini anymore for the hcta bot") onto whatever LLM_PROVIDER is already
configured in .env — the same Alibaba/Qwen (DashScope) key the main
TradingAgents debate uses, via ask_xanthum.py's existing OpenAI-compatible
call helper. This also folds Ask XANTHUM's answering straight into this same
chat box: when the user's message isn't a dashboard action (run a scan,
analyze a ticker, backtest, etc.) it's handed to ask_xanthum.ask(), which now
behaves like a genuine general-purpose chat assistant (per follow-up request:
"i want xanthum the ai chat to be like an ai llm like claude but answers
base on the whole xanthum data and also outside world") — free to answer
absolutely anything using its own broad knowledge, exactly like Claude/
ChatGPT would, AND grounded in a real live snapshot of the user's own paper
trades, live MooMoo positions, conviction calibration, exit-review verdicts,
recent scan history, and (when a ticker is named) a live yfinance valuation/
analyst-consensus/technical-position snapshot whenever the question touches
the user's own dashboard data. So "should I sell NVDA" blends real numbers
with genuine market judgment, "what's the Fed doing this week" gets a normal
general-knowledge answer, and both work in the same conversation. There is
still no action for placing, modifying, or cancelling any order — XANTHUM
stays read-only, on purpose, always.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

import requests

ROOT = Path(__file__).parent

env_file = ROOT / ".env"
if env_file.exists():
    for line in env_file.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, _, v = line.partition("=")
            os.environ.setdefault(k.strip(), v.strip())

# Same provider table as ask_xanthum.py (kept as a local copy — this module
# only needs one endpoint call, not a shared import that could break either
# module independently) — Alibaba DashScope ("qwen") is the default this
# project already runs the main debate on, so the chatbot now rides the same
# key rather than needing its own separate signup/API key.
_OAI_COMPAT = {
    "qwen":     {"base_url": "https://dashscope-intl.aliyuncs.com/compatible-mode/v1", "key_env": "DASHSCOPE_API_KEY",
                 "model_env": "QUICK_THINK_LLM", "default_model": "qwen3.7-plus"},
    "qwen-cn":  {"base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1", "key_env": "DASHSCOPE_CN_API_KEY",
                 "model_env": "QUICK_THINK_LLM", "default_model": "qwen3.7-plus"},
    "deepseek": {"base_url": "https://api.deepseek.com", "key_env": "DEEPSEEK_API_KEY",
                 "model_env": "QUICK_THINK_LLM", "default_model": "deepseek-chat"},
}


def _provider() -> str:
    return os.environ.get("LLM_PROVIDER", "").strip().lower()


TOOLS = {
    "scan": {
        "desc": "Run today's morning scan: builds the ticker universe, reads charts, "
               "runs the bull/bear debate on the top scorers, pulls news/Reddit.",
        "args": {},
    },
    "analyze": {
        "desc": "Full research on ONE specific ticker: chart read + 4-analyst debate + news. "
               "Use this when the user names a company or symbol.",
        "args": {"ticker": "the stock symbol, e.g. NVDA, 1155.KL"},
    },
    "position": {
        "desc": "Deep-dive a ticker the user currently HOLDS in MooMoo: support/resistance, "
                "bull/bear debate, news, and a hold/trim/sell read. Use when the user asks "
                "'should I sell/hold X' and X is something they own.",
        "args": {"ticker": "the stock symbol they hold"},
    },
    "backtest": {
        "desc": "Backtest a trading strategy on a symbol. Strategy ids: ma_cross, "
               "rsi_reversion, bollinger_breakout, macd_momentum, supertrend, "
               "trend_pullback, or 'all' to compare every strategy.",
        "args": {"symbol": "ticker or futures symbol, e.g. GC=F for gold",
                 "strategy": "one of the strategy ids above, default trend_pullback",
                 "period": "1y/2y/5y/10y, default 5y"},
    },
    "portfolio": {
        "desc": "Look up the user's real MooMoo balance and current positions.",
        "args": {},
    },
    "earnings_summary": {
        "desc": "A quick 10-second earnings readout for ONE ticker — real EPS estimate-vs-actual "
               "beat/miss history for the last few quarters plus recent headlines, summarized. Use "
               "when the user asks to summarize/explain a company's earnings, results, or 'how did "
               "X's quarter look'.",
        "args": {"ticker": "the stock symbol, e.g. NVDA"},
    },
    "past_scan": {
        "desc": "Shows a PAST day's scan results — every ticker it looked at that day, with signal/"
               "conviction/confirmed status, pulled from the real signals_log.md history (no new "
               "scan run). Use when the user asks about a scan from a specific day other than today "
               "(e.g. 'show me yesterday's scan', 'what did Monday's scan find', 'scan from "
               "2026-09-15') — for TODAY's results use 'todays_debate' or 'none' instead.",
        "args": {"date_phrase": "the user's own words for which day, verbatim, e.g. "
                                 "'yesterday', 'last Monday', '3 days ago', '2026-09-15'"},
    },
    "todays_debate": {
        "desc": "Shows the real bull/bear AI debate text already generated for today's top scan "
               "picks (no new scan run, no extra LLM cost — reads today's cached scan result). Use "
               "when the user asks to see/send the debate, reasoning, or bull/bear case for today's "
               "top picks (e.g. 'send me the debate for today's top 3').",
        "args": {},
    },
    "todays_news": {
        "desc": "Real recent headlines (with links) worth reading today — macro market news plus "
               "news for whatever the user currently holds in MooMoo. Use when the user asks for "
               "news links, what to read today, or what's moving the market/their holdings.",
        "args": {},
    },
    "screen_market": {
        "desc": "Natural-language market screener — the user describes a setup in plain English "
               "(a sector, an RSI/trend condition, a cap size, a volume condition) and this runs a "
               "FRESH search across a real ticker universe for names that actually match right now. "
               "Use when the user asks to 'find'/'screen for'/'show me' stocks matching a described "
               "condition (e.g. 'oversold semiconductors', 'large caps below their 50-day average', "
               "'small caps with a volume spike') — this is different from 'scan' (which runs the "
               "full debate-based morning scan) and different from 'analyze' (which is about ONE "
               "named ticker).",
        "args": {"query": "the user's screening sentence, verbatim"},
    },
    "none": {
        "desc": "No dashboard action needed — answered as a general chat assistant (like Claude/"
               "ChatGPT): free to use outside/world knowledge for anything, AND grounded in the "
               "user's own real trade/portfolio/scan-history/market data when the question touches "
               "that.",
        "args": {},
    },
}

ROUTE_SYSTEM_PROMPT = f"""You are XANTHUM's assistant, embedded in a trading research dashboard.
The dashboard covers four areas: Dashboard (portfolio + morning scan), Research (analyze any
ticker), Gold/Crypto (Kronos forecasts), and Strategy Lab (backtesting).

You decide whether the user's message needs a real dashboard action run, by responding with
ONLY a JSON object (no other text):
{{"action": "<one of: {', '.join(TOOLS)}>", "args": {{...}}, "say": "<one short sentence telling the user what you're about to do>"}}

Available actions:
{chr(10).join(f'- {k}: {v["desc"]} args: {v["args"]}' for k, v in TOOLS.items())}

Rules:
- If the user wants something done on the dashboard (run a scan, check a stock, backtest a
  strategy, look at gold, check their positions), pick the matching action.
- For EVERYTHING else — questions about their own data (a buy/sell/hold judgment, "how am I
  doing"), general knowledge questions, casual conversation, anything you're not sure needs a
  fresh scan/backtest run — use action "none". A separate step (a full general chat assistant,
  grounded in real dashboard data where relevant) handles the actual answer for that case, so just
  route correctly here and keep "say" short.
- Never invent an action outside the list above. There is no action for placing, modifying, or
  cancelling any order — XANTHUM is read-only and never trades automatically. If asked to
  auto-trade, explain that plainly in "say" with action "none".
- Respond with ONLY the JSON object, nothing before or after it.
"""

SUMMARY_PROMPT = """You just ran a dashboard action for the user and got back real data (below,
as JSON). Write like a veteran analyst with ~20 years on a real desk — direct, specific, numbers-
first — not a chatty generalist bot. The user has said explicitly they'd rather spend more tokens
on a real, evidence-backed take than a short generic one, so for anything touching a trade
judgment (a signal, a debate result, a hold/sell read), walk through the actual evidence that
produced it — price levels, RSI/trend structure, conviction reasoning, what the debate agreed or
disagreed on — the way a real analyst would talk through a name, citing the real numbers as you
go. Don't repeat raw JSON back at them, and don't pad with a factor you don't have real data for.
Purely factual lookups (a balance, a quick status check) can still stay short. End by noting this
is analysis, not financial advice, only when the reply is the kind where that matters (e.g. a
buy/sell read) — skip it for purely factual lookups."""


def chatbot_available() -> bool:
    """True if either the configured LLM_PROVIDER's key or ANTHROPIC_API_KEY
    is set — mirrors ask_xanthum.ask()'s own fallback order."""
    provider = _provider()
    spec = _OAI_COMPAT.get(provider)
    if spec and os.environ.get(spec["key_env"]):
        return True
    return bool(os.environ.get("ANTHROPIC_API_KEY"))


# Kept for any old call sites — same meaning as chatbot_available() now that
# Gemini is gone.
def gemini_available() -> bool:
    return chatbot_available()


def _call_oai_compat(messages: list[dict], max_tokens: int = 700) -> str | None:
    provider = _provider()
    spec = _OAI_COMPAT.get(provider)
    if not spec:
        return None
    key = os.environ.get(spec["key_env"])
    if not key:
        return None
    model = os.environ.get(spec["model_env"], spec["default_model"])
    import ask_xanthum as _ax
    if _ax.provider_down(provider):
        return None
    messages = _clean_messages(messages, keep_system=True)
    resp = requests.post(
        f"{spec['base_url']}/chat/completions",
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        json={"model": model, "messages": messages, "temperature": 0.4, "max_tokens": max_tokens},
        timeout=45,
    )
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"].strip()


def _call_anthropic(messages: list[dict], max_tokens: int = 700) -> str | None:
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        return None
    import claude_budget
    if not claude_budget.allow("haiku"):
        return None
    claude_budget.record("haiku")
    system = next((m["content"] for m in messages if m["role"] == "system"), None)
    convo = _clean_messages([m for m in messages if m["role"] != "system"], keep_system=False)
    resp = requests.post(
        "https://api.anthropic.com/v1/messages",
        headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
        json={"model": "claude-haiku-4-5-20251001", "max_tokens": max_tokens,
              **({"system": system} if isinstance(system, str) and system else {}), "messages": convo},
        timeout=45,
    )
    if resp.status_code >= 400:
        raise RuntimeError(f"anthropic HTTP {resp.status_code}: {resp.text[:200]}")
    data = resp.json()
    return "".join(b.get("text", "") for b in data.get("content", [])).strip()


def _clean_messages(messages: list[dict], keep_system: bool) -> list[dict]:
    """Both providers returned HTTP 400 on the same chat request (server log,
    2026-09-28): empty turns and back-to-back same-role turns are rejected.
    Drops empty content, merges consecutive same-role turns, and makes sure
    the conversation starts with a user turn and ends with one."""
    out = []
    for m in messages:
        role, content = m.get("role"), m.get("content")
        if content is None and m.get("parts"):  # legacy Gemini shape
            content = "\n".join(pt.get("text", "") for pt in m["parts"] if isinstance(pt, dict))
        if role == "model":
            role = "assistant"
        if isinstance(content, (dict, list)):
            content = json.dumps(content, default=str)
        content = (content or "").strip()
        if not content or (role == "system" and not keep_system):
            continue
        if out and out[-1]["role"] == role and role != "system":
            out[-1]["content"] += "\n\n" + content
        else:
            out.append({"role": role, "content": content})
    body = [m for m in out if m["role"] != "system"]
    while body and body[0]["role"] != "user":
        out.remove(body.pop(0))
    if body and body[-1]["role"] != "user":
        out.append({"role": "user", "content": "Continue."})
    return out


NO_KEY_MESSAGE = (
    "No chat model key is configured yet. This dashboard's chat rides the same "
    "LLM_PROVIDER key as the main scan (Alibaba/Qwen — DASHSCOPE_API_KEY in .env) "
    "or falls back to ANTHROPIC_API_KEY if that's set. Add one of those to .env "
    "and restart the server."
)


def _ask(messages: list[dict], max_tokens: int = 700) -> str:
    """Tries the configured LLM_PROVIDER (qwen by default) first, then falls
    back to Anthropic — same order/logic as ask_xanthum.ask()."""
    try:
        text = _call_oai_compat(messages, max_tokens=max_tokens)
        if text:
            return text
    except Exception as e:
        print(f"[chat_bot] {_provider()} call failed: {e!r}")
        try:
            import ask_xanthum as _ax
            _ax.trip(_provider(), e)
        except Exception:
            pass

    try:
        text = _call_anthropic(messages, max_tokens=max_tokens)
        if text:
            return text
    except Exception as e:
        print(f"[chat_bot] anthropic fallback call failed: {e!r}")

    if os.environ.get("DASHSCOPE_API_KEY") or os.environ.get("ANTHROPIC_API_KEY"):
        raise RuntimeError("The AI model did not answer (timeout or provider down; retries in ~10 min). "
                           "Your key is set — this is a network/provider problem, not a missing key.")
    raise RuntimeError(NO_KEY_MESSAGE)


def _extract_json(text: str) -> dict | None:
    """Pull a JSON object out of an LLM's raw text response. Models routinely
    wrap JSON in ```json fences or add a stray sentence with its own braces
    before/after the real payload — a single greedy first-{-to-last-} match
    grabs all of that as one string and fails json.loads on the whole thing.
    This tries, in order: (1) the fenced block if there is one — most
    reliable, the model explicitly marked the boundaries; (2) a direct parse
    of the whole trimmed text; (3) every {...} span found via a balanced-
    brace scan (not a greedy regex), trying each until one actually parses,
    since with multiple braces present the real payload isn't always the
    first-to-last span."""
    text = text.strip()

    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    if fence:
        try:
            return json.loads(fence.group(1))
        except Exception:
            pass

    try:
        return json.loads(text)
    except Exception:
        pass

    starts = [i for i, ch in enumerate(text) if ch == "{"]
    for start in starts:
        depth = 0
        for i in range(start, len(text)):
            if text[i] == "{":
                depth += 1
            elif text[i] == "}":
                depth -= 1
                if depth == 0:
                    candidate = text[start:i + 1]
                    try:
                        return json.loads(candidate)
                    except Exception:
                        break  # this span isn't valid JSON, try the next start
    return None


# Explicit action-trigger words — added 2026-09-17 after "the chatbot... so
# slow" feedback. Every plain question used to cost TWO sequential LLM calls
# (one to route, one from ask_xanthum.ask() itself) even though the vast
# majority of messages ("what happened yesterday", "should I sell X", "why
# didn't Y trade") were never going to be a dashboard action anyway. This is
# a cheap, local, no-network check: if the message doesn't look like a
# command to actually DO something, skip the routing LLM call entirely and
# go straight to Ask XANTHUM — cuts response time roughly in half for the
# common case. A message that legitimately needs an action but doesn't
# match one of these words just gets treated as a question, which is a safe
# failure mode (the user can always click the real dashboard button too).
_ACTION_HINTS = re.compile(
    r"\b(run|start|do)\s+(a\s+)?(the\s+)?(morning\s+)?scan\b"
    r"|\bscan\s+(now|today|the\s+market)\b"
    r"|\banalyz[e|ing]\b|\bdeep[\s-]?dive\b|\bresearch\b"
    r"|\bback ?test\b"
    r"|\b(check|show|pull up)\s+(my\s+)?(portfolio|positions|balance)\b"
    r"|\bearnings\b.*\b(summar|result|beat|miss|report)\b"
    r"|\b(summar|explain).*\bearnings\b"
    r"|\b(screen|find|search)\s+(me\s+)?(for\s+)?(stocks|tickers|names|shares)\b"
    r"|\bstocks?\s+(that|with|below|above|under|over)\b"
    r"|\bshow\s+me\s+.*\b(stocks|tickers|oversold|overbought|breakout)\b"
    r"|\bdebate\b|\b(bull|bear)\s?case\b"
    r"|\bnews\s+(link|today|to\s+read)\b|\bwhat.*(should|to)\s+i\s+read\b"
    r"|\b(update|check|show)\s+(me\s+)?(my\s+)?(on\s+)?(my\s+)?portfolio\b"
    r"|\b(yesterday|last\s+\w+day|\d+\s*days?\s*ago)\b.*\bscan\b"
    r"|\bscan\b.*\b(yesterday|last\s+\w+day|\d+\s*days?\s*ago|on\s+\d{4}-\d{2}-\d{2})\b",
    re.I,
)


def _looks_like_action(user_message: str) -> bool:
    return bool(_ACTION_HINTS.search(user_message or ""))


def route(user_message: str, history: list[dict] | None = None) -> dict:
    """First pass: decide whether this needs a dashboard action, a direct
    Ask-XANTHUM grounded answer, or nothing. Returns {"action", "args", "say"}.

    For action "none", "say" is filled in here directly from ask_xanthum.ask()
    — a real, data-grounded answer (the user's own paper trades/positions/
    conviction history, plus a live ticker snapshot if one's named) — rather
    than an ungrounded free-text reply from the routing model itself."""
    if _looks_like_action(user_message):
        messages = [{"role": "system", "content": ROUTE_SYSTEM_PROMPT}]
        for turn in (history or [])[-6:]:
            messages.append({"role": "user" if turn["role"] == "user" else "assistant", "content": turn["text"]})
        messages.append({"role": "user", "content": user_message})

        text = _ask(messages)
        parsed = _extract_json(text)
        if not parsed or "action" not in parsed:
            # Model didn't follow the JSON contract — fall through to a
            # grounded Ask XANTHUM answer rather than failing the whole turn.
            parsed = {"action": "none", "args": {}, "say": ""}
        if parsed["action"] not in TOOLS:
            parsed["action"] = "none"
        parsed.setdefault("args", {})
        parsed.setdefault("say", "")
    else:
        # Skips the routing LLM call entirely — see _looks_like_action's
        # docstring. One network round trip instead of two for every plain
        # question, which is most messages.
        parsed = {"action": "none", "args": {}, "say": ""}

    if parsed["action"] == "none":
        try:
            import ask_xanthum
            result = ask_xanthum.ask(user_message, history=history)
            if result.get("answer"):
                parsed["say"] = result["answer"]
            elif not parsed["say"]:
                parsed["say"] = result.get("error") or "Not sure how to help with that."
        except Exception as e:
            if not parsed["say"]:
                parsed["say"] = f"Couldn't reach Ask XANTHUM's data layer: {e}"

    return parsed


def summarize(user_message: str, action: str, result: dict) -> str:
    """Second pass: turn a raw JSON result into a natural reply.

    2026-09-18: payload cap raised 6000 -> 14000 and max_tokens raised
    700 -> 1800 — per direct instruction, a real analyst-depth answer that
    actually cites the evidence (levels, RSI, debate reasoning) needs both
    more of the real result in context and more room to write it out;
    trimming either was the reason answers felt shallow before."""
    payload = json.dumps(result, default=str)[:14000]
    messages = [
        {"role": "system", "content": SUMMARY_PROMPT},
        {"role": "user", "content": f"User asked: {user_message}\nAction run: {action}\nResult JSON:\n{payload}"},
    ]
    try:
        reply = _ask(messages, max_tokens=1800).strip()
    except Exception as e:
        return f"(Couldn't summarize: {e}) Raw result is shown below."
    try:   # 2026-10-13: check the AI's prices/targets against the numbers in the real result + Street feed
        import fact_guard
        reply, _ = fact_guard.annotate(reply, fact_guard.with_targets(fact_guard.facts_from(result)))
    except Exception:
        pass
    return reply


if __name__ == "__main__":
    if not chatbot_available():
        print(NO_KEY_MESSAGE)
    else:
        r = route("what's the RSI of gold right now and should I be worried")
        print(json.dumps(r, indent=2))
