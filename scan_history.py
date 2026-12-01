#!/usr/bin/env python3
"""
Scan history — parses signals_log.md (the append-only log every morning
scan writes to via run.py's log_signal()) back into a browsable structure,
so the dashboard can show past scans instead of only today's.

signals_log.md has a regular, if informal, structure — each entry is:

    ---

    ## 2026-07-25 16:04 — IP

    ```
    <full signal card text>
    ```

This module doesn't change that log format (nothing else that writes to it
needs to change); it just reads it back out.

Public API:
    list_days()        -> [{date, count, entries:[{ticker,name,signal,conviction,ts}]}]
    get_day(date_str)   -> [{ticker, name, signal, conviction, ts, text}]  (full card text)
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).parent
LOG_FILE = ROOT / "signals_log.md"

ENTRY_RE = re.compile(
    r"##\s+(\d{4}-\d{2}-\d{2})\s+(\d{2}:\d{2})\s+—\s+(\S+)\s*\n+```\n(.*?)\n```",
    re.S,
)
SIGNAL_RE = re.compile(r"SIGNAL:\s*(.+)")
CONVICTION_RE = re.compile(r"Conviction:\s*(\d+)")
# Added 2026-09-09 alongside the "log every card, not just confirmed ones"
# change in server.py's job_scan — every entry now carries a leading
# "STATUS: ..." line so History can show whether a ticker was fully
# confirmed, still waiting on a repeat scan, or below the conviction bar,
# instead of the entry silently vanishing when it wasn't a "real" pick.
# Older log entries won't have this line — status comes back None for those,
# treated as "confirmed" by the UI since that was the only thing ever logged
# before this change.
STATUS_RE = re.compile(r"STATUS:\s*(.+)")
# print_signal_card() in run.py writes "Symbol: TICKER — Full Company Name"
# whenever the name differs from the bare ticker — pull that back out so
# history shows the same full names as the live dashboard, not just tickers.
SYMBOL_RE = re.compile(r"Symbol:\s*\S+\s*—\s*(.+)")


_NAMES: dict = {}
_SEC: dict = {}
_PARSED = {"mtime": None, "rows": []}


def _company_name(ticker: str, body: str) -> str:
    m = SYMBOL_RE.search(body)
    if m:
        return m.group(1).strip()
    # Older log entries (written before names were added) won't have this line.
    # 2026-10-30: was a LIVE Yahoo lookup per entry on every History request → /api/history took ~14 s and the
    # phone sat on "loading…". Now: local SEC name table first, then a remembered lookup (never repeated).
    if ticker in _NAMES:
        return _NAMES[ticker]
    name = ticker
    try:
        if not _SEC:
            import json
            from pathlib import Path
            for base in (Path.cwd(), Path(__file__).resolve().parent):
                f = base / "sec_cache" / "company_tickers.json"
                if f.exists():
                    rows = json.loads(f.read_text())
                    rows = rows.values() if isinstance(rows, dict) else rows
                    _SEC.update({str(r.get("ticker", "")).upper(): str(r.get("title") or "") for r in rows})
                    break
        name = (_SEC.get(ticker) or "").title() or ticker
    except Exception:
        pass
    _NAMES[ticker] = name
    return name


def _parse_all() -> list[dict]:
    if not LOG_FILE.exists():
        return []
    mt = LOG_FILE.stat().st_mtime          # 2026-10-30: re-parse only when the log changed
    if _PARSED["mtime"] == mt:
        return _PARSED["rows"]
    rows = _parse_text()
    _PARSED.update(mtime=mt, rows=rows)
    return rows


def _parse_text() -> list[dict]:
    text = LOG_FILE.read_text(errors="replace")
    entries = []
    for date, time_str, ticker, body in ENTRY_RE.findall(text):
        sig_m = SIGNAL_RE.search(body)
        conv_m = CONVICTION_RE.search(body)
        status_m = STATUS_RE.search(body)
        tk = ticker.upper()
        status_text = status_m.group(1).strip() if status_m else None
        entries.append({
            "date": date,
            "ts": f"{date} {time_str}",
            "ticker": tk,
            "name": _company_name(tk, body),
            "signal": sig_m.group(1).strip() if sig_m else "?",
            "conviction": int(conv_m.group(1)) if conv_m else 0,
            "status": status_text,
            "confirmed": status_text is None or status_text.startswith("confirmed"),
            "below_bar": bool(status_text and status_text.startswith("below the bar")),
            "text": body.strip(),
        })
    return entries


def list_days() -> list[dict]:
    """Most-recent-day-first. Each day only carries lightweight summaries
    (ticker/signal/conviction) — full card text is fetched per-day on
    demand via get_day() so the initial history list stays small."""
    entries = _parse_all()
    by_date: dict[str, list[dict]] = {}
    for e in entries:
        by_date.setdefault(e["date"], []).append(e)
    days = []
    for date, day_entries in by_date.items():
        days.append({
            "date": date,
            "count": len(day_entries),
            "entries": [
                {"ticker": e["ticker"], "name": e["name"], "signal": e["signal"],
                 "conviction": e["conviction"], "ts": e["ts"], "status": e["status"],
                 "confirmed": e["confirmed"], "below_bar": e["below_bar"]}
                for e in day_entries
            ],
        })
    days.sort(key=lambda d: d["date"], reverse=True)
    return days


def get_day(date_str: str) -> list[dict]:
    """Full card text for every entry logged on this date (YYYY-MM-DD)."""
    return [e for e in _parse_all() if e["date"] == date_str]


_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def resolve_date_phrase(phrase: str) -> str | None:
    """Added 2026-09-18 so the chatbot can answer 'show me yesterday's scan'
    without the LLM having to do date arithmetic itself (LLMs are unreliable
    at 'what date was last Tuesday' — this is plain deterministic Python).
    Handles: an explicit YYYY-MM-DD already in the phrase, 'today'/
    'yesterday', a weekday name (most recent past occurrence — 'Monday'
    said on a Wednesday means 2 days ago, said on a Monday means today),
    and 'N days ago'. Returns None if nothing recognizable is in the
    phrase — caller should ask the user to be specific rather than guess."""
    from datetime import datetime, timedelta

    p = (phrase or "").strip().lower()
    if not p:
        return None

    m = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", p)
    if m:
        return m.group(1)

    today = datetime.now().date()
    if "today" in p:
        return today.isoformat()
    if "yesterday" in p:
        return (today - timedelta(days=1)).isoformat()

    m = re.search(r"(\d+)\s*days?\s*ago", p)
    if m:
        return (today - timedelta(days=int(m.group(1)))).isoformat()

    for i, wd in enumerate(_WEEKDAYS):
        if wd in p or wd[:3] in p:
            delta = (today.weekday() - i) % 7
            delta = delta or 7 if "last" in p else delta  # "last monday" always means a week ago, not today
            return (today - timedelta(days=delta)).isoformat()

    return None


if __name__ == "__main__":
    import json
    import sys
    if len(sys.argv) > 1:
        print(json.dumps(get_day(sys.argv[1]), indent=2))
    else:
        print(json.dumps(list_days(), indent=2))
