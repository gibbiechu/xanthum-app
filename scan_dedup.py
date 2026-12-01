#!/usr/bin/env python3
"""
scan_dedup.py — added 2026-09-17: "if one day scan twice or i manual scan
after auto it shouldn't be charging extra, just show back that day's already
scanned [result]."

The morning scan runs a real multi-agent LLM debate per ticker in the day's
universe — genuinely not free. Before this, a second trigger on the same
calendar day (the scheduled auto-scan firing, then the user separately
clicking "Run Morning Scan", or the auto-scheduler somehow firing twice)
re-ran the whole thing from scratch — a second full round of paid API calls
for what's almost always the same universe and the same answer.

This caches the last COMPLETED scan's full result, keyed by calendar date +
(mode, market) — those are the parameters that actually change what the scan
looks for (a "buy"-mode scan and a "short"-mode scan the same day are
genuinely different asks, and both get to run once each). risk/sector/
horizon are cosmetic filters applied to the same underlying debate output,
not separate runs, so they're deliberately excluded from the cache key —
a repeat scan with a different risk slider still just reuses today's already-
computed cards.

Resumed scans (the `resume=True` path in server.py's job_scan, picking up an
interrupted run from scan_progress.py) are NOT affected by this — that's
continuing unfinished work, not a redundant repeat of finished work.
"""
from __future__ import annotations

import json
import time
from datetime import date
from pathlib import Path

CACHE_PATH = Path(__file__).parent / "scan_dedup_cache.json"


def _today() -> str:
    return date.today().isoformat()


def _key(mode: str, market: str) -> str:
    return f"{_today()}|{(mode or 'both').lower()}|{(market or 'US').upper()}"


def _load() -> dict:
    if not CACHE_PATH.exists():
        return {}
    try:
        return json.loads(CACHE_PATH.read_text())
    except Exception:
        return {}


def get_cached(mode: str, market: str) -> dict | None:
    """Returns today's already-completed scan result for this (mode, market)
    if one exists, else None. Never raises — a corrupt/missing cache file
    just means "no cached scan", which safely falls through to a real run."""
    data = _load()
    entry = data.get(_key(mode, market))
    if entry:
        r0 = entry["result"]
        if isinstance(r0, dict):   # 2026-11-03: stamp when the scan ran so cards can show their signal time
            r0 = dict(r0, _saved_at=entry.get("saved_at"))
        return r0
    # 2026-10-06: the 07:00 auto scan (Telegram) is saved as "both"; the dashboard defaults to "buy"/"short" → the
    # key missed and a click re-ran the whole scan. Reuse today's "both" result, filtered to that side.
    m = (mode or "both").lower()
    both = data.get(_key("both", market)) if m in ("buy", "short") else None
    if both and isinstance(both.get("result"), dict):
        want = "LONG" if m == "buy" else "SHORT"
        r = dict(both["result"], _saved_at=both.get("saved_at"))
        for k in ("cards", "below_bar"):
            if isinstance(r.get(k), list):
                r[k] = [c for c in r[k] if not isinstance(c, dict) or c.get("signal") in (want, None)
                        or (want == "LONG" and c.get("signal") in ("BUY CALLS",)) or (want == "SHORT" and c.get("signal") in ("BUY PUTS",))]
        return r
    return None


def save(mode: str, market: str, result: dict, source: str = "manual") -> None:
    """Call this once, right after a scan actually completes successfully —
    never on an error/no-data early return, since those aren't a real result
    worth reusing. Auto-prunes anything not from today, so this file never
    grows unbounded."""
    data = _load()
    today = _today()
    data = {k: v for k, v in data.items() if k.startswith(today)}
    data[_key(mode, market)] = {"result": result, "saved_at": time.time(), "source": source}
    try:
        CACHE_PATH.write_text(json.dumps(data, default=str))
    except Exception as e:
        print(f"[scan_dedup] failed to save cache (non-fatal, next scan just won't be deduped): {e}")


def already_scanned_today(mode: str, market: str) -> bool:
    return get_cached(mode, market) is not None
