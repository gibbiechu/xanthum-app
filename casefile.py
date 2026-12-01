"""
casefile.py — one unified history view per ticker, instead of hunting across
three separate tabs (Track Record, signals_log.md, Paper Trade) every time
you want to know "what has XANTHUM actually said about AAPL over time."

Pulls together, read-only, no new data source:
  - TradingAgents' own decision log entries for this ticker (via track_record.py)
  - every signal card XANTHUM has logged for this ticker (signals_log.md)
  - every paper trade opened on this ticker (paper_trades.py)

Merges them into one chronological timeline. This is purely a read/aggregate
— it doesn't change how any of the three sources are written, just how
they're displayed together.
"""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parent
SIGNALS_LOG = ROOT / "signals_log.md"

_ENTRY_RE = re.compile(
    r"^## (?P<ts>\d{4}-\d{2}-\d{2} \d{2}:\d{2}) — (?P<ticker>[A-Za-z0-9.\-]+)\n\n```\n(?P<body>.*?)\n```",
    re.S | re.M,
)


def _parse_signals_log(ticker: str) -> list[dict]:
    if not SIGNALS_LOG.exists():
        return []
    try:
        text = SIGNALS_LOG.read_text()
    except Exception:
        return []
    out = []
    for m in _ENTRY_RE.finditer(text):
        if m.group("ticker").upper() != ticker.upper():
            continue
        body = m.group("body")
        # First non-empty line after "SIGNAL:" is usually the direction —
        # pull it out for a compact one-line summary in the timeline.
        sig_m = re.search(r"SIGNAL:[ \t]*(\S+(?:[ \t]+\S+)?)", body)
        conv_m = re.search(r"Conviction:\s*(\d+)", body)
        out.append({
            "date": m.group("ts"),
            "signal": sig_m.group(1).strip() if sig_m else None,
            "conviction": int(conv_m.group(1)) if conv_m else None,
            "full_text": body.strip(),
        })
    return out


def build(ticker: str) -> dict:
    """Fails soft on every sub-source — a missing/unreadable file for one
    source just means an empty list for that source, never an error for the
    whole case file."""
    ticker = ticker.strip().upper()

    debates = []
    try:
        import track_record
        tr = track_record.get_track_record(limit=None, ticker=ticker)
        debates = [e for e in (tr.get("entries") or []) if (e.get("ticker") or "").upper() == ticker]
    except Exception:
        pass

    # Attach the FULL bull/bear/per-analyst debate text when it's still
    # available, added 2026-09-25 per direct feedback ("see back the whole
    # debate and everything"). track_record.py's persistent log only ever
    # stored the final risk-manager decision + reflection — the raw bull
    # case, bear case, and 4 analyst reports were never written there. But
    # debate_cache.json keeps the complete `ta` dict (same day + one prior
    # day only, see debate_cache.py's own rotation). Where a debate entry's
    # date still has a cache hit, merge in the full text; older entries
    # correctly fall back to decision+reflection only, since that's honestly
    # all that's left of them.
    if debates:
        try:
            import debate_cache
            for d in debates:
                cached = debate_cache.get(ticker, d.get("date") or "")
                if cached and not cached.get("error"):
                    d["bull_case"] = cached.get("bull_case") or ""
                    d["bear_case"] = cached.get("bear_case") or ""
                    d["market_report"] = cached.get("market_report") or ""
                    d["sentiment_report"] = cached.get("sentiment_report") or ""
                    d["news_report"] = cached.get("news_report") or ""
                    d["fundamentals_report"] = cached.get("fundamentals_report") or ""
        except Exception:
            pass

    signals = []
    try:
        signals = _parse_signals_log(ticker)
    except Exception:
        pass

    trades = []
    try:
        import paper_trades as pt
        trades = [t for t in pt.list_trades() if (t.get("ticker") or "").upper() == ticker]
    except Exception:
        pass

    # Merge into one chronological timeline. Each source's date format is
    # slightly different (debates: "YYYY-MM-DD", signals: "YYYY-MM-DD HH:MM",
    # trades: "YYYY-MM-DD HH:MM") — normalize to a sortable key, oldest last
    # source wins ties so same-day entries still show in a sensible order.
    timeline = []
    for d in debates:
        timeline.append({"kind": "debate", "date": d.get("date") or "", **d})
    for s in signals:
        timeline.append({"kind": "signal", "date": s.get("date") or "", **s})
    for t in trades:
        timeline.append({"kind": "paper_trade", "date": t.get("entry_date") or "", **t})

    def _key(e):
        try:
            return datetime.fromisoformat(e["date"][:16].replace(" ", "T"))
        except Exception:
            return datetime.min

    timeline.sort(key=_key, reverse=True)

    return {
        "ticker": ticker,
        "timeline": timeline,
        "counts": {"debates": len(debates), "signals": len(signals), "paper_trades": len(trades)},
        "empty": not timeline,
    }
