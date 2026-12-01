"""sentiment_history.py — tracks day-over-day Reddit mention counts so the
engine can read *velocity* (mentions accelerating/decelerating) instead of
just today's snapshot level.

Why this matters: a ticker sitting at 40 Reddit mentions today tells you
almost nothing on its own — 40 could be its normal daily baseline (nothing
new), or it could be 10x last week's average (something is actually
building). The existing Sentiment analyst only ever sees "today's count",
never the trend. This module is the missing piece: a small, append-only
daily log of scanner.py's reddit_mentions() output, kept for a rolling
window, that lets velocity_for() answer "is this accelerating?" honestly.

Storage: sentiment_history.json at repo root, one record per calendar
date. Old records beyond MAX_HISTORY_DAYS are pruned on every write so the
file doesn't grow unbounded.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path

FILE = Path(__file__).parent / "sentiment_history.json"
MAX_HISTORY_DAYS = 30
DEFAULT_LOOKBACK_DAYS = 7
MIN_PRIOR_DAYS_FOR_VELOCITY = 3  # need at least this many prior days logged
# before calling a velocity read meaningful rather than noise from a thin sample.


def _load() -> dict:
    if not FILE.exists():
        return {}
    try:
        return json.loads(FILE.read_text())
    except Exception:
        return {}


def _save(data: dict) -> None:
    try:
        FILE.write_text(json.dumps(data, indent=2))
    except Exception as e:
        print(f"[sentiment_history] write failed (non-fatal): {e}")


def record(reddit_counts: dict[str, int], on_date: str | None = None) -> None:
    """Log today's (or on_date's) mention counts. Safe to call more than
    once per day — a re-scan the same day overwrites that day's record
    rather than double-counting, since reddit_counts from a later scan is
    the more complete/current read anyway."""
    on_date = on_date or date.today().isoformat()
    data = _load()
    data[on_date] = {k: int(v) for k, v in (reddit_counts or {}).items()}
    # Prune anything older than the retention window.
    cutoff = (date.today() - timedelta(days=MAX_HISTORY_DAYS)).isoformat()
    data = {d: v for d, v in data.items() if d >= cutoff}
    _save(data)


def velocity_for(ticker: str, today_count: int, lookback_days: int = DEFAULT_LOOKBACK_DAYS) -> dict | None:
    """Compares today_count against the trailing average of the prior
    lookback_days (excluding today). Returns None if there isn't enough
    prior history to make the comparison meaningful — an honest floor,
    not a guess dressed up as a number.

    velocity_pct: positive = mentions accelerating vs the recent baseline,
    negative = decelerating. e.g. +150 means today is 2.5x the recent
    average; -50 means today is half the recent average."""
    data = _load()
    today = date.today()
    prior_counts = []
    for i in range(1, lookback_days + 1):
        d = (today - timedelta(days=i)).isoformat()
        day_data = data.get(d)
        if day_data is not None and ticker in day_data:
            prior_counts.append(day_data[ticker])
    if len(prior_counts) < MIN_PRIOR_DAYS_FOR_VELOCITY:
        return None
    avg_prior = sum(prior_counts) / len(prior_counts)
    if avg_prior <= 0:
        # Ticker had zero mentions in the lookback window — any nonzero
        # count today is "new", but a percentage vs zero is undefined/
        # misleading, so report it as a plain flag instead of a bogus %.
        return {
            "today": today_count,
            "avg_prior": 0,
            "days_sampled": len(prior_counts),
            "velocity_pct": None,
            "note": "New chatter — no mentions in the prior lookback window.",
        }
    velocity_pct = round((today_count - avg_prior) / avg_prior * 100, 1)
    return {
        "today": today_count,
        "avg_prior": round(avg_prior, 1),
        "days_sampled": len(prior_counts),
        "velocity_pct": velocity_pct,
    }
