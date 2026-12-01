"""
holdings_review.py — the hold / sell / DCA verdict for EVERY position,
kept fresh automatically (2026-09-29), so the dashboard and Telegram show it
without you tapping anything.

refresh(positions)  runs holding_engine.review + position_plan per holding
                    and stores it in holdings_review_cache.json. Called by
                    position_watcher's loop (at most every REFRESH_S) and on
                    demand when the cache is stale.
get()               returns the cache {ticker: {...}, "_at": iso}.
Free data only (plus the 6h-cached company-events read). Read-only.
"""
from __future__ import annotations

import json
import threading
import time
from datetime import datetime
from pathlib import Path

CACHE = Path(__file__).parent / "holdings_review_cache.json"
REFRESH_S = 4 * 3600
_lock = threading.Lock()
_running = False


def get(demo: bool | None = None) -> dict:
    try:
        return json.loads(CACHE.read_text())
    except Exception:
        return {}


def age_s(demo: bool | None = None) -> float:
    return time.time() - (get().get("_ts") or 0)


def refresh(positions: list[dict] | None = None) -> dict:
    global _running
    with _lock:
        if _running:
            return get()
        _running = True
    try:
        import holding_engine as he
        if positions is None:
            import moomoo_bridge
            positions = moomoo_bridge.get_positions() or []
        out = {"_ts": time.time(), "_at": datetime.now().isoformat(timespec="minutes")}
        weights = he.learned_weights()
        for p in positions:
            tk = (p.get("ticker") or "").upper()
            if not tk:
                continue
            try:
                eng = he.review(tk, entry=p.get("cost_price"), pnl_pct=p.get("pnl_pct"), weights=weights)
                if eng.get("error"):
                    out[tk] = {"error": eng["error"]}
                    continue
                plan = he.position_plan(tk, p["qty"], p["cost_price"], eng=eng) \
                    if p.get("qty") and p.get("cost_price") else None
                out[tk] = {"verdict": eng["verdict"], "score": eng["score"], "action": (plan or {}).get("action"),
                           "why": (plan or {}).get("why"), "steps": (plan or {}).get("steps", []),
                           "risk": eng.get("risk", []), "top_for": eng.get("top_for", []),
                           "top_against": eng.get("top_against", []),
                           "lenses": eng.get("lenses", {}), "price": eng.get("price"),
                           "trail": eng.get("trail"), "sma50": eng.get("sma50")}
            except Exception as e:
                out[tk] = {"error": repr(e)[:120]}
        CACHE.write_text(json.dumps(out, default=str))
        return out
    finally:
        _running = False


def refresh_async_if_stale(max_age_s: float = REFRESH_S) -> None:
    if age_s(False) > max_age_s and not _running:
        threading.Thread(target=refresh, daemon=True).start()
