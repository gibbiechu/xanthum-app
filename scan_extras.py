"""
scan_extras.py — what the Morning Scan now shows beyond chart setups
(2026-09-29): INSIDER BUYING and NOTABLE VOICES, on the page and in the
Telegram summary, every scan.

  insider_buys     2+ insiders buying their own stock on the open market in
                   the last 30 days (≥ $100k) — checked across the whole scan
                   universe, not just the final cards. Free data.
  earnings_drift   strong earnings beats still holding their gap. Free data.
  voices           today's Voices + Prediction read: explicit BUY calls by the
                   people you follow, and the Today's Buy List (voices →
                   prediction model → chart check). Runs at most once per scan
                   (30-min cache) — the X API is still capped by your daily
                   budget (X_DAILY_BUDGET_MYR). Set VOICES_IN_SCAN=0 in .env
                   to make the scan use only the last manual Voices scan.

Each scan card also gets `voices_read` (who mentioned it, stance) and
`insider_cluster` (if insiders are buying it). Read-only; never trades.
"""
from __future__ import annotations

import concurrent.futures as cf
import os


def _voices(progress=None) -> dict | None:
    try:
        import json
        import voices_agent
        if os.environ.get("VOICES_IN_SCAN", "0") == "0":
            c = json.loads(voices_agent.CACHE_FILE.read_text()) if voices_agent.CACHE_FILE.exists() else None
            res = (c or {}).get("result")
        else:
            res = voices_agent.scan(days=2, use_cache=True,
                                    progress=(lambda m, p: progress(f"Voices: {m}", 86)) if progress else None)
        if not res:
            return None
        calls, seen = [], set()
        for it in res.get("feed", []):
            key = (it.get("person"), tuple(sorted(t["symbol"] for t in it.get("tickers", []))))
            if key in seen:
                continue
            if it.get("call") == "buy" and it.get("tickers"):
                seen.add(key)
                calls.append({"person": it.get("person"), "tickers": [t["symbol"] for t in it["tickers"]],
                              "title": (it.get("title") or "")[:200], "why": it.get("why", ""),
                              "source": "𝕏" if it.get("source_type") == "x" else (it.get("publisher") or "news"),
                              "url": it.get("url")})
        b = res.get("brief") or {}
        return {"generated": res.get("generated"), "buy_calls": calls[:10],
                "buy_list": [{"symbol": r["symbol"], "why": r.get("verdict_why"), "reasons": r.get("reasons", [])[:3],
                              "buy_zone": r.get("buy_zone"), "stop": r.get("stop"), "people": r.get("people", [])}
                             for r in (b.get("buys") or [])],
                "watch": [{"symbol": r["symbol"], "why": r.get("verdict_why")} for r in (b.get("watch") or [])[:5]],
                "top_tickers": res.get("top_tickers", [])[:12]}
    except Exception as e:
        print(f"[scan_extras] voices failed (non-fatal): {e!r}")
        return None


def gather(universe: list[str], progress=None) -> dict:
    out = {"insider_buys": [], "earnings_drift": [], "voices": None, "congress_buys": []}
    try:
        import special_setups
        tks = list(dict.fromkeys([t for t in universe if t and "." not in t]))[:200]
        if progress:
            progress(f"Checking {len(tks)} stocks for insider buying + earnings drift…", 84)
        with cf.ThreadPoolExecutor(max_workers=8) as pool:
            ins = list(pool.map(special_setups.insider_cluster, tks))
            dr = list(pool.map(special_setups.earnings_drift, tks))
        out["insider_buys"] = sorted([x for x in ins if x], key=lambda x: -x["total"])[:10]
        out["earnings_drift"] = sorted([x for x in dr if x], key=lambda x: -x["gap_pct"])[:10]
    except Exception as e:
        print(f"[scan_extras] insider/drift failed (non-fatal): {e!r}")
    try:
        import congress_sweep
        out["congress_buys"] = congress_sweep.sweep()["flagged"][:10]
    except Exception as e:
        print(f"[scan_extras] congress sweep failed (non-fatal): {e!r}")
    out["voices"] = _voices(progress)
    return out


def annotate(cards: list[dict], extras: dict) -> None:
    v = extras.get("voices") or {}
    mentions = {r["symbol"]: r for r in v.get("top_tickers", [])}
    calls = {}
    for cl in v.get("buy_calls", []):
        for t in cl["tickers"]:
            calls.setdefault(t, []).append(cl["person"])
    ins = {x["ticker"]: x for x in extras.get("insider_buys", [])}
    cg = {x["ticker"]: x for x in extras.get("congress_buys", [])}
    for c in cards:
        tk = c.get("ticker")
        if tk in mentions or tk in calls:
            m = mentions.get(tk, {})
            c["voices_read"] = {"mentions": m.get("mentions", 0), "bullish": m.get("bullish", 0),
                                "bearish": m.get("bearish", 0), "people": m.get("people", []),
                                "buy_calls_by": calls.get(tk, [])}
        if tk in ins:
            c["insider_cluster"] = ins[tk]
        if tk in cg:
            c["congress_read"] = cg[tk]
