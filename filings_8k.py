"""filings_8k.py — SEC 8-K item-code radar (free, official EDGAR data, US terminal only).

Every FILINGS_8K_MIN (default 15) minutes: newest 8-Ks from EDGAR's live feed -> the item codes from
data.sec.gov submissions -> keep only listed US companies with a meaningful item:

  POSITIVE-ish (ticker added to the next Morning Scans for 4 days via news_desk.add_catalyst; NO paper trade,
  NO Telegram unless the company is one you hold):
      1.01 material definitive agreement · 2.01 completed acquisition/disposition
  NEGATIVE (Telegram ONLY if you hold the stock):
      1.03 bankruptcy · 2.04 debt acceleration · 2.06 impairment · 3.01 delisting notice ·
      3.02 unregistered share sale (dilution) · 4.01 auditor change · 4.02 financials can't be relied on

Honest limit: item 1.01 includes plain credit facilities, so it is a *pointer to read the filing*, not a buy signal.
Every event is logged (filings_8k_log.json) with the price at the time and graded at 5/20 days vs SPY so the
record shows whether any item type has an edge. Alert-only: it never trades. FILINGS_8K=0 turns it off.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parent
STATE = ROOT / "filings_8k_state.json"
LOG = ROOT / "filings_8k_log.json"
FEED = ("https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type=8-K&company=&dateb=&owner=include"
        "&start={start}&count=100&output=atom")
POS = {"1.01": "material agreement", "2.01": "acquisition/disposition completed"}
NEG = {"1.03": "BANKRUPTCY", "2.04": "debt acceleration", "2.06": "impairment", "3.01": "delisting notice",
       "3.02": "unregistered share sale (dilution)", "4.01": "auditor change", "4.02": "financials not reliable"}
_started = False
_lock = threading.Lock()


def _jload(p: Path, d):
    try:
        return json.loads(p.read_text())
    except Exception:
        return d


def _get(url: str):
    import sec_insider as si
    return si._get(url)


def _held() -> set[str]:
    """Real holdings: MooMoo positions (read-only), else the last holdings-review verdict list.
    (trades.json is empty in both terminals, so reading it meant held-stock alerts could never fire.)"""
    try:
        import moomoo_bridge
        pos = moomoo_bridge.get_positions() or []
        held = {str(p.get("ticker", "")).upper() for p in pos if p.get("ticker")}
        if held:
            return held
    except Exception:
        pass
    try:
        return {k.upper() for k in json.loads((ROOT / "holding_verdicts.json").read_text())}
    except Exception:
        return set()


def _ticker_map() -> dict[int, str]:
    import sec_insider as si
    si.cik_for("SPY")
    return {int(r.get("cik_str", 0)): r.get("ticker", "").upper() for r in (si._tickers or {}).values()}


def _feed() -> list[tuple[str, int, str]]:
    """(accession, cik, company) newest 8-Ks, de-duplicated."""
    out, seen = [], set()
    for start in (0, 100):
        xml = _get(FEED.format(start=start)).text
        for e in xml.split("<entry>")[1:]:
            a = re.search(r"accession-number=([\d-]+)", e)
            t = re.search(r"<title>8-K[^-]*- (.+?) \((\d{10})\)", e)
            if a and t and a.group(1) not in seen:
                seen.add(a.group(1))
                out.append((a.group(1), int(t.group(2)), t.group(1)))
    return out


def _items(cik: int, acc: str) -> list[str]:
    try:
        r = _get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json").json()["filings"]["recent"]
        i = r["accessionNumber"].index(acc)
        return [x.strip() for x in (r["items"][i] or "").split(",") if x.strip()]
    except Exception:
        return []


def _price(tk: str):
    try:
        import moomoo_data as md
        rows = md.snapshot_many([tk]) or []          # 2026-10-13: returns a LIST (was read as a dict → price always None)
        row = rows[0] if rows else {}
        return float(row.get("last_price") or 0) or None
    except Exception:
        return None


def poll_once(send: bool = True) -> dict:
    with _lock:
        st = _jload(STATE, {})
        first = not st.get("seen")
        seen = set(st.get("seen", []))
        tmap = _ticker_map()
        held = _held()
        log = _jload(LOG, [])
        fresh = [f for f in _feed() if f[0] not in seen]
        hits = 0
        for acc, cik, name in fresh:
            seen.add(acc)
            tk = tmap.get(cik)
            if not tk or first:
                continue
            if len(tk) == 5 and tk[-1] in "WRU":   # SPAC warrants / rights / units — noise
                continue
            time.sleep(0.15)                      # SEC fair-use: <10 requests/second
            items = _items(cik, acc)
            pos = [i for i in items if i in POS]
            neg = [i for i in items if i in NEG]
            if not (pos or neg):
                continue
            link = f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={cik}&type=8-K"
            ev = {"ts": datetime.now().isoformat(timespec="minutes"), "ticker": tk, "company": name, "items": items,
                  "kind": "negative" if neg and not pos else "positive", "price": _price(tk), "acc": acc}
            log.append(ev)
            hits += 1
            if pos and not neg:
                try:
                    import news_desk
                    news_desk.add_catalyst(tk, "8-K " + "/".join(f"{i} {POS[i]}" for i in pos), link, play=False)
                except Exception:
                    pass
            if send and tk in held and neg:
                try:
                    import telegram_bridge
                    telegram_bridge.send("levels", f"⚠️ 8-K ON A STOCK YOU HOLD — ${tk} ({name})\n"
                                         + "\n".join(f"Item {i}: {NEG[i]}" for i in neg)
                                         + f"\nRead it now: {link}\nNot advice.")
                except Exception as e:
                    print(f"[filings_8k] telegram: {e!r}")
        st["seen"] = list(seen)[-4000:]
        st["last_poll"] = datetime.now().isoformat(timespec="minutes")
        STATE.write_text(json.dumps(st))
        LOG.write_text(json.dumps(log[-2000:], indent=1))
        return {"new": len(fresh), "events": hits, "first_run": first}


def _et_day(ts: str) -> str:
    try:
        from zoneinfo import ZoneInfo
        t0 = datetime.fromisoformat(str(ts)[:19]).replace(tzinfo=ZoneInfo("Asia/Kuala_Lumpur"))
        return t0.astimezone(ZoneInfo("America/New_York")).strftime("%Y-%m-%d")
    except Exception:
        return str(ts)[:10]


def grade() -> int:
    """Fill 5d / 20d returns vs SPY for logged events (uses yfinance daily closes; fail-soft)."""
    log = _jload(LOG, [])
    if not log:
        return 0
    import yfinance as yf
    n = 0
    for ev in log:
        if ev.get("r5") is not None and ev.get("r20") is not None:
            continue
        age = (datetime.now() - datetime.fromisoformat(ev["ts"])).days
        if age < 7:
            continue
        try:
            d = yf.download([ev["ticker"], "SPY"], start=_et_day(ev["ts"]), period=None, progress=False, threads=1)["Close"].dropna()
            for h, key in ((5, "r5"), (20, "r20")):
                if len(d) > h and ev.get(key) is None:
                    a = d[ev["ticker"]]
                    s = d["SPY"]
                    ev[key] = round(float((a.iloc[h] / a.iloc[0] - 1) - (s.iloc[h] / s.iloc[0] - 1)) * 100, 2)
                    n += 1
        except Exception:
            continue
    LOG.write_text(json.dumps(log, indent=1))
    return n


def record() -> dict:
    """Average 5d/20d excess return vs SPY by item code (needs ~30 graded per item before it means anything)."""
    out: dict[str, dict] = {}
    for ev in _jload(LOG, []):
        for it in ev.get("items", []):
            if it in POS or it in NEG:
                b = out.setdefault(it, {"n": 0, "r5": [], "r20": []})
                b["n"] += 1
                for k in ("r5", "r20"):
                    if ev.get(k) is not None:
                        b[k].append(ev[k])
    return {k: {"n": v["n"], "graded5": len(v["r5"]), "avg5": round(sum(v["r5"]) / len(v["r5"]), 2) if v["r5"] else None,
                "avg20": round(sum(v["r20"]) / len(v["r20"]), 2) if v["r20"] else None} for k, v in out.items()}


def _loop():
    time.sleep(90)
    last_grade = 0.0
    while True:
        try:
            r = poll_once()
            if r.get("events"):
                print(f"[filings_8k] {r['events']} item-coded 8-K event(s)")
            if time.time() - last_grade > 6 * 3600:
                grade()
                last_grade = time.time()
        except Exception as e:
            print(f"[filings_8k] poll failed: {e!r}")
        time.sleep(max(5, int(os.environ.get("FILINGS_8K_MIN", "15"))) * 60)


def start() -> None:
    global _started
    if _started or os.environ.get("FILINGS_8K", "1") == "0" or os.environ.get("XANTHUM_MARKET", "US") != "US":
        return
    _started = True
    threading.Thread(target=_loop, daemon=True, name="filings-8k").start()
    print("[filings_8k] started — SEC 8-K item codes (agreements, acquisitions, distress), alert-only")


if __name__ == "__main__":
    print(poll_once(send=False))
    print(record())
