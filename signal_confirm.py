"""
signal_confirm.py — buy-side "stricter engine," added 2026-09-05, fixed
2026-09-05 (same day) after realizing the first version reset its counter
every midnight — which meant it would NEVER confirm anything if you (like
most people) only run Morning Scan once a day: a ticker seen once today and
once tomorrow used to count as two separate "first appearances," never two
confirmations.

Mirrors position_watcher.py's SELL_CONFIRM_CHECKS on the other direction: a
fresh LONG/SHORT idea that's only shown up once has no more proof behind it
than a single noisy technical reading did on the sell side. This requires
the SAME ticker + SAME direction to reappear across BUY_CONFIRM_SCANS scan
runs — run today, tomorrow, whenever you next run the scan, it doesn't
matter — before it's trusted enough to auto-alert / auto-paper-trade / write
to signals_log. Two runs in the same day satisfy it just as well as two runs
on two different days.

A "confirmation" only counts if the runs are reasonably close together
(STALE_DAYS, default 5) — if a ticker showed the same direction two months
apart that's coincidence, not a repeating signal, so the counter resets if
too much time passed since it was last seen.

A first-time (or stale-reset) idea is never hidden — it still comes back in
the scan result so you can see it — it's just labeled "not yet confirmed"
and excluded from the auto-actions until it repeats. Pure bookkeeping across
runs you were already doing; no extra LLM cost.

Flips (LONG one run, SHORT the next) reset the counter rather than counting
toward confirmation — a signal that can't agree with itself twice in a row
isn't confirmed, it's just noisy in a different direction.
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

FILE = Path(__file__).parent / "signal_confirm.json"
CONFIRM_RUNS = int(os.environ.get("BUY_CONFIRM_SCANS", "2").split()[0])
STALE_DAYS = int(os.environ.get("BUY_CONFIRM_STALE_DAYS", "5"))


def _load() -> dict:
    if FILE.exists():
        try:
            return json.loads(FILE.read_text())
        except Exception:
            return {}
    return {}


def _save(data: dict) -> None:
    try:
        FILE.write_text(json.dumps(data, indent=2))
    except Exception:
        pass


def check(ticker: str, direction: str) -> dict:
    """Call once per ticker per scan run, on the SAME (ticker, direction)
    that's about to be shown as a top card. Returns
    {confirmed: bool, times_seen: int, needed: int}."""
    today = datetime.now().date()
    data = _load()
    entry = data.get(ticker)

    stale = False
    if entry:
        try:
            last_seen = datetime.strptime(entry.get("last_seen", ""), "%Y-%m-%d").date()
            stale = (today - last_seen).days > STALE_DAYS
        except Exception:
            stale = True

    if entry and not stale and entry.get("direction") == direction:
        entry["times"] = entry.get("times", 1) + 1
    else:
        entry = {"direction": direction, "times": 1}
    entry["last_seen"] = today.strftime("%Y-%m-%d")
    data[ticker] = entry

    # Keep the file from growing forever — drop anything not seen in a while.
    cutoff_days = STALE_DAYS * 4
    for tk in list(data.keys()):
        try:
            last = datetime.strptime(data[tk].get("last_seen", ""), "%Y-%m-%d").date()
            if (today - last).days > cutoff_days:
                data.pop(tk, None)
        except Exception:
            data.pop(tk, None)

    _save(data)
    return {"confirmed": entry["times"] >= CONFIRM_RUNS,
            "times_seen": entry["times"], "needed": CONFIRM_RUNS}
