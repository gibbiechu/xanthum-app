#!/usr/bin/env python3
"""
earnings_summary.py — added 2026-09-17, copying Moomoo AI's "AI Announcement
Summary" ("drowning in lengthy reports? transform dense corporate filings
and news into concise summaries... earnings insights in 10 seconds").

Honest scope: this is NOT reading the actual 10-Q/8-K/press-release text —
there's no free source for the full filing body wired into this project.
What IS real and free: yfinance's own earnings history (EPS estimate vs.
actual vs. surprise% for the last few reported quarters — the actual beat/
miss numbers) plus the ticker's most recent headlines (which, right around
an earnings date, are almost always about that print). The LLM is told to
summarize ONLY from those real numbers/headlines, explicitly forbidden from
inventing a revenue figure, guidance number, or specific filing detail that
isn't present — same "never fabricate a number" rule ask_xanthum.py already
enforces. Read alongside real numbers, not instead of them.
"""
from __future__ import annotations

import json

SYSTEM_PROMPT = (
    "You write a short, plain-English earnings summary — the kind that takes 10 seconds to read, "
    "like Moomoo's AI Announcement Summary. You are given REAL data only: yfinance's own earnings "
    "history (EPS estimate vs actual vs surprise% for recent quarters) and recent headlines. You do "
    "NOT have the actual filing/press-release text, so do not invent specific revenue figures, "
    "guidance numbers, or filing details that aren't in the data given — if the data doesn't cover "
    "something, say the headlines/EPS history don't cover it rather than guessing. Structure: "
    "(1) one-line beat/miss verdict for the most recent quarter with the real EPS numbers, "
    "(2) the trend across the last few quarters (consistently beating vs. mixed vs. missing), "
    "(3) one line on what the recent headlines suggest about market/analyst reaction, if any are "
    "earnings-relevant. Plain text, no markdown, 4-6 sentences total."
)


def _real_earnings_history(ticker: str, n: int = 4) -> list[dict]:
    """Last n reported quarters' EPS estimate vs actual vs surprise — real
    numbers straight from yfinance, computed nowhere else, never estimated
    or invented in this module. Returns [] (not an error) if yfinance has
    nothing for this ticker — callers treat that as 'no data', not a bug."""
    try:
        import yfinance as yf
        df = yf.Ticker(ticker).get_earnings_history()
        if df is None or df.empty:
            return []
        rows = []
        tail = df.tail(n).iloc[::-1]
        for idx, row in tail.iterrows():
            rows.append({
                "quarter": str(idx)[:10] if idx is not None else None,
                "eps_estimate": row.get("epsEstimate"),
                "eps_actual": row.get("epsActual"),
                "surprise_pct": row.get("surprisePercent"),
            })
        return rows
    except Exception as e:
        print(f"[earnings_summary] earnings history fetch failed for {ticker}: {e!r}")
        return []


def _recent_headlines(ticker: str, limit: int = 5) -> list[str]:
    try:
        import openbb_bridge
        items = openbb_bridge.get_news(ticker, limit=limit) or []
        return [it.get("title") for it in items if it.get("title")]
    except Exception:
        return []


def summarize(ticker: str) -> dict:
    """Returns {"ticker", "summary", "earnings_history", "headlines",
    "provider", "error"}. Fails soft: if there's real earnings history but no
    usable LLM key, still returns the raw numbers with summary=None and a
    plain error, rather than nothing at all — the real data is still useful
    on its own even without the write-up."""
    ticker = (ticker or "").strip().upper()
    if not ticker:
        return {"ticker": None, "summary": None, "earnings_history": [], "headlines": [],
                "provider": None, "error": "No ticker given."}

    history = _real_earnings_history(ticker)
    headlines = _recent_headlines(ticker)

    if not history and not headlines:
        return {"ticker": ticker, "summary": None, "earnings_history": [], "headlines": [],
                "provider": None, "error": f"No earnings history or recent headlines found for {ticker}."}

    payload = json.dumps({"earnings_history": history, "recent_headlines": headlines})
    question = f"Summarize {ticker}'s recent earnings performance from this real data."

    try:
        import ask_xanthum
        provider = ask_xanthum._provider()
        summary = None
        used = None
        if provider in ask_xanthum._OAI_COMPAT:
            summary = ask_xanthum._call_oai_compat(
                provider, question, payload, system_prompt=SYSTEM_PROMPT,
                max_tokens=400, timeout=35, data_label="EARNINGS DATA")
            used = provider if summary else None
        if not summary:
            summary = ask_xanthum._call_anthropic(
                question, payload, system_prompt=SYSTEM_PROMPT,
                max_tokens=400, timeout=35, data_label="EARNINGS DATA")
            used = "anthropic" if summary else used
    except Exception as e:
        summary, used = None, None
        print(f"[earnings_summary] LLM write-up failed for {ticker} (non-fatal, raw data still returned): {e!r}")

    return {
        "ticker": ticker,
        "summary": summary,
        "earnings_history": history,
        "headlines": headlines,
        "provider": used,
        "error": None if summary else "Raw earnings data below — no usable LLM key configured for the write-up.",
    }


if __name__ == "__main__":
    import sys
    tk = sys.argv[1] if len(sys.argv) > 1 else "AAPL"
    print(json.dumps(summarize(tk), indent=2, default=str))
