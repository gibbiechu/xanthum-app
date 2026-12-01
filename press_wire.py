"""press_wire.py — company press releases straight from the wires, every minute (2026-10-20, miss study).

Why: the daily miss report showed most flyers were mid-cap biotech / company news (IRON Phase 3 topline, MANE / TSHA trial
success, AGIO FDA date …). Those stories go out FIRST on the press-release wires, with the exact ticker attached — news_desk
only read general news feeds every 10 minutes and had to guess the ticker from the headline. IRON's "topline results from the
APOLLO Phase 3 trial" webcast was announced on GlobeNewswire on Sunday evening, before the +39% Monday.

What it does (US terminal, PRESS_WIRE=0 off, PRESS_WIRE_SEC=60):
  * polls GlobeNewswire (public companies + clinical study) and PR Newswire (all + health) RSS
  * takes the ticker from the wire itself (GlobeNewswire <category …/rss/stock>Nasdaq:IRON, PR Newswire "(NASDAQ: XYZ)")
    — US exchanges only, English only; law-firm / class-action spam skipped
  * scores the headline with news_desk's own rules; a BUY tag (trial success, FDA approval, big contract, takeover target,
    government deal, big-name partnership) on a stock with market cap ≥ PRESS_WIRE_MIN_CAP ($300M) →
    news_desk.add_catalyst → the normal catalyst path (urgent buy brief as a TEXT message on the insider bot, joins the next
    Morning Scan, +1 conviction as a catalyst for 10 days). No paper trade (news kinds are alert-only since 2026-10-18).
  * every US-ticker release is logged (press_wire_log.json) so the miss audit can see "the wire had it".
Alert only. Not advice."""
from __future__ import annotations

import html
import json
import os
import re
import threading
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

ROOT = Path(__file__).parent
LOG = ROOT / "press_wire_log.json"
STATE = ROOT / "press_wire_state.json"
_UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15",
       "Accept": "application/rss+xml,application/xml"}
FEEDS = [
    ("GlobeNewswire", "https://www.globenewswire.com/RssFeed/orgclass/1/feedTitle/GlobeNewswire%20-%20News%20about%20Public%20Companies"),
    ("GlobeNewswire Clinical", "https://www.globenewswire.com/RssFeed/subjectcode/22-Clinical%20Study/feedTitle/GlobeNewswire%20-%20Clinical%20Study"),
    ("PR Newswire", "https://www.prnewswire.com/rss/news-releases-list.rss"),
    ("PR Newswire Health", "https://www.prnewswire.com/rss/health-latest-news/health-latest-news-list.rss"),
]
_US_EX = re.compile(r"^(?:Nasdaq|NASDAQ|NYSE|NYSE American|NYSE MKT|NYSEAMERICAN|Cboe|BATS)\s*:\s*([A-Z]{1,5})$")
_TXT_TK = re.compile(r"\((?:NASDAQ|Nasdaq|NYSE|NYSE American|NYSE MKT)(?:/GS|/GM|/CM)?\s*:\s*([A-Z]{1,5})\)")
_SPAM = re.compile(r"class action|securities fraud|investors? (?:have|who) |shareholder rights|investor alert|law firm|"
                   r"lawsuit|reminds? investors|deadline alert|investigation (?:of|into|on behalf)|rosen law|pomerantz|"
                   r"levi & korsinsky|bronstein|glancy|bragar|faruqi|schall", re.I)
_lock = threading.Lock()
_started = False


def _j(p: Path, d):
    try:
        return json.loads(p.read_text())
    except Exception:
        return d


_ERR_LOGGED: dict = {}


def fetch(name: str, url: str) -> list[dict]:
    # 2026-10-23: GlobeNewswire answers 403 to plain urllib (1,579 failures in the log → that half of the lane was dead).
    # curl_cffi (already installed for yfinance) with a Chrome fingerprint gets 200. Errors are logged at most once/hour/feed.
    try:
        try:
            from curl_cffi import requests as _cr
            _r = _cr.get(url, impersonate="chrome", timeout=15)
            if _r.status_code != 200:
                raise RuntimeError(f"HTTP {_r.status_code}")
            raw = _r.content
        except ImportError:
            raw = urllib.request.urlopen(urllib.request.Request(url, headers=_UA), timeout=15).read()
        root = ET.fromstring(raw)
    except Exception as e:
        import time as _t
        if _t.time() - _ERR_LOGGED.get(name, 0) > 3600:
            _ERR_LOGGED[name] = _t.time()
            print(f"[press_wire] {name}: {str(e)[:80]} (next error for this feed logged in 1h)")
        return []
    out = []
    for it in root.iter("item"):
        title = html.unescape((it.findtext("title") or "").strip())
        link = (it.findtext("link") or "").strip()
        lang = (it.findtext("{http://purl.org/dc/elements/1.1/}language")
                or it.findtext("{http://dublincore.org/documents/dcmi-namespace/}language") or "en").lower()
        if not title or not link or not lang.startswith("en"):
            continue
        tks = []
        for c in it.findall("category"):
            m = _US_EX.match((c.text or "").strip())
            if m and "rss/stock" in (c.get("domain") or ""):
                tks.append(m.group(1))
        desc = html.unescape(it.findtext("description") or "")
        if not tks:
            tks = _TXT_TK.findall(title + " " + desc[:600])
        try:
            dt = parsedate_to_datetime(it.findtext("pubDate") or "")
            dt = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except Exception:
            dt = datetime.now(timezone.utc)
        out.append({"title": title, "link": link, "source": name, "feed": name, "w": 2, "kind": "wire",
                    "ts": dt.isoformat(), "tickers": list(dict.fromkeys(tks))[:2]})
    return out


def poll_once(send: bool = True) -> dict:
    import news_desk
    with _lock:
        st = _j(STATE, {})
        first = not st.get("seen")
        seen = st.setdefault("seen", {})
        items = []
        for f in FEEDS:
            items += fetch(*f)
        log = _j(LOG, [])
        flagged = 0
        min_cap = float(os.environ.get("PRESS_WIRE_MIN_CAP", "300000000"))
        for it in items:
            tkey = "T|" + re.sub(r"\W+", " ", it["title"].lower()).strip()[:120]   # 2026-10-28: same release under a new link (IOVA logged every minute)
            if it["link"] in seen or tkey in seen:
                continue
            seen[it["link"]] = it["ts"]
            seen[tkey] = it["ts"]
            if not it["tickers"] or _SPAM.search(it["title"]):
                continue
            sc = news_desk.score(it, {})
            tags = [t for t in sc.get("tags", []) if t in news_desk.BUY_TAGS]
            tk = it["tickers"][0]
            rec = {"at": datetime.now().isoformat(timespec="seconds"), "ts": it["ts"], "ticker": tk, "title": it["title"][:220],
                   "link": it["link"], "source": it["source"], "tags": sc.get("tags", []), "buy": bool(tags)}
            if tags and not first:
                try:
                    import insider_radar
                    cap = insider_radar._mcap(tk)
                except Exception:
                    cap = None
                rec["cap_b"] = round(cap / 1e9, 2) if cap else None
                if cap and cap >= min_cap:
                    rec["flagged"] = True
                    flagged += 1
                    if send:
                        news_desk.add_catalyst(tk, f"{it['title']} ({it['source']})", it["link"])
                        rec["paper"] = _paper(tk, tags[0], it)
            log.append(rec)
        st["seen"] = dict(sorted(seen.items(), key=lambda kv: kv[1])[-3000:])
        st["last"] = datetime.now().isoformat(timespec="seconds")
        STATE.write_text(json.dumps(st))
        LOG.write_text(json.dumps(log[-3000:], indent=1))
        return {"items": len(items), "flagged": flagged, "first_run": first}


def _paper(tk: str, tag: str, it: dict) -> str:
    """2026-10-20 owner: "those must be auto paper traded". Own lane (strategy_id wire:<tag>, category "Press wire news")
    so it can't mix with the tested lanes. $PRESS_WIRE_USD (1,000), stop max(−10%, 2.5×ATR), T1 2R / T2 4R, time exit
    PRESS_WIRE_HOLD_DAYS (7 calendar ≈ 5 sessions). Outside US hours paper_trades queues it and fills at the first live
    (pre-market or regular) price — never at an old close. PRESS_WIRE_PAPER=0 = alert only. UNTESTED lane."""
    if os.environ.get("PRESS_WIRE_PAPER", "1") == "0":
        return "off"
    try:
        import voices_watch, paper_trades
        lv = voices_watch._levels(tk)
        if not lv or not lv.get("price"):
            return "no price"
        px = float(lv["price"])
        qty = max(1, int(float(os.environ.get("PRESS_WIRE_USD", "1000")) // px))
        slug = re.sub(r"\W+", "_", tag.lower()).strip("_")
        t = paper_trades.add_trade(tk, px, qty, source=f"Press wire · {tag} · {it['title'][:90]}", direction="LONG",
                                   stop=lv["stop"], target_1=lv["t1"], target_2=lv["t2"], strategy_id=f"wire:{slug}",
                                   extra={"hold_days": int(os.environ.get("PRESS_WIRE_HOLD_DAYS", "7")),
                                          "exit_rule": "T1/T2 or stop, else time exit (~5 sessions) · press-wire lane (untested)",
                                          "wire_link": it.get("link")})
        return "queued" if t.get("pending") else ("opened" if t.get("id") else str(t.get("error") or "skipped"))
    except Exception as e:
        print(f"[press_wire] paper {tk}: {e!r}")
        return "error"


def had(ticker: str, since_iso: str) -> dict | None:
    """Most recent wire release on this ticker since `since_iso` (for the miss audit)."""
    for r in reversed(_j(LOG, [])):
        if r.get("ticker") == ticker and r.get("at", "") >= since_iso:
            return r
    return None


def _loop():
    time.sleep(30)
    while True:
        try:
            poll_once()
        except Exception as e:
            print(f"[press_wire] {e!r}")
        time.sleep(max(30, int(os.environ.get("PRESS_WIRE_SEC", "60"))))


def start() -> None:
    global _started
    if _started or os.environ.get("PRESS_WIRE", "1") == "0" or os.environ.get("XANTHUM_MARKET", "US") != "US":
        return
    _started = True
    threading.Thread(target=_loop, daemon=True, name="press-wire").start()
    print("[press_wire] started — GlobeNewswire + PR Newswire every minute, tickers from the wire")


if __name__ == "__main__":
    for f in FEEDS:
        xs = fetch(*f)
        print(f[0], len(xs), [(x["tickers"], x["title"][:70]) for x in xs if x["tickers"]][:6])
