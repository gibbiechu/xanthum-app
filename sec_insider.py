"""
sec_insider.py — insider trades straight from the SEC (2026-09-29).

Reads every Form 4 a company's insiders filed, directly from SEC EDGAR (the
official, free source every paid data vendor re-packages), instead of via
Yahoo. Each transaction comes with its real SEC transaction code, so we
can tell apart:

  P  open-market PURCHASE  — insider spent their own cash (the strong signal)
  S  open-market SALE      — flagged if made under a pre-planned 10b5-1 plan
  A/M/F/G  grants, option exercises, tax withholding, gifts — ignored

SEC rules: max 10 requests/second and a User-Agent identifying the caller
(SEC_USER_AGENT in .env, default below). Filings are cached forever (they
never change); each company's filing list is cached 6h. Fail-soft: returns
None on any problem so callers fall back to Yahoo.
"""
from __future__ import annotations

import json
import os
import threading
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).parent
CACHE_DIR = ROOT / "sec_cache"
UA = os.environ.get("SEC_USER_AGENT", "XANTHUM personal research tool admin@xanthum.local")
_lock = threading.Lock()
_last = [0.0]
_tickers: dict | None = None


def _get(url: str):
    import requests
    with _lock:                                   # ≤ ~8 req/s, well under SEC's 10/s
        wait = 0.125 - (time.time() - _last[0])
        if wait > 0:
            time.sleep(wait)
        _last[0] = time.time()
    r = requests.get(url, headers={"User-Agent": UA, "Accept-Encoding": "gzip, deflate"}, timeout=20)
    r.raise_for_status()
    return r


def _cache(name: str, ttl: float | None, fn):
    CACHE_DIR.mkdir(exist_ok=True)
    p = CACHE_DIR / name
    if p.exists() and (ttl is None or time.time() - p.stat().st_mtime < ttl):
        try:
            return json.loads(p.read_text())
        except Exception:
            pass
    val = fn()
    try:
        p.write_text(json.dumps(val))
    except Exception:
        pass
    return val


def cik_for(ticker: str) -> str | None:
    global _tickers
    if _tickers is None:
        _tickers = _cache("company_tickers.json", 7 * 86400,
                          lambda: _get("https://www.sec.gov/files/company_tickers.json").json())
    t = ticker.upper().replace(".", "-")
    for row in (_tickers or {}).values():
        if row.get("ticker", "").upper() == t:
            return str(row["cik_str"]).zfill(10)
    return None


def _txt(el, path: str) -> str | None:
    x = el.find(path)
    return x.text.strip() if x is not None and x.text else None


def _parse_form4(xml: str) -> list[dict]:
    root = ET.fromstring(xml)
    owner = _txt(root, "reportingOwner/reportingOwnerId/rptOwnerName") or "?"
    rel = root.find("reportingOwner/reportingOwnerRelationship")
    role = []
    if rel is not None:
        if (_txt(rel, "isDirector") or "") in ("1", "true"):
            role.append("Director")
        if (_txt(rel, "isOfficer") or "") in ("1", "true"):
            role.append(_txt(rel, "officerTitle") or "Officer")
        if (_txt(rel, "isTenPercentOwner") or "") in ("1", "true"):
            role.append("10% owner")
    plan = (_txt(root, "aff10b5One") or "") in ("1", "true")
    out = []
    for t in root.findall("nonDerivativeTable/nonDerivativeTransaction"):
        code = _txt(t, "transactionCoding/transactionCode")
        sh = float(_txt(t, "transactionAmounts/transactionShares/value") or 0)
        px = float(_txt(t, "transactionAmounts/transactionPricePerShare/value") or 0)
        out.append({"date": (_txt(t, "transactionDate/value") or "")[:10], "who": owner.title(),
                    "role": ", ".join(role), "code": code, "shares": int(sh), "price": px,
                    "value": round(sh * px, 2), "planned_10b5_1": plan,
                    "ad": _txt(t, "transactionAmounts/transactionAcquiredDisposedCode/value")})
    return out


def transactions(ticker: str, days: int = 90) -> list[dict] | None:
    """All non-derivative Form 4 transactions in the last `days`, or None."""
    try:
        cik = cik_for(ticker)
        if not cik:
            return None
        subs = _cache(f"subs_{cik}.json", 6 * 3600,
                      lambda: _get(f"https://data.sec.gov/submissions/CIK{cik}.json").json())
        rec = (subs.get("filings") or {}).get("recent") or {}
        cut = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
        rows = []
        for i, form in enumerate(rec.get("form", [])):
            if form != "4" or rec["filingDate"][i] < cut:
                continue
            acc = rec["accessionNumber"][i].replace("-", "")
            doc = rec["primaryDocument"][i].split("/")[-1]
            url = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc}/{doc}"
            try:
                tx = _cache(f"f4_{acc}.json", None, lambda url=url: _parse_form4(_get(url).text))
            except Exception:
                continue
            for t in tx:
                if t["date"] >= cut:
                    rows.append({**t, "filed": rec["filingDate"][i], "url": url})
        return rows
    except Exception as e:
        print(f"[sec_insider] {ticker}: {e!r}")
        return None


def summary(ticker: str, days: int = 90) -> dict | None:
    """Same shape as holding_engine.insider_detail, from SEC data:
    open-market purchases (P) and sales (S) only."""
    tx = transactions(ticker, days)
    if tx is None:
        return None
    buys = [t for t in tx if t["code"] == "P"]
    sells = [t for t in tx if t["code"] == "S"]
    return {"source": "SEC EDGAR Form 4", "buys": buys, "sells": sells,
            "buy_value": sum(t["value"] for t in buys), "sell_value": sum(t["value"] for t in sells),
            "planned_sell_value": sum(t["value"] for t in sells if t["planned_10b5_1"]),
            "buyers": sorted({t["who"] for t in buys}), "sellers": sorted({t["who"] for t in sells})}


if __name__ == "__main__":
    import sys
    for tk in sys.argv[1:] or ["MDB"]:
        s = summary(tk)
        if not s:
            print(tk, "no SEC data")
            continue
        print(tk, f"buys ${s['buy_value']/1e6:.2f}M by {s['buyers']}", f"| sells ${s['sell_value']/1e6:.2f}M "
              f"(planned 10b5-1 ${s['planned_sell_value']/1e6:.2f}M) by {len(s['sellers'])} sellers")
