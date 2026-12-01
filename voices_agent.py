#!/usr/bin/env python3
"""
voices_agent.py — "Notable Voices": what market-moving people just said or
did about stocks (Trump, Musk, Jensen Huang, Buffett, a founder buying his
own shares...), with the tickers pulled out and today's live move attached.

Added 2026-09-25. Earlier in this project a raw X-scraping agent was
refused (scraping X without its API breaks X's terms). This file does it
through two legitimate channels instead:

  1. NEWS (always on, free) — Google News RSS per person. Most of what
     these people say that moves stocks gets reported within minutes
     (Trump posts on Truth Social far more than X, and Truth Social has no
     public API — news coverage of those posts is the realistic source).
     Google's feed terms allow "personal, non-commercial use" — fine for
     XANTHUM running on your own machine; a commercial/multi-user XANTHUM
     must swap this for a licensed news API before launch.
  2. X (optional, needs XAI_API_KEY) — xAI's official `x_search` tool on
     its Responses API (xAI owns X; this is the sanctioned way to search
     it). Same request shape as the vendored Hermes Agent's
     tools/x_search_tool.py. Every X item must come back with a real post
     URL that xAI actually cited — anything without a citation is dropped,
     because an uncited answer came from the model's memory, not from X.

Then ONE LLM call reads every headline/post and pulls out: the tickers
involved, whether it leans bullish or bearish for each, and one plain line
on why it matters. Live price moves come from yfinance. Nothing here
places, suggests placing, or auto-triggers a trade — it's a feed you read.
"""
from __future__ import annotations

import json
import os
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import quote_plus

import requests

ROOT = Path(__file__).parent
WATCH_FILE = ROOT / "voices_watchlist.json"
CACHE_FILE = ROOT / "voices_cache.json"
CACHE_TTL_S = 10 * 60
ENRICH_CACHE = ROOT / "voices_enrich_cache.json"
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"}

_env = ROOT / ".env"
if _env.exists():
    for _line in _env.read_text().splitlines():
        _line = _line.strip()
        if _line and not _line.startswith("#") and "=" in _line:
            _k, _, _v = _line.partition("=")
            os.environ.setdefault(_k.strip(), _v.strip())

# handle=None where there's no active personal X account we're confident
# of — those people are covered by news + X *topic* search instead of a
# handle filter. Never guess a handle: a wrong one silently returns
# nothing, or worse, an impersonator.
DEFAULT_VOICES = [
    {"name": "Donald Trump", "handle": "realDonaldTrump",
     "news_q": 'Trump (stock OR stocks OR shares OR tariff OR tariffs OR "buy")',
     "note": "Posts mostly on Truth Social — covered through news reports of those posts."},
    {"name": "Elon Musk", "handle": "elonmusk", "news_q": '"Elon Musk" (stock OR shares OR Tesla OR xAI)'},
    {"name": "Jensen Huang", "handle": None, "news_q": '"Jensen Huang"'},
    {"name": "Warren Buffett", "handle": None, "news_q": '("Warren Buffett" OR Berkshire) (buys OR stake OR sells OR shares)'},
    {"name": "Cathie Wood", "handle": "CathieDWood", "news_q": '"Cathie Wood" (buys OR sells OR ARK)'},
    {"name": "Bill Ackman", "handle": "BillAckman", "news_q": '"Bill Ackman" (stake OR buys OR Pershing OR shares)'},
    {"name": "Anthony Tan (Grab)", "handle": None, "news_q": '"Anthony Tan" Grab'},
    {"name": "Fed Chair", "handle": None, "news_q": '"Fed chair" (rates OR inflation OR cut OR hike)'},
]


# ---------------------------------------------------------------------------
# Watchlist
# ---------------------------------------------------------------------------

def watchlist() -> list[dict]:
    if WATCH_FILE.exists():
        try:
            data = json.loads(WATCH_FILE.read_text())
            if isinstance(data, list) and data:
                return data
        except Exception:
            pass
    return [dict(v) for v in DEFAULT_VOICES]


def _save_watchlist(v: list[dict]) -> None:
    WATCH_FILE.write_text(json.dumps(v, indent=2))


def add_voice(name: str = "", handle: str = "") -> list[dict]:
    handle = (handle or "").strip().lstrip("@")
    name = (name or "").strip() or (handle and f"@{handle}")
    if not name:
        return watchlist()
    if handle and not re.fullmatch(r"[A-Za-z0-9_]{1,15}", handle):
        raise ValueError("That doesn't look like an X handle (letters, numbers, underscore, max 15).")
    v = watchlist()
    if any(x["name"].lower() == name.lower() for x in v):
        return v
    v.append({"name": name, "handle": handle or None, "news_q": f'"{name.lstrip("@")}"', "custom": True})
    _save_watchlist(v)
    return v


def remove_voice(name: str) -> list[dict]:
    v = [x for x in watchlist() if x["name"].lower() != (name or "").strip().lower()]
    _save_watchlist(v)
    return v


def xai_enabled() -> bool:
    return bool(os.environ.get("XAI_API_KEY", "").strip())


def x_api_enabled() -> bool:
    return bool(os.environ.get("X_BEARER_TOKEN", "").strip())


def x_enabled() -> bool:
    """Any live-X source configured (official X API preferred, xAI search as fallback)."""
    return x_api_enabled() or xai_enabled()


# ---------------------------------------------------------------------------
# Source 2a: official X API v2 (pay-per-use credits from developer.x.com)
# ---------------------------------------------------------------------------
# Added 2026-09-26 once X API credits were bought. Pricing checked the same
# day (docs.x.com/x-api/getting-started/pricing): Posts read $0.005 each,
# User read $0.010 each, same resource re-read within a UTC day is free.
# So cost is controlled three ways:
#   1. handle -> user id resolved ONCE and cached (voices_xids.json), not
#      re-bought on every scan;
#   2. the search only matches market-related posts from watched handles
#      (cashtags / stock words), never someone's whole timeline, and pulls
#      at most X_MAX_RESULTS per scan;
#   3. a hard daily cap (X_DAILY_POST_CAP, default 300 posts ≈ $1.50/day)
#      tracked in voices_xusage.json — once hit, X is skipped until tomorrow
#      and the tab says so; news keeps working.
X_API = "https://api.x.com/2"
XIDS_FILE = ROOT / "voices_xids.json"
XUSAGE_FILE = ROOT / "voices_xusage.json"
X_MARKET_TERMS = ("has:cashtags OR stock OR stocks OR shares OR buy OR bought OR sell OR sold OR "
                  "tariff OR tariffs OR market OR markets OR earnings OR Fed OR rates OR bitcoin OR crypto "
                  "OR invest OR invested OR stake")


def _x_headers() -> dict:
    return {"Authorization": f"Bearer {os.environ.get('X_BEARER_TOKEN', '').strip()}"}


def _x_usage_today() -> dict:
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    try:
        u = json.loads(XUSAGE_FILE.read_text())
        if u.get("date") == today:
            return u
    except Exception:
        pass
    return {"date": today, "posts": 0, "users": 0}


def _x_add_usage(posts: int = 0, users: int = 0) -> dict:
    u = _x_usage_today()
    u["posts"] += posts
    u["users"] += users
    try:
        XUSAGE_FILE.write_text(json.dumps(u))
    except Exception:
        pass
    return u


def _x_user_ids(handles: list[str]) -> tuple[dict, str | None]:
    try:
        cache = json.loads(XIDS_FILE.read_text()) if XIDS_FILE.exists() else {}
    except Exception:
        cache = {}
    missing = [h for h in handles if h.lower() not in cache]
    err = None
    if missing:
        try:
            r = requests.get(f"{X_API}/users/by", headers=_x_headers(), timeout=15,
                             params={"usernames": ",".join(missing[:100])})
            if r.status_code != 200:
                err = f"X user lookup HTTP {r.status_code}: {r.text[:160]}"
            else:
                data = r.json().get("data") or []
                _x_add_usage(users=len(data))
                for u in data:
                    cache[u["username"].lower()] = {"id": u["id"], "username": u["username"], "name": u.get("name")}
                XIDS_FILE.write_text(json.dumps(cache, indent=1))
        except Exception as e:
            err = f"X user lookup failed: {e!r}"
    return cache, err


def x_budget() -> dict:
    """Daily spend limit in ringgit (X_DAILY_BUDGET_MYR, set 2026-09-26 to
    RM0.50 per direct request), converted at X_USDMYR. Spend is estimated
    from what we've read today at the published unit prices — slightly
    conservative, since X doesn't re-charge a post re-read the same day."""
    myr = float(os.environ.get("X_DAILY_BUDGET_MYR", "0.50") or 0.50)
    rate = float(os.environ.get("X_USDMYR", "4.07") or 4.07)
    u = _x_usage_today()
    spent_usd = u["posts"] * 0.005 + u["users"] * 0.01
    return {"budget_myr": myr, "budget_usd": round(myr / rate, 4), "spent_usd": round(spent_usd, 4),
            "spent_myr": round(spent_usd * rate, 2), "posts": u["posts"], "users": u["users"],
            "left_posts": max(0, int((myr / rate - spent_usd) / 0.005))}


def _x_api_search(voices: list[dict], days: int) -> tuple[list[dict], str | None, dict]:
    handles = [v["handle"] for v in voices if v.get("handle")]
    usage = _x_usage_today()
    if not handles:
        return [], None, usage
    b = x_budget()
    # Recent search's minimum page size is 10 posts — if the day's budget
    # can't cover a full page, don't make the call at all.
    if b["left_posts"] < 10:
        return [], (f"Today's X budget used (RM{b['spent_myr']:.2f} of RM{b['budget_myr']:.2f}) — X resumes "
                    f"tomorrow; news keeps running. Change X_DAILY_BUDGET_MYR in .env to allow more."), usage
    ids, err = _x_user_ids(handles)
    by_id = {v["id"]: v for v in ids.values()}
    name_by_handle = {v["handle"].lower(): v["name"] for v in voices if v.get("handle")}

    # Recent search covers the last 7 days; keep the query under X's length
    # limit by chunking handles.
    days = min(days, 7)
    start = (datetime.now(timezone.utc) - timedelta(days=days, minutes=-1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    items, errors = [], [err] if err else []
    for i in range(0, len(handles), 8):
        group = handles[i:i + 8]
        left = x_budget()["left_posts"]
        if left < 10:
            break
        max_results = max(10, min(int(os.environ.get("X_MAX_RESULTS", "10") or 10), left, 100))
        query = f"({' OR '.join('from:' + h for h in group)}) -is:retweet ({X_MARKET_TERMS})"
        try:
            r = requests.get(f"{X_API}/tweets/search/recent", headers=_x_headers(), timeout=20, params={
                "query": query, "start_time": start, "max_results": max_results,
                "tweet.fields": "created_at,author_id,public_metrics,entities"})
        except Exception as e:
            errors.append(f"X search failed: {e!r}")
            continue
        if r.status_code == 402:
            errors.append("X API: out of credits — top up in the X Developer Console.")
            break
        if r.status_code == 429:
            errors.append("X API: rate-limited — try again in a few minutes.")
            break
        if r.status_code != 200:
            errors.append(f"X search HTTP {r.status_code}: {r.text[:200]}")
            continue
        data = r.json().get("data") or []
        _x_add_usage(posts=len(data))
        for tw in data:
            u = by_id.get(tw.get("author_id"), {})
            handle = u.get("username") or ""
            cashtags = [c.get("tag", "").upper() for c in (tw.get("entities") or {}).get("cashtags", []) or []]
            items.append({
                "source_type": "x", "person": name_by_handle.get(handle.lower(), u.get("name") or handle),
                "handle": handle, "title": (tw.get("text") or "").strip(), "quote": "",
                "url": f"https://x.com/{handle or 'i'}/status/{tw['id']}", "publisher": "X",
                "date": tw.get("created_at"), "cashtags": cashtags,
                "likes": ((tw.get("public_metrics") or {}).get("like_count")),
            })
    return items, ("; ".join(e for e in errors if e) or None), _x_usage_today()


# ---------------------------------------------------------------------------
# Source 1: news (Google News RSS)
# ---------------------------------------------------------------------------

def _news_for(voice: dict, days: int, limit: int = 6) -> list[dict]:
    q = f"{voice.get('news_q') or voice['name']} when:{days}d"
    url = f"https://news.google.com/rss/search?q={quote_plus(q)}&hl=en-US&gl=US&ceid=US:en"
    try:
        r = requests.get(url, headers=UA, timeout=12)
        r.raise_for_status()
        root = ET.fromstring(r.content)
    except Exception as e:
        print(f"[voices] news fetch failed for {voice['name']}: {e!r}")
        return []
    out = []
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        src_el = item.find("source")
        source = src_el.text.strip() if src_el is not None and src_el.text else ""
        # Google appends " - Publisher" to titles; strip it, we show source separately.
        if source and title.endswith(f" - {source}"):
            title = title[: -len(source) - 3]
        try:
            dt = parsedate_to_datetime(item.findtext("pubDate") or "")
        except Exception:
            dt = None
        out.append({
            "source_type": "news", "person": voice["name"], "title": title, "publisher": source,
            "url": (item.findtext("link") or "").strip(),
            "date": dt.astimezone(timezone.utc).isoformat() if dt else None,
        })
        if len(out) >= limit:
            break
    return out


# ---------------------------------------------------------------------------
# Source 2: X via xAI's official x_search tool (optional)
# ---------------------------------------------------------------------------

_X_PROMPT = (
    "Search X for posts in the given date range by or about the people listed that mention a specific "
    "stock, company, crypto, sector, tariff, interest rates, or other market-moving policy or trade "
    "(e.g. announcing they bought or sold shares). Return ONLY a JSON array, no prose, where each item "
    "is {\"person\": str, \"handle\": str|null, \"date\": \"YYYY-MM-DD\", \"url\": the x.com post URL you "
    "found, \"summary\": a neutral paraphrase in at most 25 words, \"quote\": at most 20 words quoted "
    "verbatim or \"\"}. Only include posts you actually found in the X search results, each with its "
    "real post URL. If none, return []."
)


def _xai_search(query: str, handles: list[str] | None, days: int) -> tuple[list[dict], str | None]:
    key = os.environ.get("XAI_API_KEY", "").strip()
    if not key:
        return [], "XAI_API_KEY not set"
    tool = {"type": "x_search",
            "from_date": (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")}
    if handles:
        tool["allowed_x_handles"] = handles[:10]  # xAI caps this at 10
    payload = {"model": os.environ.get("XAI_MODEL", "grok-4.5"),
               "input": [{"role": "user", "content": f"{_X_PROMPT}\n\nPEOPLE / QUERY: {query}"}],
               "tools": [tool], "store": False}
    try:
        r = requests.post("https://api.x.ai/v1/responses", json=payload, timeout=150,
                          headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
        r.raise_for_status()
        data = r.json()
    except Exception as e:
        msg = str(e)
        try:
            msg = r.text[:300]  # type: ignore[name-defined]
        except Exception:
            pass
        return [], f"xAI request failed: {msg}"

    text = (data.get("output_text") or "").strip()
    cited = set(str(c) for c in (data.get("citations") or []))
    for item in data.get("output", []) or []:
        if item.get("type") != "message":
            continue
        for c in item.get("content", []) or []:
            if not text and c.get("type") in ("output_text", "text"):
                text = (c.get("text") or "").strip()
            for a in c.get("annotations", []) or []:
                if a.get("type") == "url_citation" and a.get("url"):
                    cited.add(a["url"])
    items = _parse_json_array(text)
    out = []
    norm = lambda u: re.sub(r"^https?://(www\.)?(twitter|x)\.com", "x.com", (u or "").split("?")[0]).rstrip("/")
    cited_norm = {norm(u) for u in cited}
    for it in items:
        url = it.get("url") or ""
        # The honesty gate: keep only posts xAI actually cited from its X
        # index. No citation = the model answered from memory, not from X.
        if not url or norm(url) not in cited_norm:
            continue
        out.append({"source_type": "x", "person": it.get("person") or "", "handle": it.get("handle"),
                    "title": it.get("summary") or "", "quote": it.get("quote") or "",
                    "url": url, "publisher": "X", "date": it.get("date")})
    return out, None if out or cited else ("no cited posts found" if items else None)


def _parse_json_array(text: str) -> list[dict]:
    if not text:
        return []
    m = re.search(r"\[.*\]", text, re.S)
    if not m:
        return []
    try:
        arr = json.loads(m.group(0))
        return [a for a in arr if isinstance(a, dict)]
    except Exception:
        return []


# ---------------------------------------------------------------------------
# Enrichment: tickers + stance + why (one LLM call), live moves (yfinance)
# ---------------------------------------------------------------------------

_ENRICH_PROMPT = (
    "You classify market news about specific people. For each item (id, person, headline) decide:\n"
    "- relevant: true only if it's about THIS person saying or doing something that could move a "
    "specific stock, sector, crypto, rates or tariffs (buying/selling shares, a statement, a policy). "
    "Generic mentions, opinion columns about them, or unrelated gossip = false.\n"
    "- tickers: the directly affected PUBLICLY LISTED tickers as Yahoo symbols (e.g. NVDA, GRAB, TSLA, "
    "1155.KL, 0700.HK, BTC-USD). Only include one if the headline names the company/ticker or it's "
    "unambiguous (\"Nvidia CEO\" → NVDA). Never guess from a vague theme, never list private companies "
    "(SpaceX, OpenAI, xAI are private). Max 4. Empty is fine.\n"
    "- stance per ticker: \"bullish\", \"bearish\" or \"neutral\" for the stock, based ONLY on the headline.\n"
    "- action: one of said, bought, sold, policy, other.\n"
    "- call: \"buy\" ONLY if the person themselves explicitly bought, is buying, or tells people to buy "
    "a specific stock (e.g. 'I'm buying $X', 'load up on X', 'X is a buy here because…', a filing showing "
    "they bought). \"sell\" for the explicit opposite. \"none\" for everything else — including general "
    "commentary ('AI spending will hit trillions'), praise, product news, or a journalist's opinion.\n"
    "- why: max 16 words, plain English, what this could mean for the stock.\n"
    "Return ONLY a JSON array: [{\"id\":int,\"relevant\":bool,\"tickers\":[{\"symbol\":str,\"stance\":str}],"
    "\"action\":str,\"call\":str,\"why\":str}]. Never invent facts beyond the headline."
)


def _enrich(items: list[dict], lang: str) -> None:
    """Batched in chunks of 12, run in parallel — one giant 60-item call
    was hitting the provider's timeout AND truncating its JSON mid-array
    (found in testing 2026-09-25), which silently left every item with no
    tickers. Small chunks finish fast and a single bad chunk only costs
    those 12 items their tags, not the whole feed."""
    if not items:
        return
    import concurrent.futures as cf
    import llm_util

    # Per-post cache (added 2026-09-26 with the hourly Telegram watcher): a
    # headline/post already classified is never sent to the LLM again, so
    # background scans only pay for what's actually new.
    try:
        ecache = json.loads(ENRICH_CACHE.read_text()) if ENRICH_CACHE.exists() else {}
    except Exception:
        ecache = {}
    ekey = lambda it: it.get("url") or it["title"]
    todo = [i for i, it in enumerate(items) if ekey(it) not in ecache]
    rows = [{"id": i, "person": items[i]["person"],
             "headline": items[i]["title"] + (f" — \"{items[i]['quote']}\"" if items[i].get("quote") else "")}
            for i in todo]
    chunks = [rows[i:i + 12] for i in range(0, len(rows), 12)]

    def run(chunk):
        text, _ = llm_util.complete(_ENRICH_PROMPT, "Classify every item.", json.dumps(chunk),
                                    lang="en", max_tokens=1400, timeout=45, data_label="ITEMS")
        return _parse_json_array(text or "")

    by_id = {}
    if chunks:
        with cf.ThreadPoolExecutor(max_workers=4) as pool:
            for res in pool.map(run, chunks):
                for r in res:
                    by_id[r.get("id")] = r
    for i, it in enumerate(items):
        if ekey(it) in ecache:
            by_id[i] = ecache[ekey(it)]
        elif i in by_id:
            ecache[ekey(it)] = by_id[i]
    try:
        if len(ecache) > 3000:
            ecache = dict(list(ecache.items())[-2000:])
        ENRICH_CACHE.write_text(json.dumps(ecache))
    except Exception:
        pass
    for i, it in enumerate(items):
        r = by_id.get(i)
        if not r:
            # Unclassified (LLM chunk failed): keep it visible but untagged,
            # rather than silently dropping a possibly-important headline.
            it.update({"relevant": True, "tickers": [], "action": "other", "why": "", "unclassified": True})
            continue
        tks = []
        for t in (r.get("tickers") or [])[:4]:
            sym = str((t or {}).get("symbol") or "").strip().upper()
            if re.fullmatch(r"[A-Z0-9.\-^=]{1,12}", sym):
                tks.append({"symbol": sym, "stance": (t.get("stance") or "neutral").lower()})
        call = (r.get("call") or ("buy" if r.get("action") == "bought" else "none")).lower()
        it.update({"relevant": bool(r.get("relevant", True)), "tickers": tks,
                   "action": r.get("action") or "other", "call": call, "why": r.get("why") or ""})
    if lang == "zh":
        _translate_why(items)


def _translate_why(items: list[dict]) -> None:
    import concurrent.futures as cf
    import llm_util
    rows = [{"id": i, "headline": it["title"], "why": it.get("why", "")} for i, it in enumerate(items) if it.get("relevant")]
    if not rows:
        return
    chunks = [rows[i:i + 12] for i in range(0, len(rows), 12)]

    def run(chunk):
        text, _ = llm_util.complete(
            "Translate each headline and why into Simplified Chinese. Keep tickers exactly as given, keep "
            "company names in their usual Chinese form if common (otherwise English), and keep all numbers "
            "exactly. Return ONLY a JSON array [{\"id\":int,\"headline_zh\":str,\"why_zh\":str}].",
            "Translate.", json.dumps(chunk, ensure_ascii=False), lang="en", max_tokens=1600, timeout=60,
            data_label="ITEMS")
        return _parse_json_array(text or "")

    with cf.ThreadPoolExecutor(max_workers=4) as pool:
        for res in pool.map(run, chunks):
            for r in res:
                i = r.get("id")
                if isinstance(i, int) and 0 <= i < len(items):
                    items[i]["title_zh"] = r.get("headline_zh") or ""
                    items[i]["why_zh"] = r.get("why_zh") or ""


def _live_moves(symbols: list[str]) -> dict:
    """Today's move per symbol. fast_info's last_price vs previous_close,
    not the last two rows of history() — during market hours history() can
    return today's partial bar twice, which showed up in testing as a flat
    "+0.0%" on NVDA while it was actually moving. A symbol that returns no
    price at all is treated as not a real listed ticker and dropped by the
    caller (this is also what filters out LLM-invented tickers)."""
    import concurrent.futures as cf
    out = {}
    if not symbols:
        return out
    try:
        import yfinance as yf
    except Exception:
        return out

    def one(s):
        try:
            fi = yf.Ticker(s).fast_info
            last, prev = getattr(fi, "last_price", None), getattr(fi, "previous_close", None)
            if last and prev and prev > 0:
                return s, {"price": round(float(last), 2), "chg_pct": round((float(last) / float(prev) - 1) * 100, 2)}
        except Exception:
            pass
        try:
            h = yf.Ticker(s).history(period="5d")["Close"].dropna()
            h = h[~h.index.duplicated(keep="last")]
            if len(h) >= 2 and h.iloc[-2] > 0:
                return s, {"price": round(float(h.iloc[-1]), 2),
                           "chg_pct": round(float(h.iloc[-1] / h.iloc[-2] - 1) * 100, 2)}
        except Exception:
            pass
        return s, None

    with cf.ThreadPoolExecutor(max_workers=8) as pool:
        for s, v in pool.map(one, symbols[:40]):
            if v:
                out[s] = v
    return out


# ---------------------------------------------------------------------------
# Scan
# ---------------------------------------------------------------------------

def scan(days: int = 3, lang: str = "en", progress=None, use_cache: bool = True) -> dict:
    days = max(1, min(int(days or 3), 14))
    ck = f"{days}:{lang}"
    if use_cache and CACHE_FILE.exists():
        try:
            c = json.loads(CACHE_FILE.read_text())
            if c.get("key") == ck and time.time() - c.get("ts", 0) < CACHE_TTL_S:
                c["result"]["cached"] = True
                return c["result"]
        except Exception:
            pass

    voices = watchlist()
    items: list[dict] = []
    if progress:
        progress("Pulling the latest news on each person…", 20)
    for v in voices:
        items += _news_for(v, days)

    x_status = {"enabled": x_enabled(), "source": None, "error": None, "count": 0}
    if x_api_enabled():
        if progress:
            progress("Reading watched accounts' posts on X…", 45)
        xi, xerr, usage = _x_api_search(voices, days)
        items += xi
        x_status.update({"source": "X API", "count": len(xi), "error": xerr, "budget": x_budget()})
    elif xai_enabled():
        x_status["source"] = "xAI x_search"
        if progress:
            progress("Searching X live…", 45)
        handles = [v["handle"] for v in voices if v.get("handle")]
        x1, err1 = _xai_search(", ".join(f"{v['name']} (@{v['handle']})" for v in voices if v.get("handle")),
                               handles, days) if handles else ([], None)
        topic = [v["name"] for v in voices if not v.get("handle")]
        x2, err2 = _xai_search("Posts reporting what these people said or did about stocks: " + ", ".join(topic),
                               None, days) if topic else ([], None)
        items += x1 + x2
        x_status.update({"count": len(x1) + len(x2), "error": err1 or err2})

    # De-dupe near-identical headlines (the same story syndicated 5 times).
    seen, uniq = set(), []
    for it in sorted(items, key=lambda x: x.get("date") or "", reverse=True):
        k = re.sub(r"[^a-z0-9]", "", it["title"].lower())[:70]
        if k and k not in seen:
            seen.add(k)
            uniq.append(it)
    uniq = uniq[:60]

    if progress:
        progress("Reading every headline for tickers & stance…", 65)
    _enrich(uniq, lang)
    feed = [it for it in uniq if it.get("relevant")]

    if progress:
        progress("Checking today's price moves…", 85)
    syms = list(dict.fromkeys(t["symbol"] for it in feed for t in it.get("tickers", [])))
    moves = _live_moves(syms)
    for it in feed:
        # Drop any ticker with no real price — that's how LLM-invented or
        # private-company "tickers" (SPACEX etc.) get filtered out.
        it["tickers"] = [dict(t, **moves[t["symbol"]]) for t in it.get("tickers", []) if t["symbol"] in moves]

    # Most-mentioned tickers across the feed, net stance — the "what's the
    # crowd of famous people pushing right now" summary strip.
    tally: dict[str, dict] = {}
    for it in feed:
        for t in it.get("tickers", []):
            row = tally.setdefault(t["symbol"], {"symbol": t["symbol"], "mentions": 0, "bullish": 0,
                                                 "bearish": 0, "people": set(), **moves.get(t["symbol"], {})})
            row["mentions"] += 1
            row["people"].add(it["person"])
            if t["stance"] in ("bullish", "bearish"):
                row[t["stance"]] += 1
    top = sorted(tally.values(), key=lambda r: (-r["mentions"], r["symbol"]))[:12]
    for r in top:
        r["people"] = sorted(r["people"])

    result = {"days": days, "generated": datetime.now().isoformat(timespec="seconds"),
              "voices": voices, "feed": feed, "top_tickers": top, "x": x_status,
              "dropped_irrelevant": len(uniq) - len(feed), "cached": False,
              "note": ("News source: Google News RSS (personal, non-commercial use only). "
                       + ("X source: official X API (pay-per-use)." if x_api_enabled()
                          else "X source: xAI x_search, citation-verified." if xai_enabled()
                          else "X is off — add X_BEARER_TOKEN to .env to include live X posts."))}
    # Today's Buy List: voices → prediction model → chart gate (daily_brief.py)
    try:
        import daily_brief
        result["brief"] = daily_brief.build(result, lang=lang, progress=progress)
    except Exception as e:
        result["brief"] = {"error": f"Buy list failed: {e!r}"}
    try:
        CACHE_FILE.write_text(json.dumps({"key": ck, "ts": time.time(), "result": result}, default=str))
    except Exception:
        pass
    return result


if __name__ == "__main__":
    r = scan(days=3, use_cache=False)
    print(f"{len(r['feed'])} relevant items, x={r['x']}")
    for it in r["feed"][:12]:
        tks = ", ".join(f"{t['symbol']}({t['stance'][:4]}{' %+.1f%%' % t['chg_pct'] if 'chg_pct' in t else ''})"
                        for t in it["tickers"])
        print(f"- [{it['person']}] {it['title'][:90]}  → {tks}  | {it.get('why', '')}")
    print("TOP:", [(t['symbol'], t['mentions']) for t in r['top_tickers']])
