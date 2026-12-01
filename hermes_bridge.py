#!/usr/bin/env python3
"""
Hermes bridge — the orchestration layer for XANTHUM.

Wraps Hermes Agent (github.com/NousResearch/hermes-agent, MIT license,
Nous Research), a real open-source autonomous-agent runtime, in two roles:

1. Batch orchestrator for the morning scan. Each ticker's full read
   (data fetch + TradingAgents debate) runs as an independent job on a
   bounded thread pool — this is the "job queue -> background workers"
   layer described in the architecture: nothing blocks on a single slow
   ticker, and a hard cap keeps total concurrent LLM calls (and therefore
   Anthropic API spend) predictable no matter how big the scan universe
   gets. This part uses plain concurrent.futures, following the exact
   pattern Hermes' own batch_runner.py uses for isolated concurrent
   AIAgent tasks (see: hermes-agent.nousresearch.com/docs/guides/python-library).

2. Live macro/news triage agent. A single Hermes AIAgent instance, given
   only the "web" toolset (no terminal, no browser automation, no file
   access — nothing that could touch this machine or place a trade), that
   does a real live web-search-backed sanity check on breaking macro news
   for the day's top candidates. This is a genuine upgrade over intel.py's
   `macro_risk_flag()`, which is a static day-of-month heuristic (assumes
   FOMC/CPI/NFP land on their usual calendar slots) — Hermes actually
   searches for what's scheduled or breaking *this specific week*.

INSTALL:
    pip install git+https://github.com/NousResearch/hermes-agent.git

REQUIRES (one of):
    OPENROUTER_API_KEY   (Hermes' default routing — works with any model)
    ANTHROPIC_API_KEY    (already set for TradingAgents — direct provider access)

Everything in this module fails soft: if hermes-agent isn't installed, or
no usable API key is configured, or a job/agent call errors, callers get
None/[] back and the rest of the pipeline (which doesn't depend on Hermes)
keeps working exactly as before.

This module is analysis/orchestration-only. It never places or suggests
placing an order, and the triage agent is explicitly denied terminal and
browser-automation toolsets.
"""
from __future__ import annotations

import concurrent.futures
import os
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).parent

_env_file = ROOT / ".env"
if _env_file.exists():
    for _line in _env_file.read_text().splitlines():
        _line = _line.strip()
        if _line and not _line.startswith("#") and "=" in _line:
            _k, _, _v = _line.partition("=")
            os.environ.setdefault(_k.strip(), _v.strip())

DEFAULT_MODEL = os.environ.get("HERMES_MODEL", "anthropic/claude-sonnet-4.6")
MAX_WORKERS = int(os.environ.get("HERMES_MAX_WORKERS", "4"))
JOB_TIMEOUT_S = float(os.environ.get("HERMES_JOB_TIMEOUT_S", "90"))

_AIAgent = None
_hermes_import_error: str | None = None


def _get_ai_agent_cls():
    global _AIAgent, _hermes_import_error
    if _AIAgent is not None:
        return _AIAgent
    try:
        from run_agent import AIAgent  # provided by the hermes-agent package
        _AIAgent = AIAgent
        return _AIAgent
    except Exception as e:
        _hermes_import_error = str(e)
        return None


def hermes_available() -> bool:
    has_key = bool(
        os.environ.get("OPENROUTER_API_KEY")
        or os.environ.get("ANTHROPIC_API_KEY")
        or os.environ.get("OPENAI_API_KEY")
    )
    # 2026-10-12: do NOT import the Hermes agent runtime (vendor/HermesAgent/run_agent — a full autonomous agent with
    # terminal/browser/node tooling) just to decide whether to use a thread pool. run_batch is plain
    # concurrent.futures and macro_triage runs on Qwen; the agent is only loaded if MACRO_TRIAGE_PROVIDER=hermes.
    # Suspect for the macOS XProtect "scripted malware" kill at 10:00:19 on 2026-10-12 (mid-scan).
    if os.environ.get("MACRO_TRIAGE_PROVIDER", "qwen") != "hermes":
        return True
    return has_key and _get_ai_agent_cls() is not None


# ---------------------------------------------------------------------------
# 1. Batch orchestrator — bounded concurrent job runner for the morning scan
# ---------------------------------------------------------------------------

def run_batch(tickers: list[str], job_fn: Callable[[str], Any],
              max_workers: int = MAX_WORKERS,
              timeout_s: float = JOB_TIMEOUT_S) -> dict[str, Any]:
    """Run `job_fn(ticker)` for every ticker on a bounded thread pool.

    Returns {ticker: result_or_None}. A ticker that errors or times out gets
    None rather than taking down the whole batch — same fail-soft contract
    as every other bridge in this project. This is the async job-queue /
    background-worker layer from the architecture: the morning scan no
    longer runs one slow TradingAgents debate after another in serial.
    """
    results: dict[str, Any] = {t: None for t in tickers}
    if not tickers:
        return results

    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
        future_to_ticker = {pool.submit(job_fn, t): t for t in tickers}
        for future in concurrent.futures.as_completed(future_to_ticker, timeout=None):
            ticker = future_to_ticker[future]
            try:
                results[ticker] = future.result(timeout=timeout_s)
            except Exception as e:
                results[ticker] = None
                print(f"  [hermes_bridge] job failed for {ticker}: {e}")
    return results


# ---------------------------------------------------------------------------
# 2. Macro / news triage agent — real live web search, not a static heuristic
# ---------------------------------------------------------------------------

def macro_triage(tickers: list[str], max_iterations: int = 4) -> str | None:
    """Live macro/company news check, once per scan. Runs on QWEN (DashScope) with its built-in
    web search (enable_search) — no Claude spend. Returns plain-text bullets, or None if unavailable.
    Set MACRO_TRIAGE_PROVIDER=hermes to use the old Hermes/Claude agent instead."""
    if os.environ.get("CLAUDE_MACRO_TRIAGE", "1") != "1":
        return None
    prompt = ("Search for real, current news (not speculation) on any major macro events (Fed/FOMC, CPI, NFP, other "
              "scheduled releases) in the next 7 days, and any company-specific breaking news or earnings surprises "
              f"for these tickers: {', '.join(tickers[:10])}. Reply with a short plain-text bullet list, one line per "
              "item you actually found, with the date. If nothing notable, say so explicitly rather than guessing.")
    if os.environ.get("MACRO_TRIAGE_PROVIDER", "qwen") != "hermes":
        key = os.environ.get("DASHSCOPE_API_KEY")
        if not key:
            return None
        try:
            import requests
            r = requests.post(
                "https://dashscope-intl.aliyuncs.com/compatible-mode/v1/chat/completions",
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                json={"model": os.environ.get("QWEN_MACRO_MODEL", "qwen-plus"), "enable_search": True,
                      "max_tokens": 700, "messages": [{"role": "user", "content": prompt}]},
                timeout=60)
            r.raise_for_status()
            return (r.json()["choices"][0]["message"]["content"] or "").strip() or None
        except Exception as e:
            print(f"  [hermes_bridge] qwen macro_triage failed: {e}")
            return None
    try:
        import claude_budget
        if not claude_budget.allow("hermes"):
            return None
        claude_budget.record("hermes")
    except Exception:
        pass
    AIAgent = _get_ai_agent_cls()
    if AIAgent is None:
        return None
    try:
        agent = AIAgent(model=DEFAULT_MODEL, quiet_mode=True, skip_memory=True, skip_context_files=True,
                        enabled_toolsets=["web"], disabled_toolsets=["terminal", "browser"],
                        max_iterations=max_iterations)
        return agent.chat(prompt)
    except Exception as e:
        print(f"  [hermes_bridge] macro_triage failed: {e}")
        return None


def _print_status() -> None:
    print(f"Hermes available: {hermes_available()}")
    if _hermes_import_error:
        print(f"  import error: {_hermes_import_error}")
        print("  install with: pip install git+https://github.com/NousResearch/hermes-agent.git")
    print(f"  model: {DEFAULT_MODEL}   max_workers: {MAX_WORKERS}")


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        _print_status()
        sys.exit(0)
    tks = [t.upper() for t in sys.argv[1].split(",")]
    print(macro_triage(tks) or "(hermes unavailable or returned nothing)")
