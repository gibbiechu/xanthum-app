#!/usr/bin/env python3
"""Run TradingAgents multi-agent analysis on a stock ticker (or a list from
the scanner).

Usage:
    python signal_engine.py META              # single ticker, today
    python signal_engine.py NVDA 2026-07-17   # ticker + date
    python signal_engine.py --watchlist        # tickers pinned in watchlist.json
    python signal_engine.py --tickers META,NVDA,TSLA   # ad-hoc list (used by scanner.py)

Converted from the gold version: previously this ran against GLD as a proxy
for gold futures (GC1!), with chart technicals coming from ATLAS/TradingView
for the futures contract itself. That gold-only framing is gone — this now
runs directly against whatever US equity ticker is passed in, no proxy layer
needed. All of TradingAgents' fundamentals/sentiment/news/technical analyst
debate logic, the bull-vs-bear researcher round, and the risk-manager final
call are unchanged.
"""
import sslfix  # noqa: F401  — must be first: fixes macOS SSL cert verification

import json
import logging
import os
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).parent

# Load .env if present (simple parser, no dependency)
env_file = ROOT / ".env"
if env_file.exists():
    for line in env_file.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, _, v = line.partition("=")
            os.environ.setdefault(k.strip(), v.strip())

TA_IMPORT_ERROR: str | None = None
# 2026-10-03: the pip "editable" install pointed at the OLD folder (gold-signal-agent) after the project was
# renamed, so `import tradingagents` failed and EVERY debate silently failed ("No module named 'tradingagents'").
# Self-heal: always put the vendored copy next to this file on sys.path FIRST, so a renamed/moved folder or a
# stale pip install can never take the debates down again.
import sys as _sys
_VENDOR_TA = str(ROOT / "vendor" / "TradingAgents")
if (ROOT / "vendor" / "TradingAgents" / "tradingagents").is_dir() and _VENDOR_TA not in _sys.path:
    _sys.path.insert(0, _VENDOR_TA)
try:
    from tradingagents.graph.trading_graph import TradingAgentsGraph
    from tradingagents.default_config import DEFAULT_CONFIG
except Exception as _e:  # was `except ImportError` — too narrow. A version
    # mismatch inside the vendored package (AttributeError, etc.) wasn't an
    # ImportError and would have propagated instead of degrading gracefully.
    # Broadening this to Exception AND actually keeping the message (instead
    # of discarding it) is what let us find out WHY a debate silently wasn't
    # running instead of just seeing "No debate has been run yet" with no
    # way to diagnose it.
    TradingAgentsGraph = None
    DEFAULT_CONFIG = None
    TA_IMPORT_ERROR = f"{type(_e).__name__}: {_e}"

# Fail-fast on optional network sources that are commonly blocked/slow, so a
# single unreachable vendor can't add 30s hangs per ticker. These are best-
# effort monkeypatches — wrapped so a library version change can't break us.
for _mod, _attr, _val in (
    ("tradingagents.dataflows.polymarket", "REQUEST_TIMEOUT", 5),
    ("tradingagents.dataflows.fred", "REQUEST_TIMEOUT", 5),
):
    try:
        import importlib
        setattr(importlib.import_module(_mod), _attr, _val)
    except Exception:
        pass


def build_config() -> dict:
    cfg = DEFAULT_CONFIG.copy()
    provider = os.environ.get("LLM_PROVIDER")
    if not provider:
        if os.environ.get("ANTHROPIC_API_KEY"):
            provider = "anthropic"
        elif os.environ.get("OPENAI_API_KEY"):
            provider = "openai"
        elif os.environ.get("DEEPSEEK_API_KEY"):
            provider = "deepseek"
        else:
            sys.exit("No LLM API key found. Set one in .env (see .env.example).")
    cfg["llm_provider"] = provider
    if os.environ.get("DEEP_THINK_LLM"):
        cfg["deep_think_llm"] = os.environ["DEEP_THINK_LLM"]
    if os.environ.get("QUICK_THINK_LLM"):
        cfg["quick_think_llm"] = os.environ["QUICK_THINK_LLM"]
    cfg["max_debate_rounds"] = int(os.environ.get("MAX_DEBATE_ROUNDS", "2"))
    # 2026-10-21: "Recursion limit of 100 reached" — analysts looping on tool calls (slow/failed data tools) used up the
    # graph's 100 steps. Give the graph more room; the debate itself is still capped by max_debate_rounds.
    cfg["max_recur_limit"] = int(os.environ.get("TA_RECURSION_LIMIT", "250"))
    # 2026-10-19: SDK-level retries with backoff for every debate call (timeouts / 429 / 5xx) so one slow
    # reply no longer kills a whole debate. Set LLM_MAX_RETRIES=0 to turn off.
    try:
        cfg["llm_max_retries"] = int(os.environ.get("LLM_MAX_RETRIES", "5"))
    except Exception:
        pass
    # #1 — checkpoint resume: a debate that crashes partway (rate limit, API
    # timeout — exactly what we've hit before this session) resumes from the
    # last completed LangGraph node instead of burning the whole run again.
    # Opt-out via CHECKPOINT_ENABLED=false in .env if it's ever unwanted.
    cfg["checkpoint_enabled"] = os.environ.get("CHECKPOINT_ENABLED", "true").strip().lower() not in (
        "0", "false", "no", "off")
    # US equities benchmark for the decision log's alpha calculation — the
    # vendored default is None (falls back to a per-market suffix guess);
    # pin it explicitly so "alpha vs SPY" in the track record is guaranteed
    # correct rather than inferred.
    cfg.setdefault("benchmark_ticker", None)
    if not cfg.get("benchmark_ticker"):
        cfg["benchmark_ticker"] = os.environ.get("BENCHMARK_TICKER", "SPY")
    return cfg


def selected_analysts() -> tuple[str, ...]:
    """Which analyst legs to run. Defaults to the full four-analyst debate
    (market technicals + social sentiment + news + fundamentals). If some
    external data sources (StockTwits/Reddit/FRED/Polymarket) are blocked or
    slow on your network, you can slim it down via .env, e.g.
    TA_ANALYSTS=market,fundamentals for the fast/reliable pair."""
    raw = os.environ.get("TA_ANALYSTS", "market,social,news,fundamentals")
    return tuple(a.strip() for a in raw.split(",") if a.strip())


def analyze(ticker: str, on_date: str, quiet: bool = False):
    if TradingAgentsGraph is None:
        if not quiet:
            print(
                "TradingAgents not installed — skipping multi-agent debate for "
                f"{ticker}. Run ./setup.sh (or: pip install ./vendor/TradingAgents "
                "inside the venv) to enable it. Falling back to chart-only signal."
            )
        return None
    if not quiet:
        print(f"\n{'=' * 60}\n  TradingAgents: {ticker} @ {on_date}\n{'=' * 60}")
    ta = TradingAgentsGraph(debug=False, config=build_config(), selected_analysts=selected_analysts())
    _, decision = ta.propagate(ticker, on_date)
    if not quiet:
        print("\n--- FINAL DECISION ---")
        print(decision)
    return decision


# Cheap-provider model defaults for the cost-saver escalation path in
# run.py — only used when explicitly requested via provider_override, never
# the default path. Overridable per-provider so a pricing/model-name change
# doesn't require editing code, just .env. Added "qwen" 2026-09-07 alongside
# the existing DeepSeek defaults — qwen-plus/qwen-turbo are DashScope's
# international-endpoint model names as of Sept 2026; override via
# QWEN_DEEP_THINK_LLM/QWEN_QUICK_THINK_LLM if Alibaba renames them.
_COST_SAVER_MODEL_DEFAULTS = {
    "deepseek": {
        "deep_think_llm": os.environ.get("DEEPSEEK_DEEP_THINK_LLM", "deepseek-chat"),
        "quick_think_llm": os.environ.get("DEEPSEEK_QUICK_THINK_LLM", "deepseek-chat"),
    },
    "qwen": {
        "deep_think_llm": os.environ.get("QWEN_DEEP_THINK_LLM", "qwen-plus"),
        "quick_think_llm": os.environ.get("QWEN_QUICK_THINK_LLM", "qwen-turbo"),
    },
}


def analyze_full(ticker: str, on_date: str, provider_override: str | None = None, models: dict | None = None) -> dict | None:
    """Like analyze(), but returns the full debate state (rating, bull/bear
    case, per-analyst reports) instead of just the final rating string. Used
    by run.py to merge TradingAgents' call into the daily signal cards.
    Returns None if TradingAgents isn't installed or the run errors out
    (never raises — a single ticker failing shouldn't kill the whole scan).

    provider_override: when set (e.g. "deepseek"), runs this one debate on
    that provider instead of whatever build_config() would otherwise pick —
    used by run.py's cost-saver escalation path. Leave None for normal use;
    that's the exact same behavior as before this parameter existed."""
    if TradingAgentsGraph is None:
        return {"ticker": ticker, "error": f"TradingAgents not available: "
                f"{TA_IMPORT_ERROR or 'vendor/TradingAgents not found — see kronos_bridge.py-style setup instructions in CLAUDE.md'}"}
    try:
        cfg = build_config()
        if provider_override:
            cfg["llm_provider"] = provider_override
            defaults = _COST_SAVER_MODEL_DEFAULTS.get(provider_override)
            if defaults:
                cfg["deep_think_llm"] = defaults["deep_think_llm"]
                cfg["quick_think_llm"] = defaults["quick_think_llm"]
        if models:   # 2026-10-19: retry path — a different model has its own rate limit
            cfg.update({k: v for k, v in models.items() if k in ("deep_think_llm", "quick_think_llm") and v})
        ta = TradingAgentsGraph(debug=False, config=cfg, selected_analysts=selected_analysts())
        # XANTHUM's own evidence (scenario base rates, notable-voices posts,
        # insider/congress/analyst flows) goes INTO the debate, added
        # 2026-09-26 — see debate_context.py. Fail-soft: any error just means
        # the debate runs exactly as it did before.
        xctx = ""
        if os.environ.get("DEBATE_XANTHUM_CONTEXT", "1").strip().lower() not in ("0", "false", "off"):
            try:
                import debate_context
                xctx = debate_context.build(ticker)
            except Exception as e:
                logging.getLogger(__name__).warning("debate_context failed for %s: %s", ticker, e)
        final_state, rating = ta.propagate(ticker, on_date, extra_context=xctx)
        debate = final_state.get("investment_debate_state", {}) or {}
        risk_debate = final_state.get("risk_debate_state", {}) or {}
        return {
            "xanthum_context": xctx,
            "instrument_context": final_state.get("instrument_context", ""),
            "ticker": ticker,
            "rating": rating,  # one of Buy / Overweight / Hold / Underweight / Sell
            "final_trade_decision": final_state.get("final_trade_decision", ""),
            # Kept FULL (not pre-truncated) as of 2026-09-22 — this used to
            # slice to the last 800 chars here, then run.py's signal-card
            # builder sliced THAT to the first 500 chars for display, and the
            # two truncations stacking cut the text from both ends: it
            # started mid-word ("rything" instead of "everything") AND
            # ended mid-sentence, right before the debate's own "Final
            # Verdict" conclusion. One truncation, done once, at display
            # time in run.py, on a clean word boundary — see
            # _excerpt_debate_text() there.
            "bull_case": debate.get("bull_history") or "",
            "bear_case": debate.get("bear_history") or "",
            "judge_decision": debate.get("judge_decision", ""),
            "market_report": final_state.get("market_report", ""),
            "sentiment_report": final_state.get("sentiment_report", ""),
            "news_report": final_state.get("news_report", ""),
            "fundamentals_report": final_state.get("fundamentals_report", ""),
            # Captured 2026-09-21 so finalize_with_claude() below can rebuild
            # the EXACT inputs the Portfolio Manager saw, without re-running
            # any analyst or debate step.
            "investment_plan": final_state.get("investment_plan", ""),
            "trader_investment_plan": final_state.get("trader_investment_plan", ""),
            "risk_debate_history": risk_debate.get("history", ""),
            "risk_aggressive_history": risk_debate.get("aggressive_history", ""),
            "risk_conservative_history": risk_debate.get("conservative_history", ""),
            "risk_neutral_history": risk_debate.get("neutral_history", ""),
        }
    except Exception as e:
        return {"ticker": ticker, "error": str(e)}


def finalize_with_claude(ta: dict, interesting: bool = True) -> dict | None:
    """Re-runs ONLY the Portfolio Manager's final synthesis step on Claude,
    reusing the analyst reports + bull/bear debate + risk debate that a
    cheaper provider (Qwen/DeepSeek) already produced in `ta` (from
    analyze_full above). This is deliberately NOT a second full debate: the
    four analysts, the bull-vs-bear researcher round, and the risk-manager
    round are the expensive, many-round parts of a TradingAgents run and
    stay on the cheap provider. Only the last step — reading that finished
    debate and picking Buy/Overweight/Hold/Underweight/Sell — gets handed to
    Claude, as a single extra completion.

    Added 2026-09-21 per direct instruction: "real money, no joke, must be
    quality signals" — the cheap-provider-only mode (COST_SAVER_NO_ESCALATE)
    was found to unreliably emit the exact rating format the parser expects,
    which silently defaulted ambiguous cases to Hold and capped conviction.
    Rather than re-enable full-Claude escalation (killing the cost saving)
    this puts Claude ONLY at the one step where a wrong read costs real
    money: the final call. Returns None (never raises) on any failure, so a
    ticker's cheap-provider rating is used unchanged if this step errors —
    a missing improvement, not a crash.
    """
    if TradingAgentsGraph is None or not ta or ta.get("error"):
        return None
    try:
        import claude_budget
        # Qwen decides. Claude is only asked when Qwen's verdict is Hold (or unreadable) — the final call is handed to Claude then.
        # CLAUDE_FINALIZE_MODE=hold (default) | all | actionable
        mode = os.environ.get("CLAUDE_FINALIZE_MODE", "hold")
        rating = str(ta.get("rating") or ta.get("decision") or ta.get("final_decision") or "").lower()[:300]
        actionable = any(w in rating for w in ("buy", "overweight", "sell", "underweight"))
        if (mode == "hold" and (actionable or not interesting)) or (mode == "actionable" and not actionable and rating):
            return None   # Hold mode: only an 'interesting' Hold (see run._hold_worth_claude) is handed to Claude
        if not claude_budget.allow("finalize"):
            return None
        claude_budget.record("finalize")
    except Exception:
        pass
    try:
        from tradingagents.agents.managers.portfolio_manager import create_portfolio_manager
        from tradingagents.llm_clients import create_llm_client

        if not os.environ.get("ANTHROPIC_API_KEY"):
            return None  # no Claude key configured — leave the cheap rating as-is

        claude_model = os.environ.get("CLAUDE_FINALIZE_MODEL", "claude-sonnet-4-6")
        claude_llm = create_llm_client(provider="anthropic", model=claude_model).get_llm()
        portfolio_manager = create_portfolio_manager(claude_llm)

        pm_state = {
            "company_of_interest": ta.get("ticker", ""),
            "past_context": "",
            # Same instrument context (incl. the XANTHUM evidence block) the
            # cheap-provider run saw, so Claude's final call weighs it too.
            "instrument_context": ta.get("instrument_context", ""),
            "investment_plan": ta.get("investment_plan", ""),
            "trader_investment_plan": ta.get("trader_investment_plan", ""),
            "market_report": ta.get("market_report", ""),
            "sentiment_report": ta.get("sentiment_report", ""),
            "news_report": ta.get("news_report", ""),
            "fundamentals_report": ta.get("fundamentals_report", ""),
            "risk_debate_state": {
                "history": ta.get("risk_debate_history", ""),
                "aggressive_history": ta.get("risk_aggressive_history", ""),
                "conservative_history": ta.get("risk_conservative_history", ""),
                "neutral_history": ta.get("risk_neutral_history", ""),
                "judge_decision": "",
                "current_aggressive_response": "",
                "current_conservative_response": "",
                "current_neutral_response": "",
                "count": 1,
            },
        }
        result = portfolio_manager(pm_state)
        final_trade_decision = result.get("final_trade_decision", "")
        if not final_trade_decision:
            return None

        from tradingagents.graph.signal_processing import SignalProcessor
        rating = SignalProcessor().process_signal(final_trade_decision)

        finalized = dict(ta)
        try:   # Claude-vs-Qwen forward test log (verdict_compare.py grades it later)
            import verdict_compare
            verdict_compare.log(ta.get("ticker") or ta.get("symbol"), ta.get("rating"), rating)
        except Exception:
            pass
        finalized["qwen_rating"] = ta.get("rating")
        finalized["rating"] = rating
        finalized["final_trade_decision"] = final_trade_decision
        finalized["finalized_by"] = "claude"
        return finalized
    except Exception as e:
        logging.getLogger(__name__).warning("finalize_with_claude failed, keeping cheap-provider rating: %s", e)
        return None


def main() -> None:
    args = sys.argv[1:]
    today = date.today().isoformat()

    if not args or args[0] == "--watchlist":
        wl = json.loads((ROOT / "watchlist.json").read_text())
        tickers = wl.get("stocks", []) or wl.get("tradingagents_tickers", [])
        if not tickers:
            sys.exit("watchlist.json has no pinned tickers — run scanner.py for the dynamic daily scan instead.")
        for t in tickers:
            analyze(t, today)
    elif args[0] == "--tickers":
        tickers = [t.strip().upper() for t in args[1].split(",") if t.strip()]
        for t in tickers:
            analyze(t, today)
    else:
        ticker = args[0].upper()
        on_date = args[1] if len(args) > 1 else today
        analyze(ticker, on_date)


if __name__ == "__main__":
    main()
