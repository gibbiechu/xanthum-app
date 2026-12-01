"""Authenticated Malaysia market feed adapter for the Bursa Watch dashboard.

Uses the StockerAPI / Kunpeng Data MYX WebSocket. A member API token must be
configured as STOCKER_API_TOKEN in the local environment or .env file.
"""
from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime
from urllib.parse import urlencode

try:
    import requests
except Exception:
    requests = None

try:
    from websockets.sync.client import connect
except Exception:
    connect = None

HTTP_BASE = "https://api.kun.pro"
WS_BASE = "wss://ws.kun.pro/ws"
_STATE = {"status": "idle", "last_error": None, "updated_at": None, "quotes": {}}
_LOCK = threading.RLock()
_START_LOCK = threading.Lock()
_STARTED = False


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _token() -> str:
    return os.environ.get("STOCKER_API_TOKEN", "").strip()


def _safe_error(exc: Exception) -> str:
    msg = f"{type(exc).__name__}: {exc}"
    token = _token()
    if token:
        msg = msg.replace(token, "[redacted]")
    return msg[:240]


def _as_quote(item: dict) -> dict | None:
    raw_symbol = str(item.get("symbol") or item.get("ticker") or "").strip().upper()
    ticker = str(item.get("ticker") or raw_symbol.rsplit(":", 1)[-1]).strip().upper()
    if not ticker:
        return None
    symbol = ticker if ticker.endswith(".KL") else f"{ticker}.KL"
    try:
        price = float(item.get("price"))
    except (TypeError, ValueError):
        return None
    if price <= 0:
        return None
    try:
        prev = float(item.get("prev_close")) if item.get("prev_close") is not None else None
    except (TypeError, ValueError):
        prev = None
    try:
        pct = float(item.get("chp")) if item.get("chp") is not None else None
    except (TypeError, ValueError):
        pct = None
    if pct is None and prev:
        pct = (price / prev - 1) * 100
    stamp = item.get("time", item.get("timestamp"))
    try:
        if isinstance(stamp, (int, float)):
            updated = datetime.fromtimestamp(float(stamp)).astimezone().isoformat(timespec="seconds")
        elif isinstance(stamp, str) and stamp:
            updated = datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone().isoformat(timespec="seconds")
        else:
            updated = _now()
    except (ValueError, OSError, OverflowError):
        updated = _now()
    return {
        "symbol": symbol,
        "name": str(item.get("name") or item.get("short_name") or ticker),
        "price": round(price, 3),
        "prev_close": round(prev, 3) if prev is not None else None,
        "chg_pct": round(pct, 2) if pct is not None else None,
        "updated_at": updated,
    }


def _store(item: dict) -> None:
    quote = _as_quote(item)
    if not quote:
        return
    with _LOCK:
        _STATE["quotes"][quote["symbol"]] = quote
        _STATE["updated_at"] = quote["updated_at"]


def _seed_snapshot(token: str) -> None:
    """Load a first quote set before realtime ticks arrive."""
    if requests is None:
        return
    response = requests.get(
        f"{HTTP_BASE}/api/exchange",
        params={"market": "MY", "venue": "MYX", "limit": 500},
        headers={"Authorization": f"Bearer {token}"},
        timeout=15,
    )
    response.raise_for_status()
    payload = response.json()
    if payload.get("code") not in (None, 200, "200"):
        raise RuntimeError(str(payload.get("msg") or payload.get("message") or "snapshot request failed"))
    for item in payload.get("list") or []:
        if isinstance(item, dict):
            _store(item)


def _items(message):
    if isinstance(message, list):
        return [item for item in message if isinstance(item, dict)]
    if isinstance(message, dict):
        nested = message.get("data")
        if isinstance(nested, dict) and (nested.get("symbol") or nested.get("ticker")):
            return [nested]
        if message.get("symbol") or message.get("ticker"):
            return [message]
    return []


def _run() -> None:
    if not _token():
        with _LOCK:
            _STATE["status"] = "needs_token"
            _STATE["last_error"] = "Set STOCKER_API_TOKEN in .env to enable authenticated MYX live quotes."
        return
    if requests is None or connect is None:
        with _LOCK:
            _STATE["status"] = "unavailable"
            _STATE["last_error"] = "Install requests and websockets to enable the StockerAPI feed."
        return

    while True:
        token = _token()
        if not token:
            with _LOCK:
                _STATE["status"] = "needs_token"
                _STATE["last_error"] = "Set STOCKER_API_TOKEN in .env to enable authenticated MYX live quotes."
            return
        try:
            with _LOCK:
                _STATE["status"] = "connecting"
                _STATE["last_error"] = None
            _seed_snapshot(token)
            url = f"{WS_BASE}?{urlencode({'token': token})}"
            with connect(url, open_timeout=15, close_timeout=5,
                         ping_interval=20, ping_timeout=60) as ws:
                ws.send(json.dumps({
                    "action": "subscribe",
                    "market": "MY",
                    "exchange": "MYX",
                    "replay": "last",
                }))
                confirmed = False
                while True:
                    message = json.loads(ws.recv(timeout=70))
                    batch = message if isinstance(message, list) else [message]
                    for item in batch:
                        if not isinstance(item, dict):
                            continue
                        if item.get("type") == "system" and item.get("status") == "error":
                            raise RuntimeError(str(item.get("message") or "provider rejected the connection"))
                        for quote in _items(item):
                            _store(quote)
                            confirmed = True
                        if item.get("type") == "system" and item.get("status") == "ok":
                            confirmed = True
                        if confirmed:
                            with _LOCK:
                                _STATE["status"] = "connected"
                                _STATE["last_error"] = None
        except Exception as exc:
            with _LOCK:
                _STATE["status"] = "reconnecting"
                _STATE["last_error"] = _safe_error(exc)
            time.sleep(10)


def ensure_started() -> None:
    """Start one authenticated background connection on first dashboard use."""
    global _STARTED
    with _START_LOCK:
        if _STARTED:
            return
        _STARTED = True
        threading.Thread(target=_run, name="stockerapi-myx-feed", daemon=True).start()


def snapshot(query: str = "", limit: int = 120) -> dict:
    ensure_started()
    query = (query or "").strip().upper()
    with _LOCK:
        rows = list(_STATE["quotes"].values())
        state = {key: value for key, value in _STATE.items() if key != "quotes"}
    if query:
        rows = [row for row in rows if query in row["symbol"] or query in row["name"].upper()]
    rows.sort(key=lambda row: row["updated_at"], reverse=True)
    state["quotes"] = rows[:max(1, min(int(limit), 500))]
    state["count"] = len(rows)
    state["server_time"] = _now()
    return state
