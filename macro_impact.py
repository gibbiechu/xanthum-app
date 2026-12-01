"""macro_impact.py — turns every macro message into a PREDICTION (2026-10-11, owner request).

Owner: "macro radar must include prediction — if I tell you unusual mortgage move, tell me how it will affect the stock
market, both Malaysia and US, and the stocks I hold."

enrich(msg) appends a "🔮 WHAT THIS MEANS" block to a macro Telegram message:
  • US market (S&P / Nasdaq / small caps) — direction + why
  • Malaysia market (KLCI / Bursa / ringgit) — direction + why
  • EACH stock you hold (US + Bursa, read-only from MooMoo) — direction + one-line mechanism
Each call carries a confidence (low/medium/high) and what would make it wrong. It is a reasoned scenario from the data in the
message, NOT a forecast guarantee; the block says so. Fail-soft: if the LLM is down the original message is sent unchanged.
Cached 6h per message so repeats cost nothing. MACRO_IMPACT=0 turns it off.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path

CACHE = Path(__file__).parent / "macro_impact_cache.json"
SKIP_PREFIX = ("⏰",)          # short "event in 1 hour" reminders don't need a prediction

SYSTEM = (
    "You are a macro strategist writing a short note for ONE retail investor who holds US and Malaysian (Bursa) stocks. "
    "You are given a macro alert (rates, mortgage, yields, inflation, Fed, auctions, spreads, etc.) and the investor's holdings. "
    "Explain the likely effect using real transmission mechanisms (rates→valuations, yields→banks/REITs/growth, oil→airlines, "
    "USD→ringgit/exporters, US demand→Malaysian tech/glove/semiconductor exporters, foreign flows→KLCI). Be specific and honest: "
    "if the link is weak or unclear say 'no clear effect'. Never promise outcomes. Reply with ONLY this JSON:\n"
    '{"us":{"call":"UP|DOWN|MIXED|NO CLEAR EFFECT","why":"<=25 words"},'
    '"my":{"call":"UP|DOWN|MIXED|NO CLEAR EFFECT","why":"<=25 words"},'
    '"holdings":[{"ticker":"X","call":"UP|DOWN|MIXED|NO CLEAR EFFECT","why":"<=18 words"}],'
    '"confidence":"low|medium|high","wrong_if":"<=20 words"}'
)


def _jload(p: Path, d):
    try:
        return json.loads(p.read_text())
    except Exception:
        return d


def holdings() -> list[dict]:
    """ALL positions, US + Bursa, from MooMoo (read-only). [] if OpenD is down."""
    try:
        import moomoo_bridge
        rows = moomoo_bridge._get_positions_raw() or []
        return [{"ticker": r["ticker"], "name": r.get("name", ""), "weight": r.get("market_val", 0), "pnl_pct": r.get("pnl_pct", 0)}
                for r in rows if r.get("ticker")]
    except Exception:
        return []


def _fmt(d: dict, held: list[dict]) -> str:
    icon = {"UP": "🟢", "DOWN": "🔴", "MIXED": "🟡"}
    def line(label, x):
        x = x or {}
        c = str(x.get("call", "NO CLEAR EFFECT")).upper()
        return f"{icon.get(c, '⚪')} {label}: {c} — {x.get('why', '')}"
    L = ["", "🔮 WHAT THIS MEANS (reasoned scenario, not a guarantee)",
         line("US market", d.get("us")), line("Malaysia market", d.get("my"))]
    hs = d.get("holdings") or []
    if held:
        L.append("Your holdings:")
        by = {str(h.get("ticker", "")).upper(): h for h in hs}
        for h in held[:25]:
            r = by.get(h["ticker"].upper())
            if r:
                L.append("  " + line(h["ticker"], r))
    L.append(f"Confidence: {d.get('confidence', 'low')} · wrong if: {d.get('wrong_if', 'conditions change')}")
    return "\n".join(L)


def impact(msg: str) -> str:
    """Just the prediction block ('' if unavailable)."""
    if os.environ.get("MACRO_IMPACT", "1") == "0":
        return ""
    key = hashlib.sha1(msg.encode()).hexdigest()[:16]
    cache = _jload(CACHE, {})
    hit = cache.get(key)
    held = holdings()
    if hit and time.time() - hit["ts"] < 6 * 3600:
        return _fmt(hit["d"], held)
    try:
        import llm_util
        ctx = json.dumps({"alert": msg[:3500], "holdings": [{"ticker": h["ticker"], "name": h["name"]} for h in held[:30]]})
        txt, _ = llm_util.complete(SYSTEM, "Write the impact note for this macro alert.", ctx, lang="en", max_tokens=900,
                                   timeout=60, data_label="MACRO ALERT")
        m = re.search(r"\{.*\}", txt or "", re.S)
        d = json.loads(m.group(0)) if m else None
        if not d:
            return ""
        cache[key] = {"ts": time.time(), "d": d}
        cache = {k: v for k, v in cache.items() if time.time() - v["ts"] < 24 * 3600}
        CACHE.write_text(json.dumps(cache))
        return _fmt(d, held)
    except Exception as e:
        print(f"[macro_impact] {e!r}")
        return ""


def enrich(msg: str) -> str:
    if msg.lstrip().startswith(SKIP_PREFIX):
        return msg
    return msg + ("\n" + b if (b := impact(msg)) else "")


if __name__ == "__main__":
    import sys
    print(enrich(sys.argv[1] if len(sys.argv) > 1 else "30-Year Mortgage Rate rose 0.64pp over the past month — larger than 96% of month-long moves since 1971."))
