"""alt_data.py — the Quiver-Quant-style datasets XANTHUM did not have yet, taken straight from the free
government sources Quiver itself uses (no Quiver account, no scraping of their site). US terminal only.

  gov_dod      Department of War (DoD) daily contract announcements (≥ $7.5M, published ~17:00 ET every
               business day — the TIMELY one). war.gov RSS → the day's article → "Company, City, State, has been
               awarded $X …" paragraphs.
  gov_usa      USAspending.gov contract actions ≥ $25M, all agencies, mapped to the listed PARENT company
               (recipient parent name). Broader but LAGGED: DoD data reaches USAspending ~90 days late.
  lobbying     Senate LDA filings: a company's quarterly lobbying spend vs the same quarter a year earlier
               (≥ 2× and ≥ $250k). Quarterly, slow.
  fund13f      13F-HR filings of well-known funds (Berkshire, Pershing, Scion, Appaloosa, Duquesne, ARK …):
               NEW positions and ≥ 50% adds worth ≥ 1% of the fund. 45-day reporting lag.
  (WARN layoffs: no free nationwide feed — every state publishes its own format. Not built.)

Every event is logged in alt_data_log.json with its ticker and ET date, then graded on the NEXT session's open
→ close 5 and 20 sessions later, minus SPY over the same window. record() = the scoreboard per source, so the
owner can see which dataset is actually accurate before trusting any of them. Contract awards worth ≥
ALT_GOV_ALERT_PCT (0.5%) of the company's market cap are Telegrammed (news bot); everything else is log-only.
Alert/log only — never trades. ALT_DATA=0 turns it off.
"""
from __future__ import annotations

import html as _html
import json
import os
import re
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).parent
LOG = ROOT / "alt_data_log.json"
STATE = ROOT / "alt_data_state.json"
UA = os.environ.get("SEC_USER_AGENT", "XANTHUM personal research tool admin@xanthum.local")
BROWSER_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129 Safari/537.36"
SOURCES = {"gov_dod": "DoD daily contracts", "gov_usa": "USAspending contracts", "lobbying": "Lobbying spend jump",
           "fund13f": "Famous-fund 13F buys"}
FUNDS = {  # CIK → name (13F-HR filers)
    1067983: "Berkshire Hathaway", 1336528: "Pershing Square (Ackman)", 1649339: "Scion (Burry)",
    1656456: "Appaloosa (Tepper)", 1536411: "Duquesne (Druckenmiller)", 1061768: "Baupost (Klarman)",
    1040273: "Third Point (Loeb)", 1079114: "Greenlight (Einhorn)", 1697748: "ARK Investment (Wood)",
    1029160: "Soros Fund Management", 1135730: "Coatue", 1167483: "Tiger Global", 1061165: "Lone Pine",
    1103804: "Viking Global", 1791786: "Elliott Investment Mgmt", 1350694: "Bridgewater",
}
_lock = threading.Lock()
_started = False
_names: dict | None = None


# ------------------------------------------------------------------ helpers
def _jload(p: Path, d):
    try:
        return json.loads(p.read_text())
    except Exception:
        return d


def _req(url: str, *, post: dict | None = None, ua: str = UA, timeout: int = 30):
    import requests
    h = {"User-Agent": ua, "Accept": "application/json, text/html, */*"}
    r = requests.post(url, json=post, headers=h, timeout=timeout) if post is not None else \
        requests.get(url, headers=h, timeout=timeout)
    r.raise_for_status()
    return r


_SUFFIX = re.compile(r"\b(the|inc|incorporated|corp|corporation|co|company|companies|ltd|limited|llc|l\.l\.c|lp|l\.p|"
                     r"plc|holdings?|group|n\.?v|s\.?a|ag|se|de|del|class [a-c]|cl [a-c]|com|new)\b\.?")


_ABBR = {"pete": "petroleum", "amer": "america", "finl": "financial", "hldgs": "", "intl": "international",
         "sys": "systems", "svcs": "services", "matls": "materials", "entmt": "entertainment", "tech": "technologies",
         "pharmaceuticals": "pharmaceuticals", "mfg": "manufacturing", "natl": "national", "commns": "communications",
         "of": "", "and": "", "cap": "", "stk": "", "shs": "", "ord": "", "adr": "", "sponsored": ""}


def _norm(name: str) -> str:
    s = (name or "").lower().replace("&", " and ")
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    s = _SUFFIX.sub(" ", s)
    s = " ".join(_ABBR.get(w, w) for w in s.split())
    return re.sub(r"\s+", " ", s).strip()


_FIGI = ROOT / "sec_cache" / "figi_cusip.json"


def cusip_tickers(cusips: list[str]) -> dict[str, str | None]:
    """CUSIP → US ticker via OpenFIGI (free, no key: 10 ids per request, ~25 requests/min). Cached forever."""
    cache = _jload(_FIGI, {})
    todo = [c for c in dict.fromkeys(cusips) if c and c not in cache]
    import requests
    for i in range(0, len(todo), 10):
        chunk = todo[i:i + 10]
        try:
            r = requests.post("https://api.openfigi.com/v3/mapping", timeout=20,
                              json=[{"idType": "ID_CUSIP", "idValue": c, "exchCode": "US"} for c in chunk])
            if r.status_code == 429:
                time.sleep(30)
                continue
            for c, res in zip(chunk, r.json()):
                d = [x for x in res.get("data", []) if x.get("securityType") in ("Common Stock", "ADR", "REIT", "ETP")]
                cache[c] = (d[0]["ticker"].replace("/", "-") if d else None)
        except Exception:
            break
        time.sleep(2.6)
    try:
        _FIGI.parent.mkdir(exist_ok=True)
        _FIGI.write_text(json.dumps(cache))
    except Exception:
        pass
    return {c: cache.get(c) for c in cusips}


def _name_map() -> dict[str, str]:
    """normalized SEC company title → ticker (SEC company_tickers.json, cached a week)."""
    global _names
    if _names is not None:
        return _names
    cache = ROOT / "sec_cache" / "company_tickers.json"
    try:
        if not cache.exists() or time.time() - cache.stat().st_mtime > 7 * 86400:
            cache.parent.mkdir(exist_ok=True)
            cache.write_text(_req("https://www.sec.gov/files/company_tickers.json").text)
        rows = json.loads(cache.read_text()).values()
    except Exception:
        rows = []
    m: dict[str, str] = {}
    for r in rows:
        tk = str(r.get("ticker", "")).upper()
        if not tk or "-" in tk or (len(tk) == 5 and tk[-1] in "WRUP"):
            continue
        m.setdefault(_norm(r.get("title", "")), tk)    # first = primary listing
    _names = m
    return m


ALIASES = {"raytheon": "RTX", "rtx": "RTX", "cellco partnership": "VZ", "verizon": "VZ", "at and t": "T",
           "huntington ingalls": "HII", "electric boat": "GD", "bath iron works": "GD", "gulfstream": "GD",
           "sikorsky": "LMT", "pratt and whitney": "RTX", "collins aerospace": "RTX", "boeing": "BA",
           "general electric": "GE", "ge aerospace": "GE", "l3harris": "LHX", "leidos": "LDOS",
           "booz allen hamilton": "BAH", "science applications international": "SAIC", "caci": "CACI",
           "kbr": "KBR", "humana military": "HUM", "palantir usg": "PLTR", "palantir": "PLTR",
           "honeywell": "HON", "textron": "TXT", "bell textron": "TXT", "oshkosh defense": "OSK",
           "amentum": "AMTM", "v2x": "VVX", "parsons": "PSN", "fluor": "FLR", "jacobs": "J", "anduril": None,
           "spacex": None, "space exploration technologies": None, "triwest": None}


def to_ticker(name: str) -> str | None:
    """Company name → listed US ticker, or None. Exact normalized match first, then a known-parent alias, then
    'starts with' a listed name of ≥ 2 words (subsidiary names like 'General Dynamics Information Technology')."""
    n = _norm(name)
    if not n:
        return None
    for k, v in ALIASES.items():
        if n == k or n.startswith(k + " "):
            return v
    m = _name_map()
    if n in m:
        return m[n]
    words = n.split()
    for k in range(len(words) - 1, 1, -1):          # longest prefix of ≥ 2 words that is a listed company
        cand = " ".join(words[:k])
        if cand in m:
            return m[cand]
    return None


def _mcap(tk: str) -> float | None:
    try:
        import moomoo_data as md
        rows = md.snapshot_many([tk]) or []          # 2026-10-13: returns a LIST (was read as a dict → always None)
        row = rows[0] if rows else {}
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


def _add(log: list, ev: dict) -> bool:
    key = ev["key"]
    if any(e.get("key") == key for e in log[-5000:]):
        return False
    ev.setdefault("logged", datetime.now().isoformat(timespec="minutes"))
    log.append(ev)
    return True


# ------------------------------------------------------------------ 1. DoD daily contracts (timely)
DOD_RSS = "https://www.war.gov/DesktopModules/ArticleCS/RSS.ashx?ContentType=400&Site=945&max=10"
_AWARD = re.compile(r"^(?P<co>[A-Z0-9][^,]{2,90}?),\s+(?:doing business as [^,]+,\s+)?[A-Z][A-Za-z .'-]+,\s+"
                    r"[A-Z][A-Za-z .]+,?\s+(?:\(.*?\)\s+)?(?:is|was|has been|have been|are|were)\s+"
                    r"(?:being\s+)?(?:awarded|issued|modified|given)\b.*?\$(?P<amt>[\d,]{6,})", re.S)


def _dod_articles() -> list[tuple[str, str]]:
    xml = _req(DOD_RSS, ua=BROWSER_UA).text
    out = []
    for it in xml.split("<item>")[1:]:
        link = re.search(r"<link>\s*(\S+?)\s*</link>", it)
        title = re.search(r"Contracts for ([A-Za-z.]+ \d{1,2}, \d{4})", it)
        if link and title:
            try:
                d = datetime.strptime(title.group(1).replace(".", ""), "%b %d, %Y")
            except ValueError:
                try:
                    d = datetime.strptime(title.group(1).replace(".", ""), "%B %d, %Y")
                except ValueError:
                    continue
            out.append((link.group(1), d.strftime("%Y-%m-%d")))
    return out


def parse_dod(page: str) -> list[dict]:
    """Paragraphs of a DoD 'Contracts for …' article → [{company, amount, text}]."""
    out = []
    for p in re.findall(r"<p[^>]*>(.*?)</p>", page, re.S):
        t = _html.unescape(re.sub(r"<[^>]+>", " ", p))
        t = re.sub(r"\s+", " ", t).strip()
        m = _AWARD.match(t)
        if m:
            out.append({"company": m.group("co").strip(), "amount": float(m.group("amt").replace(",", "")),
                        "text": t[:400]})
    return out


def scan_dod(log: list, st: dict) -> list[dict]:
    new = []
    seen = set(st.get("dod_seen", []))
    for link, day in _dod_articles():
        if link in seen:
            continue
        try:
            page = _req(link, ua=BROWSER_UA).text
        except Exception as e:
            # war.gov's Akamai blocks scripted requests (403) — say it once per run, not once per article
            if not st.get("_dod_warned"):
                print(f"[alt_data] DoD contract pages blocked ({e.__class__.__name__}) — DoD lane idle, USAspending still runs")
                st["_dod_warned"] = True
            break
        seen.add(link)
        per: dict[str, dict] = {}
        for a in parse_dod(page):
            tk = to_ticker(a["company"])
            if not tk:
                continue
            b = per.setdefault(tk, {"amount": 0.0, "company": a["company"], "texts": []})
            b["amount"] += a["amount"]
            b["texts"].append(a["text"])
        for tk, b in per.items():
            ev = {"key": f"dod:{day}:{tk}", "source": "gov_dod", "ticker": tk, "date": day, "amount": b["amount"],
                  "company": b["company"], "detail": b["texts"][0][:300], "n_awards": len(b["texts"]), "link": link}
            if _add(log, ev):
                new.append(ev)
    st["dod_seen"] = list(seen)[-60:]
    st.pop("_dod_warned", None)
    return new


# ------------------------------------------------------------------ 2. USAspending (all agencies, lagged)
USA_TX = "https://api.usaspending.gov/api/v2/search/spending_by_transaction/"


def scan_usaspending(log: list, st: dict, days: int = 14, min_amt: float = 25e6) -> list[dict]:
    end = date.today()
    body = {"filters": {"award_type_codes": ["A", "B", "C", "D"],
                        "time_period": [{"start_date": str(end - timedelta(days=days)), "end_date": str(end)}],
                        "award_amounts": [{"lower_bound": min_amt}]},
            "fields": ["Award ID", "Recipient Name", "Transaction Amount", "Action Date", "Awarding Agency",
                       "Transaction Description", "recipient_id"],
            "sort": "Transaction Amount", "order": "desc", "limit": 60, "page": 1}
    rows = _req(USA_TX, post=body).json().get("results", [])
    parents = st.setdefault("usa_parent", {})
    new = []
    for r in rows:
        if float(r.get("Transaction Amount") or 0) < min_amt:
            continue
        rid = r.get("recipient_id") or ""
        if rid and rid not in parents:
            try:
                d = _req(f"https://api.usaspending.gov/api/v2/recipient/{rid}/").json()
                parents[rid] = d.get("parent_name") or d.get("name") or ""
            except Exception:
                parents[rid] = ""
            time.sleep(0.2)
        name = parents.get(rid) or r.get("Recipient Name") or ""
        tk = to_ticker(name) or to_ticker(r.get("Recipient Name") or "")
        amt = float(r.get("Transaction Amount") or 0)
        if not tk or amt <= 0:
            continue
        ev = {"key": f"usa:{r.get('Award ID')}:{r.get('Action Date')}", "source": "gov_usa", "ticker": tk,
              # graded from "date" = when WE saw it (no look-ahead)
              "date": str(date.today()), "action_date": r.get("Action Date"),
              "amount": amt, "company": name or r.get("Recipient Name"),
              "agency": r.get("Awarding Agency"), "detail": (r.get("Transaction Description") or "")[:300]}
        if _add(log, ev):
            new.append(ev)
    if len(parents) > 4000:
        st["usa_parent"] = dict(list(parents.items())[-3000:])
    return new


# ------------------------------------------------------------------ 3. Lobbying (Senate LDA, quarterly)
LDA = ("https://lda.senate.gov/api/v1/filings/", "https://lda.gov/api/v1/filings/")
PERIODS = ("first_quarter", "second_quarter", "third_quarter", "fourth_quarter")


def _lda_spend(client: str, year: int, period: str) -> float | None:
    for base in LDA:
        try:
            import requests
            q = requests.get(base, params={"client_name": client, "filing_year": year, "filing_period": period,
                                           "page_size": 25},
                             headers={"User-Agent": BROWSER_UA, "Accept": "application/json"}, timeout=25)
            if q.status_code != 200:
                continue
            tot = 0.0
            for f in q.json().get("results", []):
                tot += float(f.get("expenses") or 0) + float(f.get("income") or 0)
            return tot
        except Exception:
            continue
    return None


def scan_lobbying(log: list, tickers: list[str], names: dict[str, str]) -> list[dict]:
    """For each ticker: last completed quarter vs the same quarter a year earlier."""
    today = date.today()
    q = (today.month - 1) // 3            # current quarter index 0-3 → last completed = q-1
    yr, qi = (today.year, q - 1) if q > 0 else (today.year - 1, 3)
    new = []
    for tk in tickers:
        nm = names.get(tk)
        if not nm:
            continue
        now_s = _lda_spend(nm, yr, PERIODS[qi])
        if now_s is None:
            return new                     # API unreachable — stop, try next week
        if now_s < 250_000:
            continue
        prev = _lda_spend(nm, yr - 1, PERIODS[qi]) or 0.0
        if now_s >= 2 * max(prev, 1):
            ev = {"key": f"lda:{tk}:{yr}{qi}", "source": "lobbying", "ticker": tk, "date": str(today),
                  "amount": now_s, "company": nm, "detail": f"Q{qi + 1} {yr} lobbying ${now_s:,.0f} vs ${prev:,.0f} a year earlier"}
            if _add(log, ev):
                new.append(ev)
        time.sleep(0.5)
    return new


# ------------------------------------------------------------------ 4. Famous-fund 13F buys
def _fund_filings(cik: int) -> list[tuple[str, str]]:
    r = _req(f"https://data.sec.gov/submissions/CIK{cik:010d}.json").json()["filings"]["recent"]
    return [(a, d) for a, f, d in zip(r["accessionNumber"], r["form"], r["filingDate"]) if f == "13F-HR"]


def _holdings(cik: int, acc: str) -> dict[str, dict]:
    """issuer-normalized → {name, value, shares} from the filing's information table (puts/calls skipped)."""
    base = f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-', '')}/"
    idx = _req(base + "index.json").json()
    xmls = [i["name"] for i in idx.get("directory", {}).get("item", []) if i["name"].lower().endswith(".xml")
            and "primary_doc" not in i["name"].lower()]
    if not xmls:
        return {}
    x = _req(base + xmls[0]).text
    x = re.sub(r"<(/?)\w+:", r"<\1", x)                 # drop namespaces
    out: dict[str, dict] = {}
    for row in re.findall(r"<infoTable>(.*?)</infoTable>", x, re.S):
        g = lambda t: (re.search(rf"<{t}>(.*?)</{t}>", row, re.S) or [None, ""])[1].strip()  # noqa: E731
        if g("putCall"):
            continue
        nm = g("nameOfIssuer")
        k = _norm(nm)
        b = out.setdefault(k, {"name": nm, "value": 0.0, "shares": 0.0, "cusip": g("cusip")})
        b["value"] += float(g("value") or 0)
        b["shares"] += float(g("sshPrnamt") or 0)
    return out


def scan_13f(log: list, st: dict, backfill: int = 0) -> list[dict]:
    """New positions / ≥50% adds worth ≥1% of the fund, for every new 13F-HR of a tracked fund.
    backfill>0 also replays that many past quarters (so the scoreboard has history on day one)."""
    seen = st.setdefault("f13_seen", {})
    new = []
    for cik, fund in FUNDS.items():
        try:
            fl = _fund_filings(cik)
        except Exception:
            continue
        time.sleep(0.15)
        todo = list(range(min(len(fl) - 1, max(1, backfill))))  # index i compares fl[i] with fl[i+1]
        for i in todo:
            acc, fdate = fl[i]
            if seen.get(str(cik)) == acc and not backfill:
                break
            try:
                cur, prev = _holdings(cik, acc), _holdings(cik, fl[i + 1][0])
            except Exception:
                continue
            time.sleep(0.3)
            total = sum(v["value"] for v in cur.values()) or 1
            big = [v["cusip"] for v in cur.values() if v["value"] / total >= 0.01]
            figi = cusip_tickers(big)
            for k, v in cur.items():
                p = prev.get(k)
                share = v["value"] / total
                if share < 0.01:
                    continue
                kind = "new" if not p else ("add" if v["shares"] >= 1.5 * max(p["shares"], 1) else None)
                if not kind:
                    continue
                tk = figi.get(v["cusip"]) or to_ticker(v["name"])
                if not tk:
                    continue
                ev = {"key": f"13f:{cik}:{acc}:{tk}", "source": "fund13f", "ticker": tk, "date": fdate,
                      "amount": v["value"], "company": v["name"], "fund": fund,
                      "detail": f"{fund}: {'NEW position' if kind == 'new' else 'added ' + str(round((v['shares'] / max(p['shares'], 1) - 1) * 100)) + '%'} "
                                f"— {share * 100:.1f}% of the fund"}
                if _add(log, ev):
                    new.append(ev)
        if fl:
            seen[str(cik)] = fl[0][0]
    return new


# ------------------------------------------------------------------ grading + scoreboard
def grade(max_events: int = 400) -> int:
    """r5 / r20 = (next session open → close 5 / 20 sessions later) minus SPY over the same bars, in %."""
    log = _jload(LOG, [])
    todo = [e for e in log if e.get("ticker") and e.get("date") and (e.get("r5") is None or e.get("r20") is None)
            and (date.today() - date.fromisoformat(e["date"][:10])).days >= 8][:max_events]
    if not todo:
        return 0
    import yfinance as yf
    tks = sorted({e["ticker"] for e in todo} | {"SPY"})
    start = min(e["date"][:10] for e in todo)
    try:
        df = yf.download(tks, start=start, progress=False, threads=4, group_by="ticker", auto_adjust=True)
    except Exception:
        return 0
    n = 0
    for e in todo:
        try:
            a, s = df[e["ticker"]].dropna(), df["SPY"].dropna()
            a = a[a.index.strftime("%Y-%m-%d") > e["date"][:10]]
            s = s[s.index.strftime("%Y-%m-%d") > e["date"][:10]]
            for h, key in ((5, "r5"), (20, "r20")):
                if e.get(key) is None and len(a) > h and len(s) > h:
                    ra = a["Close"].iloc[h] / a["Open"].iloc[0] - 1
                    rs = s["Close"].iloc[h] / s["Open"].iloc[0] - 1
                    e[key] = round(float(ra - rs) * 100, 2)
                    n += 1
        except Exception:
            continue
    LOG.write_text(json.dumps(log[-6000:], indent=1))
    return n


def record() -> dict:
    """Per source: events, graded, avg excess return vs SPY at 5 and 20 sessions, % that beat SPY, ± band."""
    import statistics as stt
    out = {}
    log = _jload(LOG, [])
    for src, label in SOURCES.items():
        ev = [e for e in log if e.get("source") == src]
        row = {"label": label, "events": len(ev)}
        for k in ("r5", "r20"):
            xs = [e[k] for e in ev if e.get(k) is not None]
            row[f"n_{k}"] = len(xs)
            row[f"avg_{k}"] = round(stt.mean(xs), 2) if xs else None
            row[f"beat_{k}"] = round(sum(x > 0 for x in xs) / len(xs) * 100) if xs else None
            row[f"band_{k}"] = round(1.96 * stt.pstdev(xs) / len(xs) ** 0.5, 2) if len(xs) > 2 else None
        row["verdict"] = ("too few graded" if row["n_r20"] < 30 else
                          "EDGE" if row["avg_r20"] - (row["band_r20"] or 0) > 0 else
                          "NEGATIVE" if row["avg_r20"] + (row["band_r20"] or 0) < 0 else "no clear edge")
        out[src] = row
    return out


def recent(n: int = 40) -> list[dict]:
    return list(reversed(_jload(LOG, [])[-n:]))


# ------------------------------------------------------------------ alerts + loop
def _alert(evs: list[dict]) -> None:
    pct_min = float(os.environ.get("ALT_GOV_ALERT_PCT", "0.5"))
    lines = []
    for e in evs:
        if e["source"] not in ("gov_dod", "gov_usa"):
            continue
        mc = _mcap(e["ticker"])
        if not mc:
            continue
        pct = e["amount"] / mc * 100
        e["pct_mcap"] = round(pct, 2)
        if pct >= pct_min:
            lines.append(f"${e['ticker']} — ${e['amount'] / 1e6:,.0f}M = {pct:.1f}% of its market cap "
                         f"({SOURCES[e['source']]})\n  {e['detail'][:220]}")
    if lines:
        try:
            import telegram_bridge
            rec = record()
            r = rec.get("gov_dod", {})
            telegram_bridge.send("news", "🏛 BIG GOVERNMENT CONTRACT vs company size\n\n" + "\n\n".join(lines[:6])
                                 + f"\n\nTrack record so far (DoD lane): {r.get('n_r20', 0)} graded, "
                                   f"avg {r.get('avg_r20')}% vs SPY at 20 sessions — {r.get('verdict')}.\nNot advice.")
        except Exception as e:
            print(f"[alt_data] telegram: {e!r}")


def _universe_names() -> dict[str, str]:
    """ticker → SEC company name for holdings + last scan universe (lobbying lookups)."""
    inv = {v: k for k, v in _name_map().items()}
    tks: set[str] = set()
    try:
        import moomoo_bridge
        tks |= {str(p.get("ticker", "")).upper() for p in (moomoo_bridge.get_positions() or []) if p.get("ticker")}
    except Exception:
        pass
    try:
        u = json.loads((ROOT / "scan_universe_last.json").read_text())
        tks |= {str(x).upper() for x in (u if isinstance(u, list) else u.get("universe", []))[:300]}
    except Exception:
        pass
    raw = {}
    try:
        raw = {str(r["ticker"]).upper(): r["title"] for r in
               json.loads((ROOT / "sec_cache" / "company_tickers.json").read_text()).values()}
    except Exception:
        pass
    return {t: raw.get(t) or inv.get(t, "") for t in tks if t and "." not in t}


def poll_once(send: bool = True) -> dict:
    with _lock:
        st, log = _jload(STATE, {}), _jload(LOG, [])
        first = not st.get("started")
        res = {}
        for name, fn in (("gov_dod", lambda: scan_dod(log, st)), ("gov_usa", lambda: scan_usaspending(log, st)),
                         ("fund13f", lambda: scan_13f(log, st, backfill=4 if first else 0))):
            try:
                res[name] = fn()
            except Exception as e:
                print(f"[alt_data] {name} failed: {e!r}")
                res[name] = []
        if time.time() - st.get("lda_last", 0) > 7 * 86400:
            try:
                res["lobbying"] = scan_lobbying(log, list(_universe_names())[:150], _universe_names())
                st["lda_last"] = time.time()
            except Exception as e:
                print(f"[alt_data] lobbying failed: {e!r}")
        st["started"] = True
        st["last_poll"] = datetime.now().isoformat(timespec="minutes")
        STATE.write_text(json.dumps(st))
        LOG.write_text(json.dumps(log[-6000:], indent=1))
    if send and not first:
        _alert(res.get("gov_dod", []) + res.get("gov_usa", []))
    return {k: len(v) for k, v in res.items()}


def _loop():
    time.sleep(120)
    last_grade = 0.0
    while True:
        try:
            r = poll_once()
            if any(r.values()):
                print(f"[alt_data] new events: {r}")
            if time.time() - last_grade > 6 * 3600:
                grade()
                last_grade = time.time()
        except Exception as e:
            print(f"[alt_data] loop: {e!r}")
        time.sleep(max(15, int(os.environ.get("ALT_DATA_MIN", "60"))) * 60)


def start() -> None:
    global _started
    if _started or os.environ.get("ALT_DATA", "1") == "0" or os.environ.get("XANTHUM_MARKET", "US") != "US":
        return
    _started = True
    threading.Thread(target=_loop, daemon=True, name="alt-data").start()
    print("[alt_data] started — DoD + USAspending contracts, lobbying, famous-fund 13F (log + grade, alert-only)")


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "record":
        print(json.dumps(record(), indent=1))
    else:
        print(poll_once(send=False))
        print(grade())
        print(json.dumps(record(), indent=1))
