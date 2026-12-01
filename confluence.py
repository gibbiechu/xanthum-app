"""
confluence.py — cross-checks a candidate's direction against several
INDEPENDENT methods before it's allowed to be a final top pick.

This is explicitly not a "we found an edge that wins 80% of the time"
claim — no legitimate system can promise a fixed win rate on stock
direction (see the conversation that led to this file). What this DOES do
honestly: instead of trusting one method (TradingAgents' LLM debate) alone,
it checks whether methods that reason in completely different ways about
the same ticker actually agree. Agreement across independent methods is
a real (if partial) reduction in the chance any single method's blind spot
is driving the pick — it's not a guarantee, and disagreement is always
shown, never hidden or averaged away.

Four independent lenses, checked against the chart-rules signal already on
the candidate card (that's the hypothesis being tested, not a 5th vote):

  1. TradingAgents  — the LLM bull/bear debate (already run before this)
  2. Kronos         — a price-action foundation model forecast. Genuinely
                       different from the other two: no text reasoning at
                       all, pure learned pattern continuation over OHLCV.
  3. Backtested rules — how many of the 11 strategies in strategies.py are
                       CURRENTLY positioned the same direction, based on
                       their own historical entry/exit logic (forward-filled
                       from the last signal each one fired).
  4. Smart Money Concepts (smc.py) — market structure (BOS/CHoCH) from swing-
                       point sequence. No indicators, no learned model —
                       pure geometric read of the last few swing highs/lows,
                       a genuinely different mechanism from the other three.

Each lens can also have "no opinion" (Kronos unavailable/low-confidence,
strategies split evenly, TradingAgents errored) — those don't count against
or for agreement, they're just excluded from the denominator.
"""
from __future__ import annotations

TA_RATING_DIRECTION = {
    "Buy": "LONG", "Overweight": "LONG",
    "Sell": "SHORT", "Underweight": "SHORT",
    "Hold": None,
}


def _bars_for(ticker: str, period: str = "2y") -> list[dict]:   # 2y: 52w_high / time_series_momentum need >252 bars (1y = 251 → they never voted, bug found 2026-10-05)
    """Self-contained OHLCV fetch (not importing server.py, to avoid a
    circular import — server.py imports run.py which will import this
    module). Same yfinance source as everything else in XANTHUM."""
    try:
        import yfinance as yf
        hist = yf.Ticker(ticker).history(period=period, interval="1d")
        if hist is None or hist.empty:
            return []
        out = []
        for idx, row in hist.iterrows():
            out.append({"t": str(idx)[:10], "o": round(float(row["Open"]), 2),
                        "h": round(float(row["High"]), 2), "l": round(float(row["Low"]), 2),
                        "c": round(float(row["Close"]), 2),
                        "v": float(row.get("Volume", 0) or 0)})
        return out
    except Exception:
        return []


def _ta_vote(ta: dict | None) -> str | None:
    if not ta or ta.get("error"):
        return None
    return TA_RATING_DIRECTION.get(ta.get("rating"))


def _strategies_vote(bars: list[dict]) -> tuple[str | None, dict]:
    """Runs all 11 backtested strategies from strategies.py, forward-fills
    each one's last fired signal to get its CURRENT stance (a strategy only
    emits a signal on the exact crossing bar; forward-filling answers "what
    position would this strategy have you in right now"), then majority-
    votes across whichever ones currently have a nonzero stance."""
    if len(bars) < 60:
        return None, {"available": False, "reason": "not enough price history"}
    try:
        import strategies as st
        longs = shorts = flat = 0
        per_strategy = {}
        for meta in st.list_strategies():
            try:
                result = st.run_strategy(meta["id"], bars)
                sig = result["signals"]
                stance = 0
                for v in sig:  # forward-fill: last nonzero value wins
                    if v != 0:
                        stance = v
                per_strategy[meta["id"]] = "LONG" if stance > 0 else "SHORT" if stance < 0 else "FLAT"
                if stance > 0:
                    longs += 1
                elif stance < 0:
                    shorts += 1
                else:
                    flat += 1
            except Exception:
                continue
        total_opinionated = longs + shorts
        if total_opinionated == 0 or longs == shorts:
            vote = None
        else:
            vote = "LONG" if longs > shorts else "SHORT"
        return vote, {"available": True, "longs": longs, "shorts": shorts, "flat": flat,
                      "per_strategy": per_strategy}
    except Exception as e:
        return None, {"available": False, "reason": str(e)}


def _smc_vote(bars: list[dict]) -> tuple[str | None, dict]:
    """direction is only set on an actual BOS/CHoCH break — "structure
    intact, no break yet" correctly returns no vote rather than forcing an
    opinion, same "unavailable != penalized" rule as the other lenses."""
    try:
        import smc
        v, detail = smc.vote(bars)
        return v, {"available": True, **detail}
    except Exception as e:
        return None, {"available": False, "reason": str(e)}


def check(ticker: str, direction: str, ta: dict | None) -> dict:
    """direction: the card's own chart-rules signal ("LONG" or "SHORT") —
    the hypothesis every lens below is checked against.

    Returns {"agree": n, "total": m, "lenses": {...}} — "total" is only the
    lenses that actually had an opinion, so a Kronos-unavailable environment
    doesn't get silently penalized or silently boosted."""
    if direction not in ("LONG", "SHORT"):
        return {"agree": 0, "total": 0, "lenses": {}, "note": "NO TRADE — confluence not applicable"}

    lenses = {}
    agree = 0
    total = 0

    ta_v = _ta_vote(ta)
    if ta_v is not None:
        total += 1
        matched = ta_v == direction
        agree += 1 if matched else 0
        lenses["trading_agents"] = {"vote": ta_v, "agrees": matched}
    else:
        lenses["trading_agents"] = {"vote": None, "agrees": None}

    # Kronos lens REMOVED 2026-10-05 (owner): no proven edge (did worse than "always say down"; UP calls all lost).

    bars = _bars_for(ticker)
    s_v, s_detail = _strategies_vote(bars)
    if s_v is not None:
        total += 1
        matched = s_v == direction
        agree += 1 if matched else 0
        lenses["strategies"] = {"vote": s_v, "agrees": matched, **s_detail}
    else:
        lenses["strategies"] = {"vote": None, "agrees": None, **s_detail}

    smc_v, smc_detail = _smc_vote(bars)
    if smc_v is not None:
        total += 1
        matched = smc_v == direction
        agree += 1 if matched else 0
        lenses["smc"] = {"vote": smc_v, "agrees": matched, **smc_detail}
    else:
        lenses["smc"] = {"vote": None, "agrees": None, **smc_detail}

    return {"agree": agree, "total": total, "lenses": lenses}
