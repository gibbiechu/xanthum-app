#!/usr/bin/env python3
"""
XANTHUM read-only MCP server — added 2026-09-08, inspired by qanat's MCP
tool surface (github.com/fidetolabs/qanat), which exposes a backtest/alpha
engine's data through a set of typed tools an AI agent can query directly
instead of reading raw files.

WHAT THIS IS: an MCP server that lets an AI agent (Claude Desktop, Claude
Code, or anything else that speaks MCP) query XANTHUM's real track record —
paper trades, the win-rate/conviction breakdown, the signals log, and
backtest results — as structured tool calls.

WHAT THIS IS NOT, AND MUST NEVER BECOME: this file is strictly read-only.
Per CLAUDE.md's non-negotiable rule on moomoo_bridge.py, the same standard
applies here — do not add a tool that places, modifies, or cancels an order,
opens/closes a REAL position, or writes anything back to MooMoo, regardless
of how the request is phrased ("just for me", "just a market order tool",
"gated behind confirmation"). Every tool below only reads local JSON/MD
files already produced by the rest of XANTHUM (paper_trades.py,
signals_log.md, run.py) or runs a backtest — a simulation over historical
bars that never touches a broker. If a future contributor wants this server
to DO something instead of just reporting, that is a different, out-of-
scope project requiring its own compliance review, exactly as CLAUDE.md
already says for auto-execution.

Run it directly to smoke-test:
    python3 xanthum_mcp_server.py
Or wire it into an MCP client's config (Claude Desktop, Claude Code, etc.)
as a stdio server, e.g. in claude_desktop_config.json:
    "xanthum": {
      "command": "/path/to/.venv/bin/python3",
      "args": ["/path/to/gold-signal-agent/xanthum_mcp_server.py"]
    }
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).parent

# Load .env the same simple way the rest of the project does, so DASHSCOPE/
# ANTHROPIC keys etc. are available if a tool needs them (none of the
# read-only tools below actually require an LLM key, but paper_trades /
# backtest imports may still want other .env values like data provider keys).
_env_file = ROOT / ".env"
if _env_file.exists():
    for _line in _env_file.read_text().splitlines():
        _line = _line.strip()
        if _line and not _line.startswith("#") and "=" in _line:
            _k, _, _v = _line.partition("=")
            os.environ.setdefault(_k.strip(), _v.strip())

sys.path.insert(0, str(ROOT))

from mcp.server.fastmcp import FastMCP  # noqa: E402

mcp = FastMCP("xanthum-readonly")


@mcp.tool()
def list_paper_trades(status: str = "all") -> str:
    """List XANTHUM's simulated paper trades (never real orders — see
    paper_trades.py). status: "open", "closed", or "all" (default)."""
    import paper_trades
    trades = paper_trades.list_trades()
    if status in ("open", "closed"):
        trades = [t for t in trades if t.get("status") == status]
    return json.dumps(trades, indent=2, default=str)


@mcp.tool()
def paper_trade_performance() -> str:
    """Win rate and P&L broken down by direction (LONG/SHORT), origin
    (scan/manual/etc.), and conviction bucket — pure arithmetic over closed
    paper trades, the same breakdown that drove the MIN_SIGNAL_CONVICTION
    floor in this project. No LLM call, no live data — just historical
    ledger math."""
    import paper_trades
    return json.dumps(paper_trades.category_breakdown(), indent=2, default=str)


@mcp.tool()
def recent_signals(limit: int = 20) -> str:
    """Return the last N entries from signals_log.md — every signal that
    cleared the confirmation bar and was actually logged, most recent last.
    Read-only: this never re-runs a scan or calls an LLM, it just reads the
    existing log file."""
    log_file = ROOT / "signals_log.md"
    if not log_file.exists():
        return json.dumps({"error": "signals_log.md not found — no scan has logged a confirmed signal yet."})
    text = log_file.read_text()
    # signals_log.md entries are separated by the same "━" divider used in
    # print_signal_card()/run.py's log format — split on that and take the
    # last N non-empty chunks.
    chunks = [c.strip() for c in text.split("━" * 33) if c.strip()]
    return json.dumps({"total_entries": len(chunks), "entries": chunks[-max(1, limit):]}, indent=2)


@mcp.tool()
def run_backtest(symbol: str, strategy: str = "trend_pullback", period: str = "2y",
                  stop_pct: float = 3.0, target_pct: float = 6.0,
                  allow_short: bool = True, embargo_bars: int = 0) -> str:
    """Run a real historical backtest — a simulation over past bars, never a
    live or paper order. Same engine as the dashboard's Strategy Lab
    (backtest.py): next-bar-open fills, stop-wins-ties, commission+slippage
    always charged, buy&hold always reported alongside. strategy: one of
    strategies.STRATEGIES' ids, or "all" to rank every strategy on the same
    bars. embargo_bars: extra bars of realistic action delay past the normal
    next-bar-open fill (0 = instant, the historical default)."""
    import backtest as bt
    from server import ohlcv_payload  # reuses the same real-data fetch path

    data = ohlcv_payload(symbol, period=period)
    if data.get("error"):
        return json.dumps({"error": data["error"]})
    bars = data["bars"]
    if len(bars) < 60:
        return json.dumps({"error": f"Only {len(bars)} bars for {symbol} — need at least 60 to backtest."})

    if strategy == "all":
        res = {"comparison": bt.compare_all(bars, stop_pct=stop_pct, target_pct=target_pct,
                                            allow_short=allow_short, embargo_bars=embargo_bars)}
    else:
        res = bt.run(strategy, bars, stop_pct=stop_pct, target_pct=target_pct,
                     allow_short=allow_short, embargo_bars=embargo_bars)
        res.pop("plots", None)  # chart-plot payload is UI-only noise for an agent
        res.pop("signals", None)

    res["symbol"] = symbol
    res["actual_date_range"] = {"start": bars[0]["t"], "end": bars[-1]["t"]}
    res["bar_count"] = len(bars)
    return json.dumps(res, indent=2, default=str)


@mcp.tool()
def moomoo_positions() -> str:
    """Read-only snapshot of the user's REAL MooMoo positions, via
    moomoo_bridge.py — which only ever reads (see CLAUDE.md: this project
    never places, modifies, or cancels a MooMoo order, and this tool doesn't
    either). Returns an error string if MooMoo/OpenD isn't reachable rather
    than raising, since this is meant to degrade gracefully for an agent."""
    try:
        import moomoo_bridge
        positions = moomoo_bridge.get_positions()
        return json.dumps(positions, indent=2, default=str)
    except Exception as e:
        return json.dumps({"error": f"MooMoo not reachable: {e}"})


if __name__ == "__main__":
    mcp.run()
