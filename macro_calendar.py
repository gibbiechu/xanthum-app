"""
macro_calendar.py — MACRO RADAR: XANTHUM finds the market-moving US events ITSELF (2026-10-05).

Owner: "the US 10Y note auction, Fed meeting minutes, all these — I shouldn't have to feed you, find out yourself."
Sources (official, free, no key except FRED's existing one):
  • FRED release calendar   — CPI, PPI, Jobs (NFP), PCE + GDP, Retail sales, JOLTS, weekly jobless claims
  • federalreserve.gov      — FOMC decision days (+ press conference) and minutes (decision + 21 days, 2pm ET)
  • TreasuryDirect API      — every upcoming 2Y–30Y note/bond auction (reopenings mapped: "9-Year 10-Month" = 10Y), and
                              the RESULTS (high yield, bid-to-cover, foreign/indirect demand) right after 1pm ET
What it sends (news bot), all times in Malaysia time + ET:
  📅 MACRO RADAR — every weekday morning (MACRO_BRIEF_TIME, default 07:30) + a week-ahead on Sunday evening (20:00):
     each event, when, and WHAT USUALLY HAPPENS (from real history: CPI hot/soft, Fed hike/cut, auction strong/weak,
     minutes days) so you know before it hits
  ⏰ ~60 min before each event: reminder + what to watch
  🏛 AUCTION RESULT — minutes after a 2Y+ auction closes: yield, bid-to-cover vs its last-12 average, indirect (foreign)
     share, STRONG/WEAK/NORMAL, and what TLT / S&P did the next day after past weak/strong auctions
  🔮 for CPI / Fed decisions / injections the existing macro_predict prediction fires off the headline as before
History, not a guarantee. MACRO_CALENDAR=0 off.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).parent
STATE = ROOT / "macro_calendar_state.json"
CACHE = ROOT / "scenario_cache"
_started = False
UA = {"User-Agent": "Mozilla/5.0 (XANTHUM personal research)"}
TD = "https://www.treasurydirect.gov/TA_WS/securities"

RELEASES = {  # FRED release id: (name, ET time, what it is)
    10: ("CPI inflation", "08:30", "the inflation number the Fed watches most"),
    46: ("PPI producer prices", "08:30", "wholesale inflation — leads CPI"),
    50: ("Jobs report (NFP)", "08:30", "payrolls + unemployment rate"),
    54: ("PCE inflation + spending", "08:30", "the Fed's preferred inflation gauge"),
    53: ("GDP", "08:30", "economic growth"),
    9: ("Retail sales", "08:30", "consumer spending"),
    192: ("JOLTS job openings", "10:00", "labour demand"),
    180: ("Weekly jobless claims", "08:30", "early layoffs signal"),
}
TERMS = {2: "2Y", 3: "3Y", 5: "5Y", 7: "7Y", 10: "10Y", 20: "20Y", 30: "30Y"}


# ------------------------------------------------------------------ helpers
def _j(p: Path, d):
    try:
        return json.loads(p.read_text())
    except Exception:
        return d


def _w(p: Path, v) -> None:
    p.parent.mkdir(exist_ok=True)
    p.write_text(json.dumps(v, indent=1, default=str))


def _get(url: str, **kw):
    import requests
    r = requests.get(url, headers=UA, timeout=kw.pop("timeout", 30), **kw)
    r.raise_for_status()
    return r


def _cached(name: str, hours: float, fn):
    p = CACHE / name
    if p.exists() and time.time() - p.stat().st_mtime < hours * 3600:
        v = _j(p, None)
        if v is not None:
            return v
    v = fn()
    if v in ([], {}, None):      # a failed fetch must not be cached for hours (empty calendar)
        return v if v is not None else []
    _w(p, v)
    return v


def _et_to_local(d: str, hhmm: str) -> datetime:
    """ET wall time → this machine's local time (MYT for the owner)."""
    from zoneinfo import ZoneInfo
    et = datetime.strptime(f"{d} {hhmm}", "%Y-%m-%d %H:%M").replace(tzinfo=ZoneInfo("America/New_York"))
    return et.astimezone().replace(tzinfo=None)


def _term_years(term: str) -> int | None:
    m = re.match(r"(\d+)-Year(?: (\d+)-Month)?", term or "")
    if not m:
        return None
    y = int(m.group(1)) + (int(m.group(2)) / 12 if m.group(2) else 0)
    best = min(TERMS, key=lambda t: abs(t - y))
    return best if abs(best - y) <= 0.5 else None


# ------------------------------------------------------------------ sources
def fred_releases(days: int = 14) -> list[dict]:
    import scenario_engine as se
    today = date.today().isoformat()

    def fetch():
        import requests
        out = []
        for rid, (name, et, what) in RELEASES.items():
            try:
                r = requests.get(se.FRED + "/release/dates", params={
                    "release_id": rid, "api_key": se._fred_key(), "file_type": "json", "realtime_start": today,
                    "realtime_end": "9999-12-31", "include_release_dates_with_no_data": "true",
                    "sort_order": "asc", "limit": 6}, timeout=30).json()
                for d in r.get("release_dates", []):
                    out.append({"kind": "data", "rid": rid, "name": name, "date": d["date"], "et": et, "what": what})
            except Exception as e:
                print(f"[macro_calendar] FRED release {rid}: {e!r}")
        return out
    rows = _cached(f"macro_fred_cal_{today}.json", 12, fetch)
    cut = (date.today() + timedelta(days=days)).isoformat()
    return [r for r in rows if today <= r["date"] <= cut]


def fomc_dates() -> dict:
    """{'decisions': [YYYY-MM-DD...], 'minutes': [YYYY-MM-DD...]} from the Fed's own calendar page."""
    def fetch():
        t = _get("https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm").text
        dec, mins = [], []
        for yr in range(date.today().year - 5, date.today().year + 2):
            i = t.find(f"{yr} FOMC Meetings")
            if i < 0:
                continue
            j = t.find("FOMC Meetings", i + 20)
            blk = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", t[i:j if j > 0 else i + 40000]))
            for m in re.finditer(r"(January|February|March|April|May|June|July|August|September|October|November|December)"
                                 r"(?:/(\w+))? (\d{1,2})-(\d{1,2})\*?", blk):
                mon2 = m.group(2) or m.group(1)
                try:
                    end = datetime.strptime(f"{mon2} {m.group(4)} {yr}", "%B %d %Y").date()
                except ValueError:
                    continue
                dec.append(end.isoformat())
                after = blk[m.end():m.end() + 400]
                rel = re.search(r"Released (\w+ \d{1,2}, \d{4})", after.split("FOMC")[0])
                nxt = re.search(r"(January|February|March|April|May|June|July|August|September|October|November|December)"
                                r"(?:/\w+)? \d{1,2}-\d{1,2}", after)
                if rel and (not nxt or after.find(rel.group(0)) < nxt.start()):
                    mins.append(datetime.strptime(rel.group(1), "%B %d, %Y").date().isoformat())
                else:
                    mins.append((end + timedelta(days=21)).isoformat())   # standard: 3 weeks after, 2pm ET
        return {"decisions": sorted(set(dec)), "minutes": sorted(set(mins))}
    return _cached("macro_fomc_dates.json", 24, fetch)


def _adate(x: dict) -> str:
    """TreasuryDirect renamed auctionDate -> competitiveAuctionCloseDate (seen 2026-10-17)."""
    return (x.get("auctionDate") or x.get("competitiveAuctionCloseDate") or x.get("noncompetitiveAuctionCloseDate") or "")[:10]


def _indirect(x: dict) -> float:
    acc = x.get("indirectBidderAccepted") or x.get("indirectBiddersCompetitiveParAwarded") or 0
    try:
        return float(acc or 0) / float(x.get("offeringAmount") or 1)
    except Exception:
        return 0.0


def auctions_upcoming() -> list[dict]:
    def fetch():
        out = []
        for x in _get(f"{TD}/upcoming?format=json").json():
            y = _term_years(x.get("securityTerm", ""))
            if x.get("securityType") in ("Note", "Bond") and y and y >= 2:
                out.append({"kind": "auction", "name": f"{TERMS[y]} Treasury auction" + (" (reopening)" if "Month" in x["securityTerm"] else ""),
                            "term": TERMS[y], "date": _adate(x), "et": "13:00",
                            "cusip": x.get("cusip"), "amount_b": round(float(x.get("offeringAmount") or 0) / 1e9, 1),
                            "what": "how much demand there is for US debt — weak demand pushes yields UP and hits stocks"})
        return out
    return _cached(f"macro_auctions_{date.today().isoformat()}.json", 6, fetch)


def auction_history(term: str) -> list[dict]:
    """Past auctions of this tenor since 2010 (incl. reopenings) — for the strong/weak study."""
    yrs = {v: k for k, v in TERMS.items()}[term]

    def fetch():
        out = []
        for typ in ("Note", "Bond"):
            try:
                rows = _get(f"{TD}/search?format=json&securityType={typ}&startDate=2010-01-01").json()
            except Exception:
                continue
            for x in rows:
                if _term_years(x.get("securityTerm", "")) == yrs and x.get("bidToCoverRatio") and x.get("highYield"):
                    out.append({"date": _adate(x), "yield": float(x["highYield"]),
                                "btc": float(x["bidToCoverRatio"]),
                                "indirect": _indirect(x)})
        return sorted({r["date"]: r for r in out}.values(), key=lambda r: r["date"])
    return _cached(f"macro_auction_hist_{term}.json", 24, fetch)


# ------------------------------------------------------------------ history: "what usually happens"
def _panel():
    import yfinance as yf
    def fetch():
        d = yf.download(["SPY", "TLT", "QQQ"], start="2009-12-01", progress=False, auto_adjust=True, threads=4)["Close"]
        return {c: {str(k.date()): float(v) for k, v in d[c].dropna().items()} for c in d.columns}
    return _cached("macro_panel.json", 20, fetch)


def _react(dates: list[str], tk: str, h: int = 1) -> list[float]:
    s = _panel().get(tk, {})
    keys = sorted(s)
    out = []
    import bisect
    for d in dates:
        i = bisect.bisect_left(keys, d) - 1                  # close BEFORE the event day
        if i < 0 or i + h >= len(keys):
            continue
        out.append(s[keys[i + h]] / s[keys[i]] - 1)
    return out


def _stat(v: list[float]) -> str:
    if not v:
        return "no history"
    v = sorted(v)
    med = v[len(v) // 2]
    up = sum(x > 0 for x in v) / len(v)
    return f"median {med * 100:+.2f}%, up {up * 100:.0f}% (n={len(v)})"


def auction_study(term: str) -> dict:
    """Split past auctions into WEAK (bid-to-cover in the bottom third vs its own last-12) and STRONG (top third);
    TLT / SPY next-day move after each."""
    def fetch():
        h = auction_history(term)
        weak, strong = [], []
        for i, a in enumerate(h):
            prev = [x["btc"] for x in h[max(0, i - 12):i]]
            if len(prev) < 6:
                continue
            avg = sum(prev) / len(prev)
            if a["btc"] <= avg * 0.95:
                weak.append(a["date"])
            elif a["btc"] >= avg * 1.05:
                strong.append(a["date"])
        alld = [a["date"] for a in h]
        return {"term": term, "n": len(h),
                "weak": {"n": len(weak), "TLT": _stat(_react(weak, "TLT")), "SPY": _stat(_react(weak, "SPY"))},
                "strong": {"n": len(strong), "TLT": _stat(_react(strong, "TLT")), "SPY": _stat(_react(strong, "SPY"))},
                "all": {"TLT": _stat(_react(alld, "TLT")), "SPY": _stat(_react(alld, "SPY"))}}
    return _cached(f"macro_auction_study_{term}.json", 24 * 7, fetch)


def minutes_study() -> dict:
    def fetch():
        past = [d for d in fomc_dates()["minutes"] if d < date.today().isoformat()]
        mv = [abs(x) for x in _react(past, "SPY")]
        alld = sorted(_panel().get("SPY", {}))
        s = _panel()["SPY"]
        norm = sorted(abs(s[b] / s[a] - 1) for a, b in zip(alld[-1500:], alld[-1499:]))
        return {"n": len(mv), "spy_abs_move": round(sorted(mv)[len(mv) // 2] * 100, 2) if mv else None,
                "normal_abs_move": round(norm[len(norm) // 2] * 100, 2), "spy": _stat(_react(past, "SPY"))}
    return _cached("macro_minutes_study.json", 24 * 7, fetch)


def expectation(ev: dict) -> str:
    try:
        if ev["kind"] == "auction" and ev.get("term"):
            st = auction_study(ev["term"])
            return (f"Past {ev['term']} auctions: WEAK demand (n={st['weak']['n']}) → next day bonds TLT {st['weak']['TLT']}, "
                    f"S&P {st['weak']['SPY']}; STRONG → TLT {st['strong']['TLT']}, S&P {st['strong']['SPY']}. "
                    "Watch: bid-to-cover vs ~2.5 and foreign (indirect) share.")
        if ev["kind"] == "minutes":
            st = minutes_study()
            return (f"Past minutes days (n={st['n']}): S&P typical move {st['spy_abs_move']}% vs {st['normal_abs_move']}% on a "
                    f"normal day — {st['spy']}. Market reacts to hawkish (more hikes) vs dovish wording.")
        if ev["kind"] == "fomc":
            return "Rate decision 2:00pm ET + press conference 2:30pm. XANTHUM sends the hike/cut prediction the moment the decision headline lands."
        if ev.get("rid") == 10:
            import macro_predict as mp
            out = []
            for e in ("cpi_high", "cpi_low"):
                st = mp._study(e)
                spy = next((r for r in st.get("rows", []) if r["ticker"] == "SPY"), None)
                if spy:
                    c, why = mp.call_for(spy)
                    out.append(f"{'HOT (≥0.4% m/m)' if e == 'cpi_high' else 'SOFT (≤0.1%)'} → S&P next month {why}")
            return "; ".join(out) or ev["what"]
    except Exception as e:
        print(f"[macro_calendar] expectation {ev.get('name')}: {e!r}")
    return ev.get("what", "")


# ------------------------------------------------------------------ the calendar
def upcoming(days: int = 8) -> list[dict]:
    evs = []
    try:
        evs += fred_releases(days)
    except Exception as e:
        print(f"[macro_calendar] FRED calendar: {e!r}")
    try:
        f = fomc_dates()
        today, cut = date.today().isoformat(), (date.today() + timedelta(days=days)).isoformat()
        for d in f["decisions"]:
            if today <= d <= cut:
                evs.append({"kind": "fomc", "name": "FOMC rate decision + press conference", "date": d, "et": "14:00",
                            "what": "the Fed sets interest rates"})
        for d in f["minutes"]:
            if today <= d <= cut:
                evs.append({"kind": "minutes", "name": "Fed meeting minutes", "date": d, "et": "14:00",
                            "what": "detailed notes of the last Fed meeting — hints at the next move"})
    except Exception as e:
        print(f"[macro_calendar] FOMC calendar: {e!r}")
    try:
        cut = (date.today() + timedelta(days=days)).isoformat()
        evs += [a for a in auctions_upcoming() if date.today().isoformat() <= a["date"] <= cut]
    except Exception as e:
        print(f"[macro_calendar] auctions: {e!r}")
    for e in evs:
        e["local"] = _et_to_local(e["date"], e["et"]).isoformat(timespec="minutes")
    return sorted(evs, key=lambda e: e["local"])


def brief(days: int = 1, title: str = "📅 MACRO RADAR — today & tomorrow") -> str:
    evs = upcoming(days + 1)
    if not evs:
        return ""
    L = [title + " (times = your time / New York)"]
    try:                                                    # 2026-10-18: market brain (regime + tested playbook + economist note)
        import market_brain
        if os.environ.get("MARKET_BRAIN", "1") != "0":
            L += market_brain.lines(market_brain.build(), short=False) + [""]
    except Exception as e:
        print(f"[macro_calendar] market brain: {e!r}")
    try:                                                    # 2026-10-07 Moomoo: FedWatch odds + earnings on your holdings
        import moomoo_alerts
        L += moomoo_alerts.fedwatch_lines() + moomoo_alerts.earnings_lines(7 if days >= 7 else 3)
    except Exception:
        pass
    try:
        import macroradar
        b = macroradar.backdrop()
        if b:
            L.append(b)
        mv = macroradar.unusual_moves()
        if mv:
            L.append("⚡ Unusual macro moves: " + " | ".join(mv))
    except Exception:
        pass
    for e in evs:
        lt = datetime.fromisoformat(e["local"])
        imp = "🔴" if e["kind"] in ("fomc",) or e.get("rid") in (10, 50, 54) or e.get("term") in ("10Y", "30Y") else "🟠"
        L.append(f"\n{imp} {lt:%a %d %b %H:%M} / {e['et']} ET — {e['name']}" + (f" (${e['amount_b']}B)" if e.get("amount_b") else ""))
        L.append(f"   {expectation(e)}")
    L.append("\nXANTHUM will message you again ~1h before each 🔴/🟠 event and right after with the result. History, not a guarantee.")
    return "\n".join(L)


# ------------------------------------------------------------------ results
def auction_result(ev: dict) -> str | None:
    """After 1pm ET: the real result of today's auction, graded vs its own history."""
    term = ev["term"]
    rows = _get(f"{TD}/auctioned?format=json&type={'Bond' if term in ('20Y', '30Y') else 'Note'}&days=2").json()
    r = next((x for x in rows if _term_years(x.get("securityTerm", "")) == {v: k for k, v in TERMS.items()}[term]
              and _adate(x) == ev["date"] and x.get("bidToCoverRatio")), None)
    if not r:
        return None
    h = [x for x in auction_history(term) if x["date"] < ev["date"]][-12:]
    btc, yld = float(r["bidToCoverRatio"]), float(r["highYield"])
    ind = _indirect(r)
    avg_btc = sum(x["btc"] for x in h) / len(h) if h else None
    avg_ind = sum(x["indirect"] for x in h) / len(h) if h else None
    grade = "NORMAL"
    if avg_btc and btc <= avg_btc * 0.95:
        grade = "WEAK"
    elif avg_btc and btc >= avg_btc * 1.05:
        grade = "STRONG"
    st = auction_study(term)
    nxt = st["weak"] if grade == "WEAK" else st["strong"] if grade == "STRONG" else st["all"]
    L = [f"🏛 {term} AUCTION RESULT — {'🔴 WEAK' if grade == 'WEAK' else '🟢 STRONG' if grade == 'STRONG' else '⚪ NORMAL'} demand",
         "(The US government sold new bonds to raise money. Weak buyer interest pushes interest rates up, which usually hurts tech and growth stocks.)",
         f"Yield {yld:.3f}% · bid-to-cover {btc:.2f}" + (f" (last-12 avg {avg_btc:.2f})" if avg_btc else "")
         + f" · foreign/indirect {ind * 100:.0f}%" + (f" (avg {avg_ind * 100:.0f}%)" if avg_ind else ""),
         f"After past {grade.lower()} {term} auctions, next day: bonds TLT {nxt['TLT']}; S&P {nxt['SPY']}.",
         ("Weak demand = buyers want higher yields → pressure on rate-sensitive stocks (tech, small caps, REITs)."
          if grade == "WEAK" else "Strong demand = yields ease → supportive for stocks and bonds." if grade == "STRONG"
          else "Nothing unusual — little reason for a big market move from this."),
         "Not advice."]
    return "\n".join(L)


# ------------------------------------------------------------------ loop
def _send(msg: str) -> None:
    try:
        import telegram_bridge
        import macro_impact
        telegram_bridge.send("macro", macro_impact.enrich(msg))
    except Exception as e:
        print(f"[macro_calendar] telegram: {e!r}")


def tick(now: datetime | None = None, send: bool = True) -> list[str]:
    now = now or datetime.now()
    try:
        import moomoo_alerts
        moomoo_alerts.tick(send)                            # analyst upgrades (throttled 30 min)
    except Exception as e:
        print(f"[macro_calendar] moomoo alerts: {e!r}")
    st = _j(STATE, {})
    sent = []
    day = now.strftime("%Y-%m-%d")
    # morning brief (weekdays) + Sunday evening week-ahead
    bt = os.environ.get("MACRO_BRIEF_TIME", "07:30")
    if now.weekday() < 5 and now.strftime("%H:%M") >= bt and st.get("brief") != day:
        try:
            m = brief(1)
        except Exception as e:                 # 2026-10-09: network down at 07:30 → brief was marked sent but never sent
            print(f"[macro_calendar] brief failed, will retry: {e!r}")
            m = None
        if m:
            if send:
                _send(m)
            st["brief"] = day
            sent.append("brief")
    if now.weekday() == 6 and now.strftime("%H:%M") >= "20:00" and st.get("week") != day:
        m = brief(7, "📅 MACRO RADAR — WEEK AHEAD")
        if m and send:
            _send(m)
        st["week"] = day
        sent.append("week")
    if st.get("regime_check", "") < now.strftime("%Y-%m-%d %H"):
        try:
            import macroradar
            macroradar.regime_watch(send)
        except Exception as e:
            print(f"[macro_calendar] regime watch: {e!r}")
        st["regime_check"] = now.strftime("%Y-%m-%d %H")
    done = set(st.get("done", []))
    for e in upcoming(2):
        lt = datetime.fromisoformat(e["local"])
        key = f"{e['name']}|{e['date']}"
        if timedelta(0) <= lt - now <= timedelta(minutes=70) and key + "|pre" not in done:
            if send and os.environ.get("MACRO_REMINDERS", "0") == "1":   # 2026-10-27 owner: reminders were spam
                _send(f"⏰ IN ~{max(1, int((lt - now).total_seconds() // 60))} MIN — {e['name']} "
                      f"({lt:%H:%M} your time / {e['et']} ET)\n{expectation(e)}")
            done.add(key + "|pre")
            sent.append("pre:" + e["name"])
        if e["kind"] == "auction" and timedelta(minutes=5) <= now - lt <= timedelta(hours=6) and key + "|res" not in done:
            try:
                m = auction_result(e)
            except Exception as ex:
                m = None
                print(f"[macro_calendar] auction result: {ex!r}")
            if m:
                if send:
                    _send(m)
                done.add(key + "|res")
                sent.append("res:" + e["name"])
    st["done"] = sorted(done)[-300:]
    _w(STATE, st)
    return sent


def _loop():
    time.sleep(150)
    while True:
        try:
            tick()
        except Exception as e:
            print(f"[macro_calendar] tick: {e!r}")
        time.sleep(300)


def start() -> None:
    global _started
    if _started or os.environ.get("MACRO_CALENDAR", "1") == "0" or os.environ.get("XANTHUM_MARKET", "US") != "US":
        return
    _started = True
    threading.Thread(target=_loop, daemon=True, name="macro-calendar").start()
    print("[macro_calendar] started — FRED releases, FOMC decisions/minutes, Treasury auctions → Telegram")
