"""
track_record.py — reads TradingAgents' own built-in decision log
(~/.tradingagents/memory/trading_memory.md, written by the vendored
TradingMemoryLog class every time signal_engine.py runs a debate) and turns
it into a dashboard-ready summary.

This is a SEPARATE, independent record from XANTHUM's own signals_log.md and
Paper Trade ledger — it's TradingAgents grading its own past calls (realized
return + alpha vs benchmark) using the reflection step that already runs on
every propagate(). We're just reading it, never writing to vendor code.
"""
from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path

ROOT = Path(__file__).parent
VENDOR = ROOT / "vendor" / "TradingAgents" / "tradingagents" / "agents" / "utils"


def _load_module(qualified_name: str, filename: str):
    """Load a single vendored module directly by file path, bypassing the
    tradingagents/tradingagents.agents package __init__ chain entirely.

    Why: a normal `import tradingagents.agents.utils.memory` executes
    tradingagents/agents/__init__.py first, which imports every analyst —
    several of those require langchain_core/langgraph. Those are heavy
    dependencies needed for actually running a debate, but reading a
    markdown log file shouldn't require them to be installed. Registering
    the module under its real dotted name in sys.modules first also lets
    memory.py's own `from tradingagents.agents.utils.rating import
    parse_rating` resolve via the cache instead of re-triggering the
    package chain."""
    path = VENDOR / filename
    spec = importlib.util.spec_from_file_location(qualified_name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"could not load {filename}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[qualified_name] = mod
    spec.loader.exec_module(mod)
    return mod


# ROOT-CAUSE FIX 2026-09-26 — the recurring "TradingAgents not available:
# No module named 'tradingagents.graph'; 'tradingagents' is not a package"
# Research/Deep Dive failure. The stubs below used to be LEFT in
# sys.modules forever. A bare types.ModuleType has no __path__, so once
# anything imported this file (opening a case file, the post-scan resolve
# sweep), every later `from tradingagents.graph...` in the same server
# process hit the fake package and failed — while the exact same import
# worked fine run by hand in Terminal. Now: stub only what's missing, load
# the two files, then put sys.modules back exactly as it was. The loaded
# TradingMemoryLog class keeps working (its imports are already bound).
_STUB_NAMES = ("tradingagents", "tradingagents.agents", "tradingagents.agents.utils")
_LOADED_NAMES = ("tradingagents.agents.utils.rating", "tradingagents.agents.utils.memory")
_added_stubs: list[str] = []
_prev_loaded = {n: sys.modules.get(n) for n in _LOADED_NAMES}
try:
    for _pkg in _STUB_NAMES:
        if _pkg not in sys.modules:
            sys.modules[_pkg] = types.ModuleType(_pkg)
            _added_stubs.append(_pkg)
    _load_module("tradingagents.agents.utils.rating", "rating.py")
    _memory_mod = _load_module("tradingagents.agents.utils.memory", "memory.py")
    TradingMemoryLog = _memory_mod.TradingMemoryLog
except Exception:
    TradingMemoryLog = None
finally:
    for _n, _m in _prev_loaded.items():
        if _m is None:
            sys.modules.pop(_n, None)
        else:
            sys.modules[_n] = _m
    for _n in _added_stubs:
        sys.modules.pop(_n, None)


def _config():
    try:
        import signal_engine
        return signal_engine.build_config()
    except Exception:
        # Fall back to the vendored default path if signal_engine's config
        # build fails for any reason (e.g. no API key set yet) — reading the
        # log doesn't need an LLM key, just the same log path.
        from pathlib import Path as _P
        home = _P.home() / ".tradingagents"
        return {"memory_log_path": str(home / "memory" / "trading_memory.md"),
                "memory_log_max_entries": None}


def get_track_record(limit: int | None = 40, ticker: str | None = None) -> dict:
    """Fails soft — always returns a dict, never raises. Empty log or no
    TradingAgents install just means empty lists, not an error."""
    if TradingMemoryLog is None:
        return {"entries": [], "summary": None, "by_ticker": [],
                "note": "TradingAgents not importable — run a debate at least once first."}
    try:
        cfg = _config()
        log = TradingMemoryLog(cfg)
        entries = log.load_entries()
    except Exception as e:
        return {"entries": [], "summary": None, "by_ticker": [], "note": f"Could not read decision log: {e}"}

    resolved = [e for e in entries if not e.get("pending")]
    pending = [e for e in entries if e.get("pending")]

    def _pct(s):
        try:
            return float(str(s).strip().rstrip("%")) / 100.0
        except Exception:
            return None

    wins = losses = 0
    alphas = []
    raws = []
    # Per-ticker win/loss tally — "name and percentage" summary, separate
    # from the aggregate numbers above and from the detailed entry table.
    by_ticker: dict[str, dict] = {}
    for e in resolved:
        raw = _pct(e.get("raw"))
        alpha = _pct(e.get("alpha"))
        tk = e.get("ticker") or "?"
        row = by_ticker.setdefault(tk, {"ticker": tk, "wins": 0, "losses": 0, "flat": 0})
        if raw is not None:
            raws.append(raw)
            if raw > 0:
                wins += 1
                row["wins"] += 1
            elif raw < 0:
                losses += 1
                row["losses"] += 1
            else:
                row["flat"] += 1
        if alpha is not None:
            alphas.append(alpha)

    summary = None
    if resolved:
        summary = {
            "total_resolved": len(resolved),
            "total_pending": len(pending),
            "win_rate": round(wins / len(resolved), 3) if resolved else None,
            "avg_raw_return": round(sum(raws) / len(raws), 4) if raws else None,
            "avg_alpha": round(sum(alphas) / len(alphas), 4) if alphas else None,
            "beat_benchmark_rate": (round(sum(1 for a in alphas if a > 0) / len(alphas), 3)
                                     if alphas else None),
        }

    by_ticker_out = []
    for tk, row in by_ticker.items():
        n = row["wins"] + row["losses"] + row["flat"]
        if n == 0:
            continue
        by_ticker_out.append({
            "ticker": tk, "wins": row["wins"], "losses": row["losses"],
            "win_rate": round(row["wins"] / n, 3), "total": n,
        })
    by_ticker_out.sort(key=lambda r: (r["win_rate"], r["total"]), reverse=True)

    # Most recent first, capped for the dashboard — this can grow unbounded
    # over months of daily scans otherwise.
    # BUG FIXED 2026-09-26: the case file filtered THIS list by ticker, but
    # it was already cut to the 40 newest debates across ALL tickers — so
    # once 40 newer debates existed, an older ticker's history (MDB's
    # 2026-09-18 debate) vanished from its own case file. Filter by ticker
    # first, then apply the cap; casefile.py passes limit=None.
    ordered = list(reversed(entries))
    if ticker:
        ordered = [e for e in ordered if (e.get("ticker") or "").upper() == ticker.upper()]
    if limit:
        ordered = ordered[:limit]
    # Fixed 2026-09-25 per direct feedback: "see back the whole debate and
    # everything not just a one sentence thing". The persistent log actually
    # DOES store the full risk-manager verdict text (`decision`, i.e. the
    # final_trade_decision the debate produced) alongside the reflection —
    # this function was just dropping it before it ever reached the UI, and
    # truncating the reflection itself to 400 chars on top of that. Both are
    # now sent in full; webui.py renders them in a collapsible "full debate"
    # section instead of leaving them out.
    #
    # Honest limit worth knowing: this persistent log never stored the raw
    # bull-case/bear-case/per-analyst text, only the final decision — so for
    # entries older than debate_cache.json's ~2-day window, the full 4-analyst
    # back-and-forth genuinely isn't recoverable, only the risk manager's
    # final verdict + reflection are. See case_file_full_debate() below for
    # the same-day/prior-day path that DOES include the full bull/bear text.
    out_entries = [{
        "date": e.get("date"), "ticker": e.get("ticker"), "rating": e.get("rating"),
        "pending": e.get("pending"), "raw_return": e.get("raw"), "alpha": e.get("alpha"),
        "holding_days": e.get("holding"),
        "decision": e.get("decision") or "",
        "reflection": e.get("reflection") or "",
    } for e in ordered]

    return {"entries": out_entries, "summary": summary, "by_ticker": by_ticker_out, "note": None}


def resolve_all_pending() -> dict:
    """Sweep every pending decision-log entry, regardless of ticker, and
    resolve any that now have enough real price history behind them.

    Why this exists: TradingAgentsGraph._resolve_pending_entries(ticker) only
    ever runs as a side effect of propagate() — i.e. only when THAT SAME
    ticker gets debated again. XANTHUM has no fixed watchlist (see
    CLAUDE.md — the universe is rebuilt fresh every morning from movers/
    Reddit/news), so a one-off scan pick almost never comes back up, and its
    pending entry just sits there forever with no return ever calculated.
    This sweep does the same resolve step but across ALL pending tickers in
    one pass, so a call resolves once enough real trading days have passed —
    not only if the scanner happens to re-pick that exact ticker again.

    Fails soft: any error building the graph or resolving a given ticker is
    swallowed and reported in the returned dict, never raised — this is
    meant to be called opportunistically (e.g. once per morning scan) and
    must never be able to break the scan it's piggybacking on."""
    if TradingMemoryLog is None:
        return {"resolved": 0, "still_pending": 0, "tickers_checked": 0,
                "note": "TradingAgents not importable."}
    try:
        from tradingagents.graph.trading_graph import TradingAgentsGraph
    except Exception as e:
        return {"resolved": 0, "still_pending": 0, "tickers_checked": 0,
                "note": f"Could not import TradingAgentsGraph: {e}"}
    try:
        import signal_engine
        cfg = signal_engine.build_config()
        analysts = signal_engine.selected_analysts()
    except Exception as e:
        return {"resolved": 0, "still_pending": 0, "tickers_checked": 0,
                "note": f"Could not build config: {e}"}

    try:
        log = TradingMemoryLog(cfg)
        before = {(e["date"], e["ticker"]) for e in log.get_pending_entries()}
        tickers = sorted({e["ticker"] for e in log.get_pending_entries()})
    except Exception as e:
        return {"resolved": 0, "still_pending": 0, "tickers_checked": 0,
                "note": f"Could not read pending entries: {e}"}

    if not tickers:
        return {"resolved": 0, "still_pending": 0, "tickers_checked": 0, "note": None}

    try:
        # Building the graph sets up config/memory_log/reflector — it does
        # NOT run the debate pipeline, so this is cheap; the only real work
        # (and only LLM calls) happen inside _resolve_pending_entries for
        # entries that actually have price data available now.
        ta = TradingAgentsGraph(debug=False, config=cfg, selected_analysts=analysts)
    except Exception as e:
        return {"resolved": 0, "still_pending": 0, "tickers_checked": 0,
                "note": f"Could not build TradingAgentsGraph: {e}"}

    checked = 0
    for tk in tickers:
        try:
            ta._resolve_pending_entries(tk)
            checked += 1
        except Exception:
            continue  # this ticker's resolve failed — leave it pending, try again next sweep

    after = {(e["date"], e["ticker"]) for e in log.get_pending_entries()}
    resolved_count = len(before - after)
    return {"resolved": resolved_count, "still_pending": len(after),
            "tickers_checked": checked, "note": None}


if __name__ == "__main__":
    import json
    print(json.dumps(get_track_record(), indent=2))
