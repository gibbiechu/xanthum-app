"""
scan_progress.py — lets the Morning Scan be stopped mid-way (Stop button,
avoid burning further API/LLM calls on tickers it hasn't gotten to yet) and
then picked back up later without re-reading charts it already read.

Checkpointed at the end of every ticker's chart read in job_scan's universe
loop — the cheap, no-LLM stage. That's the part that's actually resumable:
once the pool moves into the bull/bear debate, that batch call either
finishes or it doesn't, there's no meaningful "resume from ticker 3 of 5"
inside a single TradingAgents debate call.

Storage: scan_progress.json at repo root, ONE record (single scan slot —
there's only ever one morning scan running/pending resume at a time).
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

FILE = Path(__file__).parent / "scan_progress.json"


def _load() -> dict | None:
    if not FILE.exists():
        return None
    try:
        return json.loads(FILE.read_text())
    except Exception:
        return None


def _save(data: dict) -> None:
    try:
        FILE.write_text(json.dumps(data, indent=2, default=str))
    except Exception as e:
        print(f"[scan_progress] write failed (non-fatal): {e}")


def _filters_key(mode: str, risk, sector, horizon, max_hold_days, market: str = "US") -> dict:
    return {"mode": mode, "risk": risk, "sector": sector,
            "horizon": horizon, "max_hold_days": max_hold_days,
            "market": (market or "US").upper()}


def start(mode: str, risk, sector, horizon, max_hold_days,
          universe: list[str], reddit_counts: dict, market: str = "US") -> None:
    """Called once at the top of a fresh (non-resumed) scan — establishes
    the checkpoint record that save_tick() then updates as it goes."""
    _save({
        "status": "running",
        "filters": _filters_key(mode, risk, sector, horizon, max_hold_days, market),
        "universe": universe,
        "reddit_counts": reddit_counts,
        "cards": [],
        "next_index": 0,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    })


def save_tick(cards: list[dict], next_index: int, status: str = "running") -> None:
    data = _load()
    if data is None:
        return
    data["cards"] = cards
    data["next_index"] = next_index
    data["status"] = status
    data["updated_at"] = datetime.now(timezone.utc).isoformat()
    _save(data)


def mark_done() -> None:
    """Scan finished naturally (not stopped) — clear the resume slot so a
    later 'Resume' click doesn't try to pick up stale, already-used data."""
    data = _load()
    if data is not None:
        data["status"] = "done"
        data["updated_at"] = datetime.now(timezone.utc).isoformat()
        _save(data)


def load_for_resume(mode: str, risk, sector, horizon, max_hold_days, market: str = "US") -> dict | None:
    """Returns the saved state only if it's actually resumable — status
    'running' or 'cancelled' (a crash mid-scan leaves 'running', which is
    just as resumable as an explicit Stop) AND the filters match what's
    being requested now. A filter mismatch means the saved partial cards
    were scored under different rules and can't be safely reused."""
    data = _load()
    if not data or data.get("status") not in ("running", "cancelled"):
        return None
    if data.get("filters") != _filters_key(mode, risk, sector, horizon, max_hold_days, market):
        return None
    # 2026-10-12: only resume TODAY's scan (a crash yesterday must not feed stale prices into today).
    try:
        from datetime import datetime as _d, timezone as _tz
        if _d.fromisoformat(str(data.get("updated_at"))).astimezone().date() != _d.now(_tz.utc).astimezone().date():
            return None
    except Exception:
        return None
    return data


def check_resumable() -> dict:
    """For the frontend to show 'Resume previous scan (12/40 done)' before
    the user even starts a new one."""
    data = _load()
    if not data or data.get("status") not in ("running", "cancelled"):
        return {"available": False}
    total = len(data.get("universe") or [])
    done = data.get("next_index", 0)
    if total == 0:
        return {"available": False}
    return {
        "available": True,
        "done": done,
        "total": total,
        "filters": data.get("filters"),
        "updated_at": data.get("updated_at"),
    }


def scan_running() -> bool:
    """2026-10-09: True while a Morning Scan is mid-run (updated in the last 15 min). Yahoo-heavy radars pause so
    the scan isn't starved by Yahoo rate limits (Oct 9 scan took 15h+ because radars hammered Yahoo too)."""
    try:
        from datetime import datetime, timezone
        d = _load() or {}
        if d.get("status") != "running":
            return False
        u = datetime.fromisoformat(str(d.get("updated_at")))
        return (datetime.now(timezone.utc) - u).total_seconds() < 900
    except Exception:
        return False
