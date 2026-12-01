"""manual_holdings.py — holdings typed in by hand (no broker connection needed).  2026-10-13

Owner: "add a manual add in holdings on the dashboard; it should have the same features as connecting Moomoo".
Every lane that watches holdings (dashboard, position_watcher alerts, holdings_review, Portfolio Manager, daily check-in,
analyst rating, 8-K distress, "hold or sell X" on Telegram) reads moomoo_bridge.get_positions() — so manual rows are
merged in THERE, shaped exactly like a Moomoo position, with live prices. If Moomoo already holds the same ticker, the
Moomoo row wins (no double counting).

Stored per terminal in manual_holdings.json: [{id, ticker, name, qty, cost_price, added}]. Read/write only from the UI;
never sent anywhere. search(q) = ticker/company autocomplete (Moomoo search → Yahoo search → SEC/Bursa name lists).
"""
from __future__ import annotations

import json
import os
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parent
FILE = ROOT / "manual_holdings.json"
_lock = threading.Lock()
_px: dict[str, tuple[float, float, float]] = {}      # ticker -> (price, prev_close, ts)
PX_TTL = 60


def market_of(tk: str) -> str:
    t = tk.upper()
    return "MY" if t.endswith(".KL") else "HK" if t.endswith(".HK") else "US"


def load() -> list[dict]:
    try:
        return json.loads(FILE.read_text())
    except Exception:
        return []


def _save(rows: list[dict]) -> None:
    FILE.write_text(json.dumps(rows, indent=1))


def add(ticker: str, qty: float, cost_price: float, name: str | None = None) -> dict:
    tk = ticker.upper().strip()
    if not tk or qty == 0 or cost_price <= 0:
        raise ValueError("ticker, quantity and average cost are required")
    with _lock:
        rows = load()
        for r in rows:                         # same ticker again = add to it (weighted average cost)
            if r["ticker"] == tk:
                tot = r["qty"] + qty
                r["cost_price"] = round((r["qty"] * r["cost_price"] + qty * cost_price) / tot, 6) if tot else cost_price
                r["qty"] = tot
                _save(rows)
                return r
        r = {"id": uuid.uuid4().hex[:10], "ticker": tk, "name": name or tk, "qty": float(qty),
             "cost_price": float(cost_price), "added": datetime.now().strftime("%Y-%m-%d %H:%M")}
        rows.append(r)
        _save(rows)
        return r


def update(hid: str, qty: float | None = None, cost_price: float | None = None) -> dict | None:
    with _lock:
        rows = load()
        for r in rows:
            if r["id"] == hid:
                if qty is not None:
                    r["qty"] = float(qty)
                if cost_price is not None:
                    r["cost_price"] = float(cost_price)
                _save(rows)
                return r
    return None


def remove(hid: str) -> bool:
    with _lock:
        rows = load()
        keep = [r for r in rows if r["id"] != hid]
        _save(keep)
        return len(keep) < len(rows)


def _prices(tickers: list[str]) -> dict[str, tuple[float, float]]:
    now = time.time()
    need = [t for t in tickers if t not in _px or now - _px[t][2] > PX_TTL]
    if need:
        us = [t for t in need if market_of(t) == "US"]
        try:
            import moomoo_data
            for r in moomoo_data.snapshot_many(us) or []:
                tk = str(r.get("code") or "").split(".", 1)[-1].upper()
                p = float(r.get("last_price") or 0)
                pc = float(r.get("prev_close_price") or 0)
                if p > 0:
                    _px[tk] = (p, pc, now)
        except Exception:
            pass
        rest = [t for t in need if t not in _px or now - _px[t][2] > PX_TTL]
        if rest:
            try:
                import yfinance as yf
                df = yf.download(rest, period="5d", interval="1d", progress=False, group_by="ticker", threads=4, auto_adjust=False)
                for t in rest:
                    try:
                        c = (df[t]["Close"] if len(rest) > 1 or t in df.columns.get_level_values(0) else df["Close"]).dropna()
                        if len(c):
                            _px[t] = (float(c.iloc[-1]), float(c.iloc[-2]) if len(c) > 1 else 0.0, now)
                    except Exception:
                        continue
            except Exception:
                pass
    return {t: (_px[t][0], _px[t][1]) for t in tickers if t in _px}


def positions(market: str | None = None) -> list[dict]:
    """Manual holdings in exactly the moomoo_bridge position shape (+ source='manual', id, day_pct)."""
    rows = load()
    if market:
        rows = [r for r in rows if market_of(r["ticker"]) == market]
    px = _prices([r["ticker"] for r in rows])
    out = []
    for r in rows:
        p, pc = px.get(r["ticker"], (0.0, 0.0))
        cur = p or r["cost_price"]
        mv = cur * r["qty"]
        pnl = (cur - r["cost_price"]) * r["qty"]
        out.append({"ticker": r["ticker"], "name": r.get("name") or r["ticker"], "qty": r["qty"],
                    "cost_price": r["cost_price"], "current_price": round(cur, 4), "market_val": round(mv, 2),
                    "pnl_dollar": round(pnl, 2),
                    "pnl_pct": round((cur / r["cost_price"] - 1) * 100, 2) if r["cost_price"] else 0.0,
                    "direction": "LONG" if r["qty"] >= 0 else "SHORT", "market": market_of(r["ticker"]),
                    "source": "manual", "id": r["id"], "price_live": bool(p),
                    "day_pct": round((p / pc - 1) * 100, 2) if p and pc else None})
    return out


def summary(market: str | None = None) -> dict:
    ps = positions(market)
    mv = sum(p["market_val"] for p in ps)
    pnl = sum(p["pnl_dollar"] for p in ps)
    return {"total_assets": round(mv, 2), "market_val": round(mv, 2), "cash": 0.0, "power": None,
            "unrealized_pl": round(pnl, 2), "currency": {"MY": "MYR", "HK": "HKD"}.get(market or "US", "USD"),
            "source": "manual"}


def search(q: str, limit: int = 8) -> list[dict]:
    """Autocomplete: 'nv' → NVDA NVIDIA … Bursa terminal searches Bursa names; others US/HK."""
    q = (q or "").strip()
    if len(q) < 1:
        return []
    mk = os.environ.get("XANTHUM_MARKET", "US").upper()
    out, seen = [], set()

    def add_row(sym, name, exch=""):
        s = (sym or "").upper()
        if s and s not in seen:
            seen.add(s)
            out.append({"symbol": s, "name": name or s, "exchange": exch})

    ql = q.lower()
    if mk == "MY":
        try:
            import bursa_universe
            for code, name in (bursa_universe.universe() or {}).items():
                c = code if code.endswith(".KL") else f"{code}.KL"
                if ql in str(name).lower() or c.lower().startswith(ql):
                    add_row(c, name, "Bursa")
                if len(out) >= limit:
                    break
        except Exception:
            pass
    # US: exact/prefix ticker matches first, then names (SEC company list, offline + fast)
    if mk != "MY" and len(out) < limit:
        try:
            import sec_insider as si
            si.cik_for("SPY")
            rows = list((si._tickers or {}).values())
            up = q.upper()
            exact = [r for r in rows if r.get("ticker", "").upper() == up]
            pref = [r for r in rows if r.get("ticker", "").upper().startswith(up) and r not in exact]
            name = [r for r in rows if ql in str(r.get("title", "")).lower() and r not in exact and r not in pref]
            # SEC's company_tickers.json is ordered by size (largest first) → keep that order, so "NV" → NVDA first
            for r in (exact + pref[:4] + name)[:limit * 2]:
                add_row(r.get("ticker"), str(r.get("title", "")).title(), "US")
                if len(out) >= limit:
                    break
        except Exception:
            pass
    if len(out) < 3:
        try:
            import requests
            j = requests.get("https://query2.finance.yahoo.com/v1/finance/search",
                             params={"q": q, "quotesCount": limit, "newsCount": 0},
                             headers={"User-Agent": "Mozilla/5.0"}, timeout=6).json()
            for r in j.get("quotes", []):
                sym = r.get("symbol", "")
                if mk == "MY" and not sym.endswith(".KL"):
                    continue
                if mk == "HK" and not sym.endswith(".HK"):
                    continue
                if mk == "US" and "." in sym:
                    continue
                if r.get("quoteType") not in ("EQUITY", "ETF"):
                    continue
                add_row(sym, r.get("longname") or r.get("shortname"), r.get("exchDisp", ""))
        except Exception:
            pass
    # rank: exact ticker, then ticker prefix, then name prefix, then the rest
    up = q.upper()

    def rank(ir):
        i, r = ir
        s, n = r["symbol"].split(".")[0], r["name"].lower()
        return (0 if s == up else 1 if (s.startswith(up) or n.startswith(ql)) else 2, i)
    out = [r for _, r in sorted(enumerate(out), key=rank)]
    return out[:limit]
