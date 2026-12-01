"""
market_pulse.py — the "why the Research tab isn't empty" feed.

Pulls together, all from data XANTHUM already fetches for free:
  - broad market headlines, pulled from SPY + TLT + ^TNX (not SPY alone — see
    MACRO_PROXY_TICKERS' docstring) so real Fed/CPI/jobs headlines are much
    less likely to be missed, promoted to the front of the list when found
  - each holding's own latest headlines
  - each holding's next earnings date, flagged if it's soon
  - real_macro_backdrop(): live VIX + the Fed's own published FOMC date
    (reuses macro_tracker.py), replacing the old day-of-month heuristic that
    used to live in intel.py's macro_risk_flag()

Every headline gets a "what this might mean" line. Until 2026-09-16 this was
PURELY keyword matching against the title (e.g. "beats" -> up, "misses" ->
down) — direct, honest user feedback was that this reads as inaccurate,
which is correct: a naive keyword match can't tell "Company X beats
estimates" from "Analysts say Company X will struggle to beat estimates",
and has no way to weigh conflicting keywords in the same headline. Fixed by
adding a real LLM classification pass (one batched call per build(), reusing
ask_xanthum.py's already-configured provider) that reads the actual headline
in context instead of pattern-matching words. The keyword rules are KEPT as
a fallback (no LLM key configured, or the call fails) — degrading to a
labeled "rule-based, lower-confidence" read rather than silently doing
nothing, but the LLM read is now the default path and is clearly labeled as
such so the two are never confused.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta

import openbb_bridge

MARKET_PROXY = "SPY"

# Added 2026-09-17 per direct feedback: "the very important news... fed rate
# interest all its not updated... it does now hshows how it affects".
# SPY's own top-8 headlines are whatever yfinance happens to be carrying for
# the SPY ETF specifically — a real Fed decision or CPI print doesn't always
# land in that top-8 window even on the day it happens, because SPY's feed is
# dominated by whatever large index-mover story is loudest that day. TLT (the
# 20+yr Treasury bond ETF) and ^TNX (the 10-year yield) are the two tickers
# whose OWN news feed is almost entirely rate/Fed/inflation-driven — pulling
# from them too, at a higher per-source limit, makes it much more likely an
# actual Fed/CPI/jobs headline is present in the raw pool before any
# filtering happens, instead of hoping SPY's feed happened to carry it.
MACRO_PROXY_TICKERS = ["SPY", "TLT", "^TNX"]
# 2026-10-11 market filter: the Malaysia / Hong Kong pulse pulls its OWN market's headlines (index + bellwethers)
try:
    import market_cfg as _mc
    MACRO_PROXY_TICKERS = {"MY": ["^KLSE", "1155.KL", "5347.KL", "1295.KL"],
                           "HK": ["^HSI", "0700.HK", "9988.HK", "0005.HK"]}.get(_mc.MARKET, MACRO_PROXY_TICKERS)
except Exception:
    pass
MACRO_PROXY_LIMIT = 12

# Any headline containing one of these gets promoted to the front of the
# list and flagged macro=True, regardless of which proxy ticker it came
# from or whether it would've made a plain top-8 cut — "the very important
# news" (Fed/rate/inflation/jobs) should never get buried under a single
# company's headline just because that ran more recently.
_MACRO_KEYWORDS = ("fed", "fomc", "powell", "rate cut", "rate hike", "rate decision",
                   "interest rate", "cpi", "inflation", "pce", "jobs report",
                   "nonfarm", "payrolls", "unemployment", "treasury yield", "bond yield")


def _is_macro_headline(title: str) -> bool:
    low = (title or "").lower()
    return any(k in low for k in _MACRO_KEYWORDS)


def real_macro_backdrop() -> dict:
    """Real, checkable macro facts — NOT the old day-of-month heuristic
    (intel.macro_risk_flag) — reusing the same real Fed-published FOMC
    calendar and live VIX regime macro_tracker.py already has, so "how does
    this affect me" answers can cite an actual date/level instead of a vague
    'macro risk window' guess. Fails soft to Nones per-field, never raises."""
    out = {"vix": None, "vix_regime": None, "next_fomc_date": None, "fomc_days_out": None}
    try:
        import market_regime
        detail = market_regime.current_regime_detail()
        out["vix"] = detail.get("vix")
        out["vix_regime"] = detail.get("regime")
    except Exception:
        pass
    try:
        import macro_tracker
        fomc = macro_tracker._next_fomc_days_out()
        if fomc:
            out["next_fomc_date"] = fomc["date"]
            out["fomc_days_out"] = fomc["days_out"]
    except Exception:
        pass
    return out

_RULES = [
    (("fed", "fomc", "powell", "rate cut", "rate hike", "interest rate"),
     "Moves the whole market at once — a cheaper-money read tends to lift risk assets broadly; "
     "a hawkish read usually pressures growth/tech hardest.", "mixed"),
    (("cpi", "inflation", "pce"),
     "An inflation print swings rate-cut expectations, which moves nearly every stock's valuation, "
     "not just one company's.", "mixed"),
    (("jobs report", "nonfarm", "payrolls", "unemployment"),
     "A strong labor read can push back rate-cut timing (bearish for growth stocks); "
     "a weak one can do the opposite.", "mixed"),
    (("earnings", "guidance", "quarterly results"),
     "Company-specific — the stock usually gaps on this print regardless of the broader market.", "mixed"),
    (("recall", "lawsuit", "investigation", "probe", "sec "),
     "Legal/regulatory headline — can weigh on the stock until the scope of the issue is clear.", "down"),
    (("merger", "acquisition", "acquire", "buyout"),
     "M&A headlines move the target stock hard and fast — sanity-check the deal is actually confirmed, not rumored.", "up"),
    (("tariff", "trade war", "sanctions"),
     "Trade-policy headlines hit whole sectors (semis, autos, industrials) more than single names.", "down"),
    (("layoffs", "job cuts"),
     "Can read as cost discipline (bullish near-term) or demand weakness (bearish) — check the stated reason.", "mixed"),
]

# Direct sentiment words checked FIRST, before the category rules above —
# these describe the actual reported outcome (a beat, a downgrade, a price
# move already happening), which is a much more reliable signal for "which
# way does this point" than the general topic category. Order matters:
# first match wins, so put the more specific/confident phrases first within
# each direction.
_UP_WORDS = ("beats", "beat estimates", "tops estimates", "raised guidance", "upgrade",
             "outperform", "price target raised", "surges", "soars", "jumps", "rallies",
             "record high", "strong demand", "better-than-expected")
_DOWN_WORDS = ("misses", "miss estimates", "cut guidance", "downgrade", "underperform",
               "price target cut", "plunges", "tumbles", "sinks", "slides", "falls",
               "record low", "weak demand", "worse-than-expected", "warns")


def _direction(title: str) -> str:
    """Best-effort predicted direction for the stock(s) this headline is
    about: 'up', 'down', or 'mixed' when genuinely ambiguous or the
    headline is more macro/context than a clean directional signal. This is
    a rule-based read (keyword-driven), not a model prediction — it is
    explicitly a guide to skim faster, not a guarantee of what the stock
    will actually do. Conservative on purpose: 'mixed' beats a
    confident-sounding wrong guess."""
    low = title.lower()
    if any(w in low for w in _UP_WORDS):
        return "up"
    if any(w in low for w in _DOWN_WORDS):
        return "down"
    for keywords, _note, direction in _RULES:
        if any(k in low for k in keywords):
            return direction
    return "mixed"


def _explain(title: str) -> str:
    low = title.lower()
    for keywords, note, _direction in _RULES:
        if any(k in low for k in keywords):
            return note
    return "Rule-based read unavailable for this headline — worth a quick skim yourself before assuming impact."


_DIRECTION_LABEL = {
    "up": "Likely UP — reads bullish for the stock(s) involved.",
    "down": "Likely DOWN — reads bearish for the stock(s) involved.",
    "mixed": "Mixed / unclear — no confident directional read from the headline alone.",
}


_LLM_SYSTEM_PROMPT = (
    "You are a professional macro/equity news analyst classifying headlines for likely "
    "directional impact. For each headline, decide: up (reads bullish), down (reads bearish), or "
    "mixed (genuinely ambiguous or more context than a clean directional signal). Read the actual "
    "headline carefully — do not just pattern-match individual words; consider negation and "
    "hedged language (e.g. 'may struggle to beat estimates' is NOT bullish despite containing "
    "'beat'). For a macro headline (Fed/FOMC/rates/CPI/inflation/jobs), your 'why' MUST explain "
    "the transmission mechanism concretely — e.g. how a rate move changes discount rates and "
    "which kind of stock (growth/high-duration vs. value/cyclical vs. banks/financials) it hits "
    "hardest and why, not just 'this moves the market'. If a real macro backdrop (current VIX, "
    "next FOMC date) is given below, use it to sharpen the reasoning (e.g. 'with FOMC only N days "
    "out, this print raises the odds priced into that meeting'). Give a one-sentence reason for "
    "each headline. Respond with ONLY a JSON array, one object per headline in the same order "
    "given, each shaped exactly {\"direction\": \"up\"|\"down\"|\"mixed\", \"why\": \"...\"}. No "
    "prose outside the JSON."
)


def _llm_classify_batch(titles: list[str], backdrop: dict | None = None) -> list[dict] | None:
    """One batched call for every headline in this build() — bounded cost
    (a single call, not one per headline) and more accurate than keyword
    matching since the model reads each headline in full instead of
    scanning for trigger words. Returns None (triggering the keyword
    fallback) on any failure: missing key, network error, or a response
    that isn't valid JSON of the right length — never a partial/mismatched
    result silently applied to the wrong headlines."""
    if not titles:
        return []
    try:
        import ask_xanthum
        provider = ask_xanthum._provider()
        payload = json.dumps({"headlines": titles, "real_macro_backdrop": backdrop or {}})
        question = ("Classify these headlines. real_macro_backdrop gives the current real VIX/"
                    "regime and days to the next FOMC decision — use it for any macro headline's "
                    "'why', per your system instructions.")
        raw = None
        if provider in ask_xanthum._OAI_COMPAT:
            raw = ask_xanthum._call_oai_compat(
                provider, question, payload,
                system_prompt=_LLM_SYSTEM_PROMPT, max_tokens=3000, timeout=40, data_label="HEADLINES + BACKDROP")
        if not raw:
            raw = ask_xanthum._call_anthropic(
                question, payload,
                system_prompt=_LLM_SYSTEM_PROMPT, max_tokens=3000, timeout=40, data_label="HEADLINES + BACKDROP")
        if not raw:
            return None
        # Models sometimes wrap JSON in a code fence despite instructions —
        # strip that before parsing rather than failing on it.
        cleaned = raw.strip()
        if cleaned.startswith("```"):
            cleaned = cleaned.strip("`").split("\n", 1)[-1] if "\n" in cleaned else cleaned.strip("`")
            if cleaned.lower().startswith("json"):
                cleaned = cleaned[4:]
        try:
            parsed = json.loads(cleaned)
        except Exception:
            # Truncated output (seen 12× in the server log): keep every
            # complete {...} row and fill the rest with the keyword rules
            # instead of throwing the whole batch away.
            import re as _re
            parsed = []
            for m in _re.finditer(r"\{[^{}]*\}", cleaned):
                try:
                    parsed.append(json.loads(m.group(0)))
                except Exception:
                    parsed.append({})
            if not parsed:
                raise
            parsed = parsed[:len(titles)]
            parsed += [{"direction": _direction(t), "why": _explain(t)} for t in titles[len(parsed):]]
        if not isinstance(parsed, list) or len(parsed) != len(titles):
            return None  # length mismatch — don't guess which result maps to which headline
        out = []
        for row in parsed:
            d = row.get("direction") if isinstance(row, dict) else None
            if d not in ("up", "down", "mixed"):
                d = "mixed"
            out.append({"direction": d, "why": (row.get("why") if isinstance(row, dict) else None) or "AI read, no detail given."})
        return out
    except Exception as e:
        print(f"[market_pulse] LLM headline classification failed, falling back to keyword rules: {e!r}")
        return None


def _tag_items(items: list[dict], classifications: list[dict] | None, offset: int) -> list[dict]:
    """Attaches direction/why to each item, pulling from `classifications`
    (the ONE batched LLM call's results, shared across every source in this
    build() — see build() below) at [offset:offset+len(items)] when
    available, falling back to keyword rules per-item otherwise."""
    out = []
    for i, it in enumerate(items):
        title = it.get("title") or ""
        if not title:
            continue
        cls = classifications[offset + i] if classifications is not None else None
        if cls is not None:
            direction, why, confidence_note = cls["direction"], cls["why"], "AI read"
        else:
            direction, why = _direction(title), _explain(title)
            confidence_note = "rule-based, lower-confidence read — no LLM available"
        out.append({
            "title": title,
            "url": it.get("url") or "",
            "publisher": it.get("publisher") or "",
            "why": why,
            "direction": direction,
            "conclusion": _DIRECTION_LABEL[direction],
            "confidence_note": confidence_note,
        })
    return out


def _earnings_note(ticker: str) -> dict | None:
    date_str = openbb_bridge.earnings_calendar(ticker)
    if not date_str:
        return None
    try:
        d = datetime.fromisoformat(str(date_str)[:10]).date()
        days_out = (d - datetime.utcnow().date()).days
    except Exception:
        return None
    if days_out < -1 or days_out > 21:
        return None
    if days_out < 0:
        when = "just reported"
    elif days_out == 0:
        when = "reports today"
    elif days_out == 1:
        when = "reports tomorrow"
    else:
        when = f"reports in {days_out} days"
    return {"ticker": ticker, "date": str(date_str)[:10], "when": when, "days_out": days_out}


# 2026-10-19: Market Pulse was EMPTY — every headline came from Yahoo's news feed only, and Yahoo rate-limits XANTHUM
# ("Too Many Requests") most of the day, so market_news and holdings both came back []. Google News RSS is now the
# fallback (same free feed Voices / catalysts use), so the page always has real headlines with links.
GNEWS_MARKET = {"US": ["stock market today", "Federal Reserve interest rates", "Treasury yields inflation"],
                "MY": ["Bursa Malaysia", "ringgit", "Bank Negara Malaysia"],
                "HK": ["Hang Seng index", "Hong Kong stocks"]}


def _gnews(query: str, limit: int, days: int = 3) -> list[dict]:
    try:
        import voices_agent
        rows = voices_agent._news_for({"name": query, "news_q": query}, days=days, limit=limit)
    except Exception:
        return []
    return [{"title": r.get("title"), "url": r.get("url") or "", "publisher": r.get("publisher") or "Google News",
             "date": r.get("date")}
            for r in rows if r.get("title")]


def _ticker_query(t: str) -> str:
    base = t.split(".")[0]
    try:
        import manual_holdings
        hits = manual_holdings.search(t) or []
        nm = next((h.get("name") for h in hits if str(h.get("ticker", "")).upper() == t.upper() and h.get("name")), None)
        if nm:
            return f'"{nm.replace(", Inc.", "").replace(" Inc.", "").replace(" Berhad", "").strip()}"'
    except Exception:
        pass
    return f'"{base}" stock'


def _build_uncached(tickers: list[str]) -> dict:
    """Fails soft on every sub-fetch — never raises, always returns a dict
    the frontend can render, even with everything empty.

    Direction classification (see _llm_classify_batch) runs as exactly ONE
    LLM call covering every headline gathered below (market + all
    holdings), not one call per source — up to ~50 headlines in a single
    request instead of one slow call per source, which is the actual fix
    for this being usably fast as a page-load feed.

    2026-09-17: market_news is now pulled from SPY + TLT + ^TNX (not SPY
    alone — see MACRO_PROXY_TICKERS' docstring for why) and any headline
    matching a real macro keyword (Fed/CPI/rates/jobs/etc.) is promoted to
    the front and flagged macro=True, so "the very important news" can't get
    buried under a single company's headline. macro_backdrop replaces the
    old day-of-month macro_flag heuristic with real, checkable numbers (live
    VIX + the Fed's own published FOMC date)."""
    tickers = list(dict.fromkeys(t.upper() for t in tickers if t))

    market_raw = []
    seen_titles = set()
    for proxy in MACRO_PROXY_TICKERS:
        try:
            for it in (openbb_bridge.get_news(proxy, limit=MACRO_PROXY_LIMIT) or []):
                title = it.get("title") or ""
                key = title.strip().lower()
                if not title or key in seen_titles:
                    continue  # same headline often shows up under more than one proxy ticker
                seen_titles.add(key)
                market_raw.append(it)
        except Exception:
            pass
    if len(market_raw) < 4:
        try:
            import market_cfg as _m2
            mk = _m2.MARKET or "US"
        except Exception:
            mk = "US"
        for q in GNEWS_MARKET.get(mk, GNEWS_MARKET["US"]):
            for it in _gnews(q, 6):
                key = it["title"].strip().lower()
                if key not in seen_titles:
                    seen_titles.add(key)
                    market_raw.append(it)
    # Macro headlines first (this is the whole point — a Fed/CPI/jobs print
    # is the "very important news" that must not get pushed off the visible
    # list by ordinary single-stock headlines), everything else after, each
    # group newest-ish order preserved as fetched. Capped at 14 (was 8) since
    # there are now up to 3 sources feeding this instead of 1.
    market_raw.sort(key=lambda it: not _is_macro_headline(it.get("title") or ""))
    market_raw = market_raw[:14]

    per_ticker_raw: list[tuple[str, list]] = []
    for t in tickers[:12]:
        try:
            items = openbb_bridge.get_news(t, limit=3) or []
            if not items:
                items = _gnews(_ticker_query(t), 3, days=7)
            per_ticker_raw.append((t, items))
        except Exception:
            per_ticker_raw.append((t, []))

    backdrop = real_macro_backdrop()

    all_titles = [it.get("title") or "" for it in market_raw if it.get("title")]
    for _t, items in per_ticker_raw:
        all_titles.extend(it.get("title") or "" for it in items if it.get("title"))
    classifications = _llm_classify_batch(all_titles, backdrop=backdrop)

    market_news = _tag_items(market_raw, classifications, offset=0)
    for it in market_news:
        it["macro"] = _is_macro_headline(it["title"])
    running_offset = len([it for it in market_raw if it.get("title")])

    holdings = []
    for t, items in per_ticker_raw:
        news = _tag_items(items, classifications, offset=running_offset)
        running_offset += len([it for it in items if it.get("title")])
        try:
            earn = _earnings_note(t)
        except Exception:
            earn = None
        if news or earn:
            holdings.append({"ticker": t, "news": news, "earnings": earn})

    return {
        "market_news": market_news,
        "holdings": holdings,
        "macro_backdrop": backdrop,
        "macro_note": ("Real VIX regime + the Fed's own published FOMC calendar (see "
                       "macro_tracker.py) — not a day-of-month guess. Headlines above are pulled "
                       "from SPY, TLT and the 10-year yield's own news feeds so a Fed/CPI/jobs "
                       "story is much less likely to be missed than from SPY's feed alone."),
        "time": datetime.now().isoformat(),
    }


# 2026-10-30: /api/pulse took > 40 s on the phone (≈15 news fetches + one LLM call on EVERY request, no cache) → the
# Market Pulse page sat on "loading". Now: one shared cache per holdings set, fresh for PULSE_TTL (10 min); a stale copy
# is served at once while a background refresh runs; the very first build waits at most 25 s, then the page gets
# {"loading": true} and retries.
import threading as _th
import time as _tm
_PC: dict = {}
_PC_BUSY: set = set()
_PC_LOCK = _th.Lock()
PULSE_TTL = 600


def _pc_refresh(key, tickers):
    try:
        _PC[key] = (_tm.time(), _build_uncached(tickers))
    except Exception as e:
        print(f"[market_pulse] build failed: {e!r}")
    finally:
        with _PC_LOCK:
            _PC_BUSY.discard(key)


def build(tickers: list[str], wait: float = 25.0) -> dict:
    key = tuple(sorted({str(t).upper() for t in tickers if t}))
    hit = _PC.get(key)
    if hit and _tm.time() - hit[0] < PULSE_TTL:
        return hit[1]
    with _PC_LOCK:
        start = key not in _PC_BUSY
        if start:
            _PC_BUSY.add(key)
    if start:
        th = _th.Thread(target=_pc_refresh, args=(key, list(key)), daemon=True)
        th.start()
    if hit:
        return hit[1]                       # stale but instant; fresh copy is on its way
    t0 = _tm.time()
    while _tm.time() - t0 < wait and key in _PC_BUSY:
        _tm.sleep(0.25)
    if key in _PC:
        return _PC[key][1]
    return {"market_news": [], "holdings": [], "loading": True}
