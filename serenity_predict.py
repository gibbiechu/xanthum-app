"""
serenity_predict.py — turns a Serenity post into a PREDICTION, not a summary (2026-10-02).

Owner: "don't just send me what she says — think what it means and predict: is this stock
going up or down." For each post:
  1. VERIFIED facts per ticker (price, SMAs, RSI, recent move, headlines) are pinned in the prompt
     so the model cannot invent prices.
  2. The model reasons about the MECHANISM (why the post matters: supply chain, demand, pricing,
     catalyst) and answers per ticker: UP / DOWN / FLAT, horizon, expected-move range, confidence,
     what would prove it wrong. It may also name up to 3 SECOND-ORDER tickers the post implies
     (suppliers/customers/competitors that win or lose) — flagged as inferred, not said by her.
  3. Every call is stored with the entry price and GRADED at 5 and 20 trading days vs the real
     move, so the confidence number is earned (hit rate shown on the card once >= 10 graded).
It is a forecast from one AI reading one post plus data — not advice, and it is often wrong.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone

_SYS = (
    "You are a sell-side style equity strategist. A well-known AI/semiconductor supply-chain analyst (Serenity) "
    "posted on X. Do NOT summarise it. Work out what it MEANS for the stock price: what is the mechanism "
    "(demand, pricing, capacity, a customer win, a supply bottleneck, a catalyst date), is it already priced in "
    "given the VERIFIED FACTS (price vs moving averages, RSI, recent move, headlines), and what happens next. "
    "Reply ONLY with JSON: "
    '{"calls":[{"symbol":"NVDA","direction":"UP|DOWN|FLAT","horizon_days":5-60,"move_pct_low":-3,"move_pct_high":12,'
    '"confidence":1-10,"mechanism":"<=35 words: why this post moves the stock","priced_in":"yes|partly|no + <=15 words",'
    '"catalyst":"<=15 words or n/a","wrong_if":"<=20 words concrete invalidation","inferred":false}],'
    '"second_order":[{"symbol":"TICKER","direction":"UP|DOWN","why":"<=25 words, the supply-chain/competitive link"}]}. '
    "Rules: use ONLY the post text and the VERIFIED FACTS; never quote a price that is not in the facts; if the post "
    "gives no tradable information say FLAT with confidence <=3; be willing to say DOWN or 'priced in' when the stock has "
    "already run (RSI>70 or far above its 50-day). second_order = at most 3, real listed US tickers you are sure of, "
    "set only if the post clearly implies them; they are inferred, not stated by the author. confidence 8+ needs a "
    "clear mechanism AND a stock that has not already run."
)


def _facts(sym: str) -> str:
    try:
        from atlas_bridge import get_stock_data
        d = get_stock_data(sym)
        px = d.get("price")
        if not px:
            return f"{sym}: no verified price available"
        sma, rsi = d.get("sma") or {}, d.get("rsi") or {}
        s = f"{sym}: price ${px:,.2f}"
        s += "".join(f", {k} ${v:,.2f}" for k, v in sma.items() if v)
        if rsi.get("Daily"):
            s += f", daily RSI {rsi['Daily']:.0f}"
        try:
            import openbb_bridge
            heads = [h.get("title") for h in (openbb_bridge.get_news(sym, limit=3) or []) if h.get("title")]
            if heads:
                s += " | headlines: " + " ; ".join(h[:110] for h in heads)
        except Exception:
            pass
        return s
    except Exception as e:
        return f"{sym}: facts unavailable ({e!r})"


def _price(sym: str):
    try:
        from atlas_bridge import get_stock_data
        return get_stock_data(sym).get("price")
    except Exception:
        return None


def predict_post(post: dict) -> dict | None:
    """One post -> prediction dict (or None if nothing tradable / LLM down)."""
    an = post.get("analysis") or {}
    syms = [t["symbol"] for t in an.get("tickers", []) if re.fullmatch(r"[A-Z.\-]{1,6}", t.get("symbol", ""))][:4]
    if not syms:
        return None
    facts = "\n".join(_facts(s) for s in syms)
    try:
        import llm_util
        text, prov = llm_util.complete(_SYS, "Predict what happens to each ticker.",
                                       json.dumps({"post": post["text"][:1500], "post_date": post.get("date"), "VERIFIED_FACTS": facts}),
                                       lang="en", max_tokens=1500, timeout=90, data_label="POST + VERIFIED FACTS")
        m = re.search(r"\{.*\}", text or "", re.S)
        out = json.loads(m.group(0)) if m else None
    except Exception as e:
        print(f"[serenity_predict] LLM failed: {e!r}")
        return None
    if not out:
        return None
    now = datetime.now(timezone.utc).isoformat()
    calls = []
    for c in out.get("calls", []):
        sym = str(c.get("symbol", "")).upper().lstrip("$")
        if sym not in syms or c.get("direction") not in ("UP", "DOWN", "FLAT"):
            continue
        c.update(symbol=sym, entry_price=_price(sym), made_at=now, graded={})
        c["confidence"] = max(1, min(10, int(c.get("confidence") or 3)))
        calls.append(c)
    so = []
    for x in (out.get("second_order") or [])[:3]:
        sym = str(x.get("symbol", "")).upper().lstrip("$")
        if re.fullmatch(r"[A-Z]{1,5}", sym) and x.get("direction") in ("UP", "DOWN") and sym not in syms:
            so.append({"symbol": sym, "direction": x["direction"], "why": str(x.get("why", ""))[:200],
                       "entry_price": _price(sym), "made_at": now, "graded": {}, "inferred": True})
    return {"calls": calls, "second_order": so} if (calls or so) else None


def predict_new(s: dict, posts: list[dict]) -> list[dict]:
    """Predict any analysed post that has tickers and no prediction yet. Stores in s['predictions']."""
    preds = s.setdefault("predictions", {})
    done = []
    for p in posts:
        if p["id"] in preds or not p.get("analysis"):
            continue
        r = predict_post(p)
        preds[p["id"]] = r or {"calls": [], "second_order": []}
        if r:
            done.append(p)
    return done


def grade(s: dict) -> None:
    """Grade stored calls at 5 and 20 trading days (~7 / 28 calendar days) against the real price."""
    now = datetime.now(timezone.utc)
    for pid, pr in (s.get("predictions") or {}).items():
        for c in (pr.get("calls") or []) + (pr.get("second_order") or []):
            if not c.get("entry_price"):
                continue
            age = (now - datetime.fromisoformat(c["made_at"])).days
            for label, need in (("5d", 7), ("20d", 28)):
                if label in c["graded"] or age < need:
                    continue
                px = _price(c["symbol"])
                if not px:
                    continue
                move = (px / c["entry_price"] - 1) * 100
                hit = (move > 1) if c["direction"] == "UP" else (move < -1) if c["direction"] == "DOWN" else abs(move) <= 3
                c["graded"][label] = {"move_pct": round(move, 2), "hit": bool(hit)}


def track_record(s: dict) -> dict:
    n = h = 0
    by_conf: dict[str, list[int]] = {"high(8+)": [0, 0], "mid(5-7)": [0, 0], "low(<5)": [0, 0]}
    for pr in (s.get("predictions") or {}).values():
        for c in pr.get("calls") or []:
            g = c.get("graded", {}).get("5d")
            if not g:
                continue
            n += 1
            h += g["hit"]
            k = "high(8+)" if c["confidence"] >= 8 else "mid(5-7)" if c["confidence"] >= 5 else "low(<5)"
            by_conf[k][0] += 1
            by_conf[k][1] += g["hit"]
    return {"graded": n, "hit_rate": round(100 * h / n) if n else None,
            "by_conf": {k: (f"{round(100 * v[1] / v[0])}% of {v[0]}" if v[0] else "n/a") for k, v in by_conf.items()}}


def format_post(pr: dict) -> str:
    """Telegram lines for one post's prediction."""
    L = []
    for c in pr.get("calls") or []:
        arrow = {"UP": "📈 UP", "DOWN": "📉 DOWN", "FLAT": "➖ FLAT"}[c["direction"]]
        L.append(f"🔮 ${c['symbol']} {arrow} · {c.get('horizon_days', '?')}d · "
                 f"{c.get('move_pct_low', '?')}% to {c.get('move_pct_high', '?')}% · confidence {c['confidence']}/10")
        L.append(f"   Why: {c.get('mechanism', '')}")
        L.append(f"   Priced in? {c.get('priced_in', 'n/a')} · Catalyst: {c.get('catalyst', 'n/a')}")
        L.append(f"   Wrong if: {c.get('wrong_if', 'n/a')}")
    for x in pr.get("second_order") or []:
        L.append(f"🧩 Inferred (she did NOT say this): ${x['symbol']} {x['direction']} — {x['why']}")
    return "\n".join(L)
