"""
insider_radar.py — market-wide insider BUYING radar (2026-10-04).

Owner: "if it's like insider news and you know it and I should buy, you must inform me on Telegram."
Every INSIDER_RADAR_MIN (default 15) minutes reads SEC EDGAR's live feed of the newest Form 4 filings for EVERY
US-listed company (not just holdings / scan names), parses each one, and keeps only real open-market PURCHASES
(SEC code "P": an insider spending their own cash). A purchase worth ≥ INSIDER_RADAR_MIN_USD (default $250k), or
≥ $100k by the CEO/CFO, sends an instant 🚨🔴 RED FLAG Telegram (news bot) with ticker, who, role, $ amount, price
they paid vs today's price, and adds the ticker to the next Morning Scans (news_desk catalyst watch, 4 days).
Companies below INSIDER_RADAR_MIN_MCAP (default $300M) are skipped (micro-cap noise). 10b5-1 plan buys are labelled.
Grants, option exercises, sales: ignored here (sales on HELD stocks are already alerted by position_watcher).
Read-only, free, official SEC data. Never trades. INSIDER_RADAR=0 turns it off.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parent
STATE = ROOT / "insider_radar_state.json"
FEED = ("https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type=4&company=&dateb=&owner=include"
        "&start={start}&count=100&output=atom")
_started = False
_lock = threading.Lock()


def _load() -> dict:
    try:
        return json.loads(STATE.read_text())
    except Exception:
        return {}


def _save(s: dict) -> None:
    s["seen"] = s.get("seen", [])[-6000:]
    s["alerted"] = dict(list(s.get("alerted", {}).items())[-500:])
    STATE.write_text(json.dumps(s, indent=1))


def _filings(known: set | None = None, max_pages: int = 20) -> list[tuple[str, str]]:
    """(accession, index-url) of the newest Form 4s, de-duplicated (each filing is listed twice: issuer + owner).
    2026-10-12 (GME/Ryan Cohen question): only 2 pages (~100 filings) were read per poll — at the 16:00–21:00 ET
    filing burst, or after XANTHUM was down, filings scrolled off the feed unseen. Now pages back until a whole
    page is already known (max 20 pages ≈ 1,000 filings ≈ 2-4 days)."""
    import sec_insider as si
    known = known or set()
    out, seen = [], set()
    for start in range(0, max_pages * 100, 100):
        xml = si._get(FEED.format(start=start)).text
        entries = xml.split("<entry>")[1:]
        if not entries:
            break
        page_new = 0
        for entry in entries:
            h = re.search(r'<link rel="alternate" type="text/html" href="([^"]+)"', entry)
            a = re.search(r"accession-number=([\d-]+)", entry)
            if not (h and a):
                continue
            acc, href = a.group(1), h.group(1)
            if acc not in seen:
                seen.add(acc)
                out.append((acc, href))
                if acc not in known:
                    page_new += 1
        if known and page_new == 0:
            break                              # reached filings we've already read
        if not known and start >= 100:
            break                              # first run: 2 pages are enough to learn the backlog
    return out


def _form4_xml(index_url: str) -> str | None:
    import sec_insider as si
    base = index_url.rsplit("/", 1)[0]
    try:
        items = si._get(base + "/index.json").json()["directory"]["item"]
    except Exception:
        return None
    for it in items:
        n = it.get("name", "")
        if n.lower().endswith(".xml") and not n.startswith("R") and "index" not in n.lower():
            return si._get(f"{base}/{n}").text
    return None


def parse(xml: str) -> dict | None:
    """Open-market purchases in one Form 4 → {ticker, issuer, who, role, ceo_cfo, shares, value, avg_price, date, plan}."""
    import sec_insider as si
    root = ET.fromstring(xml)
    tk = (si._txt(root, "issuer/issuerTradingSymbol") or "").upper().strip()
    if not tk or tk in ("NONE", "N/A"):
        return None
    buys = [t for t in si._parse_form4(xml) if t.get("code") == "P" and t.get("ad") in ("A", None) and t["value"] > 0]
    if not buys:
        return None
    sh = sum(t["shares"] for t in buys)
    val = sum(t["value"] for t in buys)
    role = buys[0]["role"]
    return {"ticker": tk, "issuer": si._txt(root, "issuer/issuerName") or tk, "who": buys[0]["who"], "role": role,
            "ceo_cfo": bool(re.search(r"\b(ceo|chief executive|cfo|chief financial|president|chair)", role, re.I)),
            "shares": sh, "value": round(val, 2), "avg_price": round(val / sh, 2) if sh else 0,
            "date": max(t["date"] for t in buys), "plan": any(t["planned_10b5_1"] for t in buys)}


_FUND_RE = re.compile(r"\b(fund|trust|etf|municipal|income|portfolio|bdc|reit|closed.end|strategic|opportunit)", re.I)


def worthy(b: dict, px: float | None) -> tuple[bool, str]:
    """2026-10-22 quality gate for the URGENT BUY red flag (owner: only real buys). Evidence = the 17 alerts of Oct 15-21:
    IPO-price buys (CTY $18.00, IAM $16.00, TRXB $14.00 = offering price, not open-market conviction), closed-end funds (Saba JOF/LEO),
    plan (10b5-1) buys (CRBG), corporate 10% holders with no officer/director role (Nippon Life, Alexandria) and buys after the stock
    already ran (CTY +19%) were noise. Skipped ones are still logged. INSIDER_QUALITY=0 turns the gate off."""
    if os.environ.get("INSIDER_QUALITY", "1") == "0":
        return True, ""
    if b.get("plan"):
        return False, "10b5-1 plan buy"
    if _FUND_RE.search(b.get("issuer", "")):
        return False, "fund / trust, not an operating company"
    role = b.get("role") or ""
    person = re.search(r"director|officer|ceo|cfo|coo|chief|president|chair|vp|vice", role, re.I)
    if not person:
        return False, "corporate / 10% holder without an officer or director role"
    ap = b.get("avg_price") or 0
    if ap and abs(ap - round(ap)) < 0.005 and ap >= 5:
        try:
            import yfinance as yf
            n = len(yf.Ticker(b["ticker"]).history(period="3mo"))
            if n < 40:
                return False, "round price on a new listing = IPO / offering price, not an open-market buy"
        except Exception:
            pass
    if px and ap and px >= ap * 1.08:
        return False, f"already +{(px / ap - 1) * 100:.0f}% above their price — late"
    return True, ""


def _mcap(tk: str) -> float | None:
    """Market cap: Moomoo first (real-time, no rate limit), then Yahoo. None = unknown.
    2026-10-12: an unknown cap used to PASS the ≥$300M filter, so $0.03 OMTK / $0.69 GWLL 13Ds became paper trades.
    Callers now skip unknown caps."""
    try:
        import moomoo_data
        row = (moomoo_data.snapshot_many([tk]) or [{}])
        row = row[0] if isinstance(row, list) and row else (row.get(f"US.{tk}") if isinstance(row, dict) else {}) or {}
        v = float(row.get("total_market_val") or 0)
        if v:
            return v
    except Exception:
        pass
    try:
        import yfinance as yf
        return float(yf.Ticker(tk).fast_info.get("marketCap") or 0) or None
    except Exception:
        return None


def _fmt(b: dict, px: float | None, mcap: float | None) -> str:
    chg = f" ({(px / b['avg_price'] - 1) * 100:+.1f}% vs their price)" if px and b["avg_price"] else ""
    try:
        _d = (datetime.now().date() - datetime.fromisoformat(str(b["date"])[:10]).date()).days
        _when = "today" if _d <= 0 else ("yesterday" if _d == 1 else f"{_d} days ago")
    except Exception:
        _when = str(b.get("date"))
    lines = [f"🚨🔴 URGENT RED FLAG — INSIDER BUYING ${b['ticker']} (bought {_when})",
             f"{b['who']} ({b['role'] or 'insider'}) bought {b['shares']:,} sh of {b['issuer']} on the open market",
             f"≈ ${b['value']:,.0f} @ avg ${b['avg_price']:,.2f} on {b['date']}"
             + (" · ⚠️ under a pre-set 10b5-1 plan (weaker signal)" if b["plan"] else " · own cash, own decision")]
    if px:
        lines.append(f"Now ${px:,.2f}{chg}" + (f" · mkt cap ${mcap / 1e9:,.1f}B" if mcap else "") + " (may be ~15 min delayed)")
    lines.append(f"Joins the next Morning Scan (+1 conviction as a catalyst for 10 days). Text 'research {b['ticker']}' now.")
    lines.append("Insider buys are a real but modest edge — not a buy signal on their own. Not advice.")
    return "\n".join(lines)


def _ticker_for_cik(cik: str) -> str | None:
    import sec_insider as si
    si.cik_for("SPY")                         # loads the SEC ticker table
    for row in (si._tickers or {}).values():
        if int(row.get("cik_str", 0)) == int(cik):
            return row.get("ticker", "").upper()
    return None


def activist_stakes(st: dict, send: bool = True) -> list[dict]:
    """New SCHEDULE 13D filings (someone crossed 5% AND may push for change — sale, buyback, board seats)."""
    import sec_insider as si
    import telegram_bridge
    xml = si._get("https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type=SCHEDULE%2013D&company=&dateb="
                  "&owner=include&start=0&count=100&output=atom").text
    by_acc: dict[str, dict] = {}
    for e in xml.split("<entry>")[1:]:
        t = re.search(r"<title>(.*?)</title>", e)
        a = re.search(r"accession-number=([\d-]+)", e)
        h = re.search(r'href="([^"]+)"', e)
        if not (t and a):
            continue
        m = re.match(r"(SCHEDULE 13D(?:/A)?) - (.*) \((\d+)\) \((Subject|Filed by)\)", t.group(1).replace("&amp;", "&"))
        if not m:
            continue
        d = by_acc.setdefault(a.group(1), {"form": m.group(1), "link": h.group(1) if h else ""})
        d["subject" if m.group(4) == "Subject" else "filer"] = (m.group(2), m.group(3))
    seen = st.setdefault("seen13d", [])
    first = not seen
    out = []
    for acc, d in by_acc.items():
        if acc in seen:
            continue
        seen.append(acc)
        if first or d["form"] != "SCHEDULE 13D" or "subject" not in d:
            continue                          # first run = learn backlog; amendments (/A) skipped
        tk = _ticker_for_cik(d["subject"][1])
        if not tk:
            continue
        mcap = _mcap(tk)
        if mcap is None or mcap < float(os.environ.get("INSIDER_RADAR_MIN_MCAP", "300000000")):
            continue
        px = None
        try:
            from atlas_bridge import get_stock_data
            px = get_stock_data(tk).get("price")
        except Exception:
            pass
        filer = d.get("filer", ("an investor", ""))[0].title()
        try:
            import news_desk
            news_desk.add_catalyst(tk, f"13D activist stake by {filer}", d["link"])
        except Exception:
            pass
        if send:
            telegram_bridge.send("insider", "\n".join([
                f"🚨🔴 URGENT RED FLAG — ACTIVIST STAKE ${tk}",
                f"{filer} just filed a Schedule 13D on {d['subject'][0].title()}: they now own ≥5% and plan to push for change "
                "(sale of the company, buyback, board seats…).",
                (f"Now ${px:,.2f}" if px else "") + (f" · mkt cap ${mcap / 1e9:,.1f}B" if mcap else ""),
                f"Filing: {d['link']}",
                f"Text 'research {tk}' now. Not advice."]))
        out.append({"ticker": tk, "filer": filer})
    st["seen13d"] = seen[-1000:]
    return out


def poll_once(send: bool = True) -> dict:
    import telegram_bridge
    with _lock:
        st = _load()
        first = not st.get("seen")
        seen = set(st.get("seen", []))
        min_usd = float(os.environ.get("INSIDER_RADAR_MIN_USD", "250000"))
        min_exec = float(os.environ.get("INSIDER_RADAR_MIN_USD_CEO", "100000"))
        min_mcap = float(os.environ.get("INSIDER_RADAR_MIN_MCAP", "300000000"))
        fresh = [(a, h) for a, h in _filings(seen) if a not in seen]
        hits = []
        for acc, href in fresh[:1000]:
            st.setdefault("seen", []).append(acc)
            if first:
                continue                      # first run: learn the backlog, don't flood
            try:
                xml = _form4_xml(href)
                b = parse(xml) if xml else None
            except Exception:
                b = None
            if not b or b["value"] < (min_exec if b["ceo_cfo"] else min_usd):
                continue
            key = f"{b['ticker']}|{b['who']}|{b['date']}"
            if key in st.setdefault("alerted", {}):
                continue
            # 2026-11-03 (owner: insider alerts were a week old): the buy itself must be recent. Late filers
            # (trade weeks ago, filed today) are logged as skipped, not alerted.
            try:
                _age_d = (datetime.now().date() - datetime.fromisoformat(str(b["date"])[:10]).date()).days
            except Exception:
                _age_d = 0
            if _age_d > int(os.environ.get("INSIDER_MAX_TRADE_AGE_DAYS", "4")):
                st["alerted"][key] = datetime.now().isoformat(timespec="minutes")
                st.setdefault("skipped", []).append({"at": datetime.now().isoformat(timespec="minutes"), "ticker": b["ticker"],
                                                     "who": b["who"], "value": b["value"], "price": b["avg_price"],
                                                     "why": f"old trade — bought {_age_d} days ago, filed late"})
                st["skipped"] = st["skipped"][-300:]
                continue
            mcap = _mcap(b["ticker"])
            if mcap is None or mcap < min_mcap:
                continue
            px = None
            try:
                from atlas_bridge import get_stock_data
                px = get_stock_data(b["ticker"]).get("price")
            except Exception:
                pass
            st["alerted"][key] = datetime.now().isoformat(timespec="minutes")
            ok, why = worthy(b, px)
            if not ok:
                st.setdefault("skipped", []).append({"at": datetime.now().isoformat(timespec="minutes"), "ticker": b["ticker"],
                                                     "who": b["who"], "value": b["value"], "price": b["avg_price"], "why": why})
                st["skipped"] = st["skipped"][-300:]
                continue
            try:
                import news_desk
                news_desk.add_catalyst(b["ticker"], f"Insider buy: {b['who']} ${b['value']:,.0f}", href)
            except Exception:
                pass
            if send:
                telegram_bridge.send("insider", _fmt(b, px, mcap))
            hits.append(b)
        try:
            hits += [{"ticker": x["ticker"], "who": x["filer"], "kind": "13D"} for x in activist_stakes(st, send)]
        except Exception as e:
            print(f"[insider_radar] 13D feed: {e!r}")
        st["last_poll"] = datetime.now().isoformat(timespec="minutes")
        st.setdefault("recent", [])
        st["recent"] = (st["recent"] + hits)[-50:]
        _save(st)
        return {"new_filings": len(fresh), "alerts": len(hits), "first_run": first}


def _loop():
    time.sleep(60)
    while True:
        try:
            r = poll_once()
            if r.get("alerts"):
                print(f"[insider_radar] {r['alerts']} insider buy alert(s)")
        except Exception as e:
            print(f"[insider_radar] poll failed: {e!r}")
        time.sleep(max(1, int(os.environ.get("INSIDER_RADAR_MIN", "1"))) * 60)   # 2026-10-18: 5 → 1 min (auto-news bots publish within ~0-8 min of SEC acceptance)


def start() -> None:
    global _started
    if _started or os.environ.get("INSIDER_RADAR", "1") == "0" or os.environ.get("XANTHUM_MARKET", "US") != "US":
        return
    _started = True
    threading.Thread(target=_loop, daemon=True, name="insider-radar").start()
    print("[insider_radar] started — SEC Form 4 open-market buys, all US companies")
