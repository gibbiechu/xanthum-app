"""
researched_tickers.py — remembers every ticker XANTHUM has ever actually
researched (Research tab analyze, morning scan, or a logged signal), so the
autocomplete box can surface "you already looked at this" even when the
external Yahoo symbol-search API doesn't recognize a shorthand/nickname
query (e.g. typing "mbmr" for MBM Resources Berhad / 5983.KL) or is
unreachable. Pure local memory, read/append only, no external calls here.

Storage: researched_tickers.json at repo root, a flat list of
  {symbol, name, exchange, type, last_researched_at, times}
keyed by uppercase symbol (one entry per ticker, refreshed on each hit).
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

FILE = Path(__file__).parent / "researched_tickers.json"


def _load() -> dict:
    if FILE.exists():
        try:
            return json.loads(FILE.read_text())
        except Exception:
            return {}
    return {}


def _save(data: dict) -> None:
    try:
        FILE.write_text(json.dumps(data, indent=2, default=str))
    except Exception as e:
        print(f"[researched_tickers] write failed (non-fatal): {e}")


def record(symbol: str, name: str = "", exchange: str = "", type_: str = "") -> None:
    """Called every time a ticker gets a real research pass — Research tab
    analyze, morning scan pick, or a signal getting logged. Keeps the best
    (non-empty) name/exchange/type seen so far for that symbol rather than
    overwriting a good name with a blank one on a later bare-symbol hit."""
    if not symbol:
        return
    symbol = symbol.strip().upper()
    data = _load()
    existing = data.get(symbol, {})
    data[symbol] = {
        "symbol": symbol,
        "name": name or existing.get("name", ""),
        "exchange": exchange or existing.get("exchange", ""),
        "type": type_ or existing.get("type", ""),
        "last_researched_at": datetime.now(timezone.utc).isoformat(),
        "times": existing.get("times", 0) + 1,
    }
    _save(data)


def list_all() -> list[dict]:
    """Newest-researched first."""
    data = _load()
    rows = list(data.values())
    rows.sort(key=lambda r: r.get("last_researched_at") or "", reverse=True)
    return rows


def search_local(q: str, limit: int = 8) -> list[dict]:
    """Substring match against symbol OR name — this is what lets 'mbmr'
    find a ticker you researched under the name 'MBM Resources Berhad'
    even though Yahoo's live search doesn't recognize that shorthand."""
    if not q:
        return []
    ql = q.strip().lower()
    if len(ql) < 2:
        return []

    def _hit(r: dict) -> bool:
        name = (r.get("name") or "").lower()
        # Plain substring against symbol and full name, PLUS the name with
        # spaces stripped — this is what makes a run-together shorthand like
        # "mbmr" match "MBM Resources Berhad" (no space in "mbmresources...")
        # even though it's not a substring of the spaced-out name.
        return (ql in r["symbol"].lower() or ql in name
                or ql in name.replace(" ", ""))

    out = [r for r in list_all() if _hit(r)]
    return out[:limit]
