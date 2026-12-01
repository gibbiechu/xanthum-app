#!/usr/bin/env python3
"""
human_psychology.py — crowd-reaction lens, added 2026-09-19.

Requested back on 2026-09-18 ("we are lack of human psychology in
xanthum") and never built until now — attention went to the data-source
problem for earnings dates instead. This is that missing lens: not "what
is sentiment right now" (intel.py already answers that with a single
bullish/bearish/mixed snapshot), but "is the crowd's reaction actually
INTENSIFYING" — more posts than usual, sentiment tilting harder in one
direction than it was a few days ago. That shift is the closer analogue
to what uncle described (positioning ahead of a catalyst), not a static
label.

Deliberately reuses intel.py's own Reddit + Yahoo headline fetchers rather
than re-implementing scraping — this module is a SCORING layer on top of
data intel.py already knows how to pull, not a new data source.

How it works:
  1. Pull today's Reddit mentions + sentiment (via intel.reddit_posts_for_
     ticker) and today's news headlines + sentiment (via intel.yahoo_news_
     headlines + intel._sentiment_from_titles).
  2. Compare against a rolling local history (human_psychology_history.json)
     of the last N days' mention counts/sentiment for this ticker, built up
     scan by scan — there's no free historical "Reddit mentions per day"
     API, so this has to accumulate its own baseline over time rather than
     pretending to have deep history on day one.
  3. Score:
       - "volume_shift": today's mention count vs trailing average (same
         ratio idea as price volume, applied to chatter volume)
       - "direction_shift": whether sentiment flipped or intensified vs the
         trailing average lean
     Combined into a single confirming/non-confirming vote, PLUS the raw
     numbers, so nothing is hidden behind one opaque score.

Like every other lens in this project (Kronos, TradingAgents, strategies,
SMC — see lens_track_record.py), this is graded, not trusted. Its votes
get logged the same way and can be checked against real outcomes once
enough scans have accumulated.

Public API:
    psychology_score(ticker: str) -> dict

CLI test:
    python3 human_psychology.py 8907.KL
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import intel

HISTORY_PATH = Path(__file__).parent / "human_psychology_history.json"
BASELINE_DAYS = 10  # how many past scans to average against


def _load_history() -> dict:
    try:
        return json.loads(HISTORY_PATH.read_text())
    except Exception:
        return {}


def _save_history(data: dict) -> None:
    try:
        HISTORY_PATH.write_text(json.dumps(data, indent=2))
    except Exception as e:
        print(f"[human_psychology] could not persist history (non-fatal): {e}")


def _sentiment_to_score(label: str) -> int:
    return {"bullish": 1, "bearish": -1, "mixed": 0}.get(label, 0)


def psychology_score(ticker: str) -> dict:
    """Always returns a dict, never raises — a scraping hiccup here should
    never break the caller's scan. On day one for a ticker (no history
    yet), returns today's raw numbers with confirming=None — there's
    nothing to compare against, and this module doesn't pretend otherwise."""
    ticker = ticker.upper()
    today = datetime.now().date().isoformat()

    try:
        posts, reddit_sent = intel.reddit_posts_for_ticker(ticker, limit=10)
    except Exception as e:
        posts, reddit_sent = [], "mixed"
        print(f"[human_psychology] reddit fetch failed for {ticker} (non-fatal): {e}")
    try:
        headlines = intel.yahoo_news_headlines(ticker, limit=6)
    except Exception as e:
        headlines = []
        print(f"[human_psychology] headlines fetch failed for {ticker} (non-fatal): {e}")
    news_sent = intel._sentiment_from_titles(headlines) if headlines else "mixed"

    mention_count = len(posts)
    combined_sent_score = _sentiment_to_score(reddit_sent) + _sentiment_to_score(news_sent)

    history = _load_history()
    tk_hist = history.get(ticker, [])
    # Drop any entry already logged today (re-running a scan same-day
    # shouldn't double-count) before appending fresh.
    tk_hist = [h for h in tk_hist if h.get("date") != today]
    trailing = tk_hist[-BASELINE_DAYS:]

    result = {
        "ticker": ticker, "date": today,
        "mention_count": mention_count,
        "reddit_sentiment": reddit_sent, "news_sentiment": news_sent,
        "combined_sentiment_score": combined_sent_score,  # -2..+2
        "sample_size": len(trailing),
    }

    if len(trailing) < 3:
        result["confirming"] = None
        result["note"] = f"Only {len(trailing)} prior day(s) of history for this ticker — " \
                          f"not enough baseline yet to judge a shift. Building it up scan by scan."
    else:
        avg_mentions = sum(h["mention_count"] for h in trailing) / len(trailing)
        avg_sent = sum(h["combined_sentiment_score"] for h in trailing) / len(trailing)
        mention_ratio = (mention_count / avg_mentions) if avg_mentions > 0 else (1.0 if mention_count == 0 else float("inf"))
        sent_shift = combined_sent_score - avg_sent

        chatter_spiking = mention_ratio >= 1.5
        sentiment_intensifying = abs(sent_shift) >= 1.0
        result["avg_trailing_mentions"] = round(avg_mentions, 2)
        result["mention_ratio_vs_trailing"] = round(mention_ratio, 2) if mention_ratio != float("inf") else None
        result["avg_trailing_sentiment_score"] = round(avg_sent, 2)
        result["sentiment_shift"] = round(sent_shift, 2)
        result["confirming"] = bool(chatter_spiking and sentiment_intensifying)
        result["note"] = (
            f"Chatter {'spiking' if chatter_spiking else 'normal'} "
            f"({mention_count} vs {avg_mentions:.1f} avg), sentiment "
            f"{'shifting' if sentiment_intensifying else 'stable'} "
            f"({sent_shift:+.1f} vs trailing avg)."
        )

    tk_hist.append({
        "date": today, "mention_count": mention_count,
        "combined_sentiment_score": combined_sent_score,
    })
    history[ticker] = tk_hist[-(BASELINE_DAYS * 3):]  # keep a bit more than the window, bounded growth
    _save_history(history)

    return result


if __name__ == "__main__":
    import sys
    tk = sys.argv[1] if len(sys.argv) > 1 else "8907.KL"
    print(json.dumps(psychology_score(tk), indent=2))
