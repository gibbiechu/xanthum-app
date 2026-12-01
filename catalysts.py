"""
catalysts.py — what's HAPPENING to a company, not just what its chart did
(2026-09-28, after the engine missed MDB's CEO exit + next-day Investor Day).

For one ticker:
  1. Pulls the last 7 days of company news (Google News RSS + Yahoo).
  2. One LLM call reads it and extracts:
       upcoming  — dated events ahead: earnings, investor day, product launch,
                   FDA decision, lock-up expiry, index add…
       recent    — material things that just happened: CEO change, guidance
                   cut/raise, M&A, lawsuit, big contract… with direction and size
  3. Real history: how this stock moved the day after its past earnings
     reports (yfinance), so "binary event tomorrow" comes with numbers.

Cached 6h per ticker (one LLM call per ticker per 6h at most). Fail-soft.
News source: Google News RSS — personal, non-commercial use only.
"""
from __future__ import annotations

import json
import re
import time
from datetime import datetime, timedelta
from pathlib import Path

CACHE = Path(__file__).parent / "catalysts_cache.json"
TTL_S = 6 * 3600

_PROMPT = """You read company news and extract catalysts. Today is {today}.
Return ONLY JSON: {{"upcoming": [{{"event": str, "date": "YYYY-MM-DD" or null, "type":
"earnings|investor_day|product|regulatory|legal|index|lockup|other", "why_it_matters": "<=20 words", "imminent": true|false, "src": <headline index>}}],
"recent": [{{"event": str, "date": "YYYY-MM-DD" or null, "impact": "bullish|bearish|mixed",
"magnitude": 1|2|3, "why": "<=20 words", "src": <headline index>}}]}}
"src" = the "i" of the headline the event comes from. No src, no event.
Use ONLY facts written in the headlines — never add names, destinations or numbers that aren't there.
Each headline has its publish "date". An announcement like "X to host Investor Day" is an UPCOMING
event: set its date ONLY if the event date is written in a headline, otherwise null (never use the
publish date as the event date). A headline saying "ahead of investor day" published recently means the
event is imminent — set "imminent": true on it.
Only include events actually stated in the headlines for {ticker} ({name}). magnitude 3 = changes the
investment case (CEO exit, guidance change, M&A, fraud); 1 = minor. Upcoming = scheduled in the future."""


def _load() -> dict:
    try:
        return json.loads(CACHE.read_text())
    except Exception:
        return {}


def _headlines(tk: str, name: str) -> list[dict]:
    out = []
    try:
        import voices_agent
        q = f'"{name}" OR "{tk} stock"' if name and name.upper() != tk else f'"{tk}" stock'
        out += voices_agent._news_for({"name": tk, "news_q": q}, days=7, limit=14)
        # scheduled events are announced weeks ahead — look further back for them
        base = name.replace(", Inc.", "").replace(" Inc.", "").replace(" Corporation", "").strip() or tk
        out += voices_agent._news_for({"name": tk, "news_q": f'"{base}" ("investor day" OR "to host" OR webcast OR "analyst day" OR "to report" OR conference)'},
                                      days=45, limit=10)
    except Exception:
        pass
    try:
        import intel
        for h in intel.yahoo_news_headlines(tk, limit=8):
            t = h.get("title") if isinstance(h, dict) else str(h)
            if t:
                out.append({"title": t, "date": (h.get("date") if isinstance(h, dict) else None)})
    except Exception:
        pass
    seen, uniq = set(), []
    for h in out:
        k = re.sub(r"[^a-z0-9]", "", h["title"].lower())[:60]
        if k not in seen:
            seen.add(k)
            uniq.append(h)
    return sorted(uniq, key=lambda h: h.get("date") or "", reverse=True)[:26]


_STOPW = set("the a an of to in on for and or with as at by is are was be its it this that from after over new stock "
             "shares inc corp company group ltd says said amid than more into up down".split())


def _words(t: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9$%.]+", (t or "").lower()) if len(w) > 2 and w not in _STOPW}


def _grounded(ev: dict, heads: list[dict]) -> bool:
    """Anti-hallucination: an event must point at a real headline AND share
    real words with it, and any number it states must appear in that
    headline. Anything else is dropped before it can move a score."""
    try:
        h = heads[int(ev.get("src"))]["title"]
    except Exception:
        return False
    ew, hw = _words(ev.get("event", "")), _words(h)
    if len(ew & hw) < min(2, len(ew)):
        return False
    nums = re.findall(r"\d[\d.,]*", ev.get("event", ""))
    hnums = set(re.findall(r"\d[\d.,]*", h))
    if any(n.rstrip(".,") not in {x.rstrip(".,") for x in hnums} for n in nums):
        return False
    ev["headline"] = h
    return True


def earnings_reactions(tk: str, n: int = 8) -> dict | None:
    """Real next-day moves after this stock's last `n` earnings reports."""
    try:
        import yfinance as yf
        t = yf.Ticker(tk)
        ed = t.get_earnings_dates(limit=n + 6)
        h = t.history(period="3y")["Close"]
        if ed is None or ed.empty or h.empty:
            return None
        h.index = h.index.tz_localize(None)
        moves = []
        for dt in ed.index:
            d = dt.tz_localize(None) if dt.tzinfo else dt
            if d > datetime.now():
                continue
            # after-close reports move the next session; use close before → close after
            before = h[h.index < d.normalize()]
            after = h[h.index >= d.normalize() + timedelta(days=1 if d.hour >= 12 else 0)]
            if len(before) and len(after):
                moves.append(float(after.iloc[0] / before.iloc[-1] - 1) * 100)
            if len(moves) >= n:
                break
        if not moves:
            return None
        return {"n": len(moves), "avg_abs": round(sum(abs(m) for m in moves) / len(moves), 1),
                "up_pct": round(100 * sum(m > 0 for m in moves) / len(moves)),
                "worst": round(min(moves), 1), "best": round(max(moves), 1),
                "moves": [round(m, 1) for m in moves]}
    except Exception:
        return None


def _et_today():
    """US market date. The user is in Malaysia (UTC+8): 'tomorrow' for a NY event
    must be counted on the New York calendar, not the Mac's (2026-09-30 MDB)."""
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("America/New_York")).date()
    except Exception:
        return datetime.now().date()


def _refresh_days(data: dict) -> bool:
    """Recompute days_away from today's New York date. Returns False if an
    undated 'imminent' event has now passed (caller must re-read the news)."""
    today = _et_today()
    for u in data.get("upcoming", []):
        try:
            if u.get("date"):
                u["days_away"] = (datetime.strptime(u["date"], "%Y-%m-%d").date() - today).days
            elif u.get("imminent") and data.get("asof"):
                ev = datetime.strptime(data["asof"], "%Y-%m-%d").date() + timedelta(days=1)
                u["days_away"] = (ev - today).days
                u["when"] = ev.strftime("%b %d") + " (US Eastern)"
            if u.get("days_away") is not None and u["days_away"] < 0:
                return False
        except Exception:
            pass
    return True


def get(tk: str, use_cache: bool = True) -> dict:
    tk = tk.upper()
    c = _load()
    hit = c.get(tk)
    if use_cache and hit and time.time() - hit.get("ts", 0) < TTL_S:
        if _refresh_days(hit["data"]):
            return hit["data"]
        # an "event tomorrow" from an earlier day has now passed → re-read the news
    name = tk
    try:
        import openbb_bridge
        name = openbb_bridge.company_name(tk) or tk
    except Exception:
        pass
    heads = _headlines(tk, name)
    data = {"ticker": tk, "name": name, "upcoming": [], "recent": [], "headlines": [h["title"] for h in heads[:8]]}
    if heads:
        try:
            import llm_util
            numbered = [{"i": i, "title": h["title"], "date": h.get("date")} for i, h in enumerate(heads)]
            text, _ = llm_util.complete(_PROMPT.format(today=datetime.now().strftime("%Y-%m-%d"), ticker=tk, name=name),
                                        "Extract catalysts.", json.dumps(numbered), lang="en",
                                        max_tokens=900, timeout=60, data_label="HEADLINES")
            m = re.search(r"\{.*\}", text or "", re.S)
            j = json.loads(m.group(0)) if m else {}
            data["upcoming"] = [u for u in j.get("upcoming", []) if isinstance(u, dict) and _grounded(u, heads)][:5]
            data["recent"] = [r for r in j.get("recent", []) if isinstance(r, dict) and _grounded(r, heads)][:6]
            dropped = len(j.get("upcoming", [])) + len(j.get("recent", [])) - len(data["upcoming"]) - len(data["recent"])
            if dropped:
                data["dropped_ungrounded"] = dropped
        except Exception as e:
            data["error"] = f"catalyst read failed: {e!r}"
    today = _et_today()
    data["asof"] = today.isoformat()
    # Deterministic backstop: a fresh "ahead of <event>" / "<event> tomorrow"
    # headline means the event is imminent, whatever the LLM said.
    recent_titles = [h["title"].lower() for h in heads
                     if (h.get("date") or "")[:10] >= (today - timedelta(days=3)).isoformat()]
    kw = {"investor_day": ("investor day", "analyst day"), "earnings": ("earnings", "results"),
          "product": ("launch", "event", "keynote")}
    for u in data["upcoming"]:
        for w in kw.get(u.get("type"), ()):
            if any(("ahead of" in t or "tomorrow" in t or "this week" in t) and w in t for t in recent_titles):
                u["imminent"] = True
    for u in data["upcoming"]:
        try:
            u["days_away"] = (datetime.strptime(u["date"], "%Y-%m-%d").date() - today).days
        except Exception:
            u["days_away"] = 1 if u.get("imminent") else None
            if u.get("imminent"):
                u["when"] = (today + timedelta(days=1)).strftime("%b %d") + " (US Eastern)"
    data["earnings_history"] = earnings_reactions(tk)
    c[tk] = {"ts": time.time(), "data": data}
    try:
        CACHE.write_text(json.dumps(c, default=str))
    except Exception:
        pass
    return data


def lens(data: dict) -> tuple[float, str] | None:
    """Vote from RECENT material events (upcoming events don't pick a
    direction — they're handled as 'event pending' by the engine)."""
    rec = data.get("recent") or []
    if not rec:
        return None
    v = 0.0
    for r in rec:
        s = {"bullish": 1, "bearish": -1}.get(r.get("impact"), 0)
        v += s * (r.get("magnitude") or 1) / 3
    v = max(-1.0, min(1.0, v))
    top = max(rec, key=lambda r: r.get("magnitude") or 0)
    return v, f"{top.get('event')} ({top.get('impact')}, size {top.get('magnitude')}/3)"


if __name__ == "__main__":
    import sys
    print(json.dumps(get(sys.argv[1] if len(sys.argv) > 1 else "MDB", use_cache=False), indent=1, default=str))
