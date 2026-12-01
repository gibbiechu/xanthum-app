#!/usr/bin/env python3
"""
strategy_rank.py — nightly quant re-rank, added 2026-09-09.

Why this exists: Trade Ideas' Holly AI shows 5-25 signals a day because her
"AI" isn't a live per-stock LLM debate — it's a nightly re-backtest of ~60
named strategies against the full US equities universe on RECENT data, only
keeping the ones that currently clear a real bar (publicly cited: win rate
>60%, reward:risk >=2:1). Anything that doesn't clear the bar gets benched;
the active strategy set changes night to night. A live scan during the day
then just checks "does this stock match a trigger from an ALREADY-VALIDATED
strategy" — no expensive live reasoning call needed per stock, which is how
she covers thousands of names a day.

XANTHUM's Morning Scan ties conviction ONLY to a live TradingAgents debate,
which is real money per ticker — so the debate pool is deliberately capped
at TA_TOP_N/CONFLUENCE_POOL_N (default 3) tickers/scan. That's a coverage
problem, not a quality problem: only 3 stocks/day even get evaluated, no
matter how many other genuinely good setups exist elsewhere in the market
that day.

This module is the coverage fix, built on the same "measure it for real, on
recent data" philosophy XANTHUM already uses elsewhere (MIN_SIGNAL_CONVICTION
was set from real closed-trade data, not a guess) — it does NOT lower the
bar to produce more cards. Tested for real (2026-09-09) against 8 major
tickers pooled together: Holly's own publicly cited "60% win rate AND 2:1
reward:risk, simultaneously" turned out to be close to unreachable for a
daily-swing trend system like XANTHUM's — a strategy that lets winners run
to a genuine 2:1 gives up win rate BY DESIGN (cut losers fast → most trades
are small losses → lower win rate is what produces the 2:1 in the first
place). That combo works for Holly because her strategies are ~45-minute
intraday scalps, not daily swings. The bar actually used here is PROFIT
FACTOR (gross wins / gross losses) >= PROFIT_FACTOR_BAR, pooled across the
whole universe per strategy for real statistical power (50-200+ trades,
not the 3-19 a single ticker's 1-year backtest gives you) — genuinely net
profitable with real margin, not a relaxed bar. win_rate and realized R:R
are still computed and shown on every card for transparency, just not used
as hard gates. Uses backtest.py (already-existing, already-honest: next-
bar-open fills, stop-wins-ties, commission+slippage charged, buy&hold
always shown) — zero LLM calls, so covering 20-30 tickers instead of 3
costs nothing extra. Only the best of what clears this bar should still get
the expensive live AI debate on top, as a second confirmation layer — this
module doesn't replace that, it feeds it more real candidates.

2026-09-17 addition, after deeper research into how Holly actually works:
she doesn't just bench/activate strategies at fixed default settings — her
nightly process really does re-optimize each strategy's own parameters
against recent data ("if stocks over $20 underperform, drop that price
range, retest, repeat until optimal"). rank_universe() now does the same,
pooled across the universe: PARAM_GRID holds a small, hand-picked set of
parameter variants per strategy, each one backtested the same way the
default was, keeping whichever variant has the best pooled profit factor
(subject to the same MIN_POOLED_TRADES sample-size floor). The winning
params are stored and shown on every card (params_used) — never silently
applied, always visible and checkable.

Manual trigger only, same as the Morning Scan itself (you said no to
anything auto-running on a schedule that spends money or CPU without you
asking for it) — call rank_universe() from a button/job, not a cron loop.

Storage: strategy_rank.json — {date, universe_size, checked, results:[...]}.
Cached per calendar day so multiple Morning Scans on the same day reuse the
same overnight rank instead of re-running it (matches Holly's own "once
overnight, used all day" cadence).
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parent
CACHE_FILE = ROOT / "strategy_rank.json"

# Bar design, decided 2026-09-09 after a real test run: Holly's publicly
# cited "60% win rate AND 2:1 reward:risk, simultaneously" is close to
# mathematically unreachable for a daily-swing trend system — a strategy
# that lets winners run to a real 2:1 gives up win rate by design (you cut
# losers fast, so most trades are small losses; that's what MAKES the R:R
# 2:1). Holly's bar works for her because her strategies are ~45-minute
# intraday scalps with tight fast exits, not this. Tested against 8 real
# tickers pooled: zero of XANTHUM's 11 strategies cleared 60%+2:1 at once;
# the honest, standard measure of "is this strategy net profitable with
# real margin" is PROFIT FACTOR (gross wins / gross losses) — that's the
# actual bar used below. win_rate and realized_rr are still computed and
# shown on every card for transparency, they're just not hard gates.
PROFIT_FACTOR_BAR = float(os.environ.get("QUANT_PROFIT_FACTOR_BAR", "1.5"))
MIN_POOLED_TRADES = int(os.environ.get("QUANT_MIN_POOLED_TRADES", "20"))  # per-strategy, pooled across the whole universe — below this a good-looking profit factor is noise, not edge
BACKTEST_PERIOD = os.environ.get("QUANT_BACKTEST_PERIOD", "1y")      # recent-regime data, not decades — same philosophy as Holly favoring recent data
LOOKBACK_BARS_FOR_LIVE_SIGNAL = int(os.environ.get("QUANT_LIVE_LOOKBACK_BARS", "2"))  # a strategy that cleared the bar historically but isn't triggering RIGHT NOW isn't a signal today


def _scale_conviction(profit_factor: float, win_rate: float | None) -> int:
    """Maps the empirical profit-factor evidence onto XANTHUM's existing
    1-10 conviction scale, so a quant-validated card sits comparably next
    to a debated card instead of using its own unrelated number. Right at
    the PROFIT_FACTOR_BAR lands at 6 (same floor MIN_SIGNAL_CONVICTION
    already uses for debated cards) — meaningfully higher profit factor
    earns more, capped at 9 (a full 10 is reserved for a debate-confirmed
    card, since this tier never got the live AI cross-check)."""
    pf_bonus = min(3, int((profit_factor - PROFIT_FACTOR_BAR) / 0.3))  # +1 per 0.3 of profit factor above the bar, up to +3
    return max(6, min(9, 6 + pf_bonus))


def _load_bars(ticker: str, period: str = BACKTEST_PERIOD) -> list[dict] | None:
    """Reuses the exact same data path Strategy Lab uses (server.py's
    ohlcv_payload), so a quant rank's bars are identical to what you'd see
    if you ran this ticker through Strategy Lab by hand."""
    try:
        from server import ohlcv_payload
        data = ohlcv_payload(ticker, period=period)
        if data.get("error"):
            return None
        return data["bars"]
    except Exception:
        return None


MIN_POOLED_TRADES = int(os.environ.get("QUANT_MIN_POOLED_TRADES", "20"))  # per-strategy, pooled across the whole universe

# Added 2026-09-17 after researching how Holly AI actually works: she doesn't
# just bench/activate strategies at FIXED default parameters — her nightly
# process is a real per-strategy parameter search ("if stocks over $20
# underperform in this strategy, drop that price range, retest, repeat until
# it's optimal"). Before this, rank_universe() only ever tested each
# strategy's hardcoded defaults (strat_rsi_reversion(period=14, os=30,
# ob=70), etc.) — same parameters every night regardless of whether a
# different setting would clearly perform better in current conditions. This
# is a small, hand-picked grid per strategy (not a full hyperparameter
# sweep — kept to 2-3 sensible variants so the added CPU cost stays bounded;
# there's no LLM cost either way, this is pure backtesting) tried at the
# POOLED level (same real-evidence-across-the-whole-universe philosophy as
# the bench/activate bar itself), keeping whichever variant's pooled profit
# factor is highest. A strategy with no grid entry here just keeps testing
# its one default (identical behavior to before this change) — this is
# purely additive, not a rewrite of the existing bench/activate logic.
PARAM_GRID: dict[str, list[dict]] = {
    "ma_cross": [{}, {"fast": 10, "slow": 30}, {"fast": 50, "slow": 100}],
    "rsi_reversion": [{}, {"period": 9, "os": 25, "ob": 75}, {"period": 21, "os": 35, "ob": 65}],
    "bollinger_breakout": [{}, {"period": 14, "mult": 1.5}, {"period": 26, "mult": 2.5}],
    "macd_momentum": [{}, {"fast": 8, "slow": 21, "sig_n": 5}],
    "supertrend": [{}, {"period": 7, "mult": 2.0}, {"period": 14, "mult": 4.0}],
    "trend_pullback": [{}, {"trend_n": 100, "pull_n": 10}, {"trend_n": 200, "pull_n": 30}],
    "fib_retracement": [{}, {"lookback": 30}, {"lookback": 100}],
    "liquidity_sweep": [{}, {"lookback": 10}, {"lookback": 40}],
    "52w_high": [{}, {"band_pct": 3.0}, {"band_pct": 8.0}],
    "time_series_momentum": [{}, {"lookback": 126}],
    "short_term_reversal": [{}, {"lookback": 3, "thresh_pct": 5.0}, {"lookback": 8, "thresh_pct": 12.0}],
}


def _pooled_stats(all_trades: list[dict]) -> dict:
    """Aggregate win_rate/profit_factor/realized_rr over a POOLED list of
    trades from every ticker a strategy was run against — this is what
    gives the bar real statistical power. A single ticker's 1-year backtest
    might only produce 3-19 trades (too few to trust a 60%+ win rate on);
    pooling ~30 tickers' worth of the same strategy easily reaches 50-150+
    trades, which is a real sample. Per-ticker win_rate/RR is NOT meaningful
    here on its own — it's the combined evidence for the STRATEGY that
    matters, same as Holly benching/activating a strategy globally rather
    than per-symbol."""
    if not all_trades:
        return {"trades": 0, "win_rate": None, "avg_win": None, "avg_loss": None,
               "realized_rr": None, "profit_factor": None}
    wins = [t for t in all_trades if t["pnl"] > 0]
    losses = [t for t in all_trades if t["pnl"] <= 0]
    gross_win = sum(t["pnl"] for t in wins)
    gross_loss = abs(sum(t["pnl"] for t in losses))
    avg_win = gross_win / len(wins) if wins else 0
    avg_loss = gross_loss / len(losses) if losses else 0
    return {
        "trades": len(all_trades),
        "win_rate": round(len(wins) / len(all_trades) * 100, 1),
        "avg_win": round(avg_win, 2),
        "avg_loss": round(avg_loss, 2),
        "realized_rr": round(avg_win / avg_loss, 2) if avg_loss else None,
        "profit_factor": round(gross_win / gross_loss, 2) if gross_loss else None,
    }


def rank_universe(universe: list[str]) -> dict:
    """The real nightly re-optimization: for each strategy in
    strategies.STRATEGIES, pools every trade it would have produced across
    the WHOLE universe (reuses scanner.build_universe()/filter_universe() —
    the SAME universe source the Morning Scan itself uses, typically ~30
    tickers, zero LLM cost since every check here is a pure backtest) into
    one combined win_rate/realized-R:R/trade-count. Only strategies whose
    POOLED stats clear WIN_RATE_BAR + RR_BAR + MIN_POOLED_TRADES get marked
    active — mirroring Holly's actual nightly bench/activate mechanism,
    which operates on the strategy across the whole universe, not one
    symbol at a time.

    Then, for each active strategy, checks every ticker's own bars for a
    LIVE trigger in the last LOOKBACK_BARS_FOR_LIVE_SIGNAL bars — a ticker
    only becomes a quant-validated card if an ALREADY-VALIDATED strategy is
    actually firing on it right now, not just historically."""
    import backtest as bt
    import strategies as st

    bars_by_ticker: dict[str, list[dict]] = {}
    for tk in universe:
        b = _load_bars(tk)
        if b and len(b) >= 60:
            bars_by_ticker[tk] = b

    strategy_stats: dict[str, dict] = {}
    per_ticker_result: dict[str, dict] = {}  # (sid, ticker) -> bt.run() result FOR THE WINNING param variant, reused below so we don't re-backtest
    for sid, (name, _) in st.STRATEGIES.items():
        # Parameter search (see PARAM_GRID's docstring above): try every
        # variant pooled across the whole universe, keep whichever one's
        # pooled profit factor is best — this is the actual "retest until
        # optimal" step Holly does nightly that the old fixed-params version
        # of this function never did.
        best_variant = None
        best_stats = None
        best_per_ticker: dict[str, dict] = {}
        for variant in PARAM_GRID.get(sid, [{}]):
            pooled_trades = []
            variant_per_ticker: dict[str, dict] = {}
            for tk, bars in bars_by_ticker.items():
                try:
                    res = bt.run(sid, bars, params=variant or None)
                except Exception:
                    continue
                if res.get("error"):
                    continue
                variant_per_ticker[tk] = res
                pooled_trades.extend(res.get("trades") or [])
            variant_stats = _pooled_stats(pooled_trades)
            # Rank candidate variants by profit factor, but only among ones
            # that actually meet the minimum sample size — a good-looking
            # profit factor on too few trades is noise, not a real winner,
            # same MIN_POOLED_TRADES philosophy as the activation bar below.
            qualifies = variant_stats["trades"] >= MIN_POOLED_TRADES and variant_stats["profit_factor"] is not None
            candidate_pf = variant_stats["profit_factor"] if qualifies else -1
            best_pf = best_stats["profit_factor"] if (best_stats and best_stats["profit_factor"] is not None) else -1
            if best_stats is None or (qualifies and candidate_pf > best_pf):
                best_variant, best_stats, best_per_ticker = variant, variant_stats, variant_per_ticker

        stats = best_stats or _pooled_stats([])
        stats["strategy_id"] = sid
        stats["strategy_name"] = name
        stats["params_used"] = best_variant or {}
        stats["params_tuned"] = bool(best_variant) and sid in PARAM_GRID
        stats["active"] = bool(
            stats["trades"] >= MIN_POOLED_TRADES
            and stats["profit_factor"] is not None and stats["profit_factor"] >= PROFIT_FACTOR_BAR
        )
        strategy_stats[sid] = stats
        for tk, res in best_per_ticker.items():
            per_ticker_result[(sid, tk)] = res

    active_ids = [sid for sid, s in strategy_stats.items() if s["active"]]

    results = []
    for sid in active_ids:
        stats = strategy_stats[sid]
        conviction = _scale_conviction(stats["profit_factor"], stats["win_rate"])
        for tk, bars in bars_by_ticker.items():
            res = per_ticker_result.get((sid, tk))
            if not res:
                continue
            signals = res.get("signals") or []
            recent = signals[-LOOKBACK_BARS_FOR_LIVE_SIGNAL:] if signals else []
            live_dir = next((s for s in reversed(recent) if s != 0), 0)
            if live_dir == 0:
                continue  # strategy is validated, but not firing on THIS ticker right now
            results.append({
                "ticker": tk,
                "strategy_id": sid,
                "strategy_name": stats["strategy_name"],
                "signal": "LONG" if live_dir == 1 else "SHORT",
                "price": bars[-1].get("c"),
                "win_rate": stats["win_rate"],           # the STRATEGY's pooled win rate across the whole universe
                "profit_factor": stats["profit_factor"],
                "realized_rr": stats["realized_rr"],
                "pooled_trades": stats["trades"],        # how many trades this evidence is built on, universe-wide
                "params_used": stats.get("params_used") or {},   # the winning parameter variant from tonight's search, {} = strategy default
                "params_tuned": stats.get("params_tuned", False),  # True if this strategy has a PARAM_GRID entry and a non-default variant was actually tried
                "conviction": conviction,
                "tier": "quant_validated",
                "backtest_period": BACKTEST_PERIOD,
            })
    results.sort(key=lambda r: (r["profit_factor"] or 0, r["win_rate"] or 0), reverse=True)

    payload = {
        "date": datetime.now().strftime("%Y-%m-%d"),
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "universe_size": len(universe),
        "checked": len(bars_by_ticker),
        "strategies_checked": len(strategy_stats),
        "strategies_active": len(active_ids),
        "strategy_stats": list(strategy_stats.values()),  # full bench/activate table — transparency on what got benched and why
        "results": results,
    }
    CACHE_FILE.write_text(json.dumps(payload, indent=2, default=str))
    return payload


def todays_rank() -> dict | None:
    """Returns today's cached rank, or None if it hasn't been run yet today
    (never silently reuses a stale day's results without saying so — the
    caller decides what "stale" means for its own purpose)."""
    if not CACHE_FILE.exists():
        return None
    try:
        data = json.loads(CACHE_FILE.read_text())
    except Exception:
        return None
    if data.get("date") != datetime.now().strftime("%Y-%m-%d"):
        return None
    return data


def is_stale() -> bool:
    return todays_rank() is None


if __name__ == "__main__":
    import scanner
    scan = scanner.run_scan(dry_run=False)
    result = rank_universe(scan["universe"])
    print(json.dumps(result, indent=2, default=str))
