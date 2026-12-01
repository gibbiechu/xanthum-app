#!/usr/bin/env python3
"""
Per-ticker news + sentiment intel block, attached to the bottom of each
signal card.

For each ticker, pulls:
  - Reddit: top 3 posts mentioning the ticker in the last ~3 months (REDDIT_WINDOW_DAYS
    env-configurable) + one-line sentiment summary (bullish / bearish / mixed)
  - Latest 3 news headlines from the ticker's Yahoo Finance page
  - Earnings date, flagged if within 14 days
  - Macro events (Fed / CPI / NFP) in the next 7 days
"""
from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime, timedelta

import requests

import openbb_bridge

HEADERS = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"}

BULLISH_WORDS = {"moon", "calls", "buy", "long", "bullish", "breakout", "squeeze", "rip", "up"}
BEARISH_WORDS = {"puts", "short", "bearish", "dump", "crash", "down", "sell", "drop"}


def _get(url: str, timeout: float = 8.0):
    try:
        resp = requests.get(url, headers=HEADERS, timeout=timeout)
        if resp.status_code == 200:
            return resp.text
    except Exception:
        pass
    return None


def _sentiment_from_titles(titles: list) -> str:
    """Accepts plain strings or {title,url} dicts (posts/headlines now carry
    links), so this keeps working either way."""
    bull = bear = 0
    for t in titles:
        low = (t.get("title", "") if isinstance(t, dict) else str(t)).lower()
        bull += sum(1 for w in BULLISH_WORDS if w in low)
        bear += sum(1 for w in BEARISH_WORDS if w in low)
    if bull == bear:
        return "mixed"
    return "bullish" if bull > bear else "bearish"


def reddit_posts_for_ticker(ticker: str, limit: int = 3) -> tuple[list[str], str]:
    """Was hardcoded to the last 24h via r/<sub>/hot.json — but "hot" is
    trending-right-now, not a real time filter, so it mostly just meant
    "posts trending in the last day or two." Widened to a real ~3-month
    window by querying Reddit's own search endpoint (sorted by newest,
    restricted to the subreddit) instead, which actually reaches back that
    far. Falls back to the old hot.json approach if search is unreachable,
    so this degrades gracefully rather than going to zero results."""
    posts: list[str] = []
    window_days = int(os.environ.get("REDDIT_WINDOW_DAYS", "180"))
    cutoff = datetime.utcnow() - timedelta(days=window_days)
    for sub in ("wallstreetbets", "stocks", "investing"):
        text = _get(f"https://www.reddit.com/r/{sub}/search.json?q={ticker}&restrict_sr=1"
                    f"&sort=new&limit=25&t=year") or _get(
            f"https://old.reddit.com/r/{sub}/search/.json?q={ticker}&restrict_sr=1&sort=new&limit=25&t=year"
        )
        if not text:
            # Fallback: the old trending-only view, still useful if search is blocked.
            text = _get(f"https://www.reddit.com/r/{sub}/hot.json?limit=50") or _get(
                f"https://old.reddit.com/r/{sub}/hot/.json?limit=50"
            )
        if not text:
            continue
        try:
            data = json.loads(text)
            for c in data.get("data", {}).get("children", []):
                d = c.get("data", {})
                title = d.get("title", "")
                created = datetime.utcfromtimestamp(d.get("created_utc", 0))
                if ticker.upper() in re.findall(r"\b[A-Z]{2,5}\b", title) and created >= cutoff:
                    # Keep the permalink so the dashboard can link straight to
                    # the thread instead of showing an unclickable title.
                    perma = d.get("permalink") or ""
                    posts.append({
                        "title": title,
                        "url": f"https://reddit.com{perma}" if perma else "",
                        "sub": sub,
                        "score": d.get("score", 0),
                        "date": created.strftime("%Y-%m-%d"),
                    })
        except Exception:
            continue
        if len(posts) >= limit:
            break
    posts.sort(key=lambda p: p.get("date", ""), reverse=True)
    posts = posts[:limit]
    return posts, _sentiment_from_titles(posts) if posts else "mixed"


def yahoo_news_headlines(ticker: str, limit: int = 6) -> list[dict]:
    """Returns [{title, url, publisher}] so the dashboard can link out to the
    actual article instead of showing dead text.

    Routed through OpenBB (openbb_bridge.get_news), which already returns
    this exact shape via its free yfinance-backed news provider."""
    return openbb_bridge.get_news(ticker, limit=limit)


def _et_today():
    try:
        from zoneinfo import ZoneInfo
        n = datetime.now(ZoneInfo("America/New_York"))
    except Exception:
        n = datetime.utcnow() - timedelta(hours=4)
    # after 16:00 ET the next US session is "today" for a trader in Malaysia (07:00 MYT scan = 19:00 ET)
    d = n.date() + (timedelta(days=1) if n.hour >= 16 else timedelta(0))
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def earnings_flag(ticker: str) -> str | None:
    """2026-10-28: Moomoo earnings calendar first (earnings_calendar.json, exact date + BEFORE/AFTER the session),
    counted in US trading days from the NEXT US session (was utcnow date → MSFT reporting tonight showed '2 DAYS')."""
    date_str, when = None, ""
    try:
        import json as _json
        from pathlib import Path as _P
        f = _P("earnings_calendar.json")
        if f.exists():
            row = (_json.loads(f.read_text()).get("rows") or {}).get(ticker.upper())
            if row:
                date_str, when = row.get("date"), str(row.get("when") or "").upper()
    except Exception:
        pass
    if not date_str:
        date_str = openbb_bridge.earnings_calendar(ticker)
    if not date_str:
        return None
    try:
        ed = datetime.fromisoformat(str(date_str)[:10]).date()
        base = _et_today()
        days_out = sum(1 for k in range((ed - base).days) if (base + timedelta(days=k)).weekday() < 5) if ed >= base else -1
        tm = " (before the open)" if "BEFORE" in when else " (after the close)" if "AFTER" in when else ""
        if days_out == 0:
            return f"⚠️ EARNINGS TODAY{tm}"
        if days_out == 1:
            return f"⚠️ EARNINGS TOMORROW{tm}"
        if 0 <= days_out <= 14:
            return f"⚠️ EARNINGS IN {days_out} TRADING DAYS"
    except Exception:
        return None
    return None


def macro_risk_flag() -> str | None:
    """Static-ish macro calendar check. Flags if a known macro event type is
    likely within 7 days based on the day-of-month/week (Fed=FOMC ~every 6
    weeks, CPI ~mid-month, NFP=first Friday). This is a heuristic, not a live
    economic calendar feed."""
    today = datetime.utcnow()
    # NFP: first Friday of month
    first_of_month = today.replace(day=1)
    days_to_friday = (4 - first_of_month.weekday()) % 7
    first_friday = first_of_month + timedelta(days=days_to_friday)
    if 0 <= (first_friday - today).days <= 7:
        return "⚠️ MACRO RISK — NFP due this week"
    # CPI: typically 10th-15th of month
    if 10 <= today.day <= 15:
        return "⚠️ MACRO RISK — CPI print likely this week"
    return None


def get_intel(ticker: str) -> dict:
    reddit_top, sentiment = reddit_posts_for_ticker(ticker)
    news = yahoo_news_headlines(ticker)
    flags = [f for f in (earnings_flag(ticker), macro_risk_flag()) if f]
    # Insider/institutional flow, added 2026-09-13 — a real signal input
    # none of the 4 debate analysts look at (they read the news/chart/
    # fundamentals/sentiment, not who's actually buying or selling their
    # own stock). Fails soft to None, same as everything else here.
    insider = None
    try:
        import openbb_bridge
        insider = openbb_bridge.insider_institutional_summary(ticker)
    except Exception:
        insider = None
    # Options flow, added 2026-09-13 — same rationale as insider flow: a
    # real signal input (unusual call/put volume) none of the 4 debate
    # analysts look at. Only meaningful for optionable US tickers; fails
    # soft to None for HK/MY tickers or anything without listed options.
    options_flow = None
    try:
        import openbb_bridge
        options_flow = openbb_bridge.options_flow_summary(ticker)
    except Exception:
        options_flow = None
    # Crypto-treasury NAV check, added 2026-09-22 — only returns something
    # for tickers in crypto_treasury.py's explicit, manually-maintained
    # registry (MSTR today); None for everything else, never a guess.
    nav = None
    try:
        import crypto_treasury
        nav = crypto_treasury.nav_check(ticker)
    except Exception:
        nav = None
    # Analyst price-target consensus, added 2026-09-24 — free on OpenBB's
    # current provider roster (confirmed live), so this one's real from day
    # one, unlike congressional trades / transcripts below which need a paid
    # key. A real signal input the 4 debate analysts don't independently
    # check: how far off is Wall Street's own average target from here.
    analyst = None
    try:
        import openbb_bridge
        analyst = openbb_bridge.analyst_consensus(ticker)
    except Exception:
        analyst = None
    # Congressional trades, added 2026-09-24 — requires FMP_API_KEY (see
    # openbb_bridge.congressional_trades' docstring); returns an honest
    # {"available": False, "reason": ...} until that key is set, never a
    # fabricated trade list.
    congress = None
    try:
        import openbb_bridge
        congress = openbb_bridge.congressional_trades(ticker)
    except Exception:
        congress = None
    # Finnhub insider-sentiment (MSPR), added 2026-09-24 — a sharper, more
    # actionable read than the raw buy/sell filing counts in `insider` above:
    # MSPR is Finnhub's own normalized -100..+100 monthly score, so a trend
    # across months is visible at a glance instead of having to eyeball raw
    # share counts. Separate provider (Finnhub direct REST, not OpenBB), so
    # a separate fail-soft try/except, same as everything else here. Returns
    # None until FINNHUB_API_KEY is set in .env.
    finnhub_sentiment = None
    try:
        import finnhub_bridge
        finnhub_sentiment = finnhub_bridge.insider_sentiment(ticker)
    except Exception:
        finnhub_sentiment = None
    return {
        "ticker": ticker,
        "reddit_top_posts": reddit_top,
        "reddit_sentiment": sentiment,
        "news_headlines": news,
        "flags": flags,
        "insider": insider,
        "options_flow": options_flow,
        "nav_check": nav,
        "analyst_consensus": analyst,
        "congressional_trades": congress,
        "finnhub_insider_sentiment": finnhub_sentiment,
    }


# Reconciliation thresholds, added 2026-09-22 per a direct, specific
# complaint about a real card: MSTR rated LONG/conviction 8, while the same
# card's own NEWS & SENTIMENT block showed 11 insider sell filings vs. 0
# buys (net -26.8k shares) AND heavy unusual PUT activity clustered right
# under the entry price. Both of those are real signal inputs that NONE of
# the 4 debate analysts (technical/fundamentals/news/sentiment) look at —
# they were being fetched and displayed in intel.py, but never fed back
# into the conviction number itself. A card could say "8/10 Long" while its
# own footnotes quietly argued the opposite, with nothing reconciling the
# two. This closes that gap the same way merge_tradingagents() already
# handles chart-vs-debate disagreement: cap conviction at 5, flag it
# plainly, never silently average the two into a number that hides the
# disagreement.
INSIDER_CONFLICT_MIN_NET_SHARES = 5000  # below this magnitude, insider activity is too small to mean much
OPTIONS_CONFLICT_MIN_RATIO = 5.0        # unusual-activity ratio (volume vs open interest) worth caring about


def signal_conflict(direction: str, intel: dict | None) -> dict | None:
    """Checks whether insider activity AND options flow both point against
    a LONG/SHORT signal's own direction — deliberately requires BOTH to
    agree with each other against the signal (not just one), since either
    alone is common/noisy: insiders sell for tax and diversification reasons
    all the time, and unusual options activity often reflects hedging, not
    directional conviction. Two independent signals both pointing the same
    (wrong) way is a real reason for caution; one alone isn't. Returns None
    if there's no real conflict, or intel/either data source is missing —
    this only ever ADDS a check, it never fills in a missing data point with
    an assumption."""
    if not intel or direction not in ("LONG", "SHORT"):
        return None

    insider_against = False
    insider_detail = None
    ins = intel.get("insider")
    if ins and ins.get("net_insider_shares") is not None:
        net = ins["net_insider_shares"]
        if direction == "LONG" and net <= -INSIDER_CONFLICT_MIN_NET_SHARES:
            insider_against = True
            insider_detail = f"net insider selling of {net:,.0f} shares ({ins.get('insider_sells', 0)} sell filing(s))"
        elif direction == "SHORT" and net >= INSIDER_CONFLICT_MIN_NET_SHARES:
            insider_against = True
            insider_detail = f"net insider buying of {net:,.0f} shares ({ins.get('insider_buys', 0)} buy filing(s))"

    options_against = False
    options_detail = None
    of = intel.get("options_flow")
    if of and of.get("unusual_activity"):
        opposing_side = "PUT" if direction == "LONG" else "CALL"
        opposing = [u for u in of["unusual_activity"]
                    if u.get("side") == opposing_side and (u.get("ratio") or 0) >= OPTIONS_CONFLICT_MIN_RATIO]
        if opposing:
            options_against = True
            strikes = ", ".join(f"${u['strike']}" for u in opposing[:3])
            options_detail = f"unusual {opposing_side} activity at {strikes} ({len(opposing)} strike(s))"

    if not (insider_against and options_against):
        return None  # need BOTH, not just one — see docstring

    return {
        "direction_checked": direction,
        "insider_detail": insider_detail,
        "options_detail": options_detail,
        "detail": (f"Insider activity AND options flow both contradict this {direction}: "
                   f"{insider_detail}; {options_detail}. Neither the chart read nor the AI debate "
                   f"looks at either of these — conviction capped at 5 pending manual review."),
    }


def format_intel_block(intel: dict) -> str:
    lines = ["NEWS & SENTIMENT"]
    lines.append(f"  Reddit sentiment: {intel['reddit_sentiment']}")
    def _txt(x):
        return x.get("title", "") if isinstance(x, dict) else str(x)

    if intel["reddit_top_posts"]:
        for p in intel["reddit_top_posts"]:
            lines.append(f"    - {_txt(p)}")
    else:
        lines.append("    (no Reddit mentions in the last ~3 months)")
    if intel["news_headlines"]:
        lines.append("  Headlines:")
        for h in intel["news_headlines"]:
            lines.append(f"    - {_txt(h)}")
    for flag in intel["flags"]:
        lines.append(f"  {flag}")
    ins = intel.get("insider")
    if ins:
        net = ins.get("net_insider_shares") or 0
        lines.append(f"  Insider activity: {ins.get('insider_buys',0)} buy filing(s), "
                      f"{ins.get('insider_sells',0)} sell filing(s) — net {'+' if net>=0 else ''}{net:,.0f} shares")
        if ins.get("pct_institutions_held") is not None:
            lines.append(f"  Institutional ownership: {ins['pct_institutions_held']}%")
    of = intel.get("options_flow")
    if of:
        pcr = of.get("put_call_ratio")
        lines.append(f"  Options flow (exp {of.get('expiry')}): "
                      f"call vol {of.get('call_volume',0):,} / put vol {of.get('put_volume',0):,}"
                      + (f" — P/C ratio {pcr}" if pcr is not None else ""))
        for u in of.get("unusual_activity") or []:
            lines.append(f"    - Unusual {u['side']} activity at ${u['strike']}: "
                          f"{u['volume']:,} vol vs {u['open_interest']:,} OI ({u['ratio']}x)")
    nav = intel.get("nav_check")
    if nav:
        premium = nav.get("premium_pct")
        side = "premium" if (premium or 0) >= 0 else "discount"
        stale = f" ⚠ holdings {nav['holdings_stale_days']}d stale" if nav["holdings_stale_days"] > 14 else ""
        lines.append(f"  NAV check ({nav['asset']} treasury): {nav['holdings']:,} {nav['asset']} as of "
                      f"{nav['holdings_as_of']}{stale} — trading at {abs(premium or 0):.1f}% {side} to "
                      f"treasury value (${nav['holdings_value']/1e9:.2f}B vs ${nav['market_cap']/1e9:.2f}B mkt cap)")
    ac = intel.get("analyst_consensus")
    if ac and ac.get("target_mean"):
        up = ac.get("upside_pct")
        up_txt = f" ({'+' if (up or 0) >= 0 else ''}{up}% vs current)" if up is not None else ""
        lines.append(f"  Analyst consensus: ${ac['target_mean']} avg target{up_txt}, "
                      f"range ${ac.get('target_low')}–${ac.get('target_high')} "
                      f"across {ac.get('number_of_analysts') or '?'} analyst(s)")
    congress = intel.get("congressional_trades")
    if congress and congress.get("available") and congress.get("trades"):
        lines.append(f"  Congressional trades: {len(congress['trades'])} filing(s) on record")
        for t in congress["trades"][:3]:
            who = t.get("representative") or t.get("name") or "Member of Congress"
            tx = t.get("transaction_type") or t.get("type") or ""
            lines.append(f"    - {who}: {tx} ({t.get('transaction_date') or t.get('date') or '?'})")
    elif congress and not congress.get("available"):
        # Only shown when explicitly asked to render everything (see
        # verbose= below) — not on every routine card, since "feature not
        # configured yet" isn't signal worth repeating on every scan.
        pass
    fh = intel.get("finnhub_insider_sentiment")
    if fh:
        latest = fh.get("latest_mspr")
        lines.append(f"  Insider sentiment (Finnhub MSPR): {fh.get('trend','?')} — "
                      f"latest {fh.get('latest_period','?')} score {latest:+.0f}" if latest is not None
                      else f"  Insider sentiment (Finnhub MSPR): {fh.get('trend','?')}")
    return "\n".join(lines)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("Usage: python intel.py TICKER")
    print(format_intel_block(get_intel(sys.argv[1].upper())))
