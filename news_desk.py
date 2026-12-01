"""
news_desk.py — the professional-analyst news feed (2026-10-01). Sends to the "news" Telegram bot.

Reads official + major-outlet RSS every NEWS_POLL_MIN minutes (no LLM, no cost), scores every headline by how much it can
move markets or a stock you care about, and sends:
  🚨 URGENT   — immediately (max NEWS_MAX_URGENT_PER_HOUR/hour): central-bank decisions, CPI/jobs/GDP prints, tariffs/war/sanctions,
                bank stress, plus company-moving news (earnings, guidance, M&A, SEC/probe, downgrade, bankruptcy…) on a stock
                you hold, paper-trade, or have in today's scan.
  📰 DIGEST   — the day's most important remaining stories, 2×/day (NEWS_DIGEST_TIMES, default 08:00,20:00).
Each item = headline + the link + one "why you should read this" line. The line comes from Qwen (cheap; capped at
NEWS_MAX_LLM_PER_DAY calls) with a rule-based fallback. We send the headline and the link only — never the article text.
US terminal = US + global macro feeds. Malaysia terminal = Malaysia feeds (BNM, Bursa, ringgit, Malaysian companies).
Read-only. Never trades. Telegram "news" on the news bot returns the latest top stories now.
"""
from __future__ import annotations

import hashlib
import html
import json
import os
import re
import threading
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

STATE = Path(__file__).parent / "news_desk_state.json"
_LOCK = threading.Lock()
_started = False
UA = {"User-Agent": "Mozilla/5.0 XANTHUM-news-desk"}


def _gn(q: str, region: str = "US") -> str:
    ceid = {"US": ("en-US", "US", "US:en"), "MY": ("en-MY", "MY", "MY:en")}[region]
    return f"https://news.google.com/rss/search?q={urllib.parse.quote(q)}&hl={ceid[0]}&gl={ceid[1]}&ceid={ceid[2]}"


FEEDS_US = [  # (name, url, source weight, kind)
    ("Federal Reserve", "https://www.federalreserve.gov/feeds/press_all.xml", 5, "official"),
    ("SEC", "https://www.sec.gov/news/pressreleases.rss", 3, "official"),
    ("CNBC Top", "https://www.cnbc.com/id/100003114/device/rss/rss.html", 1, "news"),
    ("CNBC Economy", "https://www.cnbc.com/id/20910258/device/rss/rss.html", 2, "news"),
    ("MarketWatch", "https://feeds.content.dowjones.io/public/rss/mw_topstories", 1, "news"),
    ("MarketWatch Pulse", "https://feeds.content.dowjones.io/public/rss/mw_marketpulse", 1, "news"),
    # 2026-10-12: removed — the URL now returns a 404 HTML page full of JavaScript (document.write/beacons), not RSS;
    # it was the last request before the 14:28 XProtect kill. ("Yahoo Finance", ".../news/rssindex", 0, "news")
    ("GNews Macro", _gn("(Federal Reserve OR FOMC OR CPI OR payrolls OR tariffs OR Treasury yields OR recession) when:1d"), 1, "news"),
    # 2026-10-03 (VST miss: "Trump administration plans $4B loan for Vistra nuclear plants", stock +4.9% on 3x volume,
    # never alerted because Vistra wasn't held/scanned): government money/deals for ANY listed company.
    ("GNews Gov deals", _gn("(\"Trump administration\" OR \"White House\" OR \"Department of Energy\" OR Pentagon OR "
                             "\"Commerce Department\" OR \"Defense Department\" OR \"U.S. government\") "
                             "(loan OR stake OR \"equity stake\" OR contract OR deal OR award OR grant OR investment) stock when:1d"), 2, "news"),
    # 2026-11-10: bad/shocking news on big companies (NVDA CEO spy story) — feeds big_news_brief
    ("GNews Big-name risk", _gn("(stock OR shares OR CEO OR company) (probe OR investigation OR lawsuit OR antitrust OR spy OR espionage OR scandal OR smuggling OR "
                                 "\"export controls\" OR subpoena OR resigns OR \"steps down\" OR hack OR breach OR recall OR fraud OR \"short seller\" OR "
                                 "\"congressional scrutiny\") (Nvidia OR Apple OR Microsoft OR Amazon OR Google OR Meta OR Tesla OR Nasdaq OR NYSE) when:1d"), 1, "news"),
    ("GNews Company risk", _gn("(\"shares fall\" OR \"stock plunges\" OR \"stock tumbles\" OR \"shares slump\") (probe OR investigation OR lawsuit OR fraud OR "
                                "scandal OR resigns OR \"steps down\" OR hack OR breach OR recall OR \"short seller\" OR subpoena) when:1d"), 1, "news"),
    ("GNews Geopolitics", _gn("(oil OR OPEC OR sanctions OR war OR \"trade deal\" OR China tariffs) markets when:1d"), 0, "news"),
]
FEEDS_MY = [
    ("GNews BNM/Economy", _gn("(\"Bank Negara\" OR OPR OR ringgit OR Malaysia economy OR Malaysia GDP OR Malaysia inflation) when:1d", "MY"), 3, "news"),
    ("GNews Bursa", _gn("(\"Bursa Malaysia\" OR KLCI OR Malaysia stocks OR Malaysian shares) when:1d", "MY"), 2, "news"),
    ("The Edge", _gn("site:theedgemalaysia.com when:1d", "MY"), 2, "news"),
    ("The Star Biz", _gn("site:thestar.com.my business when:1d", "MY"), 1, "news"),
    ("Bernama", _gn("site:bernama.com business OR economy when:1d", "MY"), 2, "news"),
    ("GNews Policy", _gn("(Malaysia budget OR Malaysia tariff OR Malaysia MIDA OR Malaysia investment OR EPF OR Petronas) when:1d", "MY"), 1, "news"),
]

# (regex, weight, tag)
RULES = [
    (r"\b(fomc|fed (?:cuts?|hikes?|raises?|holds?|keeps?|signals?)|rate (?:cut|hike|decision)|interest rates?|powell|jackson hole|dot plot|opr\b|bank negara|bnm)\b", 6, "Central bank"),
    (r"\b(cpi|consumer price|inflation|ppi|pce|nonfarm|payrolls?|jobs report|unemployment|jobless claims|gdp|retail sales|ism|pmi)\b", 4, "Macro data"),
    (r"\b(tariffs?|trade war|trade deal|sanctions?|embargo|export controls?|shutdown|debt ceiling|downgrade[sd]? (?:u\.?s\.?|the u\.?s|sovereign)|budget 20\d\d|malaysia budget)\b", 5, "Policy/trade"),
    (r"\b(war|invasion|missile|strike on|ceasefire|opec|oil (?:price|surge|plunge)|crude)\b", 3, "Geopolitics/oil"),
    (r"\b(bank (?:run|failure|collapse)|credit crunch|sovereign default|bankruptcy|chapter 11|liquidity crisis|circuit breaker|trading halt|flash crash)\b", 5, "Market stress"),
    (r"(?=.*\b(stocks?|shares|markets?|index|indices|s&p|nasdaq|dow|klci|yields?|dollar|ringgit|bitcoin|oil|gold|futures|wall street)\b).*\b(plunge[sd]?|soar[sd]?|surge[sd]?|tumble[sd]?|crash(?:es|ed)?|rall(?:y|ies|ied)|sell-?off|slump[sd]?)\b", 4, "Market move"),
    (r"\b(fomc (?:statement|minutes)|economic projections|beige book|monetary policy (?:statement|committee))\b", 4, "Central bank"),
    (r"\b(earnings|guidance|outlook|beats?|misses?|profit warning|revenue (?:forecast|miss|beat)|raises? (?:forecast|outlook)|cuts? (?:forecast|outlook)|dividend)\b", 3, "Earnings"),
    (r"^(?!.*\b(sues?|suing|lawsuit|union|cut ties|loses?|lost|cancel\w*|terminat\w*|protest\w*|ban(?:s|ned)?|probe|investigat\w*|challenge[sd]?|senators?|blocks?|halts?|mortgages?|home loans?|rate hikes?|rate cuts?|yields?|treasury yields)\b)"
     r"(?=.*\b(trump|administration|white house|department of (?:energy|defense|commerce|war)|pentagon|doe|dod|federal|"
     r"u\.s\.|us|u\.?s\.? government|government|navy|army|air force)\b)"
     r"(?=.*\b(loans?|stakes?|equity stake|contracts?|deals?|awards?|awarded|wins?|grants?|invest(?:s|ment)?|backs?|funding|offers?)\b)"
     r"(?=.*(\$\s?\d|\d+(?:\.\d+)?\s?(?:billion|million|bn|%)|\b(?:nuclear|missile|chips?|contract|stake)\b))", 7, "Government deal"),
    (r"^(?!.*\b(loses?|lost|cancel\w*|terminat\w*|protest\w*|sues?|lawsuit)\b)(?=.*\b(wins?|won|awarded|secures?|lands?|signs?|inks?|receives?)\b)"
     r"(?=.*\b(contracts?|orders?|deals?|agreements?|supply deal|partnership)\b)(?=.*(\$\s?\d|\d+(?:\.\d+)?\s?(?:billion|million|bn)))", 6, "Big contract"),
    (r"^(?!.*\b(rejects?|rejected|refus\w*|delays?|halts?|crl|complete response)\b).*?\b(fda (?:\w+ ){0,2}(?:approv\w*|clear\w*|grants?|nod)|receives? fda|wins? fda|approv\w* (?:by|from) (?:the )?fda|ema (?:approv\w*|backs?))", 6, "FDA approval"),
    # 2026-11-15 owner: "remove trial success" — rule removed (Nov press-wire trial-success buys: 1 win in 12 closed; the stock has usually already jumped).
    # 2026-10-21 SMCI miss: "preliminary Q1 update — revenue ~$19B vs est ~$15.2B" (after-hours, +11%) matched nothing.
    (r"^(?!.*\b(miss\w*|lowers?|cuts?|warns?|below|shortfall|withdraw\w*|delays?|disappoint\w*)\b)"
     r"(?=.*\b(preliminary|pre-?announce\w*|raises? (?:its |full[- ]year )?(?:guidance|outlook|forecast)|"
     r"(?:guidance|outlook|forecast) (?:raised|boosted|lifted))\b)"
     r"(?=.*\b(revenue|sales|earnings|results|quarter|q[1-4]|guidance|outlook)\b)"
     r"(?=.*\b(above|ahead of|beats?|exceed\w*|tops?|record|vs\.? (?:est|expect|consensus)|raises?|raised|stronger|up \d+%|surg\w*|soar\w*|jump\w*)\b)",
     6, "Earnings pre-announcement"),
    (r"\b(to be acquired|agrees? to be (?:bought|acquired)|takeover (?:bid|offer) for|buyout offer for|to take \w+ private|go-private deal|tender offer for"
     r"|to (?:buy|acquire) [A-Z][\w.&-]*(?: [A-Z][\w.&-]*)? for (?:about |nearly |roughly )?\$|on \$[\d.]+ ?(?:billion|bn) [A-Z][\w ]{2,30} (?:deal|takeover|buyout))", 5, "Takeover target"),
    (r"^(?!.*\b(ends?|ended|cuts?|drops?|dropped|terminat\w*|loses?|lost|not|without|instead of|rather than)\b)"
     r"(?=.*\b(altman|openai|nvidia|jensen huang|microsoft|google|alphabet|amazon|aws|apple|meta|tesla|musk|xai|anthropic|"
     r"oracle|broadcom|tsmc|softbank|pentagon|department of)\b)"
     r"(?=.*\b(partners?|partnership|close partner|deal|agreement|collaborat\w*|supplier|selects?|chooses?|picks?|"
     r"invests? in|stake in|teams? up|alliance|multi-?year)\b)", 6, "Big-name partnership"),
    (r"\b(acquires?|acquisition|merger|takeover|buyout|spin[- ]?off|buyback|stake|ipo|listing|delist)\b", 3, "M&A/corporate"),
    (r"\b(sec (?:charges|probe|investigation)|doj|antitrust|lawsuit|fraud|probe|subpoena|recall|fda (?:approv|reject)|approval|ceo (?:resign|steps? down|fired)|downgrades?|upgrades?)\b", 3, "Regulatory/analyst"),
    (r"\b(nvidia|apple|microsoft|amazon|alphabet|google|meta|tesla|broadcom|tsmc|openai|ai chips?|semiconductor|maybank|cimb|tenaga|petronas|public bank|ihh|genting|sime darby|klcc)\b", 1, "Mega-cap/bellwether"),
]
_RULES = [(re.compile(p, re.I), w, t) for p, w, t in RULES]
NOISE = re.compile(r"\b(accelerat\w* (?:and|while) revers|driver|car crash|road|murder|celebrity|horoscope|celebrity|recipe|sponsored|advertis|opinion:|how to|best credit card|mortgage rates today|coupon|deal of the day)\b", re.I)


def _load() -> dict:
    try:
        return json.loads(STATE.read_text())
    except Exception:
        return {}


def _save(s: dict) -> None:
    s["seen"] = dict(list(sorted(s.get("seen", {}).items(), key=lambda kv: kv[1])[-4000:]))
    STATE.write_text(json.dumps(s, indent=1, default=str))


def _market() -> str:
    return os.environ.get("XANTHUM_MARKET", "US") or "US"


def _fetch(name: str, url: str, weight: int, kind: str) -> list[dict]:
    try:
        raw = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=15).read()
        root = ET.fromstring(raw)
    except Exception as e:
        print(f"[news_desk] {name} failed: {str(e)[:80]}")
        return []
    out = []
    for it in list(root.iter("item"))[:40] + list(root.iter("{http://www.w3.org/2005/Atom}entry"))[:40]:
        def g(tag):
            el = it.find(tag)
            return (el.text or "").strip() if el is not None and el.text else ""
        title = html.unescape(g("title") or g("{http://www.w3.org/2005/Atom}title"))
        link = g("link")
        if not link:
            a = it.find("{http://www.w3.org/2005/Atom}link")
            link = a.get("href") if a is not None else ""
        pub = g("pubDate") or g("{http://www.w3.org/2005/Atom}updated")
        try:
            dt = parsedate_to_datetime(pub) if pub else None
            if dt and dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
        except Exception:
            dt = None
        src = name
        m = re.search(r"\s[-–]\s([^-–]{3,40})$", title)      # Google News appends " - Outlet"
        if name.startswith(("GNews", "The Edge", "The Star", "Bernama")) and m:
            src = m.group(1).strip()
            title = title[:m.start()].strip()
        if not title or not link:
            continue
        # 2026-11-03 (owner: urgent gov-deal news links were weeks/months old): hard freshness gate.
        # Google News (and any feed) can re-list old stories; an undated Google News item used to be stamped "now".
        _max_h = float(os.environ.get("NEWS_MAX_AGE_H", "36"))
        if dt is None and name.startswith("GNews"):
            continue
        if dt is not None and (datetime.now(timezone.utc) - dt).total_seconds() / 3600 > _max_h:
            continue
        out.append({"title": title, "link": link, "source": src, "feed": name, "w": weight, "kind": kind,
                    "ts": (dt or datetime.now(timezone.utc)).isoformat()})
    return out


def _my_names() -> dict:
    """tickers + company names we care about: held, paper-traded, in today's scan."""
    names = {}
    try:
        import moomoo_bridge
        for p in moomoo_bridge.get_positions() or []:
            names[(p.get("ticker") or "").upper()] = "held"
    except Exception:
        pass
    try:
        import paper_trades as pt
        for t in pt.list_trades():
            if not t.get("exit_date") and t.get("status", "open") == "open":
                names.setdefault((t.get("ticker") or "").upper(), "paper")
    except Exception:
        pass
    try:
        import scan_dedup
        for m in ("both", "buy"):
            c = scan_dedup.get_cached(m, _market())
            for card in (c or {}).get("cards", []):
                names.setdefault((card.get("ticker") or "").upper(), "scan")
    except Exception:
        pass
    names.pop("", None)
    return names


CATWATCH = Path(__file__).parent / "catalyst_watch.json"
_STOP = {"Trump", "Administration", "White", "House", "Department", "Energy", "Defense", "Commerce", "Pentagon", "Federal",
         "Government", "Plans", "Reportedly", "Stock", "Shares", "Billion", "Million", "Loan", "Deal", "Nuclear", "Corp", "Inc",
         "US", "U.S.", "The", "To", "For", "And", "With", "Of", "Says", "Report", "Exclusive", "Update",
         "Offer", "Offers", "Plans", "Wins", "Win", "Awards", "Awarded", "Takes", "Boost", "Output", "Upgrade", "Plants",
         "Next", "Navy", "Army", "Air", "Force", "Fighter", "Contract", "Missile", "Equity", "Stake", "Generation", "Gets",
         "Secures", "Lands", "Backs", "Approves", "Announces", "New", "Big", "Huge", "Major", "Massive", "Grant", "Funding",
         "Biden", "Congress", "Senate", "Washington", "America", "American", "Defense", "Navy's", "Pentagon's"}


_GENERIC = {"data", "budget", "trump", "white", "house", "federal", "government", "bank", "banks", "energy", "global",
            "american", "america", "china", "chinese", "national", "united", "states", "first", "new", "general", "group",
            "capital", "holdings", "international", "world", "market", "markets", "street", "wall", "stocks", "tech",
            "health", "power", "nuclear", "defense", "pentagon", "openai", "eras", "lime", "budget", "deal", "deals",
            "malaysia", "bursa", "europe", "european", "india", "japan", "korea", "today", "week", "billion", "million"}


ROUTINE = re.compile(r"^\s*(REG|RNS|RNS Number)\s*[-:]|transactions? in own shares|total voting rights|form 8\.3|"
                     r"holding\(s\) in company|director/pdmr|pdmr shareholding|block listing|net asset value|"
                     r"notice of (agm|general meeting)|result of (agm|general meeting)", re.I)


def resolve_ticker(title: str) -> str | None:
    """Best-effort company -> US ticker from a headline: an explicit (TICKER) / $TICKER first, else Yahoo search on
    the capitalised names in the headline. Returns None when unsure (no guessing)."""
    if ROUTINE.search(title or ""):                   # 2026-12-01: UK "REG - …" RNS notices, own-share / voting-rights filings
        return None
    m = re.search(r"\((?:NYSE|NASDAQ|NasdaqGS|Nasdaq)?:?\s*([A-Z]{1,5})\)|\$([A-Z]{1,5})\b", title)
    if m:
        return m.group(1) or m.group(2)
    aliases = {"raytheon": "RTX", "google": "GOOGL", "facebook": "META", "united technologies": "RTX", "general dynamics": "GD",
               "northrop": "NOC", "huntington ingalls": "HII", "l3harris": "LHX", "palantir": "PLTR", "westinghouse": "CCJ"}
    low = title.lower()
    for k, v in aliases.items():
        if k in low:
            return v
    _noise = {"Stock", "Stocks", "Shares", "Surges", "Soars", "Jumps", "Falls", "Rallies", "Climbs", "Slides", "Gains",
              "After", "Calls", "Says", "Inc", "Corp"}
    # 2026-12-01: "This chip stock is Morgan Stanley's new top pick" resolved to MS (the bank = the SOURCE of the pick, not
    # the subject) → card showed the bank's chart. Brokers/analyst firms named in a headline are skipped as names.
    _brokers = re.compile(r"\b(Morgan Stanley|Goldman(?: Sachs)?|JPMorgan|J\.?P\.? Morgan|Bank of America|BofA|Citi(?:group)?|"
                          r"Wells Fargo|UBS|Barclays|Deutsche Bank|Jefferies|Piper Sandler|Wedbush|Bernstein|Evercore|"
                          r"Mizuho|Needham|Raymond James|Cantor|Stifel|KeyBanc|Truist|Oppenheimer|Loop Capital|TD Cowen|"
                          r"Morningstar|Zacks|Motley Fool|Barron's|Reuters|Bloomberg|CNBC)\b", re.I)
    title = _brokers.sub("", title)
    names = []
    for w in re.findall(r"\b[A-Z][a-zA-Z&\.]{2,}(?:\s+[A-Z][a-zA-Z&\.]{2,})?", title):
        w = " ".join(x for x in w.split() if x not in _noise)      # "Cerebras Stock" -> "Cerebras" (CBRS miss)
        if w and w.split()[0] not in _STOP:
            names.append(w)
    try:
        import yfinance as yf
        for n in names[:3]:
            q = yf.Search(n, max_results=3).quotes or []
            for x in q:
                # 2026-10-10 tightened (mis-resolutions: "Budget 2027" → CAR Avis Budget, "Data centre … DayOne" →
                # DVLT Datavault, "OpenAI" → OAIW ETF, "Eras" → ERAS): the headline word must START the company's
                # name as a whole word, generic words never resolve, and funds/leveraged products are skipped.
                first = n.split()[0]
                cname = (x.get("longname") or x.get("shortname") or "").strip()
                if first.isupper() and 2 <= len(first) <= 5 and str(x.get("symbol", "")).upper() == first \
                        and x.get("quoteType") == "EQUITY":
                    return first                          # headline names the ticker itself ("… firm PTC in …")
                if first.lower() in _GENERIC or len(first) < 4:
                    break
                if x.get("quoteType") == "EQUITY" and x.get("exchange") in ("NYQ", "NMS", "NGM", "NCM", "ASE", "PCX", "BTS") \
                        and re.match(rf"{re.escape(first)}\b", cname, re.I) \
                        and not re.search(r"\b(ETF|Fund|Trust|2X|3X|Daily|Leveraged|Shares|Income)\b", cname, re.I):
                    return x["symbol"].upper()
    except Exception:
        return None
    return None


def add_catalyst(ticker: str, headline: str, link: str = "", play: bool = True) -> None:
    # 2026-10-10: the MY terminal was filling its catalyst_watch with US names (PTC, DVLT, and CAR from
    # "Budget 2027 … Bursa Malaysia") → US tickers in the Bursa scan. Each terminal keeps only its own market.
    _my = os.environ.get("XANTHUM_MARKET", "US") == "MY"
    if _my != str(ticker).upper().endswith(".KL"):
        return
    try:
        w = json.loads(CATWATCH.read_text()) if CATWATCH.exists() else []
    except Exception:
        w = []
    w = [x for x in w if x.get("ticker") != ticker] + [{"ticker": ticker, "headline": headline[:200], "link": link,
                                                        "at": datetime.now().isoformat(timespec="minutes"),
                                                        "play": bool(play)}]
    CATWATCH.write_text(json.dumps(w[-50:], indent=1))
    # 2026-10-05: every catalyst also gets its own BUY call + paper trade (catalyst lane — chart rules don't veto)
    # 2026-10-18: 8-K item 1.01 (often a plain credit line), policy-radar names and missed movers were ALSO turned into
    # "Catalyst news" paper trades (YHC, LYV, ALEC …) — they were meant as scan-universe pointers only → play=False.
    if not play:
        return
    try:
        import catalyst_plays
        threading.Thread(target=catalyst_plays.on_catalyst, args=(ticker, headline, link), daemon=True).start()
    except Exception as e:
        print(f"[news_desk] catalyst play {ticker}: {e!r}")


def catalyst_tickers(days: int = 4) -> list[str]:
    """Tickers with a government-deal / big-catalyst headline in the last `days` days — joins the scan universe."""
    try:
        cut = (datetime.now() - timedelta(days=days)).isoformat()
        return [x["ticker"] for x in json.loads(CATWATCH.read_text()) if x.get("at", "") >= cut]
    except Exception:
        return []


def score(item: dict, mine: dict) -> dict:
    t = item["title"]
    if NOISE.search(t):
        return {**item, "score": 0, "tags": []}
    sc, tags = item["w"], []
    for rx, w, tag in _RULES:
        if rx.search(t):
            sc += w
            if tag not in tags:
                tags.append(tag)
    hit = None
    up = t.upper()
    for tk, why in mine.items():
        base = tk.split(".")[0]
        if len(base) >= 2 and re.search(rf"(?<![A-Z0-9])\$?{re.escape(base)}(?![A-Z0-9])", up):
            hit = (tk, why)
            break
    if hit:
        sc += 4
        tags.append(f"{hit[0]} ({hit[1]})")
    if item["kind"] == "official":
        sc += 2
    age_h = (datetime.now(timezone.utc) - datetime.fromisoformat(item["ts"])).total_seconds() / 3600
    if age_h > 18:
        sc -= 6
    elif age_h > 6:
        sc -= 2
    return {**item, "score": sc, "tags": tags, "mine": hit[0] if hit else None}


def _why(item: dict, st: dict) -> dict:
    """One-line 'why read' via Qwen (capped), else rule-based."""
    day = datetime.now().strftime("%Y-%m-%d")
    used = st.setdefault("llm", {}).get(day, 0)
    fallback = {"why": "Matches: " + ", ".join(item["tags"] or ["market-relevant"]) + ".", "affects": item.get("mine") or "", "tone": "", "priority": "read"}
    if used >= int(os.environ.get("NEWS_MAX_LLM_PER_DAY", "40")):
        return fallback
    try:
        import llm_util
        sysm = ("You brief a professional financial analyst. For the headline given, reply ONLY JSON: "
                '{"why":"<=22 words: why a professional should read this, what it changes","affects":"<=10 words: sectors/tickers/assets hit",'
                '"tone":"risk-on|risk-off|bullish|bearish|mixed|neutral","priority":"must-read|read|skim"}. '
                "Use ONLY the headline; never invent numbers or facts not in it.")
        txt, _ = llm_util.complete(sysm, f"Headline: {item['title']}\nSource: {item['source']}", "{}", max_tokens=160, timeout=40)
        st["llm"] = {day: used + 1}
        m = re.search(r"\{.*\}", txt or "", re.S)
        if m:
            d = json.loads(m.group(0))
            return {"why": str(d.get("why", ""))[:200] or fallback["why"], "affects": str(d.get("affects", ""))[:120],
                    "tone": str(d.get("tone", ""))[:12], "priority": str(d.get("priority", "read"))[:10]}
    except Exception as e:
        print(f"[news_desk] llm brief failed: {e!r}")
    return fallback


BUY_TAGS = ("Government deal", "Big contract", "FDA approval", "Takeover target", "Big-name partnership", "Earnings pre-announcement")


_TAKE = re.compile(r"\b(to be acquired|agrees? to be (?:bought|acquired)|takeover (?:bid|offer) for|buyout offer for|tender offer for|to (?:buy|acquire))\b", re.I)


def _target_ticker(item: dict) -> str | None:
    """Takeover headlines: the TARGET is what jumps — resolve the company named on the target side."""
    if "Takeover target" not in item.get("tags", []):
        return None
    t = item["title"]
    m = _TAKE.search(t)
    if not m:
        return None
    if re.match(r"to (?:buy|acquire)", m.group(0), re.I):           # "C.H. Robinson to Buy RXO for $5.3B" → target after
        part = re.split(r"\bfor\b", t[m.end():], 1)[0]
    elif re.search(r"\bon \$[\d.]+ ?(?:billion|bn)", t, re.I) and not re.search(r"\bfor\b$", m.group(0), re.I) and m.start() == 0:
        part = t
    else:
        part = t[m.end():] if re.search(r"\bfor\b$", m.group(0), re.I) else t[:m.start()]
    return resolve_ticker(part) if part.strip() else None


def _is_buy_catalyst(item: dict) -> bool:
    return any(t in item.get("tags", []) for t in BUY_TAGS)


def _fmt(item: dict, brief: dict, urgent: bool, red: bool | None = None) -> str:
    icon = {"must-read": "🔴", "read": "🟠", "skim": "🟡"}.get(brief.get("priority"), "🟠")
    head = "🚨 URGENT" if urgent else "📰"
    # 2026-10-12: RED FLAG only when poll_once really resolved a stock (red=True) — a mortgage-rates article with
    # no ticker was labelled "BUY-CATALYST" because it had a buy tag.
    if urgent and (red if red is not None else _is_buy_catalyst(item)):
        head, icon = "🚨🔴 URGENT RED FLAG — BUY-CATALYST NEWS", "🔴"
    tags = " · ".join(item["tags"][:3]) or "Market news"
    tone = f" · {brief['tone']}" if brief.get("tone") else ""
    lines = [f"{head} {icon} {tags}{tone}", item["title"], f"Why read: {brief['why']}"]
    if brief.get("affects"):
        lines.append(f"Affects: {brief['affects']}")
    lines.append(f"{item['source']} · {item['link']}")
    return "\n".join(lines)


def poll_once(send: bool = True) -> dict:
    import telegram_bridge
    with _LOCK:
        st = _load()
        first = not st.get("seen")
        feeds = FEEDS_MY if _market() == "MY" else FEEDS_US
        mine = _my_names()
        items = []
        for f in feeds:
            items += _fetch(*f)
        new = []
        for it in items:
            h = hashlib.md5((re.sub(r"\W+", "", it["title"].lower())[:90]).encode()).hexdigest()   # same story from 2 outlets = one
            if h in st.setdefault("seen", {}):
                continue
            st["seen"][h] = it["ts"]
            new.append(score(it, mine))
        st.setdefault("recent", [])
        # 2026-11-10: big-company risk news -> "URGENT BRIEF — BIG NEWS" (scenarios, no forecast). Own thread: it calls the LLM.
        if not first and _market() != "MY":
            try:
                import big_news_brief
                for it in new:
                    if big_news_brief.detect(it["title"], mine):
                        threading.Thread(target=big_news_brief.on_item, args=(it, mine, send), daemon=True).start()
            except Exception as e:
                print(f"[news_desk] big_news_brief: {e!r}")
        urgent_min = int(os.environ.get("NEWS_URGENT_SCORE", "11"))
        digest_min = int(os.environ.get("NEWS_DIGEST_SCORE", "7"))
        sent = 0
        pend = st.setdefault("pending", [])
        if not first:      # first ever run: just learn what already exists (no flood)
            hour = datetime.now().strftime("%Y%m%d%H")
            sent_hr = st.setdefault("sent_hr", {})
            red_min = int(os.environ.get("NEWS_REDFLAG_SCORE", "6"))
            for it in sorted(new, key=lambda x: -x["score"]):
                tk = None
                buy = _is_buy_catalyst(it) and it["score"] >= red_min
                # urgent = same-day news only (NEWS_URGENT_MAX_AGE_H, default 12h)
                _age = (datetime.now(timezone.utc) - datetime.fromisoformat(it["ts"])).total_seconds() / 3600
                if _age > float(os.environ.get("NEWS_URGENT_MAX_AGE_H", "12")):
                    buy = False
                    it = {**it, "score": min(it["score"], urgent_min - 1)}
                if buy:
                    tk = it.get("mine") or _target_ticker(it) or resolve_ticker(it["title"])
                    buy = bool(tk)          # red flag only when we know WHICH stock to look at
                # buy-catalyst news on a named stock: always sent, never blocked by the hourly cap
                day = datetime.now().strftime("%Y%m%d")
                sd = st.setdefault("sent_day", {})
                if sd.get("d") != day:
                    sd.clear(); sd["d"] = day; sd["n"] = 0
                if buy or (it["score"] >= urgent_min and sd["n"] < int(os.environ.get("NEWS_MAX_URGENT_PER_DAY", "3")) and sent_hr.get(hour, 0) < int(os.environ.get("NEWS_MAX_URGENT_PER_HOUR", "1"))):
                    msg = _fmt(it, _why(it, st), True, red=buy)
                    if buy or "M&A/corporate" in it.get("tags", []):
                        tk = tk or it.get("mine") or resolve_ticker(it["title"])
                        if tk:
                            add_catalyst(tk, it["title"], it.get("link", ""))
                            try:
                                from atlas_bridge import get_stock_data
                                d = get_stock_data(tk)
                                px = d.get("price")
                                msg += (f"\n🎯 Ticker: ${tk}" + (f" · ${px:,.2f}" if px else "")
                                        + " — not added to the Morning Scan. "
                                          "Text 'research " + tk + "' for it now. Not advice.")
                            except Exception:
                                msg += f"\n🎯 Ticker: ${tk} — text 'research {tk}' for it now."
                    if buy and "Takeover target" in it.get("tags", []):
                        msg += "\n⚠️ Takeover: check whether $" + str(tk) + " is the BUYER or the TARGET — only the target usually jumps."
                    # 2026-10-14: a resolved buy-catalyst is sent by catalyst_plays in the "what/stock/entry/exit/how big/why" format
                    # (one message); this long text is only used for urgent items with no tradable stock.
                    _plays = False
                    if buy:
                        try:
                            import catalyst_plays, controls
                            _plays = controls.get("CATALYST_PLAYS", "1") != "0" and catalyst_plays.kind_of(it["title"]) in \
                                [k.strip() for k in controls.get("CATALYST_KINDS", catalyst_plays.DEFAULT_KINDS).split(",")]
                        except Exception:
                            _plays = False
                    if send and not _plays:
                        telegram_bridge.send("insider", msg)      # 2026-10-14 owner: all URGENT alerts on the insider bot
                    if not buy:
                        sent_hr[hour] = sent_hr.get(hour, 0) + 1
                        sd["n"] += 1
                    sent += 1
                elif it["score"] >= digest_min:
                    pend.append(it)
            st["sent_hr"] = {hour: sent_hr.get(hour, 0)}
            # 2026-10-05: macro headlines → automatic market prediction (macro_predict)
            try:
                import macro_predict
                for it in new:
                    if it["score"] >= digest_min:
                        threading.Thread(target=macro_predict.on_headline, args=(it,), daemon=True).start()
            except Exception as e:
                print(f"[news_desk] macro_predict: {e!r}")
        st["pending"] = pend[-60:]
        st["recent"] = (st.get("recent", []) + [x for x in new if x["score"] >= digest_min])[-60:]
        st["last_poll"] = datetime.now().isoformat(timespec="minutes")
        _save(st)
        return {"items": len(items), "new": len(new), "urgent_sent": sent, "pending": len(st["pending"]), "first_run": first}


NEWSLETTER_SYS = (
    "You write a once-a-day plain-English market newsletter for a retail investor who does NOT want to read headlines. "
    "Use ONLY the headlines given (never invent numbers, names or events). Explain like a smart friend: cause -> effect -> who is hit. "
    "Format (plain text, no markdown symbols except the emoji headers, max ~330 words):\n"
    "🌍 THE BIG PICTURE — 2-3 sentences: what is going on in the economy/markets today in simple words.\n"
    "📌 WHAT HAPPENED (3-5 items) — each one line: 'X happened -> because ... -> this hits <sectors/stocks/assets>'.\n"
    "🎯 WHO IS AFFECTED — sectors/assets that benefit vs get hurt, and any of the reader's HOLDINGS that are touched (only if clearly linked).\n"
    "👀 WATCH NEXT — 1-3 things coming up that could change the story.\n"
    "Skip noise and duplicate stories. If the day was quiet, say so in one line instead of padding."
)


def _newsletter(pend: list[dict]) -> str | None:
    try:
        import llm_util
        try:
            import macro_impact
            held = [h.get("ticker") for h in macro_impact.holdings()[:25] if h.get("ticker")]
        except Exception:
            held = []
        ctx = json.dumps({"headlines": [{"title": i["title"], "source": i["source"], "tags": i["tags"][:3]} for i in pend],
                          "holdings": held}, ensure_ascii=False)
        txt, _ = llm_util.complete(NEWSLETTER_SYS, "Write today's newsletter.", ctx, lang="en", max_tokens=900, timeout=90)
        return txt.strip() if txt and len(txt.strip()) > 80 else None
    except Exception as e:
        print(f"[news_desk] newsletter failed: {e!r}")
        return None


def digest(send: bool = True, max_items: int | None = None) -> str:
    """2026-10-14 owner: 'explain what the news is talking about in simple terms, one newsletter per day, not text per story'."""
    import telegram_bridge
    with _LOCK:
        st = _load()
        n = max_items or int(os.environ.get("NEWS_DIGEST_ITEMS", "20"))
        pend = sorted(st.get("pending", []), key=lambda x: -x["score"])[:n]
        if not pend:
            return ""
        title = f"📰 XANTHUM DAILY NEWSLETTER — {datetime.now().strftime('%a %d %b')} ({'Malaysia' if _market() == 'MY' else 'US + global'})"
        body = _newsletter(pend)
        if body:
            msg = title + "\n\n" + body + "\n\nSources: " + ", ".join(sorted({i["source"] for i in pend})[:6]) + "\n⚠ Summary of public headlines. Not financial advice."
        else:       # LLM down: plain list so nothing is lost
            lines = [title]
            for i, it in enumerate(pend[:8], 1):
                b = _why(it, st)
                lines.append(f"\n{i}. {it['title']}\n   {' · '.join(it['tags'][:3]) or 'Market news'} — {b['why']}\n   {it['source']} · {it['link']}")
            lines.append("\n⚠ Headlines + links only — read the source. Not financial advice.")
            msg = "\n".join(lines)
        st["pending"] = []
        _save(st)
    if send:
        telegram_bridge.send("news", msg)
    return msg


def _loop():
    time.sleep(45)
    last_digest = ""
    while True:
        try:
            poll_once()
            now = datetime.now()
            for t in [x.strip() for x in os.environ.get("NEWS_DIGEST_TIMES", "20:00").split(",") if x.strip()]:
                key = f"{now.strftime('%Y-%m-%d')}|{t}"
                if now.strftime("%H:%M") >= t and last_digest < key and now.strftime("%H:%M") < (datetime.strptime(t, "%H:%M") + timedelta(hours=3)).strftime("%H:%M"):
                    digest()
                    last_digest = key
        except Exception as e:
            print(f"[news_desk] loop error: {e!r}")
        time.sleep(max(3, int(os.environ.get("NEWS_POLL_MIN", "10"))) * 60)


def start() -> None:
    global _started
    if _started or os.environ.get("NEWS_DESK", "1") == "0":
        return
    _started = True
    threading.Thread(target=_loop, daemon=True, name="news-desk").start()
    try:
        if os.environ.get("XANTHUM_MARKET", "US").upper() == "US":
            import materiality
            materiality.start_backfill()     # one-time: judge + grade past news alerts (2026-11-10)
    except Exception as e:
        print(f"[news_desk] materiality backfill: {e!r}")
    try:
        import macro_predict
        macro_predict.start()
        import macro_calendar
        macro_calendar.start()
        import policy_radar
        policy_radar.start()
        import event_guard
        event_guard.start()
    except Exception as e:
        print(f"[news_desk] macro modules: {e!r}")
    try:
        import catalyst_plays
        threading.Thread(target=catalyst_plays.backfill, daemon=True, name="catalyst-backfill").start()
    except Exception:
        pass
    print(f"[news_desk] started — scanning {'Malaysia' if _market() == 'MY' else 'US + global'} feeds every {os.environ.get('NEWS_POLL_MIN', '10')} min")


def latest(n_items: int = 8) -> str:
    """On-demand: the highest-scored stories seen in the last ~12h (does not clear the digest queue)."""
    st = _load()
    cut = datetime.now(timezone.utc) - timedelta(hours=12)
    rec = [x for x in st.get("recent", []) if datetime.fromisoformat(x["ts"]) > cut]
    rec = sorted(rec, key=lambda x: -x["score"])[:n_items]
    if not rec:
        return "No important stories in the last 12 hours yet."
    L = [f"📰 Top stories right now ({'Malaysia' if _market() == 'MY' else 'US + global'})"]
    for i, it in enumerate(rec, 1):
        L.append(f"\n{i}. {it['title']}\n   {' · '.join(it['tags'][:3]) or 'Market news'}\n   {it['source']} · {it['link']}")
    L.append("\n⚠ Headlines + links only. Not financial advice.")
    return "\n".join(L)
